"""2027 KPI primi: satışta 2026 prim kontrolü ve kademe önerisi, mentor KPI'ları."""

from datetime import date
from decimal import Decimal

from pusula.finance import kpi
from pusula.finance.kpi import PROPOSED_TIERS, kpi_view, sales_audit, tier_rate
from pusula.finance.payroll import FinPayroll

MAR, APR = date(2026, 3, 1), date(2026, 4, 1)


def test_proposed_tiers() -> None:
    assert [tier_rate(PROPOSED_TIERS, n) for n in (0, 7, 8, 14, 15, 19, 20, 40)] == [1.5, 1.5, 2.5, 2.5, 3.5, 3.5, 4.5, 4.5]


def test_sales_audit_rule_paid_and_proposal() -> None:
    sales = [
        {"person": "A", "month": MAR, "counted": 10, "ciro": 400000.0},
        {"person": "A", "month": APR, "counted": 20, "ciro": 800000.0},
        {"person": "B", "month": MAR, "counted": 5, "ciro": 200000.0},
    ]
    out = sales_audit(sales, {("A", MAR): 10500.0, ("B", MAR): 5000.0}, {"A": 40000.0})
    a = next(p for p in out["people"] if p["person"] == "A")
    # 2026: 25 altı %2,5 · öneri: 10 → %2,5, 20 → %4,5
    assert a["rule_avg"] == 15000 and a["new_avg"] == (10000 + 36000) / 2
    assert a["paid_months"] == 1 and a["paid_diff"] == 500 and a["rule_share"] == 0.375
    t = out["totals"]
    assert t["top_tier_months"] == 0 and t["counted_max"] == 20 and t["unpaid_months"] == 1
    assert t["rule_total"] == 35000 and t["new_total"] == 10000 + 36000 + 3000
    assert out["people"][0]["person"] == "A"  # en yüksek ciro önce


def test_kpi_view_picks_sales_and_mentors(monkeypatch) -> None:
    seen = {}

    def fake_sales(conn, people, since, until):
        seen.update(people=people, since=since, until=until)
        return [{"person": "S", "month": MAR, "counted": 9, "ciro": 100000.0}]

    monkeypatch.setattr(kpi, "load_sales", fake_sales)
    monkeypatch.setattr(kpi, "mentor_baseline", lambda conn, mentors: {"mentors": mentors})
    lines = [
        FinPayroll(person="S", unit="Satış", company_id="tr", kind="bordro", currency="TRY", amount=Decimal("30000")),
        FinPayroll(person="M", unit="Mentor", company_id="llc", kind="sozlesme", currency="TRY", amount=Decimal("80000")),
        FinPayroll(person="X", unit="Satış", company_id="tr", kind="bordro", currency="TRY", amount=Decimal("1"), active=False),
    ]
    hist = [{"month": MAR, "person": "S", "kind": "satis_prim", "currency": "TRY", "amount": 2500.0}]
    out = kpi_view(object(), lines, hist, date(2026, 12, 9))
    assert seen == {"people": ["S"], "since": date(2026, 1, 1), "until": date(2026, 11, 30)}
    assert out["mentor"] == {"mentors": ["M"]}
    s = out["sales"]["people"][0]
    assert s["salary"] == 30000 and s["paid_diff"] == 0


def test_store_row_mentor_is_growth_owner() -> None:
    from pusula.ingest.crm_stores import row_from_record

    row = row_from_record(
        {
            "id": "1", "Name": "Shop", "Owner": {"id": "9", "name": "Okan Tıraş"}, "Owner1": {"id": "5", "name": "Ali"},
            "Paket": "Premium", "Orders": 12, "Tamamlanan_Meet": None, "Abonelik_Biti": "2027-07-16", "Created_Time": "2026-12-08T16:21:20+03:00",
        }
    )
    assert row[:6] == ("1", "Shop", "9", "Okan Tıraş", "5", "Ali")
    assert row[9] == "Premium" and row[10] == 12 and row[12] is None and row[14] == date(2027, 7, 16)
