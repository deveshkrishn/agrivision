"""Full evaluation for the four required axes + field adaptation.

  python scripts/evaluate.py --artifacts artifacts/dinov2_s

1. Familiar data accuracy        (PlantVillage held-out test, lab)
2. Error detection               (does the abstention score rank wrong answers last?)
3. Calibration                   (ECE / NLL / Brier, before vs after temperature scaling)
4. Unseen farms                  (PlantDoc real-field crops, zero-shot)
+  Unfamiliar-image detection    (held-out diseases/crops, leafless background, objects)
+  Field adaptation              (re-calibrate / few-shot head with PlantDoc train, test on PlantDoc test)
Writes reports/<name>/metrics.json and figures.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agrivision import config as C  # noqa: E402
from agrivision import metrics as M  # noqa: E402
from agrivision.model import OODScorer, fit_temperature, logits_of, softmax, train_linear_head  # noqa: E402
from agrivision.predictor import Predictor  # noqa: E402

# reference palette (light): blue, orange, aqua + text/grid inks
S1, S2, S3 = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.spines.top": False,
    "axes.spines.right": False, "font.size": 10, "axes.titlesize": 11, "axes.titlecolor": INK,
    "legend.frameon": False, "lines.linewidth": 2, "figure.dpi": 150,
})
TARGET_FIELD_ACC = 0.80  # accuracy target for risk-controlled abstention after field adaptation
SCORES = ("combined", "msp", "energy", "knn", "maha")


def load(backbone, split):
    d = np.load(C.FEAT_DIR / backbone / f"{split}.npz")
    return d["X"].astype(np.float32), d["y"], d["idx"]


def crop_of(i):
    return C.CLASS_NAMES[i].split("___")[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", default=str(C.ARTIFACT_DIR / C.DEFAULT_BACKBONE))
    a = ap.parse_args()
    art = Path(a.artifacts)
    P = Predictor(art, backbone=object())  # features are precomputed; no backbone needed
    bb, K, T = P.meta["backbone"], len(C.CLASS_NAMES), P.T
    out = C.REPORT_DIR / art.name
    out.mkdir(parents=True, exist_ok=True)
    man = pd.read_csv(C.DATA_DIR / "manifest.csv")

    D = {}
    for s in ("val", "test", "ood_test", "field_adapt", "field_test"):
        X, y, idx = load(bb, s)
        z = logits_of(X, P.W, P.b)
        D[s] = dict(X=X, y=y, idx=idx, z=z, p_raw=softmax(z), p=softmax(z, T),
                    s=P.ood.all_scores(X, z, T))
    # PlantDoc was never used for training -> all of it is unseen-farm test data
    D["field"] = {k: np.concatenate([D["field_adapt"][k], D["field_test"][k]])
                  for k in ("X", "y", "idx", "z", "p_raw", "p")}
    D["field"]["s"] = {k: np.concatenate([D["field_adapt"]["s"][k], D["field_test"]["s"][k]])
                       for k in D["test"]["s"]}
    groups = man.loc[D["field"]["idx"], "field_image"].values
    R: dict = {"model": {k: P.meta[k] for k in ("backbone", "timm_name", "temperature", "weight_decay",
                                                "combine_name", "threshold", "id_accept",
                                                "training_views")}}

    def block(d, grp=None):
        y, p, pr = d["y"], d["p"], d["p_raw"]
        pred = p.argmax(1)
        correct = (pred == y).astype(float)
        abst = d["s"]["combined"] > P.threshold
        acc_ci = M.bootstrap_ci(M.accuracy, y, pred, groups=grp)
        res = dict(
            n=int(len(y)), accuracy=M.accuracy(y, pred), accuracy_ci95=acc_ci,
            macro_f1=M.macro_f1(y, pred, labels=np.unique(y)),
            crop_accuracy=float(np.mean([crop_of(a) == crop_of(b) for a, b in zip(pred, y)])),
            healthy_vs_diseased_accuracy=float(np.mean(
                [("healthy" in C.CLASS_NAMES[a]) == ("healthy" in C.CLASS_NAMES[b]) for a, b in zip(pred, y)])),
            calibration_raw=M.calibration_report(pr, y), calibration=M.calibration_report(p, y),
            error_detection={k: M.detection_report(d["s"][k][correct == 1], d["s"][k][correct == 0])
                             for k in SCORES},
            deployed=dict(coverage=float(1 - abst.mean()),
                          selective_accuracy=float(correct[~abst].mean()) if (~abst).any() else None,
                          errors_caught=float(abst[correct == 0].mean()) if (correct == 0).any() else None,
                          correct_rejected=float(abst[correct == 1].mean())),
        )
        rc = {}
        for k in ("combined", "msp"):
            r = M.risk_coverage(d["s"][k], correct)
            rc[k] = r
            res.setdefault("selective", {})[k] = dict(
                aurc=r["aurc"], eaurc=r["eaurc"],
                **{f"risk@{c}": M.risk_at_coverage(r, c) for c in (0.5, 0.8, 0.9, 0.95, 1.0)})
        per = {}
        for c in np.unique(y):
            m = y == c
            per[C.CLASS_NAMES[c]] = dict(n=int(m.sum()), accuracy=float(correct[m].mean()))
        res["per_class"] = per
        return res, rc, correct

    # ---------------------------------------------------------------- 1-3 familiar
    R["familiar_test"], rc_test, corr_test = block(D["test"])
    # ---------------------------------------------------------------- 4 unseen farms
    R["unseen_farms"], rc_field, corr_field = block(D["field"], groups)

    # ---------------------------------------------------------------- unfamiliar
    ood_meta = man.loc[D["ood_test"]["idx"]]
    ood_groups = {"all_unfamiliar": np.ones(len(ood_meta), bool),
                  "near (unseen diseases/crops)": (ood_meta.ood == "near").values,
                  "far (non-plant / no leaf)": (ood_meta.ood == "far").values}
    for name in ood_meta.class_name.unique():
        ood_groups[name] = (ood_meta.class_name == name).values
    U = {}
    for g, m in ood_groups.items():
        U[g] = {k: M.detection_report(D["test"]["s"][k], D["ood_test"]["s"][k][m]) for k in SCORES}
        U[g]["abstain_rate_at_threshold"] = float((D["ood_test"]["s"]["combined"][m] > P.threshold).mean())
    U["familiar_test_abstain_rate"] = float((D["test"]["s"]["combined"] > P.threshold).mean())
    U["field_abstain_rate"] = float((D["field"]["s"]["combined"] > P.threshold).mean())
    R["unfamiliar_detection"] = U

    # ---------------------------------------------------------------- mixed stream
    def outcomes(d, familiar=True):
        ab = d["s"]["combined"] > P.threshold
        if not familiar:
            return dict(abstained=int(ab.sum()), wrongly_predicted=int((~ab).sum()))
        ok = d["p"].argmax(1) == d["y"]
        return dict(correct_predicted=int((ok & ~ab).sum()), wrong_predicted=int((~ok & ~ab).sum()),
                    correct_abstained=int((ok & ab).sum()), wrong_abstained=int((~ok & ab).sum()))
    R["outcomes"] = {"familiar_test": outcomes(D["test"]), "unseen_farms": outcomes(D["field"]),
                     "unfamiliar_test": outcomes(D["ood_test"], familiar=False)}

    # ---------------------------------------------------------------- field adaptation
    fa, ft = D["field_adapt"], D["field_test"]
    gtest = man.loc[ft["idx"], "field_image"].values
    Xtr = np.load(C.FEAT_DIR / bb / "train.npz")["X"].astype(np.float32)
    ytr = np.load(C.FEAT_DIR / bb / "train.npz")["y"]
    A = {}

    def eval_head(W, b, Tt, name, gate=None, tau=None):
        z = logits_of(ft["X"], W, b)
        p = softmax(z, Tt)
        pred = p.argmax(1)
        gate, tau = gate or P.ood, tau if tau is not None else P.threshold
        acc_mask = gate.all_scores(ft["X"], z, Tt)["combined"] <= tau
        ok = pred == ft["y"]
        A[name] = dict(accuracy=M.accuracy(ft["y"], pred),
                       coverage=float(acc_mask.mean()),
                       selective_accuracy=float(ok[acc_mask].mean()) if acc_mask.any() else None,
                       accuracy_ci95=M.bootstrap_ci(M.accuracy, ft["y"], pred, groups=gtest),
                       macro_f1=M.macro_f1(ft["y"], pred, labels=np.unique(ft["y"])),
                       **{k: v for k, v in M.calibration_report(p, ft["y"]).items() if k != "accuracy"})
    eval_head(P.W, P.b, T, "zero_shot")
    eval_head(P.W, P.b, fit_temperature(logits_of(fa["X"], P.W, P.b), fa["y"]), "recalibrated_T_on_field")
    rng = np.random.default_rng(C.SEED)
    for shots in (5, 20, None):
        sel = []
        for c in range(K):
            ix = np.where(fa["y"] == c)[0]
            sel.extend(rng.permutation(ix)[: shots or len(ix)])
        sel = np.array(sel)
        # half the field shots fit the head, half calibrate. Split by *source photo*:
        # crops from one photo are near-duplicates and would inflate calibration.
        photo = man.loc[fa["idx"][sel], "field_image"].values
        up = rng.permutation(np.unique(photo))
        fit_ix = sel[np.isin(photo, up[: len(up) // 2])]
        cal_ix = sel[~np.isin(photo, up[: len(up) // 2])]
        Xf = np.concatenate([Xtr, np.repeat(fa["X"][fit_ix], 5, 0)])
        yf = np.concatenate([ytr, np.repeat(fa["y"][fit_ix], 5)])
        W, b = train_linear_head(Xf, yf, K, weight_decay=P.meta["weight_decay"], epochs=40)
        Tt = fit_temperature(logits_of(fa["X"][cal_ix], W, b), fa["y"][cal_ix])
        # adapt the abstention gate too: field shots join the memory bank, and the
        # threshold is re-set to accept 95% of (lab val + held-out field shots)
        gate = OODScorer.fit(np.concatenate([Xtr, fa["X"][fit_ix]]), np.concatenate([ytr, fa["y"][fit_ix]]), K)
        Xref = np.concatenate([D["val"]["X"], fa["X"][cal_ix]])
        yref = np.concatenate([D["val"]["y"], fa["y"][cal_ix]])
        gate.set_reference(gate.all_scores(Xref, logits_of(Xref, W, b), Tt))
        gate.COMBINE = P.ood.COMBINE
        # Risk-controlled threshold: with labelled field images we can pick the
        # largest coverage whose answered *field* calibration images reach the
        # target accuracy (Geifman & El-Yaniv 2017), instead of a fixed 95% acceptance.
        nv = len(D["val"]["X"])
        cs = gate.combined(gate.all_scores(Xref, logits_of(Xref, W, b), Tt))[nv:]
        okc = (logits_of(Xref[nv:], W, b).argmax(1) == yref[nv:]).astype(float)
        order = np.argsort(cs)
        run_acc = np.cumsum(okc[order]) / np.arange(1, len(order) + 1)
        good = np.where(run_acc >= TARGET_FIELD_ACC)[0]
        tau = cs[order][good.max()] if len(good) else -np.inf
        eval_head(W, b, Tt, f"head_with_{shots or 'all'}{'_shots_per_class' if shots else '_field_labels'}"
                  f" (n={len(sel)})", gate, float(tau))
    R["field_adaptation"] = A

    (out / "metrics.json").write_text(json.dumps(R, indent=2))

    # ---------------------------------------------------------------- figures
    def reliab(ax, p, y, title):
        conf, correct = p.max(1), (p.argmax(1) == y).astype(float)
        rows = [r for r in M.reliability(conf, correct) if r["n"] > 0]
        ax.plot([0, 1], [0, 1], color=INK2, lw=1, ls="--", label="perfect calibration")
        ax.bar([(r["lo"] + r["hi"]) / 2 for r in rows], [r["acc"] for r in rows], width=0.09,
               color=S1, label="observed accuracy", edgecolor="white", linewidth=1)
        ax.plot([r["conf"] for r in rows], [r["conf"] for r in rows], "o", color=S2, ms=4,
                label="mean confidence in bin")
        e, _ = M.ece(conf, correct)
        ax.set(xlim=(0, 1), ylim=(0, 1), xlabel="confidence", ylabel="accuracy",
               title=f"{title}\nECE = {e:.3f}")

    fig, axs = plt.subplots(1, 4, figsize=(15, 3.8))
    reliab(axs[0], D["test"]["p_raw"], D["test"]["y"], "Familiar (lab) - raw")
    reliab(axs[1], D["test"]["p"], D["test"]["y"], "Familiar (lab) - temperature-scaled")
    reliab(axs[2], D["field"]["p_raw"], D["field"]["y"], "Unseen farms - raw")
    reliab(axs[3], D["field"]["p"], D["field"]["y"], "Unseen farms - temperature-scaled")
    axs[0].legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "reliability.png")
    plt.close(fig)

    fig, axs = plt.subplots(1, 2, figsize=(10, 3.8))
    for ax, rcs, corr, title in ((axs[0], rc_test, corr_test, "Familiar (lab) test"),
                                 (axs[1], rc_field, corr_field, "Unseen farms (PlantDoc)")):
        combo = " + ".join({"knn": "kNN distance", "maha": "Mahalanobis", "msp": "confidence",
                            "energy": "energy"}[c] for c in P.meta["combine"])
        for k, col, lab in (("combined", S1, f"abstention score ({combo})"),
                            ("msp", S2, "max softmax probability")):
            ax.plot(rcs[k]["coverage"], rcs[k]["risk"], color=col, label=f"{lab}  AURC={rcs[k]['aurc']:.3f}")
        ax.axhline(1 - corr.mean(), color=INK2, lw=1, ls="--", label="error with no abstention")
        ax.set(xlabel="coverage (fraction of images answered)", ylabel="error rate on answered images",
               title=title, xlim=(0, 1), ylim=(0, None))
        ax.legend(fontsize=8, loc="lower right")
    fig.tight_layout()
    fig.savefig(out / "risk_coverage.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 3.8))
    near = (ood_meta.ood == "near").values
    bins = np.linspace(0, 1.05, 60)
    for vals, col, lab in ((D["test"]["s"]["combined"], S1, "familiar test (lab)"),
                           (D["ood_test"]["s"]["combined"][near], S2, "unfamiliar: unseen diseases / crops"),
                           (D["ood_test"]["s"]["combined"][~near], S3, "unfamiliar: no leaf / non-plant")):
        ax.hist(np.clip(vals, 0, 1.05), bins=bins, color=col, alpha=0.55, label=lab, density=True)
    ax.axvline(P.threshold, color=INK, lw=1.5, ls="--")
    ax.text(P.threshold - 0.01, ax.get_ylim()[1] * 0.6, "answer  |  withhold", color=INK, fontsize=9,
            ha="center", va="bottom", rotation=90)
    ax.set(xlabel="abstention score (percentile vs familiar validation)", ylabel="density",
           title="Unfamiliar images score above the abstention threshold")
    ax.legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(out / "unfamiliar_scores.png")
    plt.close(fig)

    per = R["unseen_farms"]["per_class"]
    names = sorted(per, key=lambda n: per[n]["accuracy"])
    fig, ax = plt.subplots(figsize=(8, 7))
    ax.barh([n.replace("___", " - ").replace("_", " ") for n in names],
            [per[n]["accuracy"] for n in names], color=S1, height=0.7)
    for i, n in enumerate(names):
        ax.text(per[n]["accuracy"] + 0.01, i, f"{per[n]['accuracy']:.0%}  (n={per[n]['n']})",
                va="center", fontsize=7, color=INK2)
    ax.set(xlim=(0, 1.15), xlabel="accuracy on PlantDoc field crops",
           title="Unseen farms: per-class accuracy (zero-shot)")
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    fig.savefig(out / "field_per_class.png")
    plt.close(fig)
    print(json.dumps({k: R[k] for k in ("model", "outcomes", "field_adaptation")}, indent=1))
    print("familiar acc", R["familiar_test"]["accuracy"], "field acc", R["unseen_farms"]["accuracy"])
    print("unfamiliar AUROC", {g: round(U[g]["combined"]["auroc"], 4) for g in list(ood_groups)[:3]})
    print("wrote", out)


if __name__ == "__main__":
    main()
