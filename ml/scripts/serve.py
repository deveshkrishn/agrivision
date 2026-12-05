"""HTTP inference service used by the web app.

  uvicorn scripts.serve:app --port 8000        (run from ml/)
  python scripts/serve.py                      (same thing)

GET  /              browser demo page (upload a photo or try the samples)
POST /predict       {"image": "data:image/jpeg;base64,..."}  or multipart field "file"
GET  /health
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agrivision import config as C  # noqa: E402
from agrivision.predictor import Predictor  # noqa: E402

DEMO = Path(__file__).resolve().parents[1] / "demo"
app = FastAPI(title="AgriVision crop-condition model")
app.mount("/samples", StaticFiles(directory=DEMO / "samples"), name="samples")
_predictor: Predictor | None = None


def predictor() -> Predictor:
    global _predictor
    if _predictor is None:
        _predictor = Predictor(os.environ.get("AGRIVISION_MODEL_DIR"))
    return _predictor


@app.on_event("startup")
def _load() -> None:
    predictor()


@app.get("/", include_in_schema=False)
def demo_page():
    return FileResponse(DEMO / "index.html")


@app.get("/insights.json", include_in_schema=False)
def insights():
    """Precomputed chart data for the demo page (scripts/make_demo_data.py)."""
    return FileResponse(DEMO / "insights.json")


@app.get("/stats")
def stats():
    """Headline evaluation numbers for the demo page (from the latest evaluate.py run)."""
    f = C.REPORT_DIR / predictor().meta["backbone"] / "metrics.json"
    if not f.exists():
        return {}
    R = json.loads(f.read_text())
    u = R["unfamiliar_detection"]
    return {"familiar_accuracy": R["familiar_test"]["accuracy"],
            "field_accuracy": R["unseen_farms"]["accuracy"],
            "unfamiliar_withheld": u["far (non-plant / no leaf)"]["abstain_rate_at_threshold"],
            "familiar_withheld": u["familiar_test_abstain_rate"]}


@app.get("/health")
def health():
    p = predictor()
    return {"status": "ok", "backbone": p.meta["backbone"], "classes": len(p.classes),
            "abstention": p.meta["combine_name"], "threshold": p.threshold}


@app.post("/predict")
async def predict(request: Request):
    ctype = request.headers.get("content-type", "")
    try:
        if ctype.startswith("multipart/"):
            form = await request.form()
            raw = await form["file"].read()
        else:
            body = await request.json()
            data = body.get("image", "")
            raw = base64.b64decode(data.split(",", 1)[1] if data.startswith("data:") else data)
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except (KeyError, ValueError, UnidentifiedImageError) as e:
        raise HTTPException(400, f"Could not read an image from the request: {e}") from e
    return predictor().predict([img])[0]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)))
