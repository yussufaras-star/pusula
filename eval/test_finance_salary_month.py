from datetime import date
from decimal import Decimal

from pusula.db.models import FinFxRate
from pusula.finance.fx import FxTable
from pusula.finance.salary_month import month_table

FX = FxTable(
    [
        FinFxRate(date=date(2027, 1, 2), currency="TRY", usd_rate=Decimal("0.02")),
        FinFxRate(date=date(2027, 1, 2), currency="EUR", usd_rate=Decimal("1.1")),
    ]
)
SALARIES = [
    {"person": "Deniz Yıldız", "company_id": "tr", "unit": "Satış", "currency": "TRY", "amount": 50000.0, "amount_usd": 1000.0, "notes": None},
    {"person": "Can Ak", "company_id": "llc", "unit": "Mentor", "currency": "TRY", "amount": 100000.0, "amount_usd": 2000.0, "notes": None},
    {"person": "Eva Lang", "company_id": "gmbh", "unit": "Mentor", "currency": "EUR", "amount": 4000.0, "amount_usd": 4400.0, "notes": None},
]


def test_month_table_adds_prim_in_salary_currency() -> None:
    sales = {"reps": [{"name": "deniz  yıldız", "sayilan": 12, "ciro": 200000.0, "oran": 3.5, "prim": 7000.0}], "tiers": []}
    mentors = {
        "team": {"oran": 0.03},
        "mentors": [{"name": "Can Ak", "urun": 5000, "prim": 150.0}, {"name": "Eva Lang", "urun": 1000, "prim": 33.0}],
    }
    out = month_table(SALARIES, sales, mentors, FX)
    deniz, can, eva = out["people"]
    # Satış primi TL olduğu gibi eklenir.
    assert (deniz["prim"], deniz["odenecek"], deniz["odenecek_usd"]) == (7000.0, 57000.0, 1140.0)
    # Mentor primi $ → TL güncel kurla (1 $ = 50 TL).
    assert (can["prim"], can["odenecek"]) == (7500.0, 107500.0)
    assert (eva["prim"], eva["odenecek"]) == (30.0, 4030.0)
    assert out["mentors"][0]["prim_try"] == 7500.0
    assert out["totals"]["prim_usd"] == 140.0 + 150.0 + 33.0
    assert out["usd_try"] == 50.0


def test_unlisted_prim_is_flagged_and_zero_sales_skipped() -> None:
    sales = {"reps": [{"name": "Yeni Kişi", "sayilan": 1, "ciro": 1000.0, "oran": 2.0, "prim": 20.0}, {"name": "Boş", "sayilan": 0, "ciro": 0.0, "oran": 2.0, "prim": 0.0}]}
    out = month_table(SALARIES, sales, None, FX)
    assert [(r["name"], r["listed"]) for r in out["sales"]] == [("Yeni Kişi", False)]
    assert out["totals"]["prim_usd"] == 0.0
    assert out["mentors"] == []


def test_contest_bonus_goes_to_winner_salary_row() -> None:
    contest = {"contest": {"ad": "Ocak"}, "kazanan": "a", "bitti": True,
               "hedef": {"orta": 58, "iyi": 70, "odenecek": [{"rep_id": "r1", "ad": "Deniz", "bonus": 5000}]}}
    sales = {"reps": [{"rep_id": "r1", "name": "Deniz Yıldız", "sayilan": 0, "ciro": 0.0, "oran": 2.0, "prim": 0.0}]}
    out = month_table(SALARIES, sales, None, FX, contest)
    deniz = out["people"][0]
    assert (deniz["yarisma"], deniz["prim"], deniz["odenecek"]) == (5000.0, 5000.0, 55000.0)
    assert out["totals"]["yarisma"] == 5000.0 and out["contest"]["bonus"][0]["listed"]


def test_extra_prims_join_salary_row_in_usd() -> None:
    extras = [
        {"name": "Can Ak", "rol": "Katalog ve tedarik geliştirme", "dayanak": "Rexven 90.000 ürün", "prim": 900.0, "currency": "USD"},
        {"name": "Deniz Yıldız", "rol": "Re-Co (yenileme)", "dayanak": "Re-Co 600.000 TL", "prim": 21000.0, "currency": "TRY"},
    ]
    out = month_table(SALARIES, None, None, FX, None, extras)
    deniz, can, _ = out["people"]
    # TL prim $'a (1 TL = 0,02 $), sonra kişinin para birimine.
    assert (deniz["diger_prim_usd"], deniz["prim"], deniz["satis_prim"]) == (420.0, 21000.0, 0.0)
    assert (can["diger_prim_usd"], can["prim"], can["mentor_prim"]) == (900.0, 45000.0, 0.0)
    assert out["totals"]["diger_prim_usd"] == 1320.0 and out["totals"]["prim_usd"] == 1320.0
    assert [r["listed"] for r in out["extras"]] == [True, True]
