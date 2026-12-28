"""Haftalık bilanço oluşturma: paneldeki "Yeni hafta" ve otomatik haftalık iş.

Otomatik iş (scripts/weekly_balance.py, her sabah gun-saati) biten haftanın
bilançosunu yoksa açar: hafta pazartesi başlar, bilanço tarihi pazardır.
Bilanço tarihi geçmişte kaldığı için bakiyeler o pazarın sonuna geri
hesaplanır, kurlar o günün kurudur. Rexven cüzdanı o gün taranmadıysa en
yakın taramadan aradaki sipariş, üretici ödemesi ve satıcı yüklemesiyle o
güne taşınır (roll_wallets); yoksa banka o günün, cüzdan borcu eski günün
olur ve özkaynak gelir tablosundaki kârla tutmaz.

Geç gelen veri (pazartesi sabahı açıldıktan sonra taranan Rexven borcu,
sonradan yüklenen ekstre) kilitlenmemiş son haftaya her senkronda işlenir:
otomatik satırlar yeniden kurulur, elle girilen ve elle düzeltilen satırlar
kalır. Kilitlenen hafta değişmez.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import psycopg

from pusula.db.models import FinAccount, FinReceivable, FinSnapshotLine, FinTaxSettings, FinTransaction, FinWallet
from pusula.finance import clemta, loans, payroll, store, tax, wallet_services
from pusula.finance.fx import FxTable, load_fx
from pusula.finance.snapshot import DraftLine, build_week_lines, intercompany_balances, previous_snapshot, section_of, week_end

logger = logging.getLogger(__name__)


class WeekExists(Exception):
    def __init__(self, company_ids: Sequence[str]) -> None:
        self.company_ids = list(company_ids)
        super().__init__(f"Bu hafta zaten var: {', '.join(company_ids)}")


# Cüzdan kalemleri (fin_platform_days, Rexven cüzdan kayıtlarının günlük toplamı): satıcının
# cüzdanından düşenler ve üreticinin cüzdanına yazılanlar. Para birimi şirketi belirler.
SELLER_SPEND = ("urun_satis", "tasarim_satis", "hediye_satis", "kargo_gelir")
PRODUCER_EARN = ("urun_maliyet", "tasarim_maliyet", "hediye_maliyet")
WALLET_CURRENCY = {"llc": "USD", "tr": "TRY"}
# Taşıma bu kadar günden uzaksa yapılmaz
ROLL_MAX_DAYS = 10


def wallet_flows(conn: psycopg.Connection, fx: FxTable, company_id: str, currency: str, a: date, b: date) -> dict[str, Decimal]:
    """(a, b] aralığında cüzdan bakiyesini değiştiren hareketler, cüzdanın para biriminde.

    Üretici borcu: + üreticiye yazılan (ürün, tasarım, hediye), − üreticiye ödeme (banka 'uretici', eksi).
    Satıcı cüzdanı: + yükleme (banka 'cuzdan'), − ürün, tasarım, hediye ve kargo ödemesi, − cüzdandan kesilen
    hizmet bedeli (Re-Co, Premium, kamp)."""
    totals = dict(conn.execute(
        """SELECT metric, coalesce(sum(amount), 0) FROM fin_platform_days
           WHERE day > %s AND day <= %s AND currency = %s GROUP BY metric""",
        (a, b, currency),
    ).fetchall())
    paid = deposits = Decimal("0")
    rows = conn.execute(
        """SELECT amount, currency, booked_at, category_id FROM fin_transactions
           WHERE company_id = %s AND booked_at > %s AND booked_at <= %s AND category_id IN ('uretici', 'cuzdan')""",
        (company_id, a, b),
    ).fetchall()
    for amount, cur, booked, category in rows:
        value = amount if cur == currency else fx.to_usd(amount, cur, booked) / (fx.rate(currency, booked) or Decimal("1"))
        if category == "uretici":
            paid += value
        else:
            deposits += value
    spend = sum((totals.get(m, Decimal("0")) for m in SELLER_SPEND), Decimal("0"))
    spend += sum((v for _, v, _ in wallet_services.total(conn, a + timedelta(days=1), b, currency)), Decimal("0"))
    earn = sum((totals.get(m, Decimal("0")) for m in PRODUCER_EARN), Decimal("0"))
    return {"producer": earn + paid, "seller": deposits - spend}


def order_data_from(conn: psycopg.Connection) -> date | None:
    return conn.execute("SELECT min(day) FROM fin_platform_days").fetchone()[0]


def roll_wallets(conn: psycopg.Connection, wallets: Sequence[FinWallet], fx: FxTable, day: date) -> list[FinWallet]:
    """Rexven cüzdanlarının 'day' sonundaki tahmini: o gün taranmadıysa en yakın taramadan
    (önceki ya da sonraki) aradaki cüzdan kalemleri ve banka hareketleriyle taşınır. Dönen satırlar as_of='day' ile
    eklenir; wallets_on onları seçer. Cüzdan dökümü o aralığı kapsamıyorsa taşınmaz."""
    groups: dict[tuple[str, str, str], list[FinWallet]] = {}
    for w in wallets:
        if w.active and w.source == "rexven" and WALLET_CURRENCY.get(w.company_id) == w.currency:
            groups.setdefault((w.company_id, w.kind, w.name.strip().lower()), []).append(w)
    since = order_data_from(conn) if groups else None
    if since is None:
        return []
    out = []
    for rows in groups.values():
        before = max((w for w in rows if w.as_of <= day), key=lambda w: w.as_of, default=None)
        after = min((w for w in rows if w.as_of > day), key=lambda w: w.as_of, default=None)
        if before is not None and before.as_of == day:
            continue
        base = min(
            (w for w in (before, after) if w is not None and abs((w.as_of - day).days) <= ROLL_MAX_DAYS and min(w.as_of, day) >= since),
            key=lambda w: abs((w.as_of - day).days),
            default=None,
        )
        if base is None:
            continue
        a, b, sign = (base.as_of, day, 1) if base.as_of < day else (day, base.as_of, -1)
        flow = wallet_flows(conn, fx, base.company_id, base.currency, a, b)[base.kind]
        out.append(base.model_copy(update={"id": None, "as_of": day, "balance": base.balance + sign * flow}))
    return out


def last_closed_week(today: date) -> date:
    """Pazarı bugünden önce biten son haftanın pazartesisi."""
    sunday = today - timedelta(days=today.isoweekday())
    return sunday - timedelta(days=6)


CLOSURES_SQL = """
CREATE TABLE IF NOT EXISTS fin_manual_closures (
    company_id text NOT NULL,
    label      text NOT NULL,
    closed_on  date NOT NULL,
    closed_by  text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, label)
);
ALTER TABLE fin_manual_closures ENABLE ROW LEVEL SECURITY;
"""


def load_closures(conn: psycopg.Connection) -> dict[tuple[str, str], date]:
    """Kapandı denen elle satırlar: (şirket, etiket) → kapanış günü."""
    conn.execute(CLOSURES_SQL)
    return {(c, label): d for c, label, d in conn.execute("SELECT company_id, label, closed_on FROM fin_manual_closures").fetchall()}


def close_manual(conn: psycopg.Connection, company_id: str, label: str, day: date | None, by: str) -> None:
    """Elle satırı kapat (day) ya da kapanışı geri al (None)."""
    conn.execute(CLOSURES_SQL)
    if day is None:
        conn.execute("DELETE FROM fin_manual_closures WHERE company_id = %s AND label = %s", (company_id, label))
        return
    conn.execute(
        "INSERT INTO fin_manual_closures (company_id, label, closed_on, closed_by) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (company_id, label) DO UPDATE SET closed_on = EXCLUDED.closed_on, closed_by = EXCLUDED.closed_by",
        (company_id, label, day, by),
    )


def open_manual(lines: Sequence[FinSnapshotLine], company_id: str, end: date, closed: dict[tuple[str, str], date]) -> list[FinSnapshotLine]:
    """Bilanço tarihinde (end) hâlâ açık elle satırlar: kapanış günü bilanço tarihinden sonraysa kalır."""
    return [
        line for line in lines
        if not (line.origin == "manual" and (company_id, line.label) in closed and closed[(company_id, line.label)] <= end)
    ]


def create_week(
    conn: psycopg.Connection,
    week_date: date,
    today: date,
    company_ids: Sequence[str] | None = None,
    *,
    copy_previous: bool = True,
    include_intercompany: bool = False,
    refresh: bool = False,
    end: date | None = None,
) -> list[int]:
    """Yeni hafta: hesap bakiyeleri + açık planlı kalemler + cüzdanlar + ödeme
    kuruluşunda bekleyen tahsilat + tahmini vergi + birikmiş maaş ve prim +
    önceki elle girilenler.

    Bilanço tarihi (haftanın pazarı) bugünden önceyse hesap bakiyeleri o günün
    sonuna geri hesaplanır (güncel bakiye − sonraki hareketler), cüzdanlar o
    güne kadar girilmiş son bakiyedir ve kurlar o günün kuruyla kilitlenir;
    değilse güncel bakiye ve son kur. include_intercompany: şirketin kendi
    kayıtlarındaki net transferler (bilanço tarihine kadar) şirketler arası
    alacak / borç satırı olur. refresh: o haftanın kilitlenmemiş bilançoları
    yerinde yeniden kurulur (elle satırlar aynı etiketli otomatik satırın
    yerine geçer), kilitli olanlar atlanır. end: bilanço tarihi pazar değil
    de haftanın başka bir günüyse (ay / çeyrek / yıl sonu).
    """
    if week_date.isoweekday() != 1:
        raise ValueError("Hafta pazartesi olmalı")
    if end is None:
        end = week_end(week_date)
    elif not week_date <= end <= week_end(week_date):
        raise ValueError("Bilanço tarihi haftanın içinde olmalı")
    past = end < today
    as_of = end if past else None
    year_first = date(end.year, 1, 1)
    companies = store.load_companies(conn)
    ids = list(company_ids or [c.id for c in sorted(companies, key=lambda c: c.sort)])
    existing = store.load_snapshots(conn)
    current = {s.company_id: s for s in existing if s.week_date == week_date and s.company_id in ids}
    if refresh:
        ids = [c for c in ids if c in current and not current[c].locked]
    elif current:
        raise WeekExists(list(current))
    accounts_ = store.load_accounts(conn)
    planned = store.load_planned(conn)
    fx_table = load_fx(conn, None if include_intercompany else year_first - timedelta(days=7))
    fx_rates = fx_table.latest_rates(day=as_of)
    # Yıl başından bugüne: geri hesap, yıl başı net varlık ve vergi için (günlük toplamlar yeter)
    txs = store.load_daily_totals(conn, year_first - timedelta(days=1))
    ic_txs = store.load_transactions(conn, None, end) if include_intercompany else []
    names = {c.id: c.name for c in companies}
    # ABD vergisi yalnız ABD şirketine (LLC); AŞ / GmbH bilançosuna girmez
    us = {c.id for c in companies if c.country == "US"}
    wallets = store.load_wallets(conn)
    if past:
        wallets += roll_wallets(conn, wallets, fx_table, end)
    receivables = store.load_receivables(conn)
    loan_entries = loans.load_entries(conn)
    book = clemta.load_book(conn)
    tax_settings = {c: store.load_tax_settings(conn, c) for c in ids}
    # Anlık bilançoda bugün, geçmiş haftada bilanço tarihi
    salaries = payroll_due(conn, as_of or today)
    closed = load_closures(conn)
    created: list[int] = []
    for company_id in ids:
        previous: list[FinSnapshotLine] = []
        if refresh:
            previous = store.load_snapshot_lines(conn, [current[company_id].id])
        elif copy_previous:
            prev = previous_snapshot(existing, company_id, week_date)
            if prev and prev.id is not None:
                previous = store.load_snapshot_lines(conn, [prev.id])
        # Tahsil edilen / ödenen elle satır kapanıştan sonraki bilançolara taşınmaz
        previous = open_manual(previous, company_id, end, closed)
        ic = intercompany_balances(company_id, ic_txs, fx_table, end, names)
        own = [t for t in txs if t.company_id == company_id]
        balances = (
            {a.id: tax.balance_on(a, own, end) for a in accounts_ if a.company_id == company_id and a.id is not None}
            if past
            else None
        )
        lines = build_week_lines(
            company_id,
            accounts_,
            planned,
            () if refresh else previous,
            week_date,
            ic,
            wallets=tax.wallets_on(wallets, company_id, as_of),
            receivables=receivables_on(receivables, company_id, as_of),
            tax_due=(
                tax_due(
                    tax_settings[company_id], accounts_, wallets, own, fx_table, end, as_of, loan_entries, book,
                )
                if company_id in us
                else []
            ),
            balances=balances,
            loans=loans.open_usd(loan_entries, company_id, fx_table, as_of),
            payroll=salaries.get(company_id, []),
            affiliate=book.open_on(as_of) if company_id == clemta.COMPANY else Decimal("0"),
        )
        if refresh:
            snapshot_id = current[company_id].id
            lines = keep_manual(lines, previous)
            conn.execute("DELETE FROM fin_snapshot_lines WHERE snapshot_id = %s", (snapshot_id,))
            store.set_snapshot_fx(conn, snapshot_id, fx_rates)
        else:
            snapshot_id = store.insert_snapshot(conn, company_id, week_date, fx_rates)
        store.insert_lines(conn, snapshot_id, [line.__dict__ for line in lines])
        created.append(snapshot_id)
    return created


def payroll_due(conn: psycopg.Connection, day: date) -> dict[str, list[tuple[str, Decimal, str]]]:
    """Şirket başına 'day' gün sonundaki maaş ve prim borcu (etiket, tutar, para birimi).

    Prim ay başından o güne kazanılan primdir (satış TL, mentor $, katalog $, Re-Co TL), maaşla aynı şirketten ödenir.
    Satış verisine ulaşılamazsa prim satırı atlanır, maaş satırları kalır."""
    lines = payroll.load_payroll(conn, day)
    out = {c: payroll.accrued_payroll(lines, c, day) for c in {line.company_id for line in lines}}
    if payroll.accrued_share(day) == 0:
        return out
    try:
        from pusula.commission import as_of_moment, load_commission

        reps = load_commission(day, as_of_moment(day), asof=day)["reps"]
    except Exception:  # satış veritabanı / tablo yoksa bilanço yine kurulur
        logger.warning("Birikmiş prim okunamadı", exc_info=True)
        return out
    owner = payroll.prim_companies(lines)
    prim: dict[str, Decimal] = {}
    for rep in reps:
        if rep["prim"] > 0:
            company = owner.get(str(rep["name"]).strip().casefold(), "tr")
            prim[company] = prim.get(company, Decimal("0")) + Decimal(str(rep["prim"]))
    for company, amount in prim.items():
        out.setdefault(company, []).append((payroll.PRIM_LABEL, amount, "TRY"))
    try:
        from pusula import mentor_prim

        mentors = mentor_prim.load_mentor_prim(day, as_of_moment(day), asof=day)["mentors"]
    except Exception:  # ürün verisi yoksa mentor primi atlanır
        logger.warning("Birikmiş mentor primi okunamadı", exc_info=True)
        return out
    # Katalog ve tedarik ($), Re-Co (TL): aynı şekilde kişinin ödendiği şirkete.
    extras = mentor_prim.extra_prims(day, as_of_moment(day), asof=day)
    by_cur: dict[tuple[str, str], Decimal] = {}
    rows = [*((m["name"], m["prim"], "USD", "llc") for m in mentors), *((e["name"], e["prim"], e["currency"], "tr") for e in extras)]
    for name, value, cur, fallback in rows:
        if value:
            key = (owner.get(str(name).strip().casefold(), fallback), cur)
            by_cur[key] = by_cur.get(key, Decimal("0")) + Decimal(str(value))
    for (company, cur), amount in by_cur.items():
        out.setdefault(company, []).append((payroll.PRIM_LABEL, amount, cur))
    return out


def receivables_on(rows: Sequence[FinReceivable], company_id: str, day: date | None) -> list[FinReceivable]:
    """Kaynak başına 'day'e kadarki son değer; day None ise en son."""
    latest: dict[str, FinReceivable] = {}
    for r in rows:
        if r.company_id == company_id and (day is None or r.as_of <= day):
            if r.source not in latest or r.as_of >= latest[r.source].as_of:
                latest[r.source] = r
    return list(latest.values())


def auto_companies(conn: psycopg.Connection) -> list[str]:
    """Otomatik bilanço: aktif hesabı olan şirketler (hesapsız şirkete boş bilanço açılmaz)."""
    active = {a.company_id for a in store.load_accounts(conn) if a.active}
    return [c.id for c in sorted(store.load_companies(conn), key=lambda c: c.sort) if c.id in active]


def keep_manual(lines: Sequence[DraftLine], own: Sequence[FinSnapshotLine]) -> list[DraftLine]:
    """Yeniden kurulan haftada elle girilen / düzeltilen satır aynı bölüm + etiketli otomatik satırın yerine geçer."""
    manual = [line for line in own if line.origin == "manual"]
    taken = {(section_of(line), line.label) for line in manual}
    out = [line for line in lines if (line.section, line.label) not in taken]
    out += [DraftLine(line.side, section_of(line), line.group_name, line.label, line.amount, line.currency, "manual", 0) for line in manual]
    return [replace(line, sort=i) for i, line in enumerate(out)]


def create_closed_week(conn: psycopg.Connection, today: date, week_date: date | None = None) -> dict[str, object]:
    """Biten haftanın bilançosu; o hafta için bilançosu olan şirket atlanır (tekrar çalışınca bir şey yapmaz)."""
    week = week_date or last_closed_week(today)
    have = {s.company_id for s in store.load_snapshots(conn) if s.week_date == week}
    todo = [c for c in auto_companies(conn) if c not in have]
    ids = create_week(conn, week, today, todo) if todo else []
    return {"week_date": week, "created": todo, "ids": ids, "skipped": sorted(have)}


def rebuild_history(conn: psycopg.Connection, today: date, since: date | None = None) -> dict[str, int]:
    """Geçmiş haftalar bugünkü hesapla yeniden: kilitlenmemiş bilançolar yerinde
    kurulur (elle satırlar kalır), aktif hesabı olup o hafta bilançosu olmayan
    şirkete, hareketleri başladıktan sonraki haftalarda bilanço açılır. since
    verilmezse en eski bilançonun haftasından."""
    snaps = store.load_snapshots(conn)
    week = since or min((s.week_date for s in snaps), default=last_closed_week(today))
    week -= timedelta(days=week.weekday())
    starts = history_starts(conn)
    wanted = [c for c in auto_companies(conn) if c in starts]
    report = {"refreshed": 0, "created": 0}
    while week <= last_closed_week(today):
        have = {s.company_id for s in store.load_snapshots(conn) if s.week_date == week}
        report["refreshed"] += len(create_week(conn, week, today, refresh=True)) if have else 0
        todo = [c for c in wanted if c not in have and starts[c] <= week_end(week)]
        report["created"] += len(create_week(conn, week, today, todo)) if todo else 0
        conn.commit()
        week += timedelta(days=7)
    return report


def history_starts(conn: psycopg.Connection) -> dict[str, date]:
    """Şirket başına ilk banka hareketinin tarihi."""
    rows = conn.execute(
        "SELECT a.company_id, MIN(t.booked_at) FROM fin_transactions t"
        " JOIN fin_accounts a ON a.id = t.account_id GROUP BY a.company_id"
    ).fetchall()
    return {company: first for company, first in rows}


# --- dönem sonu bilançosu ------------------------------------------------------------
# Bilanço normalde ay, çeyrek ve yıl sonunda çıkarılır. Dönem sonu bakiyeleri
# hareketlerden geri hesaplanır (haftalık bilançodaki gibi); kaydedilmez.
PERIODS = ("ay", "ceyrek", "yil")
PERIOD_COUNT = {"ay": 24, "ceyrek": 8, "yil": 5}
# Cüzdan bakiyesi bilanço gününden bu kadar eskiyse uyarı (tarama her gün)
WALLET_STALE_DAYS = 1


def period_start(period: str, day: date) -> date:
    if period == "ay":
        return day.replace(day=1)
    if period == "ceyrek":
        return date(day.year, (day.month - 1) // 3 * 3 + 1, 1)
    return date(day.year, 1, 1)


def period_end(period: str, day: date) -> date:
    """'day'i içeren dönemin son günü."""
    start = period_start(period, day)
    months = {"ay": 1, "ceyrek": 3, "yil": 12}[period]
    month = start.month - 1 + months
    return date(start.year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def previous_end(period: str, end: date) -> date:
    return period_start(period, end) - timedelta(days=1)


def period_ends(period: str, today: date, since: date | None) -> list[date]:
    """Seçilebilir dönem sonları, yeniden eskiye; ilki içinde bulunulan dönem.
    since (en eski hareket) öncesine inilmez."""
    out = [period_end(period, today)]
    while len(out) < PERIOD_COUNT[period]:
        prev = previous_end(period, out[-1])
        if since is not None and prev < since:
            break
        out.append(prev)
    return out


def period_sheets(
    conn: psycopg.Connection, company_ids: Sequence[str], ends: Sequence[date], today: date
) -> list[int]:
    """Her tarih için bilanço kurulur (o haftanın kayıtlı bilançosu yerine).
    Çağıran işlemi geri almalı: hiçbir şey kaydedilmez."""
    wanted = set(auto_companies(conn))
    ids: list[int] = []
    for end in ends:
        day = min(end, today)
        week = day - timedelta(days=day.weekday())
        conn.execute("DELETE FROM fin_snapshots WHERE week_date = %s", (week,))
        # Şirketler arası alacak / borç: LLC'nin GmbH ve AŞ'ye gönderdiği para şirket özkaynağını değiştirmesin
        ids += create_week(conn, week, today, [c for c in company_ids if c in wanted], end=day, include_intercompany=True)
    return ids


def history_gaps(conn: psycopg.Connection, company_ids: Sequence[str], day: date) -> list[str]:
    """'day' tarihinde bakiyesi tahmin olan kaynaklar: ekstre / Rexven hesabının
    hareketleri o günden sonra başlıyor, cüzdan bakiyesi o güne yok ya da eski.
    API hesapları açılıştan bu yana çekildiği için listelenmez."""
    gaps = []
    rows = conn.execute(
        """SELECT a.name, MIN(t.booked_at) FROM fin_accounts a
           JOIN fin_transactions t ON t.account_id = a.id
           WHERE a.active AND a.company_id = ANY(%s) AND a.provider IN ('csv', 'manual', 'rexven')
           GROUP BY a.id, a.name HAVING MIN(t.booked_at) > %s ORDER BY a.name""",
        (list(company_ids), day),
    ).fetchall()
    gaps += [f"{name} (hareketler {first:%d.%m.%Y} sonrası)" for name, first in rows]
    first, last, after = conn.execute(
        """SELECT MIN(as_of), MAX(as_of) FILTER (WHERE as_of <= %s), MIN(as_of) FILTER (WHERE as_of > %s)
           FROM fin_wallets WHERE company_id = ANY(%s)""",
        (day, day, list(company_ids)),
    ).fetchone()
    since = order_data_from(conn)
    # En yakın tarama ROLL_MAX_DAYS içindeyse cüzdan o güne taşınır (roll_wallets): uyarı yok
    near = min((abs((d - day).days) for d in (last, after) if d), default=None)
    rolled = since is not None and since <= day and near is not None and near <= ROLL_MAX_DAYS
    if first and first > day:
        gaps.append(f"Rexven cüzdanları ({first:%d.%m.%Y} öncesi yok)")
    elif last and (day - last).days > WALLET_STALE_DAYS and not rolled:
        # Banka bakiyesi o günün, üretici borcu daha eski: aradaki ödemeler kasadan düşmüş, borçtan düşmemiş
        gaps.append(f"Rexven cüzdanları {last:%d.%m.%Y} tarihli (bilanço gününe {(day - last).days} gün eski)")
    return gaps


def refresh_closed_week(conn: psycopg.Connection, today: date) -> list[int]:
    """Biten haftanın kilitlenmemiş bilançolarını geç gelen veriyle yeniden kurar."""
    return create_week(conn, last_closed_week(today), today, refresh=True)


def tax_due(
    settings: FinTaxSettings,
    accounts_: list[FinAccount],
    wallets: list[FinWallet],
    txs: list[FinTransaction],
    fx_table: FxTable,
    end: date,
    as_of: date | None,
    loan_entries: Sequence[loans.LoanEntry] = (),
    affiliate: clemta.Book | None = None,
) -> list[tuple[str, Decimal]]:
    """Vergi satırları (USD): ödenmemiş geçen yıl vergisi + bugünkü yapıyla
    yıl başından bilanço tarihine kârın tahmini vergisi.

    Yıl başı net varlık bilinmiyorsa (girilmemiş, geçmiş eksik) yalnız geçen
    yıl vergisi. FDII payı girilmediyse 0. as_of None: güncel bakiyeler.
    TR ve GmbH ayrı şirketler: onlara giden para LLC'nin gideridir, kâra geri eklenmez.
    """
    company_id = settings.company_id
    assets = tax.net_assets(company_id, accounts_, wallets, fx_table, txs=txs, day=as_of, loans=loan_entries, affiliate=affiliate)
    out = []
    unpaid = tax.prior_tax_unpaid(txs, company_id, fx_table, end)
    if unpaid > 0:
        out.append((f"{end.year - 1} ABD vergisi (ödenecek)", unpaid))
    begin = tax.year_start(company_id, end.year, settings, accounts_, wallets, txs, fx_table, loan_entries, affiliate)
    prof = tax.profit(assets.net, begin.net if begin else None, settings, end)
    if prof is not None:
        due = tax.structure_tax(prof.ytd, settings, settings.fdii_share or Decimal("0"))
        out.append((f"Tahmini {end.year} ABD vergisi ({tax.STRUCTURE_LABEL[settings.structure]})", due))
    return out
