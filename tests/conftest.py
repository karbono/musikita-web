import os
import sys
from pathlib import Path

os.environ.setdefault("MUSIKITA_ENV_FILE", "")
ROOT = str(Path(__file__).resolve().parent.parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest


@pytest.fixture(autouse=True)
def _solo_web_abierto(request, monkeypatch):
    """Los tests de endpoints llaman sin credenciales (modo compat directo). Las rutas
    SOLO_WEB y AUTH_ESTRICTA exigen auth siempre; se relajan aquí salvo con sus marcadores."""
    web = sys.modules.get("web")
    if web is not None:
        if hasattr(web, "SOLO_WEB") and not request.node.get_closest_marker("solo_web"):
            monkeypatch.setattr(web, "SOLO_WEB", ())
        if hasattr(web, "AUTH_ESTRICTA") and not request.node.get_closest_marker("strict_auth"):
            monkeypatch.setattr(web, "AUTH_ESTRICTA", False)
    yield


def pytest_configure(config):
    config.addinivalue_line("markers", "solo_web: mantiene SOLO_WEB real (exige auth directa)")
    config.addinivalue_line("markers", "strict_auth: mantiene AUTH_ESTRICTA real")
