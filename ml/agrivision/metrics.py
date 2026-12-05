"""Evaluation metrics: accuracy, calibration, error detection, OOD detection."""
from __future__ import annotations

import numpy as np
from sklearn.metrics import average_precision_score, f1_score, roc_auc_score


def accuracy(y, pred):
    return float((y == pred).mean())


def macro_f1(y, pred, labels=None):
    return float(f1_score(y, pred, average="macro", labels=labels, zero_division=0))


def bootstrap_ci(fn, *arrays, n=1000, seed=0, groups=None):
    """95% percentile bootstrap CI. If `groups` is given, resample whole groups
    (e.g. all leaf crops from the same field photo) to respect correlation."""
    rng = np.random.default_rng(seed)
    N = len(arrays[0])
    if groups is not None:
        ug, inv = np.unique(groups, return_inverse=True)
        members = [np.where(inv == g)[0] for g in range(len(ug))]
    vals = []
    for _ in range(n):
        if groups is None:
            ix = rng.integers(0, N, N)
        else:
            ix = np.concatenate([members[g] for g in rng.integers(0, len(ug), len(ug))])
        vals.append(fn(*[a[ix] for a in arrays]))
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


# ------------------------------------------------------------------ calibration
def ece(conf, correct, n_bins=15):
    bins = np.linspace(0, 1, n_bins + 1)
    e, m = 0.0, 0.0
    for lo, hi in zip(bins[:-1], bins[1:]):
        s = (conf > lo) & (conf <= hi)
        if s.any():
            gap = abs(correct[s].mean() - conf[s].mean())
            e += s.mean() * gap
            m = max(m, gap)
    return float(e), float(m)


def reliability(conf, correct, n_bins=10):
    bins = np.linspace(0, 1, n_bins + 1)
    rows = []
    for lo, hi in zip(bins[:-1], bins[1:]):
        s = (conf > lo) & (conf <= hi)
        rows.append(dict(lo=lo, hi=hi, n=int(s.sum()),
                         acc=float(correct[s].mean()) if s.any() else None,
                         conf=float(conf[s].mean()) if s.any() else None))
    return rows


def nll(probs, y):
    return float(-np.log(np.clip(probs[np.arange(len(y)), y], 1e-12, 1)).mean())


def brier(probs, y):
    oh = np.zeros_like(probs)
    oh[np.arange(len(y)), y] = 1
    return float(((probs - oh) ** 2).sum(1).mean())


def calibration_report(probs, y):
    conf, pred = probs.max(1), probs.argmax(1)
    correct = (pred == y).astype(float)
    e, m = ece(conf, correct)
    return dict(ece=e, mce=m, nll=nll(probs, y), brier=brier(probs, y),
                mean_conf=float(conf.mean()), accuracy=float(correct.mean()))


# ------------------------------------------------------- detection (higher = flag)
def fpr_at_tpr(pos_scores, neg_scores, tpr=0.95):
    """FPR on negatives when the threshold catches `tpr` of positives."""
    thr = np.quantile(pos_scores, 1 - tpr)
    return float((neg_scores >= thr).mean())


def detection_report(neg_scores, pos_scores):
    """pos = the thing we want to flag (an error, or an unfamiliar image)."""
    s = np.concatenate([neg_scores, pos_scores])
    t = np.concatenate([np.zeros(len(neg_scores)), np.ones(len(pos_scores))])
    if len(pos_scores) == 0 or len(neg_scores) == 0:
        return dict(auroc=None, aupr=None, fpr95=None, n_pos=len(pos_scores), n_neg=len(neg_scores))
    return dict(auroc=float(roc_auc_score(t, s)), aupr=float(average_precision_score(t, s)),
                fpr95=fpr_at_tpr(pos_scores, neg_scores), n_pos=int(len(pos_scores)),
                n_neg=int(len(neg_scores)))


# ------------------------------------------------------------- selective prediction
def risk_coverage(uncertainty, correct):
    """Sort by confidence; return coverage, selective risk and AURC."""
    order = np.argsort(uncertainty, kind="stable")
    err = 1 - correct[order]
    n = np.arange(1, len(err) + 1)
    risk = np.cumsum(err) / n
    cov = n / len(err)
    # optimal AURC for the same error rate -> excess AURC (E-AURC)
    e = err.mean()
    opt = np.cumsum(np.sort(err)) / n
    return dict(coverage=cov, risk=risk, aurc=float(risk.mean()),
                eaurc=float(risk.mean() - opt.mean()), base_error=float(e))


def risk_at_coverage(rc, c):
    i = min(int(np.ceil(c * len(rc["coverage"]))) - 1, len(rc["coverage"]) - 1)
    return float(rc["risk"][i])
