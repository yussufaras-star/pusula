"""Test harness: run pure-logic tests where psycopg's native DLL cannot load.

Windows Smart App Control blocks the psycopg-binary DLL on some dev machines.
When that happens we register stub modules so imports succeed; tests that
really need a database are skipped via the ``db`` marker. CI imports the real
driver and this file is a no-op there.

Canlı veritabanı koruması: testler .env'deki ya da CI sırrındaki canlı adrese
asla bağlanmaz. DATABASE_URL / DATABASE_URL_POOLED testte ya TEST_DATABASE_URL'e
ya da kapalı bir adrese çevrilir (load_dotenv var olanı ezmez); canlı
sunucuya (Supabase) bağlanma girişimi doğrudan reddedilir.
"""

from __future__ import annotations

import os
import sys
import types
from unittest import mock

import pytest

_BLOCKED_DB = "postgresql://test-engeli@127.0.0.1:9/canli-veritabani-testte-kapali"
_PROD_HOST_MARKERS = ("supabase.com", "supabase.co", "pooler.")
_TEST_DB = os.environ.get("TEST_DATABASE_URL")
if _TEST_DB and any(m in _TEST_DB for m in _PROD_HOST_MARKERS):
    raise RuntimeError("TEST_DATABASE_URL canlı sunucuyu gösteriyor; testler canlı veritabanında çalışmaz")
for _key in ("DATABASE_URL", "DATABASE_URL_POOLED"):
    os.environ[_key] = _TEST_DB or _BLOCKED_DB

try:
    import psycopg  # noqa: F401

    PSYCOPG_AVAILABLE = True
except ImportError:
    PSYCOPG_AVAILABLE = False
    for name in (
        "psycopg",
        "psycopg.rows",
        "psycopg.types",
        "psycopg.types.json",
        "psycopg.errors",
        "psycopg_pool",
    ):
        module = types.ModuleType(name)
        module.__getattr__ = lambda attr: mock.MagicMock(name=attr)  # type: ignore[method-assign]
        sys.modules[name] = module


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "db: test needs a working psycopg driver")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if PSYCOPG_AVAILABLE:
        return
    skip = pytest.mark.skip(reason="psycopg native driver blocked on this machine")
    for item in items:
        if "db" in item.keywords or "db" in getattr(item, "fixturenames", ()):
            item.add_marker(skip)


def _guard_prod_connections() -> None:
    """Kod adresi ortamdan değil başka yoldan alsa bile canlı sunucuya bağlanılmasın."""
    if not PSYCOPG_AVAILABLE:
        return

    def _check(target: object) -> None:
        text = str(target or "")
        if any(m in text for m in _PROD_HOST_MARKERS):
            raise RuntimeError("test canlı veritabanına bağlanmaya çalıştı; TEST_DATABASE_URL kullanın")
        # Kapalı adrese ağa çıkmadan düş (Windows reddedilen bağlantıyı uzun süre yeniden dener).
        if text == _BLOCKED_DB:
            raise psycopg.OperationalError("testte veritabanı kapalı; TEST_DATABASE_URL verin")

    real_connect = psycopg.Connection.connect.__func__  # type: ignore[attr-defined]

    def guarded(cls, conninfo: str = "", **kwargs):  # type: ignore[no-untyped-def]
        _check(conninfo)
        _check(kwargs.get("host"))
        return real_connect(cls, conninfo, **kwargs)

    psycopg.Connection.connect = classmethod(guarded)  # type: ignore[method-assign]
    psycopg.connect = psycopg.Connection.connect  # type: ignore[assignment]


_guard_prod_connections()


@pytest.fixture(autouse=True)
def _no_usage_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Testler gerçek veritabanına giriş / kullanım kaydı yazmasın (.env bağlantısı yüklü olabilir)."""
    from pusula import panel_usage

    monkeypatch.setattr(panel_usage, "record_login", lambda *a, **k: None)
    monkeypatch.setattr(panel_usage, "heartbeat", lambda *a, **k: None)
    monkeypatch.setattr(panel_usage, "record_visit", lambda *a, **k: None)
