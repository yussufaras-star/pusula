"""Clemta affiliate komisyonu: ödemelerden şirket başı oran, açılış ayına tahakkuk, açık alacak,
bilanço satırı, net varlık ve gelir tablosu kırılımı."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from pusula.finance import clemta, monthly, tax
from pusula.finance.fx import FxTable
from pusula.finance.snapshot import TRADE_RECEIVABLE, build_week_lines

D = Decimal


def book() -> clemta.Book:
    # Ağu 2 + Eyl 2 şirket → 2 Eki'de 2.400; Eki 1 şirket → 17 Kas'ta 1.200; Kas 2 şirket henüz ödenmedi
    referrals = [date(2026, 8, 5), date(2026, 8, 20), date(2026, 9, 3), date(2026, 9, 30), date(2026, 10, 10), date(2026, 11, 2), date(2026, 11, 28)]
    return clemta.Book(referrals, [(date(2026, 10, 2), D("2400")), (date(2026, 11, 17), D("1200"))])


def test_rate_from_payouts_over_companies_before_last_payout_month() -> None:
    assert book().rate == D("720")  # 3.600 ÷ (Ağu–Eki 5 şirket)
    assert clemta.Book([date(2026, 8, 5)], []).rate is None
    assert not clemta.Book([date(2026, 8, 5)], []).active


def test_earned_by_referral_month_and_open_receivable() -> None:
    b = book()
    assert b.earned(date(2026, 11, 1), date(2026, 11, 30)) == (2, D("1440"))
    assert b.open_on(date(2026, 9, 30)) == D("2880")  # 4 × 720, ödeme yok
    assert b.open_on(date(2026, 10, 31)) == D("1200")  # 5 × 720 − 2.400
    assert b.open_on() == D("1440")  # 7 × 720 − 3.600
    assert b.open_on(date(2026, 7, 31)) == 0


def test_payout_recognized_by_payer_on_llc_only() -> None:
    assert clemta.is_payout("llc", "Startup Law Consultancy, Inc.", None)
    assert not clemta.is_payout("llc", "Cash bonus for Clemta deal.", "Mercury")
    assert not clemta.is_payout("tr", "Startup Law Consultancy, Inc.", None)


def test_balance_sheet_trade_receivable_line() -> None:
    lines = build_week_lines("llc", [], [], affiliate=D("1440"))
    [line] = lines
    assert (line.section, line.group_name, line.amount, line.currency, line.origin) == ("current_assets", TRADE_RECEIVABLE, D("1440"), "USD", "receivable")
    assert build_week_lines("llc", [], []) == []


def test_net_assets_include_open_commission_for_llc() -> None:
    fx = FxTable([])
    assert tax.net_assets("llc", [], [], fx, day=date(2026, 11, 30), affiliate=book()).affiliate_usd == D("1440")
    assert tax.net_assets("tr", [], [], fx, day=date(2026, 11, 30), affiliate=book()).affiliate_usd == 0


def test_statement_splits_affiliate_into_clemta_accrual_and_bank() -> None:
    p: dict = defaultdict(lambda: defaultdict(D))
    p["clemta"]["llc"] = D("1440")
    p["affiliate_banka"]["llc"] = D("150")
    p["affiliate"]["llc"] = D("1590")
    lines = monthly.statement(p, ["llc"], [], {}, [], {"clemta": "2 şirket × $720", "vergi": ""})
    rows = {line["ad"]: line for line in lines}
    assert rows["Affiliate gelirleri"]["toplam"] == 1590
    assert rows["Clemta komisyonu (tahakkuk)"]["not"] == "2 şirket × $720"
    assert rows["Diğer affiliate"]["git"] == "akis:affiliate:in"
