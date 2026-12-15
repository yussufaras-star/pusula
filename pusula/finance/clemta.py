"""Clemta affiliate komisyonu (LLC): tahakkuk esası.

REXVEN koduyla açılan her şirketin komisyonu (%40) açılış gününde kazanılır: gelir tablosunda
açılış ayının geliri, bilançoda tahsil edilene kadar ticari alacak. Clemta Affiliate API tutar
vermez (yalnız şirket ve durumu); şirket başı komisyon Mercury'ye gelen Clemta ödemelerinden
(Startup Law Consultancy) çıkarılır: ödemeler toplamı ÷ son ödemenin ayından önce açılan şirket
sayısı (Clemta her ayın komisyonunu ertesi ay öder). Her ödemede oran yenilenir; açık alacak =
açılan şirket × oran − gelen ödemeler. İade / iptal edilen şirket sayılmaz. Henüz ödeme yoksa
oran yoktur ve affiliate geliri eskisi gibi bankadan yazılır.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import psycopg

from pusula.finance.providers.base import ProviderError

ZERO = Decimal("0")
BASE = "https://api.clemta.com/affiliate/v1"
PAGE_SIZE = 100
COMPANY = "llc"
AFFILIATE = "affiliate"
# Ödemeyi yapan (banka açıklaması / karşı taraf); "Cash bonus for Clemta deal" Mercury'nin bonusu, Clemta ödemesi değil
PAYERS = ("startup law",)
# Komisyonu geri alınan şirketler
VOID = frozenset({"refunded", "cancelled"})
TZ = ZoneInfo("Europe/Istanbul")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_affiliate_referrals (
    id          text PRIMARY KEY,
    source      text NOT NULL DEFAULT 'clemta',
    name        text NOT NULL DEFAULT '',
    status      text NOT NULL,
    referred_at timestamptz NOT NULL,
    updated_at  timestamptz,
    synced_at   timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE fin_affiliate_referrals ENABLE ROW LEVEL SECURITY;
"""


def configured() -> bool:
    return bool(os.environ.get("CLEMTA_API_TOKEN"))


def ensure_schema(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT to_regclass('fin_affiliate_referrals')").fetchone()
    if row is None or row[0] is None:
        conn.execute(SCHEMA_SQL)


def fetch(http: httpx.Client) -> list[dict[str, Any]]:
    """REXVEN koduyla açılan tüm şirketler (imleçli sayfalar)."""
    headers = {"Authorization": f"Bearer {os.environ['CLEMTA_API_TOKEN']}", "Accept": "application/json", "User-Agent": "pusula"}
    out: list[dict[str, Any]] = []
    params: dict[str, Any] = {"limit": PAGE_SIZE}
    while True:
        r = http.get(f"{BASE}/companies", params=params, headers=headers)
        if r.status_code != 200:
            raise ProviderError(f"Clemta şirket listesi alınamadı (HTTP {r.status_code})")
        body = r.json()
        out += body.get("items", [])
        page = body.get("page") or {}
        if not page.get("has_next_page") or not page.get("end_cursor"):
            return out
        params["after"] = page["end_cursor"]


def save(conn: psycopg.Connection, items: Iterable[dict[str, Any]]) -> int:
    ensure_schema(conn)
    n = 0
    for it in items:
        conn.execute(
            "INSERT INTO fin_affiliate_referrals (id, name, status, referred_at, updated_at) VALUES (%s, %s, %s, %s, %s)"
            " ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, status = EXCLUDED.status,"
            " referred_at = EXCLUDED.referred_at, updated_at = EXCLUDED.updated_at, synced_at = now()",
            (it["id"], it.get("name") or "", it["status"], it.get("referred_at") or it["created_at"], it.get("updated_at")),
        )
        n += 1
    return n


def is_payout(company_id: str, description: str | None, counterparty: str | None) -> bool:
    who = f"{description or ''} {counterparty or ''}".lower()
    return company_id == COMPANY and any(p in who for p in PAYERS)


def _month(d: date) -> date:
    return d.replace(day=1)


@dataclass(frozen=True)
class Book:
    """Açılış günleri (iade / iptal hariç) ve gelen ödemeler (gün, USD)."""

    referrals: Sequence[date] = ()
    payouts: Sequence[tuple[date, Decimal]] = ()
    rate: Decimal | None = field(init=False)

    def __post_init__(self) -> None:
        rate = None
        if self.payouts:
            cutoff = _month(max(d for d, _ in self.payouts))
            covered = sum(1 for d in self.referrals if d < cutoff)
            if covered:
                rate = sum((a for _, a in self.payouts), ZERO) / covered
        object.__setattr__(self, "rate", rate)

    @property
    def active(self) -> bool:
        return self.rate is not None

    def earned(self, a: date, b: date) -> tuple[int, Decimal]:
        """[a, b] içinde açılan şirket sayısı ve tahakkuk eden komisyon (USD)."""
        n = sum(1 for d in self.referrals if a <= d <= b)
        return n, n * (self.rate or ZERO)

    def open_on(self, day: date | None = None) -> Decimal:
        """'day' sonunda tahsil edilmemiş komisyon (USD); day None ise bugüne kadar hepsi."""
        if self.rate is None:
            return ZERO
        n = sum(1 for d in self.referrals if day is None or d <= day)
        paid = sum((a for d, a in self.payouts if day is None or d <= day), ZERO)
        return max(n * self.rate - paid, ZERO)


def load_book(conn: psycopg.Connection) -> Book:
    ensure_schema(conn)
    referrals = [
        r[0].astimezone(TZ).date() if isinstance(r[0], datetime) else r[0]
        for r in conn.execute("SELECT referred_at FROM fin_affiliate_referrals WHERE status <> ALL(%s)", (list(VOID),)).fetchall()
    ]
    rows = conn.execute(
        "SELECT booked_at, amount, description, counterparty FROM fin_transactions"
        " WHERE company_id = %s AND category_id = %s AND amount > 0 AND currency = 'USD'",
        (COMPANY, AFFILIATE),
    ).fetchall()
    payouts = [(d, Decimal(a)) for d, a, desc, cp in rows if is_payout(COMPANY, desc, cp)]
    return Book(sorted(referrals), sorted(payouts))


def label(book: Book, n: int) -> str:
    return f"{n} şirket × ${round(book.rate or 0):,}".replace(",", ".")
