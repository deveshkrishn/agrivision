"""Train the head, calibrate it, fit the unfamiliar-image detector, set thresholds.

  python scripts/train.py --backbone dinov2_s

Only `train` (+ augmented views), `val` (familiar, lab) and `ood_val` (held-out
classes + textures) are touched here. Test splits and PlantDoc are never seen.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agrivision import config as C  # noqa: E402
from agrivision.metrics import detection_report, nll  # noqa: E402
from agrivision.model import OODScorer, fit_temperature, logits_of, softmax, train_linear_head  # noqa: E402

CANDIDATES = {
    "knn": ("knn",), "maha": ("maha",), "msp": ("msp",), "energy": ("energy",),
    "knn+msp": ("knn", "msp"), "maha+msp": ("maha", "msp"), "knn+maha": ("knn", "maha"),
}


def load(backbone, split):
    d = np.load(C.FEAT_DIR / backbone / f"{split}.npz")
    return d["X"].astype(np.float32), d["y"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backbone", default=C.DEFAULT_BACKBONE, choices=list(C.BACKBONES))
    ap.add_argument("--views", default="aug,bgswap",
                    help="extra training views to use: comma list of aug,bgswap ('' = clean only)")
    ap.add_argument("--id-accept", type=float, default=0.95,
                    help="fraction of familiar val images that must be accepted")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = Path(a.out) if a.out else C.ARTIFACT_DIR / a.backbone
    out.mkdir(parents=True, exist_ok=True)
    K = len(C.CLASS_NAMES)

    Xtr, ytr = load(a.backbone, "train")
    Xfit, yfit = Xtr, ytr
    used_views = ["clean"]
    for view in a.views.split(","):
        if view and (C.FEAT_DIR / a.backbone / f"train_{view}.npz").exists():
            Xa, ya = load(a.backbone, f"train_{view}")
            Xfit, yfit = np.concatenate([Xfit, Xa]), np.concatenate([yfit, ya])
            used_views.append(view)
    print("training views:", used_views, Xfit.shape)
    Xva, yva = load(a.backbone, "val")
    Xoo, _ = load(a.backbone, "ood_val")
    oo_src = pd.read_csv(C.DATA_DIR / "manifest.csv").loc[
        np.load(C.FEAT_DIR / a.backbone / "ood_val.npz")["idx"], "class_name"].values

    # 1. head: pick weight decay by val NLL (temperature-free)
    best = None
    for wd in (1e-4, 1e-3, 1e-2, 5e-2):
        W, b = train_linear_head(Xfit, yfit, K, weight_decay=wd)
        z = logits_of(Xva, W, b)
        acc = float((z.argmax(1) == yva).mean())
        score = nll(softmax(z, fit_temperature(z, yva)), yva)
        print(f"wd={wd:g}  val_acc={acc:.4f}  val_nll(after T)={score:.4f}")
        if best is None or score < best[0]:
            best = (score, wd, W, b)
    _, wd, W, b = best

    # 2. temperature scaling on val
    zva = logits_of(Xva, W, b)
    T = fit_temperature(zva, yva)
    print(f"chosen wd={wd:g}  temperature={T:.3f}")

    # 3. unfamiliar-image detector (fit on clean train embeddings only)
    ood = OODScorer.fit(Xtr, ytr, K)
    s_va = ood.all_scores(Xva, zva, T)
    ood.set_reference(s_va)
    s_oo = ood.all_scores(Xoo, logits_of(Xoo, W, b), T)

    # 4. choose which signals to combine, using ood_val only
    sel = {}
    for name, combo in CANDIDATES.items():
        ood.COMBINE = combo
        neg = ood.combined(s_va) if len(combo) > 1 else s_va[combo[0]]
        pos = ood.combined(s_oo) if len(combo) > 1 else s_oo[combo[0]]
        per = {src: detection_report(neg, pos[oo_src == src])["auroc"] for src in np.unique(oo_src)}
        sel[name] = dict(pooled=detection_report(neg, pos), per_source_auroc=per,
                         macro_auroc=float(np.mean(list(per.values()))))
        print(f"  {name:9s} ood_val macro-AUROC={sel[name]['macro_auroc']:.4f} "
              + " ".join(f"{k[:12]}={v:.3f}" for k, v in per.items()))
    # Every *type* of unfamiliar image counts equally (macro over sources), so a single
    # hard look-alike class cannot dictate the choice. Near-ties (<0.01) go to
    # combinations, which cover both "far from training data" and "classifier confused".
    top = max(v["macro_auroc"] for v in sel.values())
    choice = max((n for n in sel if sel[n]["macro_auroc"] >= top - 0.01),
                 key=lambda n: (len(CANDIDATES[n]), sel[n]["macro_auroc"]))
    ood.COMBINE = CANDIDATES[choice]
    s_va["combined"] = ood.combined(s_va)
    tau = float(np.quantile(s_va["combined"], a.id_accept))
    print(f"abstention score = {choice}; threshold = {tau:.4f} (accepts {a.id_accept:.0%} of familiar val)")

    np.savez(out / "head.npz", W=W.astype(np.float32), b=b.astype(np.float32), T=np.float32(T))
    np.savez(out / "ood.npz", bank=ood.bank, means=ood.means, prec=ood.prec,
             **{f"ref_{k}": v for k, v in ood.ref.items()})
    meta = dict(backbone=a.backbone, timm_name=C.BACKBONES[a.backbone], img_size=C.IMG_SIZE,
                class_names=C.CLASS_NAMES, weight_decay=wd, temperature=T, knn_k=ood.k,
                combine=list(ood.COMBINE), combine_name=choice, threshold=tau,
                id_accept=a.id_accept, training_views=used_views,
                ood_val_selection=sel)
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    print("saved ->", out)


if __name__ == "__main__":
    main()
