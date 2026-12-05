"""Precompute the data behind the demo website's charts -> demo/insights.json.

  python scripts/make_demo_data.py --artifacts artifacts/dinov2_s

Needs the cached features (scripts/extract_features.py). The JSON is committed so the
demo page works without the dataset.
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
from agrivision.model import logits_of, softmax  # noqa: E402
from agrivision.predictor import Predictor  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", default=str(C.ARTIFACT_DIR / C.DEFAULT_BACKBONE))
    a = ap.parse_args()
    art = Path(a.artifacts)
    P = Predictor(art, backbone=object())
    bb = P.meta["backbone"]
    man = pd.read_csv(C.DATA_DIR / "manifest.csv")

    def split(s):
        f = np.load(C.FEAT_DIR / bb / f"{s}.npz")
        z = logits_of(f["X"], P.W, P.b)
        p = softmax(z, P.T)
        return dict(s=P.ood.all_scores(f["X"], z, P.T)["combined"], p=p, y=f["y"], idx=f["idx"],
                    ok=(p.argmax(1) == f["y"]))

    val, test, ood = split("val"), split("test"), split("ood_test")
    fa, ft = split("field_adapt"), split("field_test")
    field = {k: np.concatenate([fa[k], ft[k]]) for k in fa}
    near = (man.loc[ood["idx"], "ood"] == "near").values

    # Trade-off curve: what each acceptance level on familiar validation photos means.
    tradeoff = []
    for acc in np.round(np.arange(0.50, 0.995, 0.01), 2):
        t = np.quantile(val["s"], acc)
        ans_t, ans_f = test["s"] <= t, field["s"] <= t
        tradeoff.append(dict(
            accept=float(acc),
            familiar_withheld=float(1 - ans_t.mean()),
            familiar_acc_answered=float(test["ok"][ans_t].mean()) if ans_t.any() else None,
            unseen_disease_withheld=float((ood["s"][near] > t).mean()),
            non_plant_withheld=float((ood["s"][~near] > t).mean()),
            farm_answered=float(ans_f.mean()),
            farm_acc_answered=float(field["ok"][ans_f].mean()) if ans_f.any() else None,
        ))

    def reliability(d, bins=10):
        conf = d["p"].max(1)
        edges = np.linspace(0, 1, bins + 1)
        out = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            m = (conf > lo) & (conf <= hi)
            out.append(dict(lo=float(lo), hi=float(hi), n=int(m.sum()),
                            conf=float(conf[m].mean()) if m.any() else None,
                            acc=float(d["ok"][m].mean()) if m.any() else None))
        return out

    R = json.loads((C.REPORT_DIR / art.name / "metrics.json").read_text())
    ablation = []
    for name, label in (("dinov2_s_clean", "Clean lab photos only"),
                        ("dinov2_s_aug", "+ field-style augmentation"),
                        ("dinov2_s", "+ background swap (final)")):
        f = C.REPORT_DIR / name / "metrics.json"
        if f.exists():
            r = json.loads(f.read_text())
            ablation.append(dict(name=label, familiar=r["familiar_test"]["accuracy"],
                                 farm=r["unseen_farms"]["accuracy"]))

    crops: dict[str, list[str]] = {}
    for n in C.CLASS_NAMES:
        crop, cond = n.split("___")
        crops.setdefault(crop.replace("_", " "), []).append(cond.replace("_", " "))

    ud = R["unfamiliar_detection"]
    per_unseen = {g.replace("___", " – ").replace("_", " "): v["abstain_rate_at_threshold"]
                  for g, v in ud.items() if isinstance(v, dict) and g in
                  set(C.UNFAMILIAR_TEST.values()) | {"Background_without_leaves", "imagenette"}}
    out = dict(
        current_accept=P.meta["id_accept"],
        headline=dict(
            familiar_accuracy=R["familiar_test"]["accuracy"],
            familiar_answered_accuracy=R["familiar_test"]["deployed"]["selective_accuracy"],
            farm_accuracy=R["unseen_farms"]["accuracy"],
            farm_crop_accuracy=R["unseen_farms"]["crop_accuracy"],
            farm_errors_withheld=R["unseen_farms"]["deployed"]["errors_caught"],
            ece_lab=R["familiar_test"]["calibration"]["ece"],
            ece_farm=R["unseen_farms"]["calibration"]["ece"],
            ece_farm_recal=R["field_adaptation"]["recalibrated_T_on_field"]["ece"],
            error_auroc_lab=R["familiar_test"]["error_detection"]["msp"]["auroc"],
            error_auroc_farm=R["unseen_farms"]["error_detection"]["msp"]["auroc"],
            unseen_auroc=ud["near (unseen diseases/crops)"]["combined"]["auroc"],
            non_plant_withheld=ud["far (non-plant / no leaf)"]["abstain_rate_at_threshold"],
            unseen_withheld=ud["near (unseen diseases/crops)"]["abstain_rate_at_threshold"],
            familiar_withheld=ud["familiar_test_abstain_rate"],
            n_train=int((man.split == "train").sum()), n_test=int((man.split == "test").sum()),
            n_farm=int(man.split.isin(["field_adapt", "field_test"]).sum()),
        ),
        tradeoff=tradeoff,
        reliability=dict(lab=reliability(test), farm=reliability(field)),
        per_class_farm={k.replace("___", " – ").replace("_", " "): v["accuracy"]
                        for k, v in R["unseen_farms"]["per_class"].items()},
        per_unseen_withheld=per_unseen,
        ablation=ablation,
        adaptation={k.split(" (")[0].replace("_", " "): v["accuracy"] for k, v in R["field_adaptation"].items()},
        crops=crops,
    )
    p = Path(__file__).resolve().parents[1] / "demo" / "insights.json"
    p.write_text(json.dumps(out, indent=1))
    print("wrote", p, f"{p.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
