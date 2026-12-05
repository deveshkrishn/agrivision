"""Classifier head, temperature calibration and unfamiliar-image (OOD) scoring.

Everything here works on L2-normalised backbone embeddings, so it is cheap to
train on CPU and to ship (a few MB of numpy arrays).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import torch
import torch.nn.functional as F


# --------------------------------------------------------------------------- head
def train_linear_head(X: np.ndarray, y: np.ndarray, n_classes: int, weight_decay: float,
                      epochs: int = 60, lr: float = 0.05, bs: int = 512, seed: int = 0,
                      label_smoothing: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Multinomial logistic regression (one linear layer) trained with AdamW."""
    torch.set_num_threads(1)  # tiny matmuls: extra threads only add contention
    g = torch.Generator().manual_seed(seed)
    Xt, yt = torch.from_numpy(X).float(), torch.from_numpy(y).long()
    lin = torch.nn.Linear(X.shape[1], n_classes)
    opt = torch.optim.AdamW(lin.parameters(), lr=lr, weight_decay=weight_decay)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    # inverse-frequency class weights: PlantVillage is imbalanced
    w = torch.bincount(yt, minlength=n_classes).float()
    w = (w.sum() / (n_classes * w.clamp(min=1)))
    for _ in range(epochs):
        perm = torch.randperm(len(Xt), generator=g)
        for i in range(0, len(Xt), bs):
            b = perm[i:i + bs]
            # features are unit-norm; scale so logits have a useful range
            loss = F.cross_entropy(lin(Xt[b] * 10), yt[b], weight=w, label_smoothing=label_smoothing)
            opt.zero_grad()
            loss.backward()
            opt.step()
        sched.step()
    return lin.weight.detach().numpy() * 10, lin.bias.detach().numpy()


def logits_of(X: np.ndarray, W: np.ndarray, b: np.ndarray) -> np.ndarray:
    return X @ W.T + b


def softmax(z: np.ndarray, T: float = 1.0) -> np.ndarray:
    z = z / T
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def fit_temperature(logits: np.ndarray, y: np.ndarray) -> float:
    """Temperature scaling (Guo et al. 2017): one scalar minimising val NLL."""
    z, t = torch.from_numpy(logits).double(), torch.from_numpy(y).long()
    logT = torch.zeros(1, dtype=torch.double, requires_grad=True)
    opt = torch.optim.LBFGS([logT], lr=0.1, max_iter=200)

    def closure():
        opt.zero_grad()
        loss = F.cross_entropy(z / logT.exp(), t)
        loss.backward()
        return loss

    opt.step(closure)
    return float(logT.detach().exp())


# --------------------------------------------------------------------------- OOD
@dataclass
class OODScorer:
    """Scores where *higher = more unfamiliar*.

    knn   : cosine distance to the k-th nearest training embedding (Sun et al. 2022)
    maha  : min class-conditional Mahalanobis distance, shared covariance (Lee et al. 2018)
    msp   : 1 - calibrated max softmax probability (Hendrycks & Gimpel 2017)
    energy: -T * logsumexp(logits / T) (Liu et al. 2020)
    """
    bank: np.ndarray                      # (N, D) train embeddings, float16
    means: np.ndarray                     # (K, D)
    prec: np.ndarray                      # (D, D) shared precision
    k: int = 10
    ref: dict = field(default_factory=dict)  # score -> sorted ID-val scores (for percentiles)

    @classmethod
    def fit(cls, X: np.ndarray, y: np.ndarray, n_classes: int, k: int = 10, shrink: float = 0.1):
        means = np.stack([X[y == c].mean(0) for c in range(n_classes)])
        Z = X - means[y]
        cov = Z.T @ Z / len(Z)
        cov = (1 - shrink) * cov + shrink * np.trace(cov) / cov.shape[0] * np.eye(cov.shape[0])
        return cls(bank=X.astype(np.float16), means=means.astype(np.float32),
                   prec=np.linalg.inv(cov).astype(np.float32), k=k)

    def knn(self, X: np.ndarray, chunk: int = 2048) -> np.ndarray:
        bank = torch.from_numpy(self.bank.astype(np.float32))
        out = []
        for i in range(0, len(X), chunk):
            sim = torch.from_numpy(X[i:i + chunk]).float() @ bank.T
            out.append(1 - sim.topk(self.k, dim=1).values[:, -1].numpy())
        return np.concatenate(out)

    def maha(self, X: np.ndarray) -> np.ndarray:
        # (x-mu)' P (x-mu) = x'Px - 2 x'P mu + mu'P mu, without an (N, K, D) tensor
        XP = X @ self.prec
        mP = self.means @ self.prec
        m = (XP * X).sum(1, keepdims=True) - 2 * XP @ self.means.T + (mP * self.means).sum(1)[None]
        return m.min(1)

    def all_scores(self, X: np.ndarray, logits: np.ndarray, T: float) -> dict[str, np.ndarray]:
        p = softmax(logits, T)
        z = logits / T
        lse = z.max(1) + np.log(np.exp(z - z.max(1, keepdims=True)).sum(1))
        s = {"knn": self.knn(X), "maha": self.maha(X), "msp": 1 - p.max(1), "energy": -T * lse}
        if self.ref:
            s["combined"] = self.combined(s)
        return s

    # Combined score: each base score mapped to its ID-val percentile, then max.
    # "Unfamiliar if *either* the image is far from all training data *or* the
    # classifier cannot decide" -- robust to whichever signal fires.
    COMBINE = ("knn", "msp")

    def set_reference(self, val_scores: dict[str, np.ndarray]) -> None:
        self.ref = {k: np.sort(v) for k, v in val_scores.items() if k != "combined"}

    def pct(self, name: str, s: np.ndarray) -> np.ndarray:
        r = self.ref[name]
        return np.searchsorted(r, s, side="right") / len(r)

    def combined(self, s: dict[str, np.ndarray]) -> np.ndarray:
        # tie-break with raw kNN distance so the score stays continuous beyond the ID range
        return np.max([self.pct(n, s[n]) for n in self.COMBINE], axis=0) + 1e-3 * s["knn"]
