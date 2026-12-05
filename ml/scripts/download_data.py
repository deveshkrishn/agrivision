"""Download the raw datasets from the Hugging Face Hub into $AGRIVISION_RAW (default ../../data).

  python scripts/download_data.py
"""
import sys
from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agrivision import config as C  # noqa: E402

C.RAW_DIR.mkdir(parents=True, exist_ok=True)
snapshot_download("DScomp380/plant_village", repo_type="dataset", local_dir=C.RAW_DIR / "plant_village")
snapshot_download("agyaatcoder/PlantDoc", repo_type="dataset", local_dir=C.RAW_DIR / "PlantDoc")
hf_hub_download("tanganke/dtd", "data/test-00000-of-00001.parquet", repo_type="dataset",
                local_dir=C.RAW_DIR / "dtd")
hf_hub_download("johnowhitaker/imagenette2-320", "data/train-00000-of-00001.parquet",
                repo_type="dataset", local_dir=C.RAW_DIR / "imagenette")
print("raw data in", C.RAW_DIR)
