import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def brookline():
    return json.loads((ROOT / "data" / "brookline.json").read_text())


@pytest.fixture(scope="session")
def beverly():
    return json.loads((ROOT / "data" / "beverly.json").read_text())
