"""Makes `import app` work when pytest runs from the repo root or from backend/.

The root `make test` installs only the pipeline requirements, so backend tests skip cleanly
when FastAPI is missing (CI runs them in their own job with backend/requirements.txt).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _backend_deps_installed() -> bool:
    try:
        import fastapi  # noqa: F401
        import shapely  # noqa: F401
    except ImportError:
        return False
    return True


def pytest_ignore_collect(collection_path, config):
    """Skip everything under backend/ (including backend/tests/conftest.py) without the backend packages."""
    if _backend_deps_installed():
        return None
    return collection_path != Path(__file__) and Path(__file__).parent in collection_path.parents or None


@pytest.fixture(autouse=True)
def _no_network_by_default(monkeypatch):
    """Tests never call the free public services; they patch the client instead."""
    monkeypatch.setenv("CRIMERADAR_OFFLINE", "1")
