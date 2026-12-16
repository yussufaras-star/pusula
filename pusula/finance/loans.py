"""Girişimci alacakları: para gelmeden cüzdana yüklenen bakiye ve panel dışı borçlar.

Rexven'de bir girişimciye borç verildiğinde cüzdanına elle bakiye eklenir
(adminCredit: "5000 dolar borç verildi", "önden yükleme", "kontrol edilecek").
Satıcı cüzdanı bilançoda alınan avans (borç) olarak durduğundan kasaya girmeyen
bu tutar aynı büyüklükte bir alacakla dengelenmelidir. Geri ödeme cüzdandan
elle kesilir (adminDebit: "borçtan düşüldü", "önden eklenen düşüldü").

Kayıtlar iki kaynaktan gelir:
- rexven: platform taraması cüzdan kayıtlarından yazar (log_id tekil).
- manuel: panel dışı borç ya da ödeme, panelden girilir.

Rexven'den gelen kayıt "bekliyor" durumunda gelir; bilanço, vergi ve haftalık
kapanışa yalnız onaylanan ("onayli") kayıtlar girer, "red" borç değildir. Elle
girilen kayıt girenin onayıyla gelir. Cüzdana yanlış yüklenip "yanlış" notuyla
geri alınan tutar düzeltmedir: ikisi de kendiliğinden "red" olur.

Açık alacak girişimci başına verilen − düşülen (eksiye inmez: dönem öncesi bir
borcun ödemesi alacağı eksiltmez). Bilançoda "Diğer alacaklar", vergide net
varlığa eklenir. Yeni borç ve DUE_DAYS gün düşülmeyen borç Cliq'e bildirilir.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

from pusula.config import panel_url
from pusula.finance.fx import FxTable
from pusula.metrics import TZ

ZERO = Decimal("0")
DUE_DAYS = 14  # bu kadar gün düşülmeyen borç hatırlatılır
DUST = Decimal("1")  # bir birimin altında kalan küsurat (ödeme yuvarlanınca) kapanmış sayılır
COMPANY_OF = {"USD": "llc", "TRY": "tr"}

# Borç sayılmayan elle yüklemeler: kendi hesaplarımız ve cüzdanlar arası aktarma
NOT_LOAN = re.compile(r"bizim hesap|üretici cüzdan|aktarma|tersine çevrildi", re.I)
LOAN = re.compile(r"borç|borc|önden|kontrol edilecek", re.I)
REPAY = re.compile(r"borç|borc|önden", re.I)
# Yanlış yükleme geri alındı: aynı tutarlı borç kaydını da kapatır
CORRECTION = re.compile(r"yanlış|yanlis|hatalı|hatali|geri al", re.I)
STATUSES = ("bekliyor", "onayli", "red")
# Onay akışından önce (10 Ara geriye dönük taramasından önce) gelen kayıtlar zaten bilançodaydı
APPROVED_BEFORE = "2026-12-10"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_seller_loans (
    id          bigserial PRIMARY KEY,
    company_id  text NOT NULL,
    seller_id   bigint,
    name        text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('verilen', 'odeme')),
    amount      numeric(14, 2) NOT NULL CHECK (amount > 0),
    currency    text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    day         date NOT NULL,
    note        text NOT NULL DEFAULT '',
    source      text NOT NULL CHECK (source IN ('rexven', 'manuel')),
    log_id      bigint UNIQUE,
    notified_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fin_seller_loans_day ON fin_seller_loans (day);

CREATE TABLE IF NOT EXISTS fin_seller_loan_reminders (
    seller_key  text PRIMARY KEY,
    reminded_at timestamptz NOT NULL
);

ALTER TABLE fin_seller_loans ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_seller_loan_reminders ENABLE ROW LEVEL SECURITY;

ALTER TABLE fin_seller_loans ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'bekliyor'
    CHECK (status IN ('bekliyor', 'onayli', 'red'));
ALTER TABLE fin_seller_loans ADD COLUMN IF NOT EXISTS decided_by text;
ALTER TABLE fin_seller_loans ADD COLUMN IF NOT EXISTS decided_at timestamptz;

ALTER TABLE fin_snapshot_lines DROP CONSTRAINT IF EXISTS fin_snapshot_lines_origin_check;
ALTER TABLE fin_snapshot_lines ADD CONSTRAINT fin_snapshot_lines_origin_check
    CHECK (origin IN ('account', 'planned', 'intercompany', 'wallet', 'receivable', 'tax', 'loan', 'payroll', 'manual'));
"""


def ensure_schema(conn: psycopg.Connection) -> None:
    row = conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'fin_seller_loans' AND column_name = 'decided_at'"
    ).fetchone()
    if row is None:
        conn.execute(SCHEMA_SQL)
        conn.execute(
            "UPDATE fin_seller_loans SET status = 'onayli', decided_by = 'ilk kurulum', decided_at = now() WHERE source = 'manuel' OR created_at < %s",
            (APPROVED_BEFORE,),
        )


@dataclass(frozen=True)
class LoanEntry:
    company_id: str
    key: str  # girişimci: "id:<userId>" ya da elle girilen ad
    day: date
    amount: Decimal  # verilen +, düşülen −
    currency: str


def seller_key(seller_id: int | None, name: str) -> str:
    return f"id:{seller_id}" if seller_id else f"ad:{name.strip().lower()}"


# --- Rexven kayıtlarından (saf) ------------------------------------------------------------


def from_logs(logs: Iterable[Mapping[str, Any]], own: frozenset[int] = frozenset()) -> list[dict[str, Any]]:
    """Satıcı cüzdanına borç olarak eklenen bakiye ve borçtan yapılan kesintiler."""
    out = []
    for log in logs:
        tx = str(log.get("transactionType") or "")
        desc = str(log.get("description") or "").strip()
        if tx not in ("adminCredit", "adminDebit") or log.get("type") != "seller" or NOT_LOAN.search(desc):
            continue
        correction = tx == "adminDebit" and bool(CORRECTION.search(desc))
        if not correction and not (LOAN if tx == "adminCredit" else REPAY).search(desc):
            continue
        uid = int(log.get("userId") or 0)
        currency = str(log.get("currency") or "").upper()
        if uid in own or currency not in COMPANY_OF:
            continue
        out.append(
            {
                "company_id": COMPANY_OF[currency],
                "seller_id": uid,
                "name": f"{log.get('firstName') or ''} {log.get('lastName') or ''}".strip() or f"#{uid}",
                "kind": "verilen" if tx == "adminCredit" else "odeme",
                "amount": Decimal(str(log.get("amount") or "0")),
                "currency": currency,
                "day": datetime.fromisoformat(str(log["createdAt"]).replace("Z", "+00:00")).astimezone(TZ).date(),
                "note": desc[:200],
                "log_id": int(log["id"]),
                "status": "red" if correction else "bekliyor",
            }
        )
    return [r for r in out if r["amount"] > 0]


def save_rexven(conn: psycopg.Connection, rows: Sequence[Mapping[str, Any]], notified: datetime | None = None) -> int:
    """Taramadan gelen kayıtlar onay bekler; aynı kayıt (log_id) ikinci kez yazılmaz. notified
    verilirse (geçmişi ilk yükleme) kayıtlar bildirilmiş sayılır. Düzeltme ("yanlış") kaydı
    yalnız iki gün içinde aynı tutarlı bir borcu kapatıyorsa yazılır, ikisi de "red" olur
    (sipariş farkı, itiraz gibi borçla ilgisiz düzeltmeler yazılmaz)."""
    if not rows:
        return 0
    ensure_schema(conn)
    added = 0
    # Borç kaydı önce: aynı parçadaki düzeltme onu bulabilsin
    ordered = sorted(rows, key=lambda r: r.get("status") == "red")
    with conn.cursor() as cur:
        for r in ordered:
            if r.get("status") == "red":
                if conn.execute("SELECT 1 FROM fin_seller_loans WHERE log_id = %s", (r["log_id"],)).fetchone():
                    continue
                cur.execute(
                    """
                    UPDATE fin_seller_loans
                    SET status = 'red', decided_by = 'yanlış yükleme geri alındı', decided_at = now(), notified_at = COALESCE(notified_at, now())
                    WHERE id = (
                        SELECT id FROM fin_seller_loans
                        WHERE source = 'rexven' AND kind = 'verilen' AND status <> 'red' AND seller_id = %(seller_id)s
                          AND currency = %(currency)s AND amount = %(amount)s AND day BETWEEN %(day)s - 2 AND %(day)s
                        ORDER BY day DESC, id DESC LIMIT 1
                    )
                    """,
                    r,
                )
                if not cur.rowcount:
                    continue
            cur.execute(
                """
                INSERT INTO fin_seller_loans (company_id, seller_id, name, kind, amount, currency, day, note, source, log_id, notified_at, status, decided_by)
                VALUES (%(company_id)s, %(seller_id)s, %(name)s, %(kind)s, %(amount)s, %(currency)s, %(day)s, %(note)s, 'rexven', %(log_id)s, %(notified)s, %(status)s, %(by)s)
                ON CONFLICT (log_id) DO NOTHING
                """,
                {"status": "bekliyor", **r, "notified": notified, "by": "yanlış yükleme geri alındı" if r.get("status") == "red" else None},
            )
            added += cur.rowcount
    return added


# --- elle -----------------------------------------------------------------------------------


def add_manual(conn: psycopg.Connection, row: Mapping[str, Any]) -> int:
    ensure_schema(conn)
    found = conn.execute(
        """
        INSERT INTO fin_seller_loans (company_id, seller_id, name, kind, amount, currency, day, note, source, status, decided_by, decided_at)
        VALUES (%(company_id)s, %(seller_id)s, %(name)s, %(kind)s, %(amount)s, %(currency)s, %(day)s, %(note)s, 'manuel', 'onayli', %(by)s, now())
        RETURNING id
        """,
        {"by": None, **row},
    ).fetchone()
    return int(found[0])


def delete_manual(conn: psycopg.Connection, loan_id: int) -> bool:
    """Yalnız elle girilen kayıt silinir; Rexven kaydı cüzdanda düzeltilmeli."""
    ensure_schema(conn)
    return conn.execute("DELETE FROM fin_seller_loans WHERE id = %s AND source = 'manuel'", (loan_id,)).rowcount > 0


def decide(conn: psycopg.Connection, ids: Sequence[int], status: str, by: str) -> int:
    """Onay: "onayli" ana tablolara girer, "red" borç değil, "bekliyor" kararı geri alır."""
    if status not in STATUSES:
        raise ValueError(status)
    ensure_schema(conn)
    return conn.execute(
        "UPDATE fin_seller_loans SET status = %s, decided_by = %s, decided_at = now() WHERE id = ANY(%s)",
        (status, by if status != "bekliyor" else None, list(ids)),
    ).rowcount


# --- hesap (saf) ---------------------------------------------------------------------------


def load_entries(conn: psycopg.Connection) -> list[LoanEntry]:
    """Bilanço, vergi ve haftalık kapanış için: yalnız onaylanan kayıtlar."""
    ensure_schema(conn)
    rows = conn.execute(
        "SELECT company_id, seller_id, name, kind, amount, currency, day FROM fin_seller_loans WHERE status = 'onayli'"
    ).fetchall()
    return [
        LoanEntry(c, seller_key(sid, name), d, Decimal(a) if kind == "verilen" else -Decimal(a), cur)
        for c, sid, name, kind, a, cur, d in rows
    ]


def open_usd(entries: Iterable[LoanEntry], company_id: str, fx: FxTable, day: date | None = None) -> tuple[Decimal, int]:
    """'day' sonunda açık alacak (USD) ve borçlu sayısı. Girişimci ve para birimi başına
    eksiye inmez, DUST altı küsurat kapanmıştır; tutar kaydın gününün kuruyla çevrilir."""
    native: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    usd: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for e in entries:
        if e.company_id == company_id and (day is None or e.day <= day):
            native[(e.key, e.currency)] += e.amount
            usd[(e.key, e.currency)] += fx.to_usd(e.amount, e.currency, e.day) if e.currency != "USD" else e.amount
    open_ = [k for k, v in native.items() if v >= DUST and usd[k] > 0]
    return sum((usd[k] for k in open_), ZERO), len({key for key, _ in open_})


def fifo_open_since(items: Sequence[tuple[date, Decimal]]) -> date | None:
    """Ödemeler en eski borçtan düşülür; hâlâ açık en eski borcun günü."""
    queue: list[list[Any]] = []
    paid = ZERO
    for d, amount in sorted(items, key=lambda x: (x[0], x[1] < 0)):
        if amount > 0:
            queue.append([d, amount])
        else:
            paid += -amount
    for item in queue:
        take = min(item[1], paid)
        item[1] -= take
        paid -= take
        if item[1] > 0:
            return item[0]
    return None


def summary(conn: psycopg.Connection, scope: Sequence[str], fx: FxTable, today: date) -> dict[str, Any]:
    """Bilanço kartı: onaylı kayıtlarla girişimci başına verilen, düşülen, açık; onay
    bekleyen ve borç değil denen kayıtlar girişimci başına ayrı."""
    ensure_schema(conn)
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """
            SELECT id, company_id, seller_id, name, kind, amount, currency, day, note, source, status, decided_by, created_at
            FROM fin_seller_loans WHERE company_id = ANY(%s) ORDER BY day, id
            """,
            (list(scope),),
        ).fetchall()
    sellers = _sellers([r for r in rows if r["status"] == "onayli"], fx, today)
    open_ = [s for s in sellers if s["acik"] > 0]
    return {
        "sellers": sellers,
        "bekleyen": _sellers([r for r in rows if r["status"] == "bekliyor"], fx, today),
        "reddedilen": _sellers([r for r in rows if r["status"] == "red"], fx, today),
        "acik_usd": sum((s["acik_usd"] for s in open_), ZERO),
        "borclu": len(open_),
        "geciken": sum(1 for s in open_ if (s["acik_gun"] or 0) >= DUE_DAYS),
        "due_days": DUE_DAYS,
    }


def _sellers(rows: Sequence[dict[str, Any]], fx: FxTable, today: date) -> list[dict[str, Any]]:
    """Girişimci ve para birimi başına verilen, düşülen, açık ve kayıtlar."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[(r["company_id"], seller_key(r["seller_id"], r["name"]), r["currency"])].append(r)
    sellers = []
    for (company_id, key, currency), items in groups.items():
        given = sum((Decimal(r["amount"]) for r in items if r["kind"] == "verilen"), ZERO)
        paid = sum((Decimal(r["amount"]) for r in items if r["kind"] == "odeme"), ZERO)
        balance = given - paid if given - paid >= DUST else ZERO
        since = fifo_open_since([(r["day"], Decimal(r["amount"]) * (1 if r["kind"] == "verilen" else -1)) for r in items])
        sellers.append(
            {
                "key": key,
                "company_id": company_id,
                "seller_id": next((r["seller_id"] for r in items if r["seller_id"]), None),
                "name": items[-1]["name"],
                "currency": currency,
                "verilen": given,
                "odenen": paid,
                "acik": balance,
                "acik_usd": fx.to_usd(balance, currency, today) if currency != "USD" else balance,
                "acik_gun": (today - since).days if since and balance > 0 else None,
                "son_odeme": max((r["day"] for r in items if r["kind"] == "odeme"), default=None),
                "kayitlar": items,
            }
        )
    sellers.sort(key=lambda s: (-s["acik_usd"], s["name"]))
    return sellers


# --- bildirim ------------------------------------------------------------------------------


def _money(value: Decimal, currency: str) -> str:
    text = f"{value:,.0f}".replace(",", ".")
    return f"{text} {'$' if currency == 'USD' else currency}"


def notify(conn: psycopg.Connection, now: datetime, send: Any) -> int:
    """Yeni borç kayıtları ve DUE_DAYS gün düşülmeyen borçlar (girişimci başına DUE_DAYS'te bir)."""
    from pusula.finance import alerts as fin_alerts

    users = fin_alerts.recipients()
    if not users:
        return 0
    ensure_schema(conn)
    today = now.astimezone(TZ).date()
    with conn.cursor(row_factory=dict_row) as cur:
        fresh = cur.execute(
            "SELECT id, name, amount, currency, day, note, source FROM fin_seller_loans WHERE kind = 'verilen' AND status <> 'red' AND notified_at IS NULL ORDER BY day, id"
        ).fetchall()
    reminded = {r[0]: r[1] for r in conn.execute("SELECT seller_key, reminded_at FROM fin_seller_loan_reminders").fetchall()}
    data = summary(conn, list(set(COMPANY_OF.values())), FxTable([]), today)
    late = [
        s
        for s in data["sellers"]
        if s["acik"] > 0
        and (s["acik_gun"] or 0) >= DUE_DAYS
        and (s["key"] not in reminded or reminded[s["key"]] <= now - timedelta(days=DUE_DAYS))
    ]
    if not fresh and not late:
        return 0
    slides = []
    if fresh:
        rows = [
            {"Tarih": f"{r['day']:%d.%m}", "Girişimci": r["name"], "Tutar": _money(Decimal(r["amount"]), r["currency"]),
             "Not": (r["note"] or ("elle girildi" if r["source"] == "manuel" else ""))[:40]}
            for r in fresh
        ]
        slides.append({"type": "table", "title": f"Yeni borç · onay bekliyor · {len(fresh)}", "data": {"headers": ["Tarih", "Girişimci", "Tutar", "Not"], "rows": rows}})
    if late:
        rows = [
            {"Girişimci": s["name"], "Açık": _money(s["acik"], s["currency"]), "Gün": str(s["acik_gun"]),
             "Son düşüm": f"{s['son_odeme']:%d.%m}" if s["son_odeme"] else "yok"}
            for s in late
        ]
        slides.append({"type": "table", "title": f"{DUE_DAYS} gündür düşülmeyen · {len(late)}", "data": {"headers": ["Girişimci", "Açık", "Gün", "Son düşüm"], "rows": rows}})
    text = "*Girişimci alacakları*"
    panel = panel_url()
    if panel:
        text += f" · [Bilanço › Girişimci alacakları]({panel.rstrip('/')}/#/finans/bilanco)"
    send(text, users, card={"title": f"Girişimci alacakları · {now:%d.%m.%Y}", "theme": "modern-inline"}, slides=slides)
    if fresh:
        conn.execute("UPDATE fin_seller_loans SET notified_at = %s WHERE id = ANY(%s)", (now, [r["id"] for r in fresh]))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO fin_seller_loan_reminders (seller_key, reminded_at) VALUES (%s, %s) ON CONFLICT (seller_key) DO UPDATE SET reminded_at = EXCLUDED.reminded_at",
            [(s["key"], now) for s in late],
        )
    return len(fresh) + len(late)
