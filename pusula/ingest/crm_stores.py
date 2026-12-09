"""Zoho Stores → crm_stores (mentor ataması mağaza bazında) + günlük sipariş kaydı.

Stores modülü (CustomModule6): her müşteri mağazası bir kayıt. Owner alanı
"Store Growth Owner", yani mağazanın mentoru; Owner1 mağaza sahibi (Contact).
Orders mağazanın toplam sipariş sayısı, Paket mağazanın paketi, Tamamlanan_Meet
mentor görüşmesi sayısı. İlk çalışma tüm mağazalar, sonra Modified_Time ile
değişenler. crm_store_daily her gün mağaza başına bir satır tutar: sipariş
artışı (mentor KPI'ı) bu kayıtların farkından ölçülür.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.db import client
from pusula.db.models import SyncState
from pusula.ingest.contact_profiles import _date, _int, _lookup, _text
from pusula.ingest.crm_actions import parse_zoho_time
from pusula.metrics import TZ
from pusula.zoho.crm import get_records

logger = logging.getLogger(__name__)

SOURCE = "zoho_stores"
MODULE = "Stores"
FIELDS = (
    "id", "Name", "Owner", "Owner1", "Platform", "Kategori", "Seviye", "Paket", "Orders",
    "Liste_Say_s", "Tamamlanan_Meet", "Abonelik_Ba_lang", "Abonelik_Biti", "Rexven_ID",
    "Created_Time", "Modified_Time",
)
OVERLAP = timedelta(minutes=5)
BATCH = 500

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS crm_stores (
    org_id        text NOT NULL DEFAULT 'rexven',
    store_id      text NOT NULL,
    name          text,
    owner_rep_id  text,
    owner_name    text,
    contact_id    text,
    contact_name  text,
    platform      text,
    kategori      text,
    seviye        text,
    paket         text,
    orders        integer,
    liste         integer,
    meet          integer,
    abonelik_bas  date,
    abonelik_bit  date,
    rexven_id     bigint,
    created_at    timestamptz,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, store_id)
);
CREATE TABLE IF NOT EXISTS crm_store_daily (
    org_id      text NOT NULL DEFAULT 'rexven',
    store_id    text NOT NULL,
    day         date NOT NULL,
    owner_name  text,
    paket       text,
    orders      integer,
    PRIMARY KEY (org_id, store_id, day)
);
"""

Row = tuple[Any, ...]


def row_from_record(record: dict[str, Any]) -> Row | None:
    rid = record.get("id")
    if rid is None:
        return None
    owner_id, owner_name = _lookup(record.get("Owner"))
    contact_id, contact_name = _lookup(record.get("Owner1"))
    return (
        str(rid),
        _text(record.get("Name")),
        owner_id,
        owner_name,
        contact_id,
        contact_name,
        _text(record.get("Platform")),
        _text(record.get("Kategori")),
        _text(record.get("Seviye")),
        _text(record.get("Paket")),
        _int(record.get("Orders")),
        _int(record.get("Liste_Say_s")),
        _int(record.get("Tamamlanan_Meet")),
        _date(record.get("Abonelik_Ba_lang")),
        _date(record.get("Abonelik_Biti")),
        _int(record.get("Rexven_ID")),
        parse_zoho_time(record.get("Created_Time")),
    )


def _write(rows: list[Row]) -> int:
    if not rows:
        return 0
    org_id = get_org_id()
    with client.transaction() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO crm_stores (org_id, store_id, name, owner_rep_id, owner_name, contact_id,
                    contact_name, platform, kategori, seviye, paket, orders, liste, meet,
                    abonelik_bas, abonelik_bit, rexven_id, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (org_id, store_id) DO UPDATE SET
                    name = EXCLUDED.name, owner_rep_id = EXCLUDED.owner_rep_id,
                    owner_name = EXCLUDED.owner_name, contact_id = EXCLUDED.contact_id,
                    contact_name = EXCLUDED.contact_name, platform = EXCLUDED.platform,
                    kategori = EXCLUDED.kategori, seviye = EXCLUDED.seviye, paket = EXCLUDED.paket,
                    orders = EXCLUDED.orders, liste = EXCLUDED.liste, meet = EXCLUDED.meet,
                    abonelik_bas = EXCLUDED.abonelik_bas, abonelik_bit = EXCLUDED.abonelik_bit,
                    rexven_id = EXCLUDED.rexven_id, created_at = EXCLUDED.created_at,
                    updated_at = now()
                """,
                [(org_id, *row) for row in rows],
            )
    return len(rows)


def snapshot_day(day: date) -> int:
    """Bugünün sipariş / paket / mentor kaydı (gün içinde yeniden çalışınca güncellenir)."""
    with client.transaction() as conn:
        cur = conn.execute(
            """
            INSERT INTO crm_store_daily (org_id, store_id, day, owner_name, paket, orders)
            SELECT org_id, store_id, %s, owner_name, paket, orders FROM crm_stores WHERE org_id = %s
            ON CONFLICT (org_id, store_id, day) DO UPDATE SET
                owner_name = EXCLUDED.owner_name, paket = EXCLUDED.paket, orders = EXCLUDED.orders
            """,
            (day, get_org_id()),
        )
        return cur.rowcount


def sync_stores(now: datetime) -> dict[str, int]:
    with client.transaction() as conn:
        conn.execute(SCHEMA_SQL)
    state = client.get_sync_state(SOURCE)
    cursor = state.last_synced_at if state and state.last_synced_at else None
    since = cursor - OVERLAP if cursor else None
    fetched = written = 0
    newest = cursor
    batch: list[Row] = []
    for record in get_records(MODULE, FIELDS, modified_since=since):
        fetched += 1
        row = row_from_record(record)
        if row:
            batch.append(row)
        modified = parse_zoho_time(record.get("Modified_Time"))
        if modified and (newest is None or modified > newest):
            newest = modified
        if len(batch) >= BATCH:
            written += _write(batch)
            batch = []
    written += _write(batch)
    client.set_sync_state(SyncState(source_name=SOURCE, last_synced_at=newest or now, last_cursor="ok"))
    return {"fetched": fetched, "written": written, "daily": snapshot_day(now.astimezone(TZ).date())}
