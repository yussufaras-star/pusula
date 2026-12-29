from datetime import date, datetime

from pusula.mentor_cliq import group_text, morning_text
from pusula.mentor_kpi import call_list, rollup, trend_days
from pusula.mentor_prim import TOTAL, live_pace, mentor_trend, snapshot_pair


def test_snapshot_pair_latest_and_yesterday_same_hour():
    rows = [
        (datetime(2027, 1, 5, 10, 2), TOTAL, 500), (datetime(2027, 1, 5, 10, 2), "Can", 40),
        (datetime(2027, 1, 5, 14, 3), TOTAL, 1800), (datetime(2027, 1, 5, 14, 3), "Can", 150),
        (datetime(2027, 1, 4, 14, 1), TOTAL, 1600), (datetime(2027, 1, 4, 18, 0), TOTAL, 2400),
    ]
    now, prev = snapshot_pair(rows, date(2027, 1, 5))
    assert now["rexven"] == 1800 and now["mentorlar"] == {"Can": 150}
    assert prev["rexven"] == 1600  # 18:00 değil, aynı saat


def test_snapshot_pair_without_today():
    assert snapshot_pair([(datetime(2027, 1, 4, 14, 0), TOTAL, 10)], date(2027, 1, 5)) == (None, None)


def test_mentor_trend_weeks_and_curve():
    days = [{"mentorlar": {"Can": 20}}] * 7 + [{"mentorlar": {"Can": 10}}] * 7
    t = mentor_trend(days, "Can")
    assert (t["dun"], t["son7"], t["onceki7"], t["degisim7"]) == (20, 140, 70, 100.0)
    assert len(t["egri"]) == 14 and t["egri"][-1] == 20


def test_live_pace_counts_today_in_remaining_days():
    team = {"sonraki": {"ad": "Orta", "esik": 90000}}
    p = live_pace(team, live_total=60000, elapsed=20, days=31, hiz7=2500)
    assert p["kalan"] == 30000 and p["gunluk_gereken"] == round(30000 / 11) and p["yetisir"] is False


def test_live_pace_top_level():
    assert live_pace({"sonraki": None}, live_total=1, elapsed=1, days=31, hiz7=1)["kalan"] is None


def test_call_list_renewals_first_and_unique():
    rows = [
        ("s1", "Bitecek", "Can", "Can", "Premium", "Premium", 10, 10, date(2027, 1, 10)),
        ("s2", "Düşen", "Can", "Can", "Premium", "Freemium", 5, 6, None),
        ("s3", "Durgun", "Can", "Can", "Plus", "Plus", 3, 3, date(2027, 6, 1)),
    ]
    k = rollup(rows, ["Can"], limit=30, today=date(2027, 1, 1))["Can"]
    calls = call_list(k)
    assert [c["store_id"] for c in calls] == ["s1", "s2", "s3"]
    assert calls[0]["neden"] == "Premium, abonelik bitişi 10 Ocak"
    assert calls[1]["tur"] == "dusen"


def test_trend_days_weekly_oldest_first():
    assert trend_days(date(2026, 12, 9), date(2026, 12, 28)) == [date(2026, 12, 14), date(2026, 12, 21), date(2026, 12, 28)]


def _live():
    team = {
        "toplam": 60000, "tahmin": 85000, "hedef": {"kotu": 69000, "orta": 90000, "iyi": 105000}, "adlar": ["Çok kötü", "Kötü", "Orta", "İyi"],
        "tahmin_kademe": 1, "tahmin_oran": 0.02, "sonraki": {"ad": "Orta", "esik": 90000},
    }
    m = {"rep_id": "1", "name": "Can Ak", "urun": 9000, "dun": 400, "son7": 2800, "tahmin_urun": 12000, "tahmin_prim": 240.0,
         "olursa": [120.0, 240.0, 360.0, 480.0], "degisim7": 12.5, "gecen_ay_degisim": 8.0}
    return {"team": team, "canli": {"toplam": 61800, "kalan": 28200, "gunluk_gereken": 2564, "hiz7": 2500, "hedef_ad": "Orta", "bugun_dahil": True},
            "bugun": {"asof": datetime(2027, 1, 20, 14, 0), "rexven": 1800}, "dun_ayni": {"rexven": 1600}, "gecen_ay": None,
            "mentors": [m], "yukselen": "Can Ak"}


def test_group_text():
    text = group_text(_live(), datetime(2027, 1, 20, 14, 5))
    assert "Rexven bu ay 61.800 ürün (bugün 14:00'e kadar 1.800, dün bu saatte 1.600)" in text
    assert "Orta senaryo için 28.200 ürün kaldı" in text
    assert "Haftanın yükseleni: **Can Ak** (%+12,5)" in text


def test_morning_text_lists_calls_with_limit():
    d = _live()
    calls = [{"store_id": str(i), "name": f"M{i}", "neden": "x"} for i in range(10)]
    text = morning_text(d["mentors"][0], d, calls, date(2027, 1, 19))
    assert text.startswith("**Günaydın Can · 19 Ocak özeti**")
    assert "Orta senaryoya çıkarsa 360 $ olur" in text
    assert "**Bugün aranacaklar (10)**" in text and "… ve 2 mağaza daha" in text


def test_morning_text_before_scenarios():
    d = _live()
    d["team"]["hedef"] = None
    text = morning_text({**d["mentors"][0], "tahmin_prim": None}, d, [], date(2026, 12, 29))
    assert "Tahmini primin" not in text and "Bugün aranacak acil mağaza yok." in text
