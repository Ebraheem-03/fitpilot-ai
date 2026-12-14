"""Where the API finds the files it reads at runtime (M5 S0, NFR-Portability).

`FITPILOT_DATA_DIR` points at a folder holding `exercise-catalog/` and `nutrition/`; the container
sets it (services/api/Dockerfile). Unset, it is the repo's `data/` folder, as in local dev and CI.
Read from the environment directly, not `Settings`, because the loaders resolve it at import.
"""

import os
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[2]  # services/api (alembic.ini, alembic/)
REPO_ROOT = API_ROOT.parent.parent  # .parent, not .parents[n]: shallow in a container


def data_root() -> Path:
    configured = os.environ.get("FITPILOT_DATA_DIR", "").strip()
    return Path(configured) if configured else REPO_ROOT / "data"


DATA_ROOT = data_root()
