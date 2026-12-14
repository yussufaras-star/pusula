"""Panel bağlantısı her yerde kendi alan adı: eski yansılar ortamda kalsa da yok sayılır."""

import pytest

from pusula.config import DEFAULT_PANEL_URL, panel_url


@pytest.mark.parametrize("value", [
    "", "https://rexven-pusula.netlify.app", "https://pusula-yussufaras-3785s-projects.vercel.app/",
    "https://yussufaras-star.github.io/pusula", "https://evil.example/rexven.com",
])
def test_old_mirrors_fall_back_to_own_domain(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("PUSULA_PANEL_URL", value)
    assert panel_url() == DEFAULT_PANEL_URL == "https://pusula.rexven.com"


def test_own_domain_and_local_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUSULA_PANEL_URL", "https://pusula.rexven.com/")
    assert panel_url() == "https://pusula.rexven.com"
    monkeypatch.setenv("PUSULA_PANEL_URL", "http://localhost:8000")
    assert panel_url() == "http://localhost:8000"
