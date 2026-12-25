"""Synthetic sources are registered only for tests exercising legacy fixtures."""

import pytest

from .sources import CATALOG, DEMO


@pytest.fixture
def sample_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(CATALOG, DEMO[0], ("本地样本", "https://example.invalid/local"))
    monkeypatch.setitem(
        CATALOG, DEMO[1], ("远程样本", "https://example.invalid/remote")
    )
    monkeypatch.setattr("jobs.views.DEFAULT_SCOPE", "demo")
