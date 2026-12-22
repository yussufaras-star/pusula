"""Gelir tablosu ucu: tek ay ya da dönem (start/end), sınırlar."""

from contextlib import nullcontext
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from pusula.finance import monthly
from pusula.panel_auth import AuthUser
from pusula.web.auth import encode_session
from pusula.web import finance as web_finance
from pusula.web.app import app


@pytest.fixture
def calls(monkeypatch) -> list[tuple[date, date]]:
    got: list[tuple[date, date]] = []
    monkeypatch.setattr(web_finance, "connect", lambda: nullcontext(object()))
    monkeypatch.setattr(web_finance, "load_fx", lambda conn, d: None)
    monkeypatch.setattr(web_finance, "_now", lambda: datetime(2026, 12, 22, 12, 0, tzinfo=web_finance.TZ))
    monkeypatch.setattr(monthly, "period_result", lambda conn, fx, a, b, today: got.append((a, b)) or {"month": b.isoformat()[:7]})
    return got


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("PUSULA_SESSION_SECRET", "test-session-secret-that-is-longer-than-32-characters")
    monkeypatch.setenv("DATABASE_URL_POOLED", "postgres://test")
    monkeypatch.delenv("PUSULA_FINANCE_EMAILS", raising=False)
    client = TestClient(app)
    client.cookies.set("pusula_session", encode_session(AuthUser(email="yusuf.aras@rexven.com", role="admin", rep_id=None, full_name=None)))
    return client


def test_default_is_current_month(client, calls) -> None:
    assert client.get("/api/finance/monthly").status_code == 200
    assert calls == [(date(2026, 12, 1), date(2026, 12, 1))]


def test_single_month_and_range(client, calls) -> None:
    client.get("/api/finance/monthly?month=2026-06")
    client.get("/api/finance/monthly?start=2026-01&end=2026-12")
    # Gelecek ay bugünkü aya kırpılır
    client.get("/api/finance/monthly?start=2026-10&end=2027-03")
    assert calls == [
        (date(2026, 6, 1), date(2026, 6, 1)),
        (date(2026, 1, 1), date(2026, 12, 1)),
        (date(2026, 10, 1), date(2026, 12, 1)),
    ]


@pytest.mark.parametrize("q", ["start=2026-12&end=2026-01", "start=2023-01&end=2026-12", "month=2026-13", "month=x"])
def test_bad_period_is_refused(client, calls, q) -> None:
    assert client.get(f"/api/finance/monthly?{q}").status_code == 400
    assert calls == []
