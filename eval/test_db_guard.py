"""Testlerin canlı veritabanına bağlanamadığını doğrular (conftest koruması)."""

import os

import psycopg
import pytest


def test_live_urls_replaced() -> None:
    for key in ("DATABASE_URL", "DATABASE_URL_POOLED"):
        url = os.environ[key]
        assert "supabase" not in url and "pooler." not in url


@pytest.mark.parametrize(
    "conninfo",
    [
        "postgresql://u:p@aws-0-eu-central-1.pooler.supabase.com:6543/postgres",
        "postgresql://u:p@db.abcdef.supabase.co:5432/postgres",
    ],
)
def test_live_connection_refused(conninfo: str) -> None:
    with pytest.raises(RuntimeError, match="canlı veritabanı"):
        psycopg.connect(conninfo)
    with pytest.raises(RuntimeError, match="canlı veritabanı"):
        psycopg.Connection.connect(conninfo)
