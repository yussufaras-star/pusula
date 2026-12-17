"""Rexven'in bankadan gördüğü satıcı cüzdan yüklemeleri → banka hareketi 'cüzdan yüklemesi'.

Satıcı LLC'nin Mercury veya Wise hesabına para gönderince Rexven bunu kendisi
algılar ve cüzdana yazar: /wallets/logs'ta transactionType 'sellerCredit',
açıklama 'mercury_deposit' / 'wise_deposit'. Havalede 'REX-…' referansı
olmayabilir (gönderen çoğu kez satıcının şirketi), bu yüzden banka hareketi
Rexven kaydıyla tutar ve gün üzerinden birebir eşleştirilir.

Eşleşme: aynı tutar (USD), kaynakla aynı sağlayıcının LLC hesabı, en fazla
MATCH_DAYS gün fark; en yakın gün önce, eşitlikte zaten cüzdan olan hareket.
Elle düzeltilmiş, şirketler arası, hesap arası ve elle kategorisi verilmiş
hareket değişmez; kuralla verilmiş kategori değişebilir. Her Rexven kaydı ve
her banka hareketi bir kez kullanılır (fin_rexven_deposits.bank_tx_id).

Rexven'in görmediği yüklemeler (is_unseen): kategori kuralı ve üyelikten sonra kategorisiz
kalan LLC girişi cüzdan yüklemesi sayılır; sonradan gelen Rexven kaydı yine eşleşebilir.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg

from pusula.db.models import FinAccount, FinTransaction
from pusula.finance.analytics import fold_text
from pusula.finance.tax import WALLET_CATEGORY

CREDIT_TYPE = "sellerCredit"
# Rexven açıklaması → banka sağlayıcısı (fin_accounts.provider)
SOURCES = {"mercury_deposit": "mercury", "wise_deposit": "wise"}
COMPANY = "llc"
MATCH_DAYS = 2
# Rexven'in görmediği (elle yüklediği) girişten sayılmayanlar: geri dönen gönderim, kendi
# yüklememiz / aktarımımız, hesap doğrulama kuruşları. "Consulting" referansı da yüklemedir
# (eskiden satıcılar cüzdan parasını böyle gönderiyordu).
NOT_SELLER = re.compile(
    r"sent money to|topped up|acctverify|from usd bank account|transfer (from another bank account|between your)"
)
# Referansında ay adı olan satıcı ödemesi ("Ekim Neshely", "Temmuz-Agustos") bize olan aylık
# borcun ödemesidir, cüzdan yüklemesi değil: diğer giriş
MONTHLY_DEBT = re.compile(
    r"(?<![a-z])(ocak|subat|mart|nisan|mayis|haziran|temmuz|agustos|eylul|ekim|kasim|aralik)(?![a-z])"
)
MONTHLY_DEBT_CATEGORY = "diger_gir"
MIN_UNSEEN = Decimal("1")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_rexven_deposits (
    log_id      bigint PRIMARY KEY,
    provider    text NOT NULL CHECK (provider IN ('mercury', 'wise')),
    seller_id   bigint,
    amount      numeric(14, 2) NOT NULL,
    currency    text NOT NULL,
    day         date NOT NULL,
    bank_tx_id  bigint UNIQUE REFERENCES fin_transactions (id) ON DELETE SET NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fin_rexven_deposits_day ON fin_rexven_deposits (day);
ALTER TABLE fin_rexven_deposits ENABLE ROW LEVEL SECURITY;
"""


@dataclass(frozen=True)
class Deposit:
    log_id: int
    provider: str
    amount: Decimal
    day: date


def ensure_schema(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT to_regclass('fin_rexven_deposits')").fetchone()
    if row is None or row[0] is None:
        conn.execute(SCHEMA_SQL)


# --- saf ---------------------------------------------------------------------------------


def from_logs(logs: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Mercury / Wise kaynaklı dolar yüklemeleri (gün: UTC, bankanın işlem günüyle aynı)."""
    out = []
    for log in logs:
        provider = SOURCES.get(str(log.get("description") or "").strip())
        if log.get("transactionType") != CREDIT_TYPE or provider is None:
            continue
        if str(log.get("currency") or "").upper() != "USD":
            continue
        amount = Decimal(str(log.get("amount") or "0"))
        if amount <= 0:
            continue
        out.append(
            {
                "log_id": int(log["id"]),
                "provider": provider,
                "seller_id": int(log.get("userId") or 0) or None,
                "amount": amount,
                "currency": "USD",
                "day": datetime.fromisoformat(str(log["createdAt"]).replace("Z", "+00:00")).date(),
            }
        )
    return out


def candidate(tx: FinTransaction) -> bool:
    """Cüzdan yüklemesi yapılabilecek banka hareketi (zaten cüzdan olan dahil)."""
    if tx.id is None or tx.amount <= 0 or tx.currency != "USD":
        return False
    if tx.user_edited_at is not None or tx.counterparty_company_id:
        return False
    return tx.category_id in (None, WALLET_CATEGORY) or tx.category_rule_id is not None


def match(
    deposits: Sequence[Deposit], txs: Sequence[FinTransaction], providers: Mapping[int, str]
) -> dict[int, int]:
    """Rexven kaydı → banka hareketi (log_id → tx id), birebir."""
    pool: dict[tuple[str, Decimal], list[FinTransaction]] = {}
    for tx in txs:
        provider = providers.get(tx.account_id)
        if provider and candidate(tx):
            pool.setdefault((provider, tx.amount), []).append(tx)
    used: set[int] = set()
    out: dict[int, int] = {}
    for dep in sorted(deposits, key=lambda d: (d.day, d.log_id)):
        best: tuple[int, int, int] | None = None
        for tx in pool.get((dep.provider, dep.amount), ()):
            gap = abs((tx.booked_at - dep.day).days)
            if tx.id in used or gap > MATCH_DAYS:
                continue
            key = (gap, 0 if tx.category_id == WALLET_CATEGORY else 1, tx.id or 0)
            if best is None or key < best:
                best = key
        if best is not None:
            used.add(best[2])
            out[dep.log_id] = best[2]
    return out


def is_unseen(tx: FinTransaction, providers: Mapping[int, str]) -> bool:
    """Rexven'in kendisi algılamadığı, cüzdana elle yüklenen satıcı parası.

    Satıcılar LLC'nin Mercury / Wise hesaplarına (eski cüzdan hesabı ••6808 dahil) cüzdan
    bakiyesi yükler; Rexven eşleştiremeyince yüklemeyi elle yapar (adminCredit). Kural ve
    üyelikten sonra hâlâ kategorisiz kalan giriş bu yüzden cüzdan yüklemesidir.
    """
    if tx.company_id != COMPANY or tx.account_id not in providers:
        return False
    if tx.amount < MIN_UNSEEN or tx.currency != "USD":
        return False
    text = _ascii(fold_text(f"{tx.description} {tx.counterparty or ''}"))
    return not NOT_SELLER.search(text) and not MONTHLY_DEBT.search(text)


def is_monthly_debt(tx: FinTransaction, providers: Mapping[int, str]) -> bool:
    """Satıcının bize olan aylık borcunu ödediği giriş (referansta ay adı)."""
    if tx.company_id != COMPANY or tx.account_id not in providers or tx.amount <= 0:
        return False
    return bool(MONTHLY_DEBT.search(_ascii(fold_text(f"{tx.description} {tx.counterparty or ''}"))))


def _ascii(text: str) -> str:
    return text.translate(str.maketrans("çğöşü", "cgosu"))


# --- veritabanı ---------------------------------------------------------------------------


def save(conn: psycopg.Connection, rows: Sequence[Mapping[str, Any]]) -> int:
    """Taramadan gelen yüklemeler; aynı kayıt (log_id) ikinci kez yazılmaz."""
    if not rows:
        return 0
    ensure_schema(conn)
    added = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                "INSERT INTO fin_rexven_deposits (log_id, provider, seller_id, amount, currency, day)"
                " VALUES (%(log_id)s, %(provider)s, %(seller_id)s, %(amount)s, %(currency)s, %(day)s)"
                " ON CONFLICT (log_id) DO NOTHING",
                r,
            )
            added += cur.rowcount
    return added


def bank_accounts(accounts: Iterable[FinAccount]) -> dict[int, str]:
    """LLC'nin Mercury / Wise hesapları (kart hariç) → sağlayıcı."""
    return {
        a.id: a.provider
        for a in accounts
        if a.id is not None and a.company_id == COMPANY and a.provider in SOURCES.values() and a.type != "card"
    }


def apply(conn: psycopg.Connection, since: date | None = None) -> int:
    """Eşleşmeyen Rexven yüklemelerini banka hareketiyle eşleştirir; cüzdana alınan hareket sayısı."""
    from pusula.finance import store

    if conn.execute("SELECT to_regclass('fin_rexven_deposits')").fetchone()[0] is None:
        return 0
    query = "SELECT log_id, provider, amount, day FROM fin_rexven_deposits WHERE bank_tx_id IS NULL"
    params: list[object] = []
    if since is not None:
        query += " AND day >= %s"
        params.append(since - timedelta(days=MATCH_DAYS))
    deps = [Deposit(int(r[0]), r[1], Decimal(r[2]), r[3]) for r in conn.execute(query, params).fetchall()]
    if not deps:
        return 0
    providers = bank_accounts(store.load_accounts(conn))
    first = min(d.day for d in deps) - timedelta(days=MATCH_DAYS)
    last = max(d.day for d in deps) + timedelta(days=MATCH_DAYS)
    txs = _unlinked(conn, store.load_transactions(conn, first, last), providers)
    pairs = match(deps, txs, providers)
    if not pairs:
        return 0
    with conn.cursor() as cur:
        for log_id, tx_id in pairs.items():
            cur.execute("UPDATE fin_rexven_deposits SET bank_tx_id = %s WHERE log_id = %s", (tx_id, log_id))
    rows = conn.execute(
        "UPDATE fin_transactions SET category_id = %s, category_rule_id = NULL"
        " WHERE id = ANY(%s) AND category_id IS DISTINCT FROM %s AND user_edited_at IS NULL"
        " AND counterparty_company_id IS NULL AND (category_id IS NULL OR category_rule_id IS NOT NULL)"
        " RETURNING id",
        (WALLET_CATEGORY, sorted(pairs.values()), WALLET_CATEGORY),
    ).fetchall()
    return len(rows)


def _unlinked(conn: psycopg.Connection, txs: Sequence[FinTransaction], providers: Mapping[int, str]) -> list[FinTransaction]:
    """Daha önce bir Rexven kaydına bağlanmamış hareketler."""
    ids = [t.id for t in txs if t.account_id in providers and t.id is not None]
    linked = {r[0] for r in conn.execute("SELECT bank_tx_id FROM fin_rexven_deposits WHERE bank_tx_id = ANY(%s)", (ids,)).fetchall()}
    return [t for t in txs if t.account_id in providers and t.id not in linked]
