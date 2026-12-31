"""Finans tablolarına okuma/yazma (düz psycopg3 + SQL).

Hareketler ON CONFLICT DO NOTHING ile eklenir: mevcut satır, kullanıcının
kategori / şirketler arası düzeltmesi dahil, hiç değişmez.
"""

from __future__ import annotations

from collections.abc import Sequence, Set
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Json

from pusula.config import get_org_id
from pusula.db.models import (
    API_PROVIDERS,
    FinAccount,
    FinCategory,
    FinCategoryRule,
    FinCompany,
    FinDecision,
    FinPlannedItem,
    FinReceivable,
    FinSnapshot,
    FinSnapshotLine,
    FinTaxSettings,
    FinTransaction,
    FinWallet,
)
from pusula.finance import deposits, memberships, payroll
from pusula.finance.analytics import OWN_CATEGORY, OWN_MATCH_DAYS, auto_intercompany, categorize, own_transfers
from pusula.finance.providers.rexven import WalletTotal
from pusula.finance.statement import Parsed, bank_counterparty
from pusula.finance.tax import TAX_CATEGORY, WALLET_CATEGORY, WALLET_COMPANIES, is_wallet_deposit

ACCOUNT_COLUMNS = (
    "id, company_id, name, institution, type, currency, provider, provider_account_id,"
    " credential_key, current_balance, balance_at, anchor_on, anchor_balance, last_synced_at, sync_error,"
    " sync_warning, active, sort, created_at"
)
SYNC_SOURCE = "finance_sync"
ERROR_MAX = 200


def load_companies(conn: psycopg.Connection) -> list[FinCompany]:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            "SELECT id, name, country, base_currency, match_patterns, sort"
            " FROM fin_companies ORDER BY sort, id"
        ).fetchall()
    return [FinCompany(**{**r, "match_patterns": list(r["match_patterns"] or [])}) for r in rows]


def load_account(conn: psycopg.Connection, account_id: int) -> FinAccount | None:
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            f"SELECT {ACCOUNT_COLUMNS} FROM fin_accounts WHERE id = %s", (account_id,)
        ).fetchone()
    return FinAccount(**row) if row else None


def load_sync_accounts(
    conn: psycopg.Connection, account_id: int | None = None
) -> list[FinAccount]:
    """Aktif API hesapları; en uzun süredir senkronlanmayan önce.

    Süre bütçesi dolup yarım kalan çalıştırmada atlanan hesaplar bir
    sonrakinde başa geçer.
    """
    sql = (
        f"SELECT {ACCOUNT_COLUMNS} FROM fin_accounts"
        " WHERE active AND provider = ANY(%s)"
    )
    params: list[object] = [sorted(API_PROVIDERS)]
    if account_id is not None:
        sql += " AND id = %s"
        params.append(account_id)
    sql += " ORDER BY last_synced_at NULLS FIRST, sort, id"
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(sql, params).fetchall()
    return [FinAccount(**r) for r in rows]


def existing_external_ids(
    conn: psycopg.Connection, account_id: int, external_ids: Sequence[str]
) -> set[str]:
    if not external_ids:
        return set()
    rows = conn.execute(
        "SELECT external_id FROM fin_transactions WHERE account_id = %s AND external_id = ANY(%s)",
        (account_id, list(external_ids)),
    ).fetchall()
    return {r[0] for r in rows}


# --- hareket ekleme ----------------------------------------------------------------


@dataclass(frozen=True)
class NewTx:
    booked_at: date
    amount: Decimal
    description: str
    external_id: str
    counterparty: str | None = None
    counterparty_company_id: str | None = None
    category_id: str | None = None


def classify(
    account: FinAccount, tx: NewTx, companies: Sequence[FinCompany]
) -> NewTx:
    """Şirketler arası kalıbı eşleşirse karşı şirket + ic_transfer."""
    if account.id is None:
        raise ValueError("Kayıtlı olmayan hesap")
    draft = FinTransaction(
        account_id=account.id,
        company_id=account.company_id,
        booked_at=tx.booked_at,
        amount=tx.amount,
        currency=account.currency,
        description=tx.description,
        counterparty=tx.counterparty,
        external_id=tx.external_id,
        source="api",
    )
    match = auto_intercompany(draft, companies)
    if match is None:
        return tx
    return NewTx(
        booked_at=tx.booked_at,
        amount=tx.amount,
        description=tx.description,
        external_id=tx.external_id,
        counterparty=tx.counterparty,
        counterparty_company_id=match[0],
        category_id=match[1],
    )


def insert_transactions(
    conn: psycopg.Connection, account: FinAccount, rows: Sequence[NewTx], source: str
) -> int:
    """Tek sorguda ekler; var olan external_id atlanır. Eklenen satır sayısı."""
    return _insert(conn, account, rows, source)


def statement_ids(conn: psycopg.Connection, account: FinAccount, rows: Sequence[NewTx]) -> set[str]:
    """API yokken Drive'dan ekstreyle yazılmış günler: aynı gün ve tutarda n ekstre
    satırı varsa API'nin ilk n'i atlanır (kimlikler farklı, ON CONFLICT yakalamaz)."""
    if not rows or account.id is None:
        return set()
    days = [r.booked_at for r in rows]
    found = conn.execute(
        "SELECT booked_at, amount, count(*) FROM fin_transactions WHERE account_id = %s AND source = 'csv'"
        " AND booked_at BETWEEN %s AND %s GROUP BY booked_at, amount",
        (account.id, min(days), max(days)),
    ).fetchall()
    have = {(r[0], Decimal(r[1]).quantize(Decimal("0.01"))): r[2] for r in found}
    if not have:
        return set()
    seen: dict[tuple[date, Decimal], int] = {}
    skip: set[str] = set()
    for r in rows:
        key = (r.booked_at, r.amount)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= have.get(key, 0):
            skip.add(r.external_id)
    return skip


def _insert(conn: psycopg.Connection, account: FinAccount, rows: Sequence[NewTx], source: str) -> int:
    """Eklenen satır sayısı."""
    if not rows:
        return []
    inserted = conn.execute(
        """
        INSERT INTO fin_transactions (
            account_id, company_id, booked_at, amount, currency, description,
            counterparty, counterparty_company_id, category_id, external_id, source
        )
        SELECT %s, %s, u.booked_at, u.amount, %s, u.description, u.counterparty,
               u.cp, u.cat, u.ext, %s
        FROM unnest(
            %s::date[], %s::numeric[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[]
        ) AS u(booked_at, amount, description, counterparty, cp, cat, ext)
        ON CONFLICT (account_id, external_id) DO NOTHING
        RETURNING id
        """,
        (
            account.id,
            account.company_id,
            account.currency,
            source,
            [r.booked_at for r in rows],
            [r.amount for r in rows],
            [r.description for r in rows],
            [r.counterparty for r in rows],
            [r.counterparty_company_id for r in rows],
            [r.category_id for r in rows],
            [r.external_id for r in rows],
        ),
    ).fetchall()
    return len(inserted)


# --- ekstre ------------------------------------------------------------------------


def refresh_card_balance(conn: psycopg.Connection, account_id: int | None, now: datetime) -> None:
    """Kart borcu = ekstredeki borç (yoksa 0) + o günden sonraki hareketler.
    Her seferinde baştan toplanır; elle giriş ya da eski ekstre borcu şişiremez."""
    conn.execute(
        "UPDATE fin_accounts a SET balance_at = %s, current_balance = coalesce(a.anchor_balance, 0)"
        " + (SELECT coalesce(sum(t.amount), 0) FROM fin_transactions t"
        "    WHERE t.account_id = a.id AND (a.anchor_on IS NULL OR t.booked_at > a.anchor_on))"
        " WHERE a.id = %s",
        (now, account_id),
    )


@dataclass(frozen=True)
class ImportResult:
    inserted: int
    duplicates: int
    balance: Decimal | None  # güncellendiyse yeni bakiye


def import_statement(
    conn: psycopg.Connection,
    account: FinAccount,
    parsed: Parsed,
    companies: Sequence[FinCompany],
    update_balance: bool,
    now: datetime,
    skip_ids: Set[str] = frozenset(),
    card_debt: tuple[date, Decimal] | None = None,
) -> ImportResult:
    """Ekstre hareketlerini ekler; bakiye istenirse en geç satırdan güncellenir.
    skip_ids: başka kaynaktan zaten yazılmış satırlar (eklenmez, bakiyeye girer).

    Kart borcu elle girilmez, her yüklemede baştan hesaplanır (refresh_card_balance).
    card_debt: ekstrenin yazdığı borç (hesap kesim günü, eksi); daha yeniyse
    başlangıç noktası olur."""
    rows = [
        classify(
            account,
            NewTx(
                booked_at=t.booked_at,
                amount=t.amount,
                description=t.description,
                external_id=t.external_id,
                counterparty=bank_counterparty(t.description, t.amount),
            ),
            companies,
        )
        for t in parsed.txs
        if t.external_id not in skip_ids
    ]
    inserted = _insert(conn, account, rows, "csv")
    if account.type == "card":
        if card_debt is not None:
            conn.execute(
                "UPDATE fin_accounts SET anchor_on = %s, anchor_balance = %s"
                " WHERE id = %s AND (anchor_on IS NULL OR anchor_on <= %s)",
                (card_debt[0], card_debt[1], account.id, card_debt[0]),
            )
        refresh_card_balance(conn, account.id, now)
    balance = parsed.last_balance if update_balance else None
    span = parsed.date_range
    if account.provider in API_PROVIDERS:
        # Yedek ekstre: API hatası görünür kalır, düzelince kaldığı yerden doldurur
        if balance is not None and span is not None:
            as_of = datetime.combine(span[1], time(23, 59), now.tzinfo)
            updated = conn.execute(
                "UPDATE fin_accounts SET current_balance = %s, balance_at = %s"
                " WHERE id = %s AND (balance_at IS NULL OR balance_at <= %s) RETURNING id",
                (balance, as_of, account.id, as_of),
            ).fetchone()
            balance = balance if updated else None
    elif balance is not None and span is not None:
        # Bakiye ekstrenin son günü itibarıyla; eski ekstre yeni bakiyeyi ezmez
        as_of = datetime.combine(span[1], time(23, 59), now.tzinfo)
        updated = conn.execute(
            "UPDATE fin_accounts SET current_balance = %s, balance_at = %s,"
            " last_synced_at = %s, sync_error = NULL"
            " WHERE id = %s AND (balance_at IS NULL OR balance_at <= %s) RETURNING id",
            (balance, as_of, now, account.id, as_of),
        ).fetchone()
        if updated is None:
            balance = None
            conn.execute(
                "UPDATE fin_accounts SET last_synced_at = %s, sync_error = NULL WHERE id = %s",
                (now, account.id),
            )
    else:
        conn.execute(
            "UPDATE fin_accounts SET last_synced_at = %s, sync_error = NULL WHERE id = %s",
            (now, account.id),
        )
    return ImportResult(inserted=inserted, duplicates=len(parsed.txs) - inserted, balance=balance)


# --- senkron durumu ------------------------------------------------------------------


def mark_synced(
    conn: psycopg.Connection,
    account_id: int,
    balance: Decimal,
    warning: str | None,
    now: datetime,
) -> None:
    conn.execute(
        "UPDATE fin_accounts SET current_balance = %s, balance_at = %s, last_synced_at = %s,"
        " sync_error = NULL, sync_warning = %s WHERE id = %s",
        (balance, now, now, warning, account_id),
    )


def mark_error(conn: psycopg.Connection, account_id: int, message: str) -> None:
    conn.execute(
        "UPDATE fin_accounts SET sync_error = %s WHERE id = %s",
        (message[:ERROR_MAX], account_id),
    )


def last_sync_run(conn: psycopg.Connection) -> datetime | None:
    row = conn.execute(
        "SELECT last_synced_at FROM sync_state WHERE org_id = %s AND source_name = %s",
        (get_org_id(), SYNC_SOURCE),
    ).fetchone()
    return row[0] if row else None


def stamp_sync_run(conn: psycopg.Connection, now: datetime) -> None:
    conn.execute(
        """
        INSERT INTO sync_state (org_id, source_name, last_synced_at, updated_at)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (org_id, source_name)
        DO UPDATE SET last_synced_at = EXCLUDED.last_synced_at, updated_at = EXCLUDED.updated_at
        """,
        (get_org_id(), SYNC_SOURCE, now, now),
    )


def apply_own_transfers(conn: psycopg.Connection, since: date) -> int:
    """Kendi hesapları arası aktarımları 'hesap_arasi' yapar; değişen sayı.

    Kategorisi boş ya da kuralla verilmiş, şirketler arası işaretsiz ve
    kullanıcının düzeltmediği satırlar değişir (SQL koşulu da zorlar).
    Eşleşme her çalıştırmada yeniden hesaplanır: artık eşleşmeyen otomatik
    işaret kaldırılır (sonraki adımlar yeniden kategorize eder). Pencere
    başındaki satırlara dokunulmaz; karşılığı pencere dışında kalmış olabilir.
    """
    ids = own_transfers(load_transactions(conn, since), load_accounts(conn), load_companies(conn))
    marked = conn.execute(
        "UPDATE fin_transactions SET category_id = %s, category_rule_id = NULL"
        " WHERE id = ANY(%s) AND user_edited_at IS NULL AND counterparty_company_id IS NULL"
        " AND (category_id IS NULL OR category_rule_id IS NOT NULL)"
        " AND category_id IS DISTINCT FROM %s RETURNING id",
        (OWN_CATEGORY, sorted(ids), OWN_CATEGORY),
    ).fetchall()
    cleared = conn.execute(
        "UPDATE fin_transactions SET category_id = NULL"
        " WHERE category_id = %s AND category_rule_id IS NULL AND user_edited_at IS NULL"
        " AND booked_at >= %s AND NOT (id = ANY(%s)) RETURNING id",
        (OWN_CATEGORY, since + timedelta(days=OWN_MATCH_DAYS), sorted(ids)),
    ).fetchall()
    return len(marked) + len(cleared)


def fill_counterparties(conn: psycopg.Connection) -> int:
    """Karşı tarafı boş banka hareketlerinde açıklamadan doldurur; güncellenen sayı.

    Türk bankası ekstresi/API'si karşı tarafı ayrı vermez, açıklamaya
    'Gönderen:… Alıcı:…' yazar. Dolu karşı taraf değişmez.
    """
    rows = conn.execute(
        "SELECT id, description, amount FROM fin_transactions"
        " WHERE counterparty IS NULL AND description ~* '(g[öo]nderen|amir)\\s*[:=]'"
    ).fetchall()
    found = [(i, name) for i, desc, amount in rows if (name := bank_counterparty(desc, amount))]
    if not found:
        return 0
    updated = conn.execute(
        "UPDATE fin_transactions t SET counterparty = u.name"
        " FROM unnest(%s::bigint[], %s::text[]) AS u(id, name)"
        " WHERE t.id = u.id AND t.counterparty IS NULL RETURNING t.id",
        ([i for i, _ in found], [n for _, n in found]),
    ).fetchall()
    return len(updated)


def apply_wallet_deposits(conn: psycopg.Connection, since: date | None = None) -> int:
    """LLC ve TR'de 'REX-…' referanslı girişleri satıcı cüzdan yüklemesi yapar; güncellenen sayı.

    Hesap arası ayrımından sonra, kategori kurallarından önce çalışır; SQL
    koşulu elle düzeltilmiş ve şirketler arası satırı yine korur. Ardından
    Rexven'in Mercury / Wise'tan gördüğü yüklemeler eşleştirilir (deposits).
    """
    query = f"SELECT {TX_COLUMNS} FROM fin_transactions WHERE company_id = ANY(%s) AND amount > 0"
    params: list[object] = [list(WALLET_COMPANIES)]
    if since is not None:
        query += " AND booked_at >= %s"
        params.append(since)
    ids = sorted(t.id for t in (FinTransaction(**r) for r in _rows(conn, query, params)) if is_wallet_deposit(t) and t.id)
    rows = conn.execute(
        "UPDATE fin_transactions SET category_id = %s, category_rule_id = NULL"
        " WHERE id = ANY(%s) AND user_edited_at IS NULL AND counterparty_company_id IS NULL"
        " AND (category_id IS NULL OR category_rule_id IS NOT NULL) RETURNING id",
        (WALLET_CATEGORY, ids),
    ).fetchall() if ids else []
    return len(rows) + deposits.apply(conn, since)


def fx_date_range(conn: psycopg.Connection) -> tuple[date | None, date | None]:
    row = conn.execute("SELECT min(date), max(date) FROM fin_fx_rates").fetchone()
    return (row[0], row[1]) if row else (None, None)


# --- ekran verisi -------------------------------------------------------------------

TX_COLUMNS = (
    "id, account_id, company_id, booked_at, amount, currency, description, counterparty,"
    " category_id, counterparty_company_id, external_id, source, user_edited_at, category_rule_id,"
    " created_at"
)
PLANNED_COLUMNS = (
    "id, company_id, direction, title, counterparty, amount, currency, due_date, recurrence,"
    " recur_until, probability, status, category_id, notes, created_at"
)
DECISION_COLUMNS = (
    "id, company_id, title, description, owner, status, priority, due_date, impact_usd,"
    " meeting_date, created_at, updated_at"
)
SNAPSHOT_COLUMNS = "id, company_id, week_date, locked, locked_at, fx, notes, created_at"
LINE_COLUMNS = "id, snapshot_id, side, section, group_name, label, amount, currency, origin, sort"
WALLET_COLUMNS = "id, company_id, kind, name, balance, currency, as_of, notes, active, sort, source, updated_at"
SETTINGS_COLUMNS = (
    "company_id, year_start_net_assets, distributions, contributions, structure, dividend_ratio,"
    " fdii_share, partners, updated_at"
)


def _rows(conn: psycopg.Connection, query: str, params: Sequence[object] = ()) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()


def load_categories(conn: psycopg.Connection) -> list[FinCategory]:
    rows = _rows(conn, "SELECT id, name, kind, sort FROM fin_categories ORDER BY sort")
    return [FinCategory(**r) for r in rows]


def load_accounts(conn: psycopg.Connection) -> list[FinAccount]:
    rows = _rows(conn, f"SELECT {ACCOUNT_COLUMNS} FROM fin_accounts ORDER BY sort, id")
    return [FinAccount(**r) for r in rows]


def load_transactions(
    conn: psycopg.Connection,
    start: date | None = None,
    end: date | None = None,
    categories: Sequence[str] | None = None,
) -> list[FinTransaction]:
    """categories verilirse yalnız o kategorilerdeki, şirketler arası olmayan hareketler."""
    query = f"SELECT {TX_COLUMNS} FROM fin_transactions WHERE true"
    params: list[object] = []
    if categories is not None:
        query += " AND category_id = ANY(%s) AND counterparty_company_id IS NULL"
        params.append(list(categories))
    if start is not None:
        query += " AND booked_at >= %s"
        params.append(start)
    if end is not None:
        query += " AND booked_at <= %s"
        params.append(end)
    return [FinTransaction(**r) for r in _rows(conn, query + " ORDER BY booked_at, id", params)]


def load_daily_totals(conn: psycopg.Connection, start: date) -> list[FinTransaction]:
    """Hesap × gün toplamları (kurumlar vergisi çıkışları ayrı satır): bilançonun bakiye geri
    hesabı ve vergi hesabı yalnız hesap, gün, tutar ve vergi kategorisini okur.
    Tek tek hareketlerin yerine geçer; satır sayısı onda birine iner."""
    rows = _rows(
        conn,
        "SELECT account_id, company_id, booked_at, currency,"
        " CASE WHEN category_id = %s THEN category_id END AS category_id, SUM(amount) AS amount"
        " FROM fin_transactions WHERE booked_at >= %s GROUP BY 1, 2, 3, 4, 5 ORDER BY booked_at",
        (TAX_CATEGORY, start),
    )
    return [FinTransaction.model_construct(external_id="", source="api", description="", **r) for r in rows]


def load_transaction(conn: psycopg.Connection, tx_id: int) -> FinTransaction | None:
    rows = _rows(conn, f"SELECT {TX_COLUMNS} FROM fin_transactions WHERE id = %s", (tx_id,))
    return FinTransaction(**rows[0]) if rows else None


def load_planned(conn: psycopg.Connection) -> list[FinPlannedItem]:
    rows = _rows(conn, f"SELECT {PLANNED_COLUMNS} FROM fin_planned_items ORDER BY due_date, id")
    return [FinPlannedItem(**r) for r in rows]


def load_decisions(conn: psycopg.Connection) -> list[FinDecision]:
    rows = _rows(conn, f"SELECT {DECISION_COLUMNS} FROM fin_decisions ORDER BY id")
    return [FinDecision(**r) for r in rows]


def load_snapshots(conn: psycopg.Connection) -> list[FinSnapshot]:
    rows = _rows(conn, f"SELECT {SNAPSHOT_COLUMNS} FROM fin_snapshots ORDER BY week_date, company_id")
    return [FinSnapshot(**r) for r in rows]


def load_snapshot(conn: psycopg.Connection, snapshot_id: int) -> FinSnapshot | None:
    rows = _rows(conn, f"SELECT {SNAPSHOT_COLUMNS} FROM fin_snapshots WHERE id = %s", (snapshot_id,))
    return FinSnapshot(**rows[0]) if rows else None


def load_line(conn: psycopg.Connection, line_id: int) -> FinSnapshotLine | None:
    rows = _rows(conn, f"SELECT {LINE_COLUMNS} FROM fin_snapshot_lines WHERE id = %s", (line_id,))
    return FinSnapshotLine(**rows[0]) if rows else None


def load_row(conn: psycopg.Connection, table: str, row_id: int) -> dict | None:
    """Planlı kalem / karar / hesap / bordro satırı: tek satır (birleştirip doğrulamak için)."""
    columns = {
        "fin_planned_items": PLANNED_COLUMNS,
        "fin_decisions": DECISION_COLUMNS,
        "fin_accounts": ACCOUNT_COLUMNS,
        "fin_wallets": WALLET_COLUMNS,
        "fin_payroll": payroll.COLUMNS,
    }[table]
    rows = _rows(conn, f"SELECT {columns} FROM {table} WHERE id = %s", (row_id,))
    return rows[0] if rows else None


def load_wallets(conn: psycopg.Connection) -> list[FinWallet]:
    rows = _rows(conn, f"SELECT {WALLET_COLUMNS} FROM fin_wallets ORDER BY company_id, kind, sort, name")
    return [FinWallet(**r) for r in rows]


def load_receivables(conn: psycopg.Connection) -> list[FinReceivable]:
    rows = _rows(
        conn,
        "SELECT company_id, source, as_of, amount, currency, notes, in_transit, transit FROM fin_receivables ORDER BY as_of",
    )
    return [FinReceivable(**r) for r in rows]


def save_receivables(conn: psycopg.Connection, rows: Sequence[FinReceivable]) -> int:
    """(şirket, kaynak, gün) başına bir satır; aynı gün yeniden yazılır."""
    for r in rows:
        conn.execute(
            "INSERT INTO fin_receivables (company_id, source, as_of, amount, currency, notes, in_transit, transit)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (company_id, source, as_of)"
            " DO UPDATE SET amount = EXCLUDED.amount, currency = EXCLUDED.currency,"
            " notes = EXCLUDED.notes, in_transit = EXCLUDED.in_transit, transit = EXCLUDED.transit, updated_at = now()",
            (
                r.company_id, r.source, r.as_of, r.amount, r.currency, r.notes, r.in_transit,
                Json([t.model_dump(mode="json") for t in r.transit]),
            ),
        )
    return len(rows)


PLATFORM_WALLET_NAME = "Rexven platformu"


def save_platform_wallets(conn: psycopg.Connection, totals: Sequence[WalletTotal], day: date) -> int:
    """Rexven cüzdan toplamları: (şirket, tür) başına günde bir satır; aynı gün yeniden yazılır."""
    for t in totals:
        conn.execute(
            "INSERT INTO fin_wallets (company_id, kind, name, balance, currency, as_of, notes, source)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, 'rexven')"
            " ON CONFLICT (company_id, kind, name, as_of) DO UPDATE SET balance = EXCLUDED.balance,"
            " currency = EXCLUDED.currency, notes = EXCLUDED.notes, source = 'rexven'",
            (t.company_id, t.kind, PLATFORM_WALLET_NAME, t.balance, t.currency, day, f"{t.count} cüzdan · otomatik"),
        )
    return len(totals)


def load_tax_settings(conn: psycopg.Connection, company_id: str) -> FinTaxSettings:
    """Kayıt yoksa varsayılan (ortaklık, yıl başı net varlık girilmemiş)."""
    rows = _rows(conn, f"SELECT {SETTINGS_COLUMNS} FROM fin_tax_settings WHERE company_id = %s", (company_id,))
    return FinTaxSettings(**rows[0]) if rows else FinTaxSettings(company_id=company_id)


def save_tax_settings(conn: psycopg.Connection, settings: FinTaxSettings) -> None:
    data = settings.model_dump(exclude={"updated_at"})
    data["partners"] = Json([{"name": p["name"], "share": str(p["share"])} for p in data["partners"]])
    columns = list(data)
    conn.execute(
        sql.SQL(
            "INSERT INTO fin_tax_settings ({cols}) VALUES ({vals})"
            " ON CONFLICT (company_id) DO UPDATE SET {sets}, updated_at = now()"
        ).format(
            cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns),
            vals=sql.SQL(", ").join(sql.Placeholder() for _ in columns),
            sets=sql.SQL(", ").join(
                sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in columns if c != "company_id"
            ),
        ),
        [data[c] for c in columns],
    )


def load_snapshot_lines(conn: psycopg.Connection, snapshot_ids: Sequence[int]) -> list[FinSnapshotLine]:
    if not snapshot_ids:
        return []
    rows = _rows(
        conn,
        f"SELECT {LINE_COLUMNS} FROM fin_snapshot_lines WHERE snapshot_id = ANY(%s)"
        " ORDER BY snapshot_id, sort, id",
        (list(snapshot_ids),),
    )
    return [FinSnapshotLine(**r) for r in rows]


# --- genel yazma ------------------------------------------------------------------------

# Tablo → elle yazılabilir kolonlar. Liste dışı alan sorguya giremez.
WRITABLE: dict[str, frozenset[str]] = {
    "fin_accounts": frozenset(
        {
            "company_id", "name", "institution", "type", "currency", "provider",
            "provider_account_id", "credential_key", "current_balance", "balance_at",
            "active", "sort",
        }
    ),
    "fin_planned_items": frozenset(
        {
            "company_id", "direction", "title", "counterparty", "amount", "currency", "due_date",
            "recurrence", "recur_until", "probability", "status", "category_id", "notes",
        }
    ),
    "fin_decisions": frozenset(
        {
            "company_id", "title", "description", "owner", "status", "priority", "due_date",
            "impact_usd", "meeting_date",
        }
    ),
    "fin_snapshots": frozenset({"notes", "locked"}),
    "fin_snapshot_lines": frozenset({"side", "section", "group_name", "label", "amount", "currency", "sort"}),
    "fin_transactions": frozenset(
        {"category_id", "counterparty_company_id", "user_edited_at", "category_rule_id"}
    ),
    "fin_wallets": frozenset(
        {"company_id", "kind", "name", "balance", "currency", "as_of", "notes", "active", "sort"}
    ),
    "fin_payroll": payroll.WRITABLE,
}
DELETABLE = frozenset(
    {"fin_planned_items", "fin_decisions", "fin_snapshots", "fin_snapshot_lines", "fin_wallets", "fin_payroll"}
)


def _check(table: str, values: dict[str, object]) -> None:
    unknown = set(values) - WRITABLE[table]
    if unknown:
        raise ValueError(f"Yazılamaz alan: {', '.join(sorted(unknown))}")


def insert_row(conn: psycopg.Connection, table: str, values: dict[str, object]) -> int:
    _check(table, values)
    columns = list(values)
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.Identifier(c) for c in columns),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    )
    row = conn.execute(query, [values[c] for c in columns]).fetchone()
    return int(row[0])


def update_row(conn: psycopg.Connection, table: str, row_id: int, values: dict[str, object]) -> bool:
    """Yalnız verilen alanlar; satır yoksa False."""
    _check(table, values)
    if not values:
        exists = sql.SQL("SELECT 1 FROM {} WHERE id = %s").format(sql.Identifier(table))
        return conn.execute(exists, (row_id,)).fetchone() is not None
    query = sql.SQL("UPDATE {} SET {} WHERE id = %s RETURNING id").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in values),
    )
    return conn.execute(query, [*values.values(), row_id]).fetchone() is not None


def delete_row(conn: psycopg.Connection, table: str, row_id: int) -> bool:
    if table not in DELETABLE:
        raise ValueError("Bu kayıt silinemez")
    query = sql.SQL("DELETE FROM {} WHERE id = %s RETURNING id").format(sql.Identifier(table))
    return conn.execute(query, (row_id,)).fetchone() is not None


def insert_snapshot(
    conn: psycopg.Connection, company_id: str, week: date, fx_rates: dict[str, Decimal]
) -> int:
    row = conn.execute(
        "INSERT INTO fin_snapshots (company_id, week_date, fx) VALUES (%s, %s, %s) RETURNING id",
        (company_id, week, Json({k: str(v) for k, v in fx_rates.items()})),
    ).fetchone()
    return int(row[0])


def set_snapshot_fx(conn: psycopg.Connection, snapshot_id: int, fx_rates: dict[str, Decimal]) -> None:
    conn.execute("UPDATE fin_snapshots SET fx = %s WHERE id = %s", (Json({k: str(v) for k, v in fx_rates.items()}), snapshot_id))


def insert_line(conn: psycopg.Connection, snapshot_id: int, values: dict[str, object]) -> int:
    """values: side, section, group_name, label, amount, currency, origin, sort."""
    row = conn.execute(
        "INSERT INTO fin_snapshot_lines"
        " (snapshot_id, side, section, group_name, label, amount, currency, origin, sort)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            snapshot_id,
            values["side"],
            values.get("section"),
            values["group_name"],
            values["label"],
            values["amount"],
            values["currency"],
            values.get("origin", "manual"),
            values.get("sort", 0),
        ),
    ).fetchone()
    return int(row[0])



def insert_lines(conn: psycopg.Connection, snapshot_id: int, lines: Sequence[dict[str, object]]) -> None:
    """Bilanço satırları tek sorguda (her satır ayrı gidiş-dönüş olmasın)."""
    if not lines:
        return
    cols = "(%s, %s, %s, %s, %s, %s, %s, %s, %s)"
    params: list[object] = []
    for v in lines:
        params += [
            snapshot_id, v["side"], v.get("section"), v["group_name"], v["label"],
            v["amount"], v["currency"], v.get("origin", "manual"), v.get("sort", 0),
        ]
    conn.execute(
        "INSERT INTO fin_snapshot_lines"
        " (snapshot_id, side, section, group_name, label, amount, currency, origin, sort)"
        " VALUES " + ", ".join([cols] * len(lines)),
        params,
    )

# --- kategori kuralları ---------------------------------------------------------------

RULE_COLUMNS = "id, company_id, direction, match_type, pattern, category_id, source, label, created_at"


def load_rules(conn: psycopg.Connection) -> list[FinCategoryRule]:
    rows = _rows(conn, f"SELECT {RULE_COLUMNS} FROM fin_category_rules ORDER BY source DESC, id")
    return [FinCategoryRule(**r) for r in rows]


def upsert_rule(conn: psycopg.Connection, rule: FinCategoryRule) -> int:
    """Aynı (şirket, yön, tür, kalıp) varsa kategorisi güncellenir ve kullanıcı kuralı olur."""
    row = conn.execute(
        """
        INSERT INTO fin_category_rules (company_id, direction, match_type, pattern, category_id, source, label)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (coalesce(company_id, ''), direction, match_type, pattern)
        DO UPDATE SET category_id = EXCLUDED.category_id, source = EXCLUDED.source, label = EXCLUDED.label
        RETURNING id
        """,
        (rule.company_id, rule.direction, rule.match_type, rule.pattern, rule.category_id, rule.source, rule.label),
    ).fetchone()
    return int(row[0])


def delete_rule(conn: psycopg.Connection, rule_id: int) -> int | None:
    """Kuralı siler, verdiği kategorileri geri alır (elle düzeltilenler hariç).

    Kural yoksa None; varsa geri alınan hareket sayısı.
    """
    reverted = conn.execute(
        "UPDATE fin_transactions SET category_id = NULL, category_rule_id = NULL"
        " WHERE category_rule_id = %s AND user_edited_at IS NULL RETURNING id",
        (rule_id,),
    ).fetchall()
    gone = conn.execute("DELETE FROM fin_category_rules WHERE id = %s RETURNING id", (rule_id,)).fetchone()
    return None if gone is None else len(reverted)


def load_uncategorized(conn: psycopg.Connection, since: date | None = None) -> list[FinTransaction]:
    """Kural adayları: kategorisiz, şirketler arası işaretsiz, elle düzeltilmemiş."""
    query = (
        f"SELECT {TX_COLUMNS} FROM fin_transactions"
        " WHERE category_id IS NULL AND counterparty_company_id IS NULL AND user_edited_at IS NULL"
    )
    params: list[object] = []
    if since is not None:
        query += " AND booked_at >= %s"
        params.append(since)
    return [FinTransaction(**r) for r in _rows(conn, query, params)]


def apply_category_rules(conn: psycopg.Connection, since: date | None = None) -> int:
    """Kuralları kategorisiz hareketlere uygular; güncellenen sayı.

    Kurala uymayan LLC yıllık üyelik girişi satış olur (memberships), referansında ay adı olan
    satıcı ödemesi aylık borç (diğer giriş); kalan satıcı parası Rexven'in görmediği cüzdan
    yüklemesidir (deposits.is_unseen).
    """
    txs = load_uncategorized(conn, since)
    matches = categorize(txs, load_rules(conn))
    accounts = load_accounts(conn)
    member_accounts = memberships.accounts(accounts)
    providers = deposits.bank_accounts(accounts)
    fallback: dict[str, list[int]] = {memberships.CATEGORY: [], deposits.MONTHLY_DEBT_CATEGORY: [], WALLET_CATEGORY: []}
    for t in txs:
        if not t.id or t.id in matches:
            continue
        if memberships.is_membership(t, member_accounts):
            fallback[memberships.CATEGORY].append(t.id)
        elif deposits.is_monthly_debt(t, providers):
            fallback[deposits.MONTHLY_DEBT_CATEGORY].append(t.id)
        elif deposits.is_unseen(t, providers):
            fallback[WALLET_CATEGORY].append(t.id)
    added = sum(len(conn.execute(
        "UPDATE fin_transactions SET category_id = %s, category_rule_id = NULL"
        " WHERE id = ANY(%s) AND category_id IS NULL AND user_edited_at IS NULL"
        " AND counterparty_company_id IS NULL RETURNING id",
        (category, ids),
    ).fetchall()) for category, ids in fallback.items() if ids)
    if not matches:
        return added
    ids = sorted(matches)
    rows = conn.execute(
        """
        UPDATE fin_transactions t SET category_id = u.cat, category_rule_id = u.rule
        FROM unnest(%s::bigint[], %s::text[], %s::bigint[]) AS u(id, cat, rule)
        WHERE t.id = u.id AND t.category_id IS NULL AND t.user_edited_at IS NULL
          AND t.counterparty_company_id IS NULL
        RETURNING t.id
        """,
        (ids, [matches[i].category_id for i in ids], [matches[i].id for i in ids]),
    ).fetchall()
    return len(rows) + added
