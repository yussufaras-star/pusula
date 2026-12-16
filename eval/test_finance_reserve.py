"""Fazla nakit: sabit gider ortalaması ve yedek hesabı."""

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


def who(t, name):
    return t.model_copy(update={"counterparty": name})


ON = date(2026, 12, 12)
PAY = reserve.Payroll(now=D("10000"), planned=D("12000"), plan_from=date(2027, 1, 1), approved=False)


def test_windows_and_next_months():
    assert reserve.window(ON) == (date(2026, 11, 1), date(2026, 11, 30))
    assert reserve.window(ON, 3) == (date(2026, 9, 1), date(2026, 11, 30))
    assert reserve.load_start(ON) == date(2025, 11, 1)
    assert reserve.next_months(ON) == [date(2027, m, 1) for m in range(1, 7)]
    assert reserve.next_months(date(2026, 8, 31))[0] == date(2026, 9, 1)


def test_other_costs_last_month_annual_spread_cancelled_and_new():
    rows = [
        # aylık abonelik: biten ayın tutarı (zamlı)
        who(tx(1, "-100", "yazilim", date(2026, 9, 3)), "Slack"),
        who(tx(2, "-100", "yazilim", date(2026, 10, 3)), "Slack"),
        who(tx(3, "-150", "yazilim", date(2026, 11, 3)), "Slack"),
        # yıllık: geçen yıl ve bu yıl Kasım'da ödenmiş → 12'ye yayılır
        who(tx(4, "-1200", "yazilim", date(2025, 11, 20)), "Domain"),
        who(tx(5, "-2400", "yazilim", date(2026, 11, 20)), "Domain"),
        # iptal: Haziran–Ağustos düzenli, son 3 ayda yok
        *(who(tx(10 + m, "-500", "yazilim", date(2026, m, 5)), "Eski") for m in (6, 7, 8)),
        # yeni: yalnız biten ayda → aylık sayılır
        who(tx(20, "-80", "telekom", date(2026, 11, 9)), "Yeni hat"),
        # üç aylık: son 12 ayın toplamı / 12
        *(who(tx(30 + m, "-300", "kira", date(2026, m, 1)), "Depo kirası") for m in (1, 4, 7, 10)),
        # danışmanlık: düzenli girer, tek seferlik ve gelire bağlı girmez
        *(who(tx(40 + m, "-600", "danismanlik", date(2026, m, 15)), "Mali müşavir") for m in (9, 10, 11)),
        who(tx(50, "-4400", "danismanlik", date(2026, 11, 14)), "NextStep"),
        who(tx(51, "-30000", "danismanlik", date(2026, 11, 27)), "Startup Law Consultancy, Inc"),
        # personel kategorileri bankadan alınmaz
        tx(60, "-9000", "maas", date(2026, 11, 30)),
        # reklam: yılın tam ayları ortalaması
        tx(70, "-1100", "reklam", date(2026, 1, 10)),
        tx(71, "-100", "reklam", date(2026, 11, 10)),
    ]
    got = {k: (v, note) for k, v, note in reserve.other_costs(rows, FX, ["llc"], ON)}
    assert got["yazilim"][0] == D("150") + D("2400") / 12
    assert got["telekom"][0] == D("80")
    assert got["kira"][0] == D("1200") / 12
    assert got["danismanlik"] == (D("600"), "yalnız düzenli ödenenler")
    assert got["reklam"] == (D("1200") / 11, "2026 aylık ortalaması")
    assert "maas" not in got


def test_forward_costs_applies_approved_plan_only_to_future_plan_year():
    rows = [who(tx(1, "-500", "kira", date(2026, m, 1)), "Ofis") for m in (9, 10, 11)]
    # personel: bankadan maaş + SGK + stopaj, yılın tam aylarının ortalaması (Oca–Kas, ayda 10.000)
    for m in range(1, 12):
        rows += [tx(100 + m, "-8000", "maas", date(2026, m, 28)), tx(200 + m, "-1500", "sgk", date(2026, m, 20)), tx(300 + m, "-500", "stopaj", date(2026, m, 20))]
    pending = reserve.forward_costs(rows, FX, ["llc"], ON, PAY)
    assert pending.monthly == D("10500") and pending.total == D("63000")
    assert not pending.plan_applied and pending.payroll_bank == D("10000") and pending.payroll_months == 11
    assert pending.rows[0][2].startswith("bankadan ödenen, 2026 aylık ortalaması (11 ay)")
    assert reserve.payroll_gap(pending) is None  # listeyle aynı

    approved = reserve.forward_costs(rows, FX, ["llc"], ON, PAY.__class__(**{**PAY.__dict__, "approved": True}))
    assert approved.plan_applied and approved.monthly == D("12500")
    assert approved.rows[0][0] == "personel" and approved.rows[0][2].endswith("onaylı zamlarla")

    # Eylül'de: Ekim–Aralık bugünkü maaşla, Ocak–Mart onaylı planla (kira henüz ödenmemiş: biten ay Ağustos)
    sept = reserve.forward_costs(rows, FX, ["llc"], date(2026, 9, 10), PAY.__class__(**{**PAY.__dict__, "approved": True}))
    assert [v for _, v in sept.months] == [D("10000")] * 3 + [D("12000")] * 3

    # Plan yılı başladıysa plan uygulanmaz; yılın bankada personel kaydı yoksa liste
    started = reserve.forward_costs(rows, FX, ["llc"], date(2027, 2, 3), PAY.__class__(**{**PAY.__dict__, "approved": True}))
    # kira Kasım'dan beri ödenmedi ama iptal eşiğine (3 ay) gelmedi: son 12 ay yayılır
    assert not started.plan_applied and started.monthly == D("10000") + D("1500") / 12


def test_payroll_gap_flags_stale_list():
    rows = [tx(m, "-13000", "maas", date(2026, m, 28)) for m in range(1, 12)]
    fixed = reserve.forward_costs(rows, FX, ["llc"], ON, PAY)
    assert reserve.payroll_gap(fixed) == D("0.3")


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
