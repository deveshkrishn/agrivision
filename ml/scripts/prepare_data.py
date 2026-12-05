"""Build the image manifest from the raw Hugging Face parquet files.

Inputs (download with scripts/download_data.py):
  plant_village/  DScomp380/plant_village   (lab photos, 39 classes incl. background)
  PlantDoc/       agyaatcoder/PlantDoc      (real-field photos with leaf bounding boxes)
  dtd/            tanganke/dtd (test split) (textures: soil, bark, fabric... far-OOD)
  imagenette/     johnowhitaker/imagenette2-320 (everyday objects: far-OOD)

Output: ml/data/images/<split>/*.jpg and ml/data/manifest.csv with columns
  path, split, label (familiar idx or -1), class_name, source, domain, ood
Splits:
  train / val / test        familiar PlantVillage (lab)
  ood_val                   held-out PV classes (val group) + DTD textures
  ood_test                  held-out PV classes (test group) + PV background + Imagenette
  field_adapt / field_test  PlantDoc leaf crops (unseen farms); train/test of PlantDoc
"""
from __future__ import annotations

import glob
import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agrivision import config as C  # noqa: E402

OUT = C.DATA_DIR / "images"


def save(img: Image.Image, split: str, name: str, max_side: int = 320) -> str:
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    p = OUT / split / f"{name}.jpg"
    p.parent.mkdir(parents=True, exist_ok=True)
    img.save(p, quality=92)
    return str(p.relative_to(C.DATA_DIR))


def iter_parquet(pattern: str, columns=None, batch_size=256):
    for f in sorted(glob.glob(str(C.RAW_DIR / pattern))):
        pf = pq.ParquetFile(f)
        for b in pf.iter_batches(batch_size=batch_size, columns=columns):
            yield from b.to_pylist()


def main() -> None:
    rng = np.random.default_rng(C.SEED)
    rows: list[dict] = []

    # ---------- PlantVillage: choose indices per label first (cheap), then decode
    labels = [r["label"] for r in iter_parquet("plant_village/data/*.parquet", ["label"], 4096)]
    labels = np.array(labels)
    assign: dict[int, tuple[str, int, str, str]] = {}  # global row idx -> (split, label, class, ood)
    for pv, (name, _) in C.FAMILIAR.items():
        idx = rng.permutation(np.where(labels == pv)[0])[: C.PV_CAP_PER_CLASS]
        n_tr = int(round(len(idx) * C.PV_SPLIT[0]))
        n_va = int(round(len(idx) * C.PV_SPLIT[1]))
        for j, i in enumerate(idx):
            split = "train" if j < n_tr else "val" if j < n_tr + n_va else "test"
            assign[int(i)] = (split, C.PV_TO_IDX[pv], name, "none")
    for group, split in ((C.UNFAMILIAR_VAL, "ood_val"), (C.UNFAMILIAR_TEST, "ood_test")):
        for pv, name in group.items():
            for i in rng.permutation(np.where(labels == pv)[0])[: C.NEAR_OOD_CAP]:
                assign[int(i)] = (split, -1, name, "near")
    for i in rng.permutation(np.where(labels == C.PV_BACKGROUND)[0])[: C.FAR_OOD_CAP]:
        assign[int(i)] = ("ood_test", -1, "Background_without_leaves", "far")

    for gi, r in enumerate(iter_parquet("plant_village/data/*.parquet")):
        if gi in assign:
            split, lab, name, ood = assign[gi]
            path = save(Image.open(io.BytesIO(r["image"]["bytes"])), split, f"pv_{gi}")
            rows.append(dict(path=path, split=split, label=lab, class_name=name,
                             source="plantvillage", domain="lab", ood=ood))
    print("plantvillage done", len(rows))

    # ---------- Far-OOD: DTD textures -> ood_val, Imagenette objects -> ood_test
    for pattern, split, src in (("dtd/data/*.parquet", "ood_val", "dtd"),
                                ("imagenette/data/*.parquet", "ood_test", "imagenette")):
        all_rows = list(iter_parquet(pattern, ["label"], 4096))
        keep = set(rng.permutation(len(all_rows))[: C.FAR_OOD_CAP].tolist())
        for gi, r in enumerate(iter_parquet(pattern)):
            if gi in keep:
                path = save(Image.open(io.BytesIO(r["image"]["bytes"])), split, f"{src}_{gi}")
                rows.append(dict(path=path, split=split, label=-1, class_name=src,
                                 source=src, domain="other", ood="far"))
    print("far-ood done", len(rows))

    # ---------- PlantDoc leaf crops (unseen farms)
    for part, split in (("train", "field_adapt"), ("test", "field_test")):
        for r in iter_parquet(f"PlantDoc/data/{part}-*.parquet", batch_size=32):
            img = Image.open(io.BytesIO(r["image"]["bytes"])).convert("RGB")
            W, H = img.size
            obj = r["objects"]
            for k, (bbox, cat) in enumerate(zip(obj["bbox"], obj["category"])):
                if cat not in C.PLANTDOC_TO_IDX:
                    continue
                x, y, w, h = bbox
                if w < C.PLANTDOC_MIN_SIDE or h < C.PLANTDOC_MIN_SIDE:
                    continue
                px, py = 0.08 * w, 0.08 * h
                box = (max(0, x - px), max(0, y - py), min(W, x + w + px), min(H, y + h + py))
                if min(box[2] - box[0], box[3] - box[1]) < C.PLANTDOC_MIN_SIDE:
                    continue  # box lies (mostly) outside the image: bad annotation
                lab = C.PLANTDOC_TO_IDX[cat]
                path = save(img.crop(box), split, f"pd_{r['image_id']}_{k}")
                rows.append(dict(path=path, split=split, label=lab, class_name=C.CLASS_NAMES[lab],
                                 source="plantdoc", domain="field", ood="none",
                                 field_image=int(r["image_id"])))
    df = pd.DataFrame(rows)
    df.to_csv(C.DATA_DIR / "manifest.csv", index=False)
    print(df.groupby(["split", "ood"]).size())


if __name__ == "__main__":
    main()
