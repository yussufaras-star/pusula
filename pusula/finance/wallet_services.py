"""Cüzdandan ödenen hizmet satışları: Re-Co, Premium, kamp bedelinin satıcı cüzdanından düşülmesi.

Re-Co satışlarının çoğu (ve bazı Premium / kamp satışları) TR'nin kartlı tahsilatı yerine
girişimcinin dolar cüzdanından elle kesilir (adminDebit: "RE-CO İÇİN ÇEKİLDİ", "YENİ PREMİUM
PAKET", "Kamp için 2 kişilik ödeme çekildi") ya da Mercury / Wise'a gelen para önce cüzdana
yazılıp sonra böyle kesilir. CRM satışı TR'nin geliri sayar ama para LLC'nin cüzdan borcunu
azaltır: gelir tablosu bu tutarı TR'den LLC'ye taşır (parası girdiği şirketin geliri, yurt
dışı hizmet satışıyla aynı kural). Cüzdan taşıması (weekly.wallet_flows) da satıcı cüzdanından düşer.

Platform taraması cüzdan kayıtlarından yazar (log_id tekil). Sipariş iptali/iadesi ("tersine
çevrildi") ve borç kesintisi (loans.REPAY) hizmet ödemesi değildir.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg

from pusula.finance.analytics import fold_text
from pusula.finance.fx import FxTable
from pusula.finance.loans import REPAY
from pusula.metrics import TZ

ZERO = Decimal("0")
COMPANY = "llc"
SERVICE = re.compile(r"re-?co|premium|kamp|paket")
NOT_SERVICE = re.compile(r"tersine cevrildi|iade|iptal|yanlis|hatali|geri al")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_wallet_services (
    log_id     bigint PRIMARY KEY,
    seller_id  bigint,
    name       text NOT NULL,
    amount     numeric(14, 2) NOT NULL,
    currency   text NOT NULL,
    day        date NOT NULL,
    note       text NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS fin_wallet_services_day ON fin_wallet_services (day);
ALTER TABLE fin_wallet_services ENABLE ROW LEVEL SECURITY;
"""


def is_service(description: str) -> bool:
    text = fold_text(description)
    return bool(SERVICE.search(text)) and not NOT_SERVICE.search(text) and not REPAY.search(description)


def from_logs(logs: Iterable[Mapping[str, Any]], own: frozenset[int] = frozenset()) -> list[dict[str, Any]]:
    """Satıcı dolar cüzdanından elle kesilen hizmet bedelleri."""
    out = []
    for log in logs:
        desc = str(log.get("description") or "").strip()
        uid = int(log.get("userId") or 0)
        if (
            log.get("transactionType") != "adminDebit" or log.get("type") != "seller"
            or str(log.get("currency") or "").upper() != "USD" or uid in own or not is_service(desc)
        ):
            continue
        out.append({
            "log_id": int(log["id"]),
            "seller_id": uid,
            "name": f"{log.get('firstName') or ''} {log.get('lastName') or ''}".strip() or f"#{uid}",
            "amount": Decimal(str(log.get("amount") or "0")),
            "currency": "USD",
            "day": datetime.fromisoformat(str(log["createdAt"]).replace("Z", "+00:00")).astimezone(TZ).date(),
            "note": desc[:200],
        })
    return out


def save(conn: psycopg.Connection, rows: Sequence[Mapping[str, Any]]) -> int:
    if not rows:
        return 0
    conn.execute(SCHEMA_SQL)
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO fin_wallet_services (log_id, seller_id, name, amount, currency, day, note)
               VALUES (%(log_id)s, %(seller_id)s, %(name)s, %(amount)s, %(currency)s, %(day)s, %(note)s)
               ON CONFLICT (log_id) DO NOTHING""",
            rows,
        )
        return cur.rowcount


def total(conn: psycopg.Connection, a: date, b: date, currency: str | None = None) -> list[tuple[date, Decimal, str]]:
    """[a, b] günlerindeki kesintiler (gün, tutar, para birimi); tablo yoksa boş."""
    if conn.execute("SELECT to_regclass('fin_wallet_services')").fetchone()[0] is None:
        return []
    sql = "SELECT day, amount, currency FROM fin_wallet_services WHERE day BETWEEN %s AND %s"
    args: list[Any] = [a, b]
    if currency:
        sql += " AND currency = %s"
        args.append(currency)
    return [(d, Decimal(v), c) for d, v, c in conn.execute(sql, args).fetchall()]


def usd(conn: psycopg.Connection, fx: FxTable, a: date, b: date) -> tuple[int, Decimal]:
    rows = total(conn, a, b)
    return len(rows), sum((fx.to_usd(v, c, d) for d, v, c in rows), ZERO)
