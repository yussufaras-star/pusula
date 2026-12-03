"""Türkiye gider faturaları: Paraşüt ve QNB e-Fatura.

Her fatura iki kaynaktan yalnız birine düşer (kullanıcı teyidi); ikisi birleşince
eksiksiz liste olur, mükerrer ayıklama gerekmez. Kasa (ödeme) kaynağı banka kalır;
fatura KDV'yi, kategoriyi ve ödenmemiş borcu ekler. Banka çıkışıyla eşleşme
bağımsız kontroldür: faturası olmayan ödeme, ödemesi görünmeyen fatura.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import psycopg

ZERO = Decimal("0")
SOURCES = ("parasut", "qnb")
# Ödeme fatura tarihinden en çok bu kadar önce (avans) ya da vadeden bu kadar sonra görülür.
PAY_BEFORE = timedelta(days=7)
PAY_AFTER = timedelta(days=45)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_tr_bills (
    source       text NOT NULL,
    external_id  text NOT NULL,
    number       text,
    issue_date   date NOT NULL,
    due_date     date,
    supplier     text NOT NULL DEFAULT '',
    tax_no       text,
    net          numeric(18, 2) NOT NULL,
    vat          numeric(18, 2) NOT NULL DEFAULT 0,
    gross        numeric(18, 2) NOT NULL,
    currency     text NOT NULL DEFAULT 'TRY',
    category     text,
    remaining    numeric(18, 2),
    synced_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, external_id)
);
CREATE INDEX IF NOT EXISTS fin_tr_bills_issue ON fin_tr_bills (issue_date);
"""


@dataclass(frozen=True)
class Bill:
    source: str
    external_id: str
    number: str
    issue_date: date
    due_date: date | None
    supplier: str
    tax_no: str | None
    net: Decimal  # KDV hariç; iade faturası eksi
    vat: Decimal
    gross: Decimal
    currency: str = "TRY"
    category: str | None = None  # Paraşüt kategorisi; QNB'de yok
    remaining: Decimal | None = None  # Paraşüt ödenmemiş kalan; QNB'de bilinmez (banka eşleşmesinden)


def save(conn: psycopg.Connection, source: str, bills: Iterable[Bill]) -> int:
    """Kaynağın faturalarını yazar (aynı kimlik güncellenir)."""
    if source not in SOURCES:
        raise ValueError(source)
    rows = [b for b in bills if b.source == source]
    conn.execute(SCHEMA_SQL)
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO fin_tr_bills (source, external_id, number, issue_date, due_date, supplier, tax_no,
                                      net, vat, gross, currency, category, remaining, synced_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (source, external_id) DO UPDATE SET
                number = EXCLUDED.number, issue_date = EXCLUDED.issue_date, due_date = EXCLUDED.due_date,
                supplier = EXCLUDED.supplier, tax_no = EXCLUDED.tax_no, net = EXCLUDED.net, vat = EXCLUDED.vat,
                gross = EXCLUDED.gross, currency = EXCLUDED.currency, category = EXCLUDED.category,
                remaining = EXCLUDED.remaining, synced_at = now()
            """,
            [
                (b.source, b.external_id, b.number, b.issue_date, b.due_date, b.supplier, b.tax_no,
                 b.net, b.vat, b.gross, b.currency, b.category, b.remaining)
                for b in rows
            ],
        )
    return len(rows)


def load(conn: psycopg.Connection, start: date, end: date) -> list[Bill]:
    if conn.execute("SELECT to_regclass('fin_tr_bills')").fetchone()[0] is None:
        return []
    rows = conn.execute(
        """
        SELECT source, external_id, number, issue_date, due_date, supplier, tax_no,
               net, vat, gross, currency, category, remaining
        FROM fin_tr_bills WHERE issue_date BETWEEN %s AND %s ORDER BY issue_date, source, external_id
        """,
        (start, end),
    ).fetchall()
    return [Bill(*r) for r in rows]


# --- banka eşleşmesi ------------------------------------------------------------------------

_SUFFIXES = {"ltd", "sti", "şti", "as", "a.s", "aş", "a.ş", "san", "tic", "ve", "limited", "sirketi", "şirketi", "anonim"}


def _tokens(text: str | None) -> set[str]:
    """Unvan karşılaştırması: Türkçe harfler sadeleşir, şirket ekleri atılır."""
    if not text:
        return set()
    plain = unicodedata.normalize("NFKD", text.replace("ı", "i").replace("İ", "i")).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]{3,}", plain.lower())
    return {w for w in words if w not in _SUFFIXES}


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= max(Decimal("1"), abs(b) * Decimal("0.005"))


@dataclass(frozen=True)
class Match:
    bill: Bill
    tx_id: int | None
    paid_on: date | None


def match(bills: Sequence[Bill], outflows: Sequence[Any]) -> tuple[list[Match], list[Any]]:
    """Her faturaya en çok bir banka çıkışı (bire bir). Tutar brüt ±%0,5, tarih
    [fatura − 7 gün, vade (yoksa fatura) + 45 gün]; unvan benzeşen ve tarihe yakın olan önce.
    Dönüş: eşleşmeler ve faturasız kalan çıkışlar."""
    used: set[int] = set()
    out: list[Match] = []
    for bill in sorted(bills, key=lambda b: (b.issue_date, -b.gross)):
        if bill.gross <= 0:
            out.append(Match(bill, None, None))
            continue
        last = (bill.due_date or bill.issue_date) + PAY_AFTER
        names = _tokens(bill.supplier)
        best: tuple[int, int, Any] | None = None
        for tx in outflows:
            if tx.id in used or tx.currency != bill.currency or not _close(-tx.amount, bill.gross):
                continue
            if not (bill.issue_date - PAY_BEFORE <= tx.booked_at <= last):
                continue
            overlap = len(names & (_tokens(tx.counterparty) | _tokens(tx.description)))
            key = (-overlap, abs((tx.booked_at - bill.issue_date).days), tx)
            if best is None or key[:2] < best[:2]:
                best = key
        if best is None:
            out.append(Match(bill, None, None))
        else:
            used.add(best[2].id)
            out.append(Match(bill, best[2].id, best[2].booked_at))
    return out, [tx for tx in outflows if tx.id not in used]


def month_summary(matches: Sequence[Match], unbilled: Sequence[Any], start: date, end: date) -> dict[str, Any]:
    """Fatura tarihine göre ay: KDV hariç gider (kategori), KDV, ödenmemiş ve faturasız ödemeler (TL)."""
    in_month = [m for m in matches if start <= m.bill.issue_date <= end]
    by_cat: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for m in in_month:
        by_cat[m.bill.category or m.bill.supplier or "Diğer"] += m.bill.net

    def unpaid(m: Match) -> Decimal:
        if m.bill.remaining is not None:
            return m.bill.remaining
        return ZERO if m.tx_id is not None else m.bill.gross

    open_bills = [m for m in matches if unpaid(m) > 0]
    return {
        "faturalar": len(in_month),
        "kaynak": {s: sum(1 for m in in_month if m.bill.source == s) for s in SOURCES},
        "net": sum((m.bill.net for m in in_month), ZERO),
        "kdv": sum((m.bill.vat for m in in_month), ZERO),
        "kategoriler": sorted(({"ad": k, "tl": v} for k, v in by_cat.items()), key=lambda r: -r["tl"]),
        "odenmemis": sum((unpaid(m) for m in open_bills), ZERO),
        "odenmemis_adet": len(open_bills),
        "faturasiz_odeme": [
            {"tarih": tx.booked_at, "kime": tx.counterparty or tx.description[:60], "tl": -tx.amount}
            for tx in unbilled
            if start <= tx.booked_at <= end
        ],
    }
