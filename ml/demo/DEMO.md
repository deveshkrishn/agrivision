# Giving the demo

## 1. Start it (one terminal, about 2 minutes the first time)

```bash
cd agrivision/ml
pip install -r requirements.txt
python scripts/serve.py
```

Open **http://127.0.0.1:8000**. That's the whole demo: no Node.js, no API keys, no dataset download.
The first start downloads the DINOv2 weights (~90 MB) from Hugging Face. After that it works offline.

To try it from a phone on the same Wi-Fi, start it with `HOST=0.0.0.0 python scripts/serve.py`
and open `http://<your-laptop-ip>:8000`. The upload box opens the phone camera.

## 2. The 3-minute script

| # | Click | What happens | What to say |
|---|---|---|---|
| 1 | **Familiar: tomato** | *Bacterial spot*, ≥99% | "On photos like its training data it's 97.5% accurate, and the confidence is calibrated: when it says 90%, it's right about 90% of the time." |
| 2 | **Farm photo: answered** | *Pepper Bacterial spot*, 98% | "This is a real farm photo it never trained on, and it answers correctly." |
| 3 | **Farm photo: withheld** | **Prediction withheld**; would-be guess "Grape Black rot ≥99%" | "Here it *would* have been 99% sure, and wrong: this is squash powdery mildew. Instead of misleading a farmer, it says it doesn't know. 99% of its field errors are withheld like this." |
| 4 | **Unseen crop/disease** | **Withheld** | "Orange citrus greening isn't in its 29 classes. A normal classifier would still output one of them." |
| 5 | **Not a plant** | **Withheld** | "Anything that isn't a leaf is rejected: 100% in our tests." |
| 6 | Take a photo of your hand, desk or a houseplant | Usually **withheld** | Live proof it isn't scripted. |

Then show **`ml/reports/REPORT.md`**: headline table, reliability diagram, risk–coverage curve.

## 3. Be ready for these questions

- **"Why only 44.5% on farms?"** PlantVillage photos are single leaves on a plain table, and farms
  are cluttered. That lab→field gap is well known. We measured it honestly on PlantDoc, which was
  never used for training. Background-swap augmentation raised it from 38.9%, and 20 labelled farm
  photos per class take it to 54%.
- **"How does it decide to withhold?"** Two signals: (a) is the photo far from all training photos
  in DINOv2 feature space (Mahalanobis distance), and (b) is the calibrated confidence low? Each is
  ranked against familiar validation photos. If either is extreme, it withholds. The threshold keeps
  95% of familiar photos answered.
- **"Did you tune on the test set?"** No. Unfamiliar *types* used for tuning (3 diseases + textures)
  are different from those used for testing (6 other diseases/crops, backgrounds, objects). PlantDoc
  was used only for evaluation, plus a separate adaptation experiment on PlantDoc's train split.
- **"Where does it fail?"** Unseen diseases that look like familiar ones (e.g. Grape Esca vs Black
  rot) slip through. It's also overconfident on farm photos until recalibrated with a few labelled
  ones.

## 4. Full app (optional)

The AgriSpectra dashboard (`web/`) shows the same verdict next to the weather-based Crop Health
Index. Keep `serve.py` running and run `cd web && npm install && npm run dev`, then open
http://localhost:3000/dashboard. Sign-in, history and GPT features need the keys in `web/SETUP.md`.
The model card works without them.
