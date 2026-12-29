"""Mentorluk primleri ve KPI'ları (saf): senaryo, tahmin, katalog yeni ürünü, Re-Co, mağaza KPI'ları."""

from datetime import date

import pytest

from pusula import katalog, reco_prim
from pusula.mentor_kpi import rollup, scaled
from pusula.mentor_prim import ORAN, SENARYO, TOTAL, daily_series, kademe, mentor_progress, scenario_progress


def test_scenarios_cover_2027_and_rise() -> None:
    assert sorted(SENARYO) == [f"2027-{m:02d}" for m in range(1, 13)]
    assert all(k < o < i for k, o, i in SENARYO.values())


def test_four_levels() -> None:
    hedef = SENARYO["2027-01"]  # Kötü 69.000, Orta 90.000, İyi 105.000
    got = [kademe(n, hedef) for n in (0, 68_999, 69_000, 89_999, 90_000, 104_999, 105_000)]
    assert got == [0, 0, 1, 1, 2, 2, 3]
    team = scenario_progress(total=50_000, hedef=hedef, rates=ORAN, elapsed=31, days=31)
    assert (team["oran"], team["adlar"][team["kademe"]], team["sonraki"]["ad"], team["sonraki"]["esik"]) == (0.01, "Çok kötü", "Kötü", 69_000)


def test_closed_month_prim() -> None:
    team = scenario_progress(total=95_000, hedef=SENARYO["2027-01"], rates=ORAN, elapsed=31, days=31)
    assert (team["kademe"], team["oran"], team["tahmin"], team["sonraki"]["ad"], team["sonraki"]["kalan"]) == (2, 0.03, 95_000, "İyi", 10_000)
    m = mentor_progress(urun=10_000, team=team, mentor_total=40_000, elapsed=31, days=31)
    assert (m["prim"], m["tahmin_prim"], m["pay"], m["olursa"]) == (300.0, 300.0, 25.0, [100.0, 200.0, 300.0, 400.0])


def test_forecast_uses_pace_and_next_scenario() -> None:
    # 10 günde 30.000: ay sonu ~93.000 → Orta; İyi için 75.000 kaldı, 21 günde günde ~3.571.
    team = scenario_progress(total=30_000, hedef=SENARYO["2027-01"], rates=ORAN, elapsed=10, days=31)
    assert (team["kademe"], team["tahmin"], team["tahmin_kademe"], team["tahmin_oran"]) == (0, 93_000, 2, 0.03)
    assert team["sonraki"] == {"ad": "İyi", "esik": 105_000, "oran": 0.04, "kalan": 75_000, "gunluk_gereken": 3571}
    m = mentor_progress(urun=3_000, team=team, mentor_total=12_000, elapsed=10, days=31)
    assert (m["prim"], m["tahmin_urun"], m["tahmin_prim"]) == (30.0, 9_300, 279.0)


def test_no_scenario_month_has_no_prim() -> None:
    team = scenario_progress(total=80_000, hedef=SENARYO.get("2026-12"), rates=ORAN, elapsed=28, days=31)
    assert team["hedef"] is None and team["oran"] is None and team["sonraki"] is None
    assert mentor_progress(urun=100, team=team, mentor_total=100, elapsed=28, days=31)["prim"] is None


def test_daily_series_newest_first() -> None:
    rows = [(date(2027, 1, 1), TOTAL, 3000), (date(2027, 1, 1), "Can", 400), (date(2027, 1, 2), TOTAL, 3100)]
    out = daily_series(rows, ["Can", "Eva"])
    assert [r["day"] for r in out] == [date(2027, 1, 2), date(2027, 1, 1)]
    assert out[1] == {"day": date(2027, 1, 1), "rexven": 3000, "mentorlar": {"Can": 400, "Eva": 0}}


def test_new_product_counts_until_year_end_once_approved() -> None:
    assert katalog.counts_in(date(2027, 3, 1), date(2027, 3, 20))
    assert katalog.counts_in(date(2027, 12, 1), date(2027, 3, 20))
    assert not katalog.counts_in(date(2028, 1, 1), date(2027, 3, 20))
    assert not katalog.counts_in(date(2027, 2, 1), date(2027, 3, 20))
    rows = [
        {"product_id": 1, "name": "Kupa", "ilk_gun": date(2027, 2, 3), "durum": "onayli", "tur": "tip", "notes": None},
        {"product_id": 2, "name": "Çanta", "ilk_gun": date(2027, 2, 9), "durum": "aday", "tur": None, "notes": None},
        {"product_id": 3, "name": "Eski", "ilk_gun": date(2026, 1, 5), "durum": "onayli", "tur": "ulke", "notes": None},
    ]
    total, out = katalog.new_part(rows, date(2027, 2, 1), {1: 120, 2: 50, 3: 999})
    assert total == 120
    assert [r["sayilir"] for r in out] == [True, False, False]
    assert out[0]["bitis"] == date(2027, 12, 31)


def test_katalog_rates_are_about_third_of_mentor() -> None:
    assert [round(m / 3, 3) for m in ORAN[1:]] == [0.007, 0.01, 0.013]
    assert katalog.ORAN == (0.0035, 0.007, 0.01, 0.013) and katalog.YENI_USD == 0.09


def test_reco_scenarios() -> None:
    team = scenario_progress(total=600_000, hedef=reco_prim.HEDEF, rates=reco_prim.ORAN, elapsed=30, days=30)
    assert (team["kademe"], team["oran"], team["sonraki"]["esik"]) == (1, 0.035, 622_000)
    low = scenario_progress(total=100_000, hedef=reco_prim.HEDEF, rates=reco_prim.ORAN, elapsed=30, days=30)
    assert low["oran"] == 0.025 and low["adlar"] == ["Kötü", "Orta", "İyi"]  # üç kademe, alt sınır yok


def test_store_kpis() -> None:
    rows = [
        # store_id, ad, eski sahip, sahip, eski paket, paket, eski sipariş, sipariş, abonelik bitişi
        ("s1", "Az", "Can", "Can", "Premium", "Premium", 100, 105, None),  # eşik altı
        ("s2", "Sıfır", "Can", "Can", "Elite", "Elite", 50, 50, None),  # siparişsiz
        ("s3", "İyi", "Can", "Can", "Premium", "Premium", 0, 400, None),
        ("s4", "Düştü", "Can", "Eva", "Premium", "Freemium", 10, 12, None),  # ücretsize düşen Can'a
        ("s5", "Yükseldi", "Eva", "Eva", "Freemium", "Plus", 0, 90, None),
        ("s6", "Yeni", None, "Eva", None, "Premium", None, 3, None),  # dönem başında yok
    ]
    out = rollup(rows, ["Can", "Eva"], limit=30)
    can, eva = out["Can"], out["Eva"]
    assert (can["magaza"], can["ucretli"], can["siparis"], can["siparissiz"]) == (3, 3, 405, 1)
    assert [s["store_id"] for s in can["esik_alti"]] == ["s2", "s1"]
    assert [s["store_id"] for s in can["dusen"]] == ["s4"] and can["baslangic_ucretli"] == 4
    assert (eva["magaza"], eva["ucretli"], eva["yukselen"], eva["dusen"]) == (3, 2, 1, [])
    assert eva["esik_alti"] == []  # yeni mağazanın dönem başı yok, eşik ölçülmez


def test_threshold_scales_to_short_window() -> None:
    assert scaled(30, 28) == 30 and scaled(30, 14) == 15 and scaled(30, 40) == 30


def test_reco_starts_in_2027() -> None:
    before = scenario_progress(total=600_000, hedef=None, rates=reco_prim.ORAN, elapsed=31, days=31)
    assert before["oran"] is None and reco_prim.START == date(2027, 1, 1)


def test_add_new_rejects_before_2027_and_bad_type() -> None:
    with pytest.raises(ValueError):
        katalog.add_new(1, date(2026, 12, 1), "tip", "a@b")
    with pytest.raises(ValueError):
        katalog.add_new(1, date(2027, 1, 1), "renk", "a@b")


def test_manual_new_product_counts_from_chosen_month() -> None:
    rows = [{"product_id": 7, "name": "Kupa", "ilk_gun": date(2027, 3, 1), "durum": "onayli", "tur": "tip", "notes": None}]
    assert katalog.new_part(rows, date(2027, 2, 1), {7: 50})[0] == 0
    assert katalog.new_part(rows, date(2027, 3, 1), {7: 50})[0] == 50
