"""Central configuration: paths, label space, and the familiar/unfamiliar split.

Label space ("familiar" classes) = the PlantVillage classes that also exist in
PlantDoc, so that PlantDoc's real-field photos can be used as an *unseen farm*
test set with the exact same labels. Every other PlantVillage class is held out
entirely and used only as "unfamiliar" (near-OOD) data the model must refuse.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # .../ml
RAW_DIR = Path(os.environ.get("AGRIVISION_RAW", ROOT.parent.parent / "data"))
DATA_DIR = Path(os.environ.get("AGRIVISION_DATA", ROOT / "data"))
FEAT_DIR = DATA_DIR / "features"
ARTIFACT_DIR = Path(os.environ.get("AGRIVISION_ARTIFACTS", ROOT / "artifacts"))
REPORT_DIR = ROOT / "reports"

SEED = 0
IMG_SIZE = 224

# PlantVillage label id -> (familiar class name, PlantDoc category name)
FAMILIAR: dict[int, tuple[str, str]] = {
    0: ("Apple___Apple_scab", "Apple Scab Leaf"),
    2: ("Apple___Cedar_apple_rust", "Apple rust leaf"),
    3: ("Apple___healthy", "Apple leaf"),
    5: ("Blueberry___healthy", "Blueberry leaf"),
    7: ("Cherry___healthy", "Cherry leaf"),
    8: ("Corn___Cercospora_leaf_spot", "Corn Gray leaf spot"),
    9: ("Corn___Common_rust", "Corn rust leaf"),
    10: ("Corn___Northern_Leaf_Blight", "Corn leaf blight"),
    12: ("Grape___Black_rot", "grape leaf black rot"),
    15: ("Grape___healthy", "grape leaf"),
    18: ("Peach___healthy", "Peach leaf"),
    19: ("Pepper___Bacterial_spot", "Bell_pepper leaf spot"),
    20: ("Pepper___healthy", "Bell_pepper leaf"),
    21: ("Potato___Early_blight", "Potato leaf early blight"),
    22: ("Potato___Late_blight", "Potato leaf late blight"),
    23: ("Potato___healthy", "Potato leaf"),
    24: ("Raspberry___healthy", "Raspberry leaf"),
    25: ("Soybean___healthy", "Soyabean leaf"),
    26: ("Squash___Powdery_mildew", "Squash Powdery mildew leaf"),
    28: ("Strawberry___healthy", "Strawberry leaf"),
    29: ("Tomato___Bacterial_spot", "Tomato leaf bacterial spot"),
    30: ("Tomato___Early_blight", "Tomato Early blight leaf"),
    31: ("Tomato___Late_blight", "Tomato leaf late blight"),
    32: ("Tomato___Leaf_Mold", "Tomato mold leaf"),
    33: ("Tomato___Septoria_leaf_spot", "Tomato Septoria leaf spot"),
    34: ("Tomato___Spider_mites", "Tomato two spotted spider mites leaf"),
    36: ("Tomato___Yellow_Leaf_Curl_Virus", "Tomato leaf yellow virus"),
    37: ("Tomato___Mosaic_virus", "Tomato leaf mosaic virus"),
    38: ("Tomato___healthy", "Tomato leaf"),
}
CLASS_NAMES: list[str] = [v[0] for v in FAMILIAR.values()]
PV_TO_IDX = {pv: i for i, pv in enumerate(FAMILIAR)}
PLANTDOC_TO_IDX = {v[1]: i for i, v in enumerate(FAMILIAR.values())}

# Held-out PlantVillage classes (never trained on). Split *by class* so the
# unfamiliar types used for test are never seen while choosing methods.
UNFAMILIAR_VAL = {1: "Apple___Black_rot", 13: "Grape___Esca", 27: "Strawberry___Leaf_scorch"}
UNFAMILIAR_TEST = {
    6: "Cherry___Powdery_mildew",
    11: "Corn___healthy",
    14: "Grape___Leaf_blight",
    16: "Orange___Citrus_greening",
    17: "Peach___Bacterial_spot",
    35: "Tomato___Target_Spot",
}
PV_BACKGROUND = 4  # "Background_without_leaves" -> far-OOD (test)

# Per-class caps for the familiar PlantVillage data (keeps CPU feature extraction fast)
PV_CAP_PER_CLASS = 700
PV_SPLIT = (0.60, 0.15, 0.25)  # train / val (calibration + thresholds) / test
NEAR_OOD_CAP = 200
FAR_OOD_CAP = 300
PLANTDOC_MIN_SIDE = 48

BACKBONES = {
    "dinov2_s": "vit_small_patch14_dinov2.lvd142m",
    "effnet_b0": "efficientnet_b0.ra_in1k",
}
DEFAULT_BACKBONE = "dinov2_s"
