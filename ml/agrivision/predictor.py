"""Inference: image -> crop condition prediction *or* a reasoned abstention."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import config as C
from .backbone import embed_pil, load_backbone
from .model import OODScorer, logits_of, softmax


def pretty(name: str) -> tuple[str, str]:
    crop, cond = name.split("___")
    return crop.replace("_", " "), cond.replace("_", " ")


class Predictor:
    def __init__(self, artifact_dir: str | Path | None = None, backbone=None):
        d = Path(artifact_dir or C.ARTIFACT_DIR / C.DEFAULT_BACKBONE)
        self.meta = json.loads((d / "meta.json").read_text())
        h = np.load(d / "head.npz")
        self.W, self.b, self.T = h["W"], h["b"], float(h["T"])
        o = np.load(d / "ood.npz")
        self.ood = OODScorer(bank=o["bank"], means=o["means"], prec=o["prec"], k=self.meta["knn_k"],
                             ref={k[4:]: o[k] for k in o.files if k.startswith("ref_")})
        self.ood.COMBINE = tuple(self.meta["combine"])
        self.threshold = self.meta["threshold"]
        self.classes = self.meta["class_names"]
        self.backbone = backbone or load_backbone(self.meta["backbone"])

    def predict_features(self, X: np.ndarray, top_k: int = 3) -> list[dict]:
        z = logits_of(X, self.W, self.b)
        p = softmax(z, self.T)
        s = self.ood.all_scores(X, z, self.T)
        out = []
        for i in range(len(X)):
            order = np.argsort(-p[i])[:top_k]
            pcts = {n: float(self.ood.pct(n, s[n][i : i + 1])[0]) for n in self.ood.COMBINE}
            abstain = bool(s["combined"][i] > self.threshold)
            # Why abstain: far from all training images -> unfamiliar; else ambiguous
            reason = None
            if abstain:
                reason = "unfamiliar" if pcts.get("knn", pcts.get("maha", 0)) >= max(pcts.values()) else "uncertain"
            crop, cond = pretty(self.classes[order[0]])
            out.append(dict(
                decision="abstain" if abstain else "predict",
                abstain_reason=reason,
                label=self.classes[order[0]],
                crop=crop, condition=cond,
                healthy=cond.lower() == "healthy",
                confidence=float(p[i, order[0]]),
                top_k=[dict(label=self.classes[j], prob=float(p[i, j])) for j in order],
                familiarity=float(1 - min(1.0, s["combined"][i])),
                scores={k: float(v[i]) for k, v in s.items()},
                threshold=self.threshold,
            ))
        return out

    def predict(self, images: list[Image.Image], top_k: int = 3) -> list[dict]:
        X = embed_pil(self.backbone, images).numpy().astype(np.float32)
        return self.predict_features(X, top_k)
