"""Dağıtılabilir nakit: sabit gider ortalaması ve yedek hesabı."""

from datetime import date
from decimal import Decimal as D

from pusula.db.models import FinTransaction
from pusula.finance import reserve
from pusula.finance.fx import FxTable
from pusula.finance.snapshot import DraftLine, snapshot_sheet

FX = FxTable([])


def tx(id_, amount, category, day, company="llc", cp_company=None):
    return FinTransaction(
        id=id_, account_id=1, company_id=company, booked_at=day, amount=D(amount), currency="USD",
        description="", category_id=category, counterparty_company_id=cp_company, external_id=str(id_), source="api",
    )


def line(section, group, amount):
    side = "asset" if section.endswith("assets") else "liability"
    return DraftLine(side, section, group, group, D(amount), "USD", "manual", 0)


def test_every_out_category_is_classified():
    """Yeni çıkış kategorisi sabit mi değişken mi seçilmeden eklenemez."""
    import re
    from pathlib import Path

    schema = (Path(__file__).parents[1] / "pusula" / "db" / "schema.sql").read_text(encoding="utf-8")
    out = set(re.findall(r"\(\s*'([a-z_]+)',\s*'[^']*',\s*'out'", schema))
    classified = set(reserve.FIXED_CATEGORIES) | set(reserve.VARIABLE_CATEGORIES)
    assert out, "şemada çıkış kategorisi bulunamadı"
    assert out - classified == set()
    assert not set(reserve.FIXED_CATEGORIES) & set(reserve.VARIABLE_CATEGORIES)


def test_window_three_full_months_before():
    assert reserve.window(date(2026, 12, 12)) == (date(2026, 9, 1), date(2026, 11, 30))
    assert reserve.window(date(2026, 1, 5)) == (date(2025, 10, 1), date(2025, 12, 31))


def test_fixed_costs_average_only_fixed_categories():
    rows = [
        tx(1, "-3000", "maas", date(2026, 9, 5)),
        tx(2, "-3000", "maas", date(2026, 10, 5)),
        tx(3, "-3000", "maas", date(2026, 11, 5)),
        tx(4, "-900", "ortak", date(2026, 11, 1)),
        tx(5, "300", "ortak", date(2026, 11, 2)),  # iade netleşir
        tx(6, "-50000", "kargo", date(2026, 10, 1)),  # değişken, sayılmaz
        tx(7, "-9000", "vergi", date(2026, 10, 1)),  # bilançoda borç, sayılmaz
        tx(8, "-1000", "maas", date(2026, 12, 1)),  # pencere dışı
        tx(9, "-6000", "maas", date(2026, 10, 1), company="gmbh"),  # kapsam dışı
        tx(10, "-6000", "kira", date(2026, 10, 1), cp_company="tr"),  # şirketler arası
    ]
    fixed = reserve.fixed_costs(rows, FX, ["llc"], date(2026, 12, 12))
    assert {k: v for k, v, _ in fixed.rows} == {"maas": D("3000"), "ortak": D("200")}
    assert fixed.monthly == D("3200")
    assert fixed.rows[0][0] == "maas"


def test_prudent_picks_higher_window_and_scales_recurring_rule():
    rows = [
        # Maaş Haziran–Ağustos yüksek, sonra düştü: 6 aylık ortalama yüksek kalır
        *(tx(i, "-9000", "maas", date(2026, m, 5)) for i, m in enumerate((6, 7, 8), start=1)),
        *(tx(i, "-3000", "maas", date(2026, m, 5)) for i, m in enumerate((9, 10, 11), start=10)),
        # 6 ayın 3'ünde ödenen danışman: 3 aylık pencerede 2/3 düzenli, 6 aylıkta 3/6 değil
        tx(20, "-600", "danismanlik", date(2026, 7, 3)),
        tx(21, "-600", "danismanlik", date(2026, 9, 3)),
        tx(22, "-600", "danismanlik", date(2026, 11, 3)),
        tx(23, "-30000", "danismanlik", date(2026, 6, 3)),
        tx(24, "-30000", "danismanlik", date(2026, 7, 3)),
        tx(25, "-30000", "danismanlik", date(2026, 8, 3)),
        tx(26, "-30000", "danismanlik", date(2026, 11, 3)),
    ]
    for i, who in ((6, "Danışman"), (7, "Danışman"), (8, "Danışman")):
        rows[i] = rows[i].model_copy(update={"counterparty": who})
    for i in (9, 10, 11, 12):
        rows[i] = rows[i].model_copy(update={"counterparty": "Startup Law Consultancy, Inc"})
    on = date(2026, 12, 12)
    assert reserve.load_start(on) == date(2026, 1, 1)
    three = reserve.fixed_costs(rows, FX, ["llc"], on, 3)
    six = reserve.fixed_costs(rows, FX, ["llc"], on, 6)
    assert {k: v for k, v, _ in three.rows} == {"maas": D("3000"), "danismanlik": D("400")}
    assert {k: v for k, v, _ in six.rows} == {"maas": D("6000")}  # Startup Law hiç girmez
    prudent = reserve.prudent_fixed_costs(rows, FX, ["llc"], on)
    assert prudent.months == 6 and prudent.monthly == D("6000") and prudent.start == date(2026, 6, 1)


def test_ads_use_year_average_and_consulting_only_recurring():
    rows = [
        tx(1, "-1100", "reklam", date(2026, 1, 10)),  # yıl ortalamasına girer
        tx(2, "-0", "reklam", date(2026, 6, 10)),
        tx(3, "-100", "reklam", date(2026, 11, 10)),
        tx(4, "-500", "reklam", date(2025, 12, 10)),  # geçen yıl
        tx(5, "-600", "danismanlik", date(2026, 9, 3)),
        tx(6, "-600", "danismanlik", date(2026, 11, 3)),
        tx(7, "-45000", "danismanlik", date(2026, 11, 20)),  # tek seferlik
        tx(8, "-926", "danismanlik", date(2026, 9, 8)),  # gelire bağlı
        tx(9, "-926", "danismanlik", date(2026, 11, 3)),
    ]
    rows[4] = rows[4].model_copy(update={"counterparty": "Muhasebeci"})
    rows[5] = rows[5].model_copy(update={"counterparty": "MUHASEBECI "})
    rows[6] = rows[6].model_copy(update={"counterparty": "Law Firm"})
    rows[7] = rows[7].model_copy(update={"counterparty": "SKY ACCOUNTING AND CONSULTING LLC"})
    rows[8] = rows[8].model_copy(update={"counterparty": "SKY ACCOUNTING AND CONSULTING LLC"})
    assert reserve.load_start(date(2026, 12, 12)) == date(2026, 1, 1)
    fixed = reserve.fixed_costs(rows, FX, ["llc"], date(2026, 12, 12))
    got = {k: (v, note) for k, v, note in fixed.rows}
    assert got["reklam"] == (D("1200") / 11, "2026 aylık ortalaması")
    assert got["danismanlik"] == (D("400"), "yalnız düzenli ödenenler")


def test_reserve_distributable_and_coverage():
    sheet = snapshot_sheet(
        [
            line("current_assets", "Hazır değerler", "1000000"),
            line("current_assets", "Ticari alacaklar", "50000"),  # nakit değil
            line("current_liabilities", "Alınan avanslar", "300000"),
            line("current_liabilities", "Ödenecek vergi, SGK ve maaş", "100000"),
        ],
        {},
    )
    r = reserve.reserve(sheet, D("100000"))
    assert r.free == D("600000")
    assert r.reserve == D("600000")
    assert r.distributable == 0
    assert r.months_covered == 6

    short = reserve.reserve(sheet, D("150000"))
    assert short.distributable == D("-300000")
    assert short.months_covered == 4

    assert reserve.reserve(sheet, D("0")).months_covered is None

    b = reserve.buckets(short)
    assert (b.operating, b.reserve_held, b.reserve_gap, b.invest, b.risk) == (D("400000"), D("600000"), D("300000"), 0, 0)


def test_buckets_split_surplus_and_add_up_to_net_cash():
    sheet = snapshot_sheet(
        [
            line("current_assets", "Hazır değerler", "1000000"),
            line("current_liabilities", "Mali borçlar", "50000"),  # kart borcu
            line("current_liabilities", "Alınan avanslar", "150000"),
        ],
        {},
    )
    r = reserve.reserve(sheet, D("50000"), account_debt=D("50000"))
    b = reserve.buckets(r)
    assert r.distributable == D("500000")
    assert (b.operating, b.reserve_held, b.reserve_gap) == (D("150000"), D("300000"), 0)
    assert b.risk == D("500000") * reserve.RISK_SHARE and b.invest + b.risk == D("500000")
    assert b.operating + b.reserve_held + b.invest + b.risk == r.cash - r.account_debt


def test_reserve_view_reconciles_with_overview_cash():
    """Kartın 'net nakit' ara toplamı Genel'deki toplam nakitle (eksi bakiyeler düşülmüş) aynıdır."""
    from pusula.db.models import FinAccount, FinSnapshot, FinSnapshotLine
    from pusula.finance import analytics, views
    from pusula.finance.snapshot import build_week_lines

    accounts = [
        FinAccount(id=1, company_id="llc", name="Mercury", institution="M", type="bank", currency="USD",
                   provider="manual", current_balance=D("1000")),
        FinAccount(id=2, company_id="llc", name="Kart", institution="M", type="card", currency="USD",
                   provider="manual", current_balance=D("-150")),
    ]
    week = date(2026, 12, 7)
    snap = FinSnapshot(id=1, company_id="llc", week_date=week, fx={})
    lines = [
        FinSnapshotLine(snapshot_id=1, side=x.side, section=x.section, group_name=x.group_name, label=x.label,
                        amount=x.amount, currency=x.currency, origin=x.origin, sort=x.sort)
        for x in build_week_lines("llc", accounts, [], week=week)
    ]
    fixed = reserve.FixedCosts(date(2026, 9, 1), date(2026, 11, 30), (), D("0"))
    out = views.reserve_view([snap], lines, ["llc"], week, fixed, {})
    assert out["cash_usd"] == 1000 and out["account_debt_usd"] == 150
    assert out["net_cash_usd"] == float(analytics.cash_usd(accounts, FX)) == 850
    assert out["other_debt_usd"] == 0 and out["free_usd"] == 850
