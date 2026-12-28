"""Otomatik haftalık bilanço: hangi hafta, hangi şirket, tekrar çalışınca ne olur (DB yok)."""

from datetime import date

import pytest

from decimal import Decimal

from pusula.db.models import FinAccount, FinCompany, FinSnapshot, FinSnapshotLine
from pusula.finance import weekly
from pusula.finance.snapshot import DraftLine


@pytest.mark.parametrize(
    ("today", "week"),
    [
        (date(2026, 11, 9), date(2026, 11, 2)),  # pazartesi: dün biten hafta
        (date(2026, 11, 4), date(2026, 10, 26)),  # çarşamba: son biten hafta
        (date(2026, 11, 8), date(2026, 10, 26)),  # pazar: bugün biten hafta henüz kapanmadı
    ],
)
def test_last_closed_week(today, week) -> None:
    assert weekly.last_closed_week(today) == week


@pytest.fixture
def fake(monkeypatch):
    companies = [
        FinCompany(id="llc", name="Rexven LLC", country="US", base_currency="USD", sort=1),
        FinCompany(id="gmbh", name="Rexven GmbH", country="DE", base_currency="EUR", sort=2),
        FinCompany(id="tr", name="Rexven TR", country="TR", base_currency="TRY", sort=3),
    ]
    accounts = [
        FinAccount(id=1, company_id="llc", name="Mercury", institution="Mercury", currency="USD"),
        FinAccount(id=2, company_id="tr", name="Kuveyt", institution="Kuveyt", currency="TRY"),
        FinAccount(id=3, company_id="gmbh", name="Kapalı", institution="X", currency="EUR", active=False),
    ]
    state = {"snapshots": [FinSnapshot(id=7, company_id="llc", week_date=date(2026, 10, 26))], "calls": []}
    monkeypatch.setattr(weekly.store, "load_companies", lambda conn: companies)
    monkeypatch.setattr(weekly.store, "load_accounts", lambda conn: accounts)
    monkeypatch.setattr(weekly.store, "load_snapshots", lambda conn: state["snapshots"])

    def create_week(conn, week, today, ids):
        state["calls"].append((week, today, list(ids)))
        return [100 + i for i, _ in enumerate(ids)]

    monkeypatch.setattr(weekly, "create_week", create_week)
    return state


def test_closed_week_skips_existing_and_accountless(fake) -> None:
    report = weekly.create_closed_week(object(), date(2026, 11, 4))
    # LLC'nin bu haftası var; GmbH'nin aktif hesabı yok
    assert fake["calls"] == [(date(2026, 10, 26), date(2026, 11, 4), ["tr"])]
    assert report == {"week_date": date(2026, 10, 26), "created": ["tr"], "ids": [100], "skipped": ["llc"]}


def test_closed_week_is_noop_when_all_done(fake) -> None:
    fake["snapshots"].append(FinSnapshot(id=8, company_id="tr", week_date=date(2026, 10, 26)))
    report = weekly.create_closed_week(object(), date(2026, 11, 5))
    assert fake["calls"] == [] and report["created"] == []


def test_explicit_week(fake) -> None:
    weekly.create_closed_week(object(), date(2026, 11, 4), date(2026, 11, 2))
    assert fake["calls"][0][0] == date(2026, 11, 2) and fake["calls"][0][2] == ["llc", "tr"]


def test_us_tax_only_on_us_company(monkeypatch) -> None:
    """ABD vergisi satırı yalnız LLC bilançosuna; AŞ'ye girmez."""
    companies = [
        FinCompany(id="llc", name="Rexven LLC", country="US", base_currency="USD", sort=1),
        FinCompany(id="tr", name="Rexven TR", country="TR", base_currency="TRY", sort=3),
    ]
    seen = {}

    class Fx:
        def latest_rates(self, day=None):
            return {}

    for name, value in {
        "load_companies": lambda conn: companies,
        "load_snapshots": lambda conn: [],
        "load_accounts": lambda conn: [],
        "load_planned": lambda conn: [],
        "load_transactions": lambda conn, start=None, end=None: [],
        "load_daily_totals": lambda conn, start: [],
        "load_wallets": lambda conn: [],
        "load_receivables": lambda conn: [],
        "load_tax_settings": lambda conn, c: None,
        "insert_snapshot": lambda conn, c, week, fx: {"llc": 1, "tr": 2}[c],
        "insert_lines": lambda conn, sid, lines: None,
    }.items():
        monkeypatch.setattr(weekly.store, name, value)
    monkeypatch.setattr(weekly, "load_fx", lambda conn, since=None: Fx())
    monkeypatch.setattr(weekly, "intercompany_balances", lambda *a: [])
    monkeypatch.setattr(weekly.loans, "load_entries", lambda conn: [])
    monkeypatch.setattr(weekly.clemta, "load_book", lambda conn: weekly.clemta.Book())
    monkeypatch.setattr(weekly, "tax_due", lambda *a: [("ABD vergisi", 1)])
    monkeypatch.setattr(weekly, "payroll_due", lambda conn, day: {})
    monkeypatch.setattr(weekly, "load_closures", lambda conn: {})
    monkeypatch.setattr(
        weekly, "build_week_lines", lambda company_id, *a, tax_due, **k: seen.setdefault(company_id, list(tax_due)) and []
    )
    assert weekly.create_week(object(), date(2026, 10, 26), date(2026, 11, 4)) == [1, 2]
    assert seen == {"llc": [("ABD vergisi", 1)], "tr": []}


def test_receivables_on_latest_per_source() -> None:
    from decimal import Decimal

    from pusula.db.models import FinReceivable

    rows = [
        FinReceivable(company_id="tr", source="lidio", as_of=date(2026, 11, 1), amount=Decimal("100")),
        FinReceivable(company_id="tr", source="lidio", as_of=date(2026, 11, 4), amount=Decimal("200")),
        FinReceivable(company_id="tr", source="iyzico", as_of=date(2026, 10, 30), amount=Decimal("50")),
        FinReceivable(company_id="llc", source="lidio", as_of=date(2026, 11, 1), amount=Decimal("9")),
    ]
    got = {r.source: r.amount for r in weekly.receivables_on(rows, "tr", date(2026, 11, 1))}
    assert got == {"lidio": Decimal("100"), "iyzico": Decimal("50")}
    assert {r.amount for r in weekly.receivables_on(rows, "tr", None)} == {Decimal("200"), Decimal("50")}


def test_refresh_keeps_manual_lines_over_auto() -> None:
    auto = [
        DraftLine("asset", "current_assets", "Diğer alacaklar", "Girişimci alacakları · 9 kişi", Decimal("34279"), "USD", "loan", 0),
        DraftLine("asset", "current_assets", "Hazır değerler", "Mercury", Decimal("100"), "USD", "account", 1),
    ]
    own = [
        FinSnapshotLine(id=1, snapshot_id=9, side="asset", section="current_assets", group_name="Hazır değerler", label="Mercury",
                        amount=Decimal("90"), currency="USD", origin="manual", sort=0),
        FinSnapshotLine(id=2, snapshot_id=9, side="asset", section="current_assets", group_name="Diğer alacaklar", label="Girişimci alacakları · 8 kişi",
                        amount=Decimal("24279"), currency="USD", origin="loan", sort=1),
    ]
    out = weekly.keep_manual(auto, own)
    assert [(l.label, l.amount, l.origin, l.sort) for l in out] == [
        ("Girişimci alacakları · 9 kişi", Decimal("34279"), "loan", 0),
        ("Mercury", Decimal("90"), "manual", 1),
    ]


def test_payroll_due_adds_month_to_date_prim_to_paying_company(monkeypatch) -> None:
    """Prim kişinin maaşının ödendiği şirkete; ay sonunda (maaş günü) prim borcu yok."""
    from decimal import Decimal

    from pusula import commission
    from pusula.finance.payroll import PRIM_LABEL, FinPayroll

    lines = [
        FinPayroll(person="Ayşe Kaya", company_id="tr", kind="bordro", currency="TRY", amount=Decimal("28075.50")),
        FinPayroll(person="Ayşe Kaya", company_id="llc", kind="sozlesme", currency="TRY", amount=Decimal("48000")),
    ]
    monkeypatch.setattr(weekly.payroll, "load_payroll", lambda conn, on=None: lines)
    reps = [{"name": "Ayşe Kaya", "prim": 1500.0}, {"name": "Yeni Kişi", "prim": 0.0}]
    monkeypatch.setattr(commission, "load_commission", lambda month, now, asof=None: {"reps": reps})
    out = weekly.payroll_due(object(), date(2026, 12, 15))
    assert (PRIM_LABEL, Decimal("1500.0"), "TRY") in out["llc"]
    assert all(label != PRIM_LABEL for label, _, _ in out["tr"])
    month_end = weekly.payroll_due(object(), date(2026, 12, 31))
    assert all(label != PRIM_LABEL for rows in month_end.values() for label, _, _ in rows)


def test_payroll_due_adds_mentor_prim_in_usd(monkeypatch) -> None:
    from decimal import Decimal

    from pusula import commission, mentor_prim
    from pusula.finance.payroll import PRIM_LABEL, FinPayroll

    lines = [FinPayroll(person="Can Ak", company_id="llc", kind="sozlesme", currency="TRY", amount=Decimal("100000"))]
    monkeypatch.setattr(weekly.payroll, "load_payroll", lambda conn, on=None: lines)
    monkeypatch.setattr(commission, "load_commission", lambda month, now, asof=None: {"reps": []})
    seen = {}

    def fake(month, now, asof=None):
        seen["asof"] = asof
        return {"mentors": [{"name": "Can Ak", "prim": 150.0}, {"name": "Sıfır", "prim": 0.0}]}

    monkeypatch.setattr(mentor_prim, "load_mentor_prim", fake)
    extras = [{"name": "Can Ak", "prim": 50.0, "currency": "USD"}, {"name": "Kimse", "prim": 2000.0, "currency": "TRY"}]
    monkeypatch.setattr(mentor_prim, "extra_prims", lambda month, now, asof=None: extras)
    out = weekly.payroll_due(object(), date(2027, 1, 15))
    # Mentor ve katalog primi aynı kişinin şirketinde $; listede olmayan Re-Co primi AŞ'de TL.
    assert (PRIM_LABEL, Decimal("200.0"), "USD") in out["llc"]
    assert (PRIM_LABEL, Decimal("2000.0"), "TRY") in out["tr"]
    assert seen["asof"] == date(2027, 1, 15)


@pytest.mark.parametrize(
    ("period", "day", "end", "previous"),
    [
        ("ay", date(2026, 12, 12), date(2026, 12, 31), date(2026, 11, 30)),
        ("ay", date(2026, 2, 3), date(2026, 2, 28), date(2026, 1, 31)),
        ("ceyrek", date(2026, 11, 30), date(2026, 12, 31), date(2026, 9, 30)),
        ("ceyrek", date(2026, 1, 1), date(2026, 3, 31), date(2025, 12, 31)),
        ("yil", date(2026, 6, 15), date(2026, 12, 31), date(2025, 12, 31)),
    ],
)
def test_period_end_and_previous(period, day, end, previous) -> None:
    assert weekly.period_end(period, day) == end
    assert weekly.previous_end(period, end) == previous


def test_period_ends_newest_first_and_stop_at_history() -> None:
    today = date(2026, 12, 12)
    assert weekly.period_ends("yil", today, date(2024, 12, 31)) == [date(2026, 12, 31), date(2025, 12, 31), date(2024, 12, 31)]
    assert weekly.period_ends("ceyrek", today, date(2026, 5, 1)) == [date(2026, 12, 31), date(2026, 9, 30), date(2026, 6, 30)]
    assert len(weekly.period_ends("ay", today, None)) == weekly.PERIOD_COUNT["ay"]


def test_create_week_end_must_be_in_week() -> None:
    with pytest.raises(ValueError):
        weekly.create_week(object(), date(2026, 11, 23), date(2026, 12, 12), end=date(2026, 11, 30))
