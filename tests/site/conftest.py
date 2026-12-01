import pytest


@pytest.fixture(autouse=True)
def every_chain_shown(monkeypatch):
    """Site tests see every chain unless they say otherwise, whatever ARB_SITE_CHAINS a local .env or shell carries."""
    monkeypatch.setenv("ARB_SITE_CHAINS", "")
