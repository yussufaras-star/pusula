from datetime import date, datetime

from pusula.mentor_cliq import group_text, morning_text
from pusula.mentor_kpi import NO_MENTOR, churn_events, mentor_churn, trend_days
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


def test_mentor_churn_official_definition():
    # Can: biri yeniledi (Re-Co vadeden önce), biri bıraktı (ücretsiz paket, hâlâ satışı var); Eva mentorsuz.
    contacts = {
        "c1": {"sales": [(date(2025, 10, 10), "Rexven-Premium"), (date(2026, 10, 1), "Re-Co-Premium")], "pre": None, "paket": "Premium"},
        "c2": {"sales": [(date(2025, 11, 5), "Rexven-Premium")], "pre": None, "paket": "Freemium", "son1": 120, "free_since": None},
        "c3": {"sales": [(date(2025, 10, 20), "Rexven-Plus")], "pre": None, "paket": "Inactive", "son1": 0, "free_since": None},
    }
    by = churn_events(contacts, {"c1": "Can", "c2": "Can"}, date(2026, 12, 29))
    can = mentor_churn(by["Can"], date(2026, 12, 29))
    assert (can["vadesi_dolan"], can["yeniledi"], can["kaybedildi"], can["ucretsiz"], can["churn"]) == (2, 1, 1, 1, 50.0)
    assert mentor_churn(by[NO_MENTOR], date(2026, 12, 29))["tamamen"] == 1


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


def test_morning_text_with_churn():
    d = _live()
    ch = {"vadesi_dolan": 17, "yeniledi": 13, "kaybedildi": 4, "ucretsiz": 4, "tamamen": 0, "churn": 23.5, "tam_churn": 0.0, "yaklasan": 9}
    text = morning_text(d["mentors"][0], d, ch, date(2027, 1, 19), {"bas": date(2026, 10, 1), "bit": date(2026, 12, 1)})
    assert text.startswith("**Günaydın Can · 19 Ocak özeti**")
    assert "Orta senaryoya çıkarsa 360 $ olur" in text
    assert "Müşterilerin (Ekim–Aralık 2026): aboneliği dolan 17 müşterinin 13 tanesi yeniledi, 4 tanesi bıraktı (churn %23,5)." in text
    assert "60 günde 9 müşterinin" in text and "aran" not in text.lower()


def test_morning_text_before_scenarios():
    d = _live()
    d["team"]["hedef"] = None
    text = morning_text({**d["mentors"][0], "tahmin_prim": None}, d, None, date(2026, 12, 29))
    assert "Tahmini primin" not in text and "Müşterilerin" not in text


def test_company_live_and_talha_text():
    from pusula.mentor_cliq import talha_text
    from pusula.mentor_prim import company_live

    d = {**_live(), "gunler": [{"rexven": 2400}, {"rexven": 1600}], "gecen_ay": {"rexven": 50000, "degisim": 20.0}}
    d["canli"] = {**d["canli"], "yetisir": False}
    live = company_live(d)
    assert (live["bugun"], live["dun_ayni"], live["dun"], live["egri"]) == (1800, 1600, 2400, [1600, 2400])
    k = {"kisi": "Talha Kuz", "team": d["team"], "tahmin_prim": 650.0, "parca1": {"tahmin_prim": 600.0, "olursa": [300, 600, 850, 1100]},
         "parca2": {"urun": 500, "tahmin_prim": 50.0}, "yeni": [{"durum": "aday"}, {"durum": "onayli"}]}
    text = talha_text(k, live, date(2027, 1, 19))
    assert text.startswith("**Günaydın Talha · 19 Ocak özeti**")
    assert "Dün Rexven'den **2.400 ürün** çıktı" in text and "geçen ayın aynı gününe göre %+20" in text
    assert "Tahmini primin **650 $**: katalog 600 $ + yeni ürünler 50 $ (500 satış)" in text
    assert "Orta senaryoya çıkarsa katalog kısmı 850 $ olur" in text and "Onay bekleyen yeni ürün: 1." in text


def test_first_day_team_forecast_from_last_closed_days():
    from pusula.mentor_prim import first_day_team

    days = [{"rexven": 2000, "mentorlar": {"Can": 300}}] * 7
    t = first_day_team({"toplam": 0, "tahmin": 0}, [{"name": "Can"}], days, first=date(2027, 1, 1), days=31, hiz7=2000)
    assert t["tahmin"] == 62000 and t["adlar"][t["tahmin_kademe"]] == "Çok kötü"
    assert t["sonraki"]["ad"] == "Kötü" and t["sonraki"]["kalan"] == 69000
    assert t["tahmin_havuz"] == round(300 * 31 * 0.01, 2)
