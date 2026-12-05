# AgriVision — crop-condition vision that knows when not to answer

**Problem 01.** Build an agricultural vision model that predicts a crop's condition from a
leaf photo, and *withholds* a prediction on unfamiliar images. Evaluate accuracy on familiar
data, error detection, calibration, and performance on unseen farms.

This project builds on the [AgriSpectra](https://github.com/Aesthetic002/envel) web app (leaf
greenness mapping, weather-based Crop Health Index, GPT-4o advice). It adds a trained crop-condition
model with an explicit abstention mechanism and a full evaluation harness. The original
repository is unchanged.

```
agrivision/
├── ml/                     # the model (Python)
│   ├── agrivision/         # library: config, backbone, head+calibration+OOD, metrics, predictor
│   ├── scripts/            # download → prepare → extract → train → evaluate → report, + serve
│   ├── artifacts/dinov2_s/ # trained model (head, temperature, OOD statistics, thresholds)
│   └── reports/            # REPORT.md, metrics.json and figures
└── web/                    # Next.js app (AgriSpectra) wired to the model
```

## How it works

1. **Backbone (frozen):** DINOv2 ViT-S/14 (self-supervised, 22M params) turns a leaf photo into a
   384-d embedding. Nothing is fine-tuned, so the whole pipeline trains on a laptop CPU.
2. **Head:** a linear softmax classifier over **29 crop–condition classes**: the PlantVillage
   classes that also exist in PlantDoc, so field performance can be measured on the same labels.
   It is trained on clean images plus two kinds of extra views:
   - *Field-style augmentation:* crop, rotation, colour, blur.
   - *Background swap:* the lab leaf is segmented and pasted onto synthetic cluttered scenes made
     only from other training images. This targets the lab→field gap.
3. **Calibration:** temperature scaling fitted on familiar validation images.
4. **Abstention ("I don't know"):** the model withholds a prediction when **either** signal fires:
   - The image is far from everything seen in training: Mahalanobis or kNN distance in embedding
     space. This catches non-plants, leafless frames, new crops and other imaging conditions.
   - The classifier is unsure between conditions: calibrated max-probability. This catches unseen
     diseases that look like known ones.

   Each signal is converted to a percentile on familiar validation data. The final score is their
   maximum, thresholded to accept 95% of familiar images. The choice of which signals to combine
   was made on a separate set of unfamiliar *types* (`ood_val`). Test-time unfamiliar types were
   never used for tuning.

## Data and splits

| Split | Source | Used for |
|---|---|---|
| train / val / test | PlantVillage, the 29 familiar classes (≤700/class, 60/15/25) | fit head · calibrate + threshold · **familiar accuracy** |
| ood_val | 3 held-out PlantVillage diseases + DTD textures | choosing the abstention score |
| ood_test | 6 *other* held-out PlantVillage diseases/crops, leafless backgrounds, Imagenette objects | **unfamiliar-image detection** |
| field (adapt + test) | PlantDoc real-field photos, cropped to annotated leaves (8.3k crops) | **unseen farms** (never trained on) |

All data comes from the Hugging Face Hub: `DScomp380/plant_village`, `agyaatcoder/PlantDoc`,
`tanganke/dtd`, `johnowhitaker/imagenette2-320`.

## Results

See **[ml/reports/REPORT.md](ml/reports/REPORT.md)** for every number, confidence intervals and figures.

| Evaluation axis | Result (final model, DINOv2 + background-swap) |
|---|---|
| **Accuracy on familiar data** (PlantVillage test, 29 classes) | **97.5%** (macro-F1 0.976); 98.6% on the 94.7% it answers |
| **Error detection** (does the score rank wrong answers as least certain?) | AUROC 0.961 lab / 0.733 field (confidence); AURC 0.002 lab |
| **Calibration** (ECE, 15 bins) | lab 0.012 → **0.005** after temperature scaling; field **0.412** (overconfident) → 0.078 after re-fitting T on field photos |
| **Unseen farms** (PlantDoc field photos, zero-shot) | **44.5%** [95% CI 42.4–46.5]; crop correct 67.0%, healthy-vs-diseased 83.9%. Up from 38.9% without augmentation |
| **Withholding on unfamiliar images** | AUROC **1.000** non-plant/no-leaf (100.0% withheld), **0.903** unseen diseases/crops; 5.3% of familiar images withheld |
| **With field labels** (PlantDoc-train → PlantDoc-test) | 20 photos/class: 39.7% → 54.0%; all labels: 62.2% |

## Reproduce

```bash
cd ml
pip install -r requirements.txt
python scripts/download_data.py        # ~2.6 GB into ../../data (override with AGRIVISION_RAW)
python scripts/prepare_data.py         # manifest + resized images in ml/data
python scripts/extract_features.py     # frozen DINOv2 embeddings (~45 min on 4 CPU cores)
python scripts/train.py                # head, temperature, OOD detector, threshold → artifacts/dinov2_s
python scripts/evaluate.py             # metrics.json + figures → reports/dinov2_s
python scripts/make_report.py --ablations dinov2_s_clean dinov2_s_aug
```

Ablations: `python scripts/train.py --views "" --out artifacts/dinov2_s_clean` (clean images only) and
`--views aug --out artifacts/dinov2_s_aug`, then run `evaluate.py --artifacts` on each.

## Demo (fastest way to see it)

```bash
cd ml && pip install -r requirements.txt && python scripts/serve.py
```

Then open http://127.0.0.1:8000. Upload any photo or click the built-in samples. A 3-minute demo
script with talking points is in [ml/demo/DEMO.md](ml/demo/DEMO.md).

## Run the full app

```bash
cd ml && python scripts/serve.py              # model API on http://127.0.0.1:8000
```

```bash
cd web && npm install && npm run dev          # http://localhost:3000 (set ML_API_URL if the API runs elsewhere)
```

Upload a leaf photo on the dashboard. The **Crop Condition Model** card shows either the predicted
crop and condition with calibrated confidence and top-3 alternatives, or a clear *"prediction
withheld"* message that says whether the image was unfamiliar or ambiguous. The model's verdict is
also passed to the GPT-4o treatment-plan feature as context. The original AgriSpectra features
(VARI stress map, Crop Health Index, chat, history) still work. See `web/SETUP.md` for their keys.

API: `POST /predict` with `{"image": "data:image/jpeg;base64,..."}` or a multipart `file`. It returns
`decision` (`predict` | `abstain`), `abstain_reason` (`unfamiliar` | `uncertain`), `crop`,
`condition`, `confidence`, `top_k`, `familiarity` and the raw scores.

## Limitations

- **Lab → field gap.** PlantVillage photos are single leaves on plain backgrounds. Zero-shot
  accuracy on real farms is far below lab accuracy, and the abstention gate (correctly) treats most
  field photos as unfamiliar. A few hundred labelled field photos help a lot (see the adaptation
  table in the report). Collecting them is the most valuable next step.
- **Look-alike unseen diseases** (e.g. Grape Esca vs the familiar Grape Black rot) are hard to flag:
  the model confidently maps them to the familiar look-alike.
- PlantVillage has several photos of the same leaf and no leaf IDs, so the random lab split
  probably flatters lab accuracy a little.
- PlantDoc crops from the same photo are correlated. Confidence intervals use a bootstrap over
  photos, not crops.
