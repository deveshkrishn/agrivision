"""Extract frozen-backbone embeddings for every split in the manifest.

  python scripts/extract_features.py --backbone dinov2_s --aug-views 2

Writes ml/data/features/<backbone>/<split>.npz (X, y, idx) and, for train,
train_aug.npz with augmented views.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agrivision import config as C  # noqa: E402
from agrivision.backbone import aug_tf, embed, eval_tf, load_backbone  # noqa: E402
from agrivision.bgswap import bg_swap  # noqa: E402


class DS(Dataset):
    def __init__(self, df, tf, swap=False):
        self.paths, self.tf, self.swap = df.path.tolist(), tf, swap
        self.pool = [str(C.DATA_DIR / p) for p in self.paths]

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        img = Image.open(C.DATA_DIR / self.paths[i]).convert("RGB")
        if self.swap:
            img = bg_swap(img, self.pool)
        return self.tf(img)


def run(model, df, tf, bs=64, swap=False):
    dl = DataLoader(DS(df, tf, swap), batch_size=bs, num_workers=2)
    out = [embed(model, x).numpy().astype(np.float32) for x in dl]
    return np.concatenate(out)


def bgswap_views(model, df, n, out):
    f = out / "train_bgswap.npz"
    if n and not f.exists():
        d = df[df.split == "train"]
        Xs = [run(model, d, aug_tf, swap=True) for _ in range(n)]
        np.savez(f, X=np.concatenate(Xs), y=np.tile(d.label.values, n), idx=np.tile(d.index.values, n))
        print("train_bgswap done", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backbone", default=C.DEFAULT_BACKBONE, choices=list(C.BACKBONES))
    ap.add_argument("--aug-views", type=int, default=2)
    ap.add_argument("--bgswap-views", type=int, default=2,
                    help="extra views with the lab background replaced by synthetic clutter")
    a = ap.parse_args()
    torch.set_num_threads(4)
    torch.manual_seed(C.SEED)
    np.random.seed(C.SEED)
    df = pd.read_csv(C.DATA_DIR / "manifest.csv")
    out = C.FEAT_DIR / a.backbone
    out.mkdir(parents=True, exist_ok=True)
    model = load_backbone(a.backbone)
    for split, d in df.groupby("split", sort=False):
        f = out / f"{split}.npz"
        if f.exists():
            continue
        t = time.time()
        X = run(model, d, eval_tf)
        np.savez(f, X=X, y=d.label.values, idx=d.index.values)
        print(f"{a.backbone} {split}: {X.shape} in {time.time() - t:.0f}s", flush=True)
    f = out / "train_aug.npz"
    if a.aug_views and not f.exists():
        d = df[df.split == "train"]
        Xs = [run(model, d, aug_tf) for _ in range(a.aug_views)]
        np.savez(f, X=np.concatenate(Xs), y=np.tile(d.label.values, a.aug_views),
                 idx=np.tile(d.index.values, a.aug_views))
        print(f"{a.backbone} train_aug done", flush=True)
    bgswap_views(model, df, a.bgswap_views, out)


if __name__ == "__main__":
    main()

