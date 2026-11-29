"""Makes `import app` work when pytest runs from the repo root or from backend/.

The root `make test` installs only the pipeline requirements, so backend tests skip cleanly
when FastAPI is missing (CI runs them in their own job with backend/requirements.txt).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


def pytest_ignore_collect(collection_path, config):
    try:
        import fastapi  # noqa: F401
    except ImportError:
        return "backend" in collection_path.parts and collection_path.name.startswith("test_")
    return None


@pytest.fixture(autouse=True)
def _no_network_by_default(monkeypatch):
    """Tests never call the free public services; they patch the client instead."""
    monkeypatch.setenv("CRIMERADAR_OFFLINE", "1")
