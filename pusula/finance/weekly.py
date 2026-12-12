"""Haftalık bilanço oluşturma: paneldeki "Yeni hafta" ve otomatik haftalık iş.

Otomatik iş (scripts/weekly_balance.py, her sabah gun-saati) biten haftanın
bilançosunu yoksa açar: hafta pazartesi başlar, bilanço tarihi pazardır.
Bilanço tarihi geçmişte kaldığı için bakiyeler o pazarın sonuna geri
hesaplanır, cüzdanlar o güne kadarki son bakiye, kurlar o günün kurudur.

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
from pusula.finance import loans, payroll, store, tax
from pusula.finance.fx import FxTable, load_fx
from pusula.finance.snapshot import DraftLine, build_week_lines, intercompany_balances, previous_snapshot, section_of, week_end

logger = logging.getLogger(__name__)


class WeekExists(Exception):
    def __init__(self, company_ids: Sequence[str]) -> None:
        self.company_ids = list(company_ids)
        super().__init__(f"Bu hafta zaten var: {', '.join(company_ids)}")


def last_closed_week(today: date) -> date:
    """Pazarı bugünden önce biten son haftanın pazartesisi."""
    sunday = today - timedelta(days=today.isoweekday())
    return sunday - timedelta(days=6)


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
    receivables = store.load_receivables(conn)
    loan_entries = loans.load_entries(conn)
    tax_settings = {c: store.load_tax_settings(conn, c) for c in ids}
    # Anlık bilançoda bugün, geçmiş haftada bilanço tarihi
    salaries = payroll_due(conn, as_of or today)
    created: list[int] = []
    for company_id in ids:
        previous: list[FinSnapshotLine] = []
        if refresh:
            previous = store.load_snapshot_lines(conn, [current[company_id].id])
        elif copy_previous:
            prev = previous_snapshot(existing, company_id, week_date)
            if prev and prev.id is not None:
                previous = store.load_snapshot_lines(conn, [prev.id])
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
                tax_due(tax_settings[company_id], accounts_, wallets, own, fx_table, end, as_of, loan_entries)
                if company_id in us
                else []
            ),
            balances=balances,
            loans=loans.open_usd(loan_entries, company_id, fx_table, as_of),
            payroll=salaries.get(company_id, []),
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

    Prim ay başından o güne kazanılan primdir (TL), maaşla aynı şirketten ödenir.
    Satış verisine ulaşılamazsa prim satırı atlanır, maaş satırları kalır."""
    lines = payroll.load_payroll(conn)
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
        ids += create_week(conn, week, today, [c for c in company_ids if c in wanted], end=day)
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
    first, last = conn.execute(
        "SELECT MIN(as_of), MAX(as_of) FILTER (WHERE as_of <= %s) FROM fin_wallets WHERE company_id = ANY(%s)",
        (day, list(company_ids)),
    ).fetchone()
    if first and first > day:
        gaps.append(f"Rexven cüzdanları ({first:%d.%m.%Y} öncesi yok)")
    elif last and (day - last).days > WALLET_STALE_DAYS:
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
) -> list[tuple[str, Decimal]]:
    """Vergi satırları (USD): ödenmemiş geçen yıl vergisi + bugünkü yapıyla
    yıl başından bilanço tarihine kârın tahmini vergisi.

    Yıl başı net varlık bilinmiyorsa (girilmemiş, geçmiş eksik) yalnız geçen
    yıl vergisi. FDII payı girilmediyse 0. as_of None: güncel bakiyeler.
    """
    company_id = settings.company_id
    assets = tax.net_assets(company_id, accounts_, wallets, fx_table, txs=txs, day=as_of, loans=loan_entries)
    out = []
    unpaid = tax.prior_tax_unpaid(txs, company_id, fx_table, end)
    if unpaid > 0:
        out.append((f"{end.year - 1} ABD vergisi (ödenecek)", unpaid))
    begin = tax.year_start(company_id, end.year, settings, accounts_, wallets, txs, fx_table, loan_entries)
    prof = tax.profit(assets.net, begin.net if begin else None, settings, end)
    if prof is not None:
        due = tax.structure_tax(prof.ytd, settings, settings.fdii_share or Decimal("0"))
        out.append((f"Tahmini {end.year} ABD vergisi ({tax.STRUCTURE_LABEL[settings.structure]})", due))
    return out
