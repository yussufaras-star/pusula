"""Satış genel bakışı: haftalık seri, aynı güne kadar kıyas, uyarılar (saf)."""

from datetime import date

from pusula import panel_perms
from pusula.sales_overview import (
    acquisition_only, alerts, build, history_note, month_to_date, series, span_start, year_over_year,
)

TODAY = date(2026, 12, 5)  # cumartesi


def deals(**days: list[float]) -> dict[date, list[float]]:
    """d2026_11_3=[edinme satış, edinme ciro, yenileme, elde ciro]"""
    return {date(*map(int, k[1:].split("_"))): v for k, v in days.items()}


def test_span_start_and_floor() -> None:
    assert span_start("3", TODAY) == date(2026, 9, 6)
    assert span_start("yil", TODAY) == date(2026, 1, 1)
    # Nisan 2026 öncesi CRM taşıma dönemi: seri oradan önce başlamaz.
    out = build({}, {}, "12", TODAY)
    assert out["seri"][0]["bas"] == date(2026, 3, 30)  # 1 Nisan'ın haftası


def test_series_splits_acquisition_and_renewal() -> None:
    leads = {date(2026, 11, 24): 30.0, date(2026, 12, 2): 10.0}
    d = deals(d2026_11_25=[2, 50_000.0, 1, 20_000.0], d2026_12_6=[1, 10_000.0, 0, 0.0])
    rows = series(leads, d, date(2026, 11, 23), TODAY)
    assert [r["bas"] for r in rows] == [date(2026, 11, 23), date(2026, 11, 30)]
    wk = rows[0]
    assert (wk["lead"], wk["satis"], wk["edinme"], wk["yenileme"], wk["elde"], wk["ciro"]) == (30, 2, 50_000.0, 1, 20_000.0, 70_000.0)
    # İleri tarihli kapanış (pazar) süren haftaya yazılır.
    assert rows[1]["suruyor"] and rows[1]["edinme"] == 10_000.0 and rows[1]["lead"] == 10


def test_month_to_date_compares_same_day() -> None:
    d = deals(
        d2026_11_3=[1, 40_000.0, 0, 0.0],
        d2026_11_20=[1, 99_000.0, 0, 0.0],  # geçen ayın 5'inden sonra: sayılmaz
        d2026_12_2=[1, 30_000.0, 1, 10_000.0],
        d2026_12_20=[1, 5_000.0, 0, 0.0],  # ileri tarihli: bugüne kadar kıyasta yok
    )
    m = month_to_date({date(2026, 12, 1): 5.0, date(2026, 11, 2): 10.0}, d, TODAY)
    assert m["onceki_bit"] == date(2026, 11, 5)
    assert m["edinme"]["ciro"] == 30_000.0 and m["edinme"]["onceki_ciro"] == 40_000.0
    assert m["edinme"]["degisim"] == -25.0
    assert m["edinme"]["degisim_lead"] == -50.0
    assert m["elde"]["ciro"] == 10_000.0 and m["elde"]["degisim"] is None  # önceki 0
    assert m["ciro"] == 40_000.0


def test_alerts_order_and_thresholds() -> None:
    rows = [
        {"lead": 100, "suruyor": False},
        {"lead": 80, "suruyor": False},  # %20 düşüş
        {"lead": 5, "suruyor": True},  # süren hafta kıyasa girmez
    ]
    mtd = {
        "edinme": {"degisim": -40.0, "ciro": 60.0, "onceki_ciro": 100.0},
        "elde": {"degisim": -10.0, "ciro": 90.0, "onceki_ciro": 100.0},
    }
    churn = {
        "available": True,
        "yaklasan": [{"kalan_gun": 3, "tutar": 100.0}, {"kalan_gun": 40, "tutar": 100.0}],
        "kaybedilen": [{"gecen_gun": 10, "tutar": 50.0}, {"gecen_gun": 90, "tutar": 50.0}],
    }
    out = alerts(rows, mtd, churn, None)
    assert out[0]["ton"] == "critical" and out[0]["kisim"] == "edinme"
    titles = [a["baslik"] for a in out]
    assert "Gelen lead %20 azaldı" in titles
    assert not any("Elde tutma cirosu" in t for t in titles)  # %10: eşiğin üstünde
    assert "1 aboneliğin vadesi 14 gün içinde" in titles
    assert "Son 30 günde 1 müşteri yenilemedi" in titles


def test_rep_does_not_see_overview() -> None:
    assert panel_perms.SALES_OVERVIEW in panel_perms.SALES
    assert panel_perms.SALES_OVERVIEW not in panel_perms.effective("rep", None)


def test_acquisition_only_hides_renewals() -> None:
    d = deals(d2026_12_1=[1, 10_000.0, 2, 30_000.0])
    out = acquisition_only(build({date(2026, 12, 1): 4.0}, d, "3", TODAY))
    last = out["seri"][-1]
    assert last["edinme"] == 10_000.0 and last["lead"] == 4
    assert "elde" not in last and "ciro" not in last and "yenileme" not in last


def test_year_over_year_same_day_and_missing_months() -> None:
    d = deals(
        d2025_11_10=[2, 60_000.0, 1, 5_000.0],
        d2026_11_20=[1, 30_000.0, 2, 20_000.0],
        d2025_12_3=[1, 10_000.0, 0, 0.0],
        d2025_12_20=[1, 99_000.0, 0, 0.0],  # geçen yıl 5 Aralık'tan sonra: sayılmaz
        d2026_12_2=[1, 15_000.0, 0, 0.0],
        d2026_12_20=[1, 7_000.0, 0, 0.0],  # ileri tarihli: bugüne kadar kıyasta yok
        d2026_1_15=[2, 80_000.0, 1, 9_000.0],
    )
    sheet = {date(2025, 1, 1): (4.0, 100_000.0, None, "tablo"), date(2025, 2, 1): (3.0, 90_000.0, None, "tablo")}
    out = year_over_year(d, TODAY, sheet)
    months = out["aylar"]
    assert len(months) == 12 and months[0]["ay"] == date(2026, 1, 1) and months[-1]["ay"] == date(2026, 12, 1)
    # Ocak 2025 edinmesi takip tablosundan; Re-Co'su ve konsolide ölçülemez (sıfır değil).
    jan = months[0]
    assert jan["edinme"]["kaynak"] == "tablo" and not jan["kesik"] and jan["edinme"]["onceki_adet"] == 4 and jan["edinme"]["ciro"] == 80_000.0
    assert jan["elde"]["onceki_ciro"] is None and jan["ciro"]["degisim"] is None and jan["elde"]["kaynak"] is None
    # Tabloda olmayan ay (Mart, Eylül…) ölçülemedi.
    assert months[2]["edinme"]["onceki_ciro"] is None and months[8]["edinme"]["onceki_ciro"] is None
    nov = months[10]
    assert nov["edinme"] == {
        "ciro": 30_000.0, "adet": 1, "onceki_ciro": 60_000.0, "onceki_adet": 2, "degisim": -50.0, "kaynak": "pusula",
    }
    assert nov["elde"]["onceki_ciro"] == 5_000.0 and nov["ciro"]["ciro"] == 50_000.0 and nov["ciro"]["onceki_ciro"] == 65_000.0
    dec = months[11]
    assert dec["suruyor"] and dec["bit"] == TODAY and dec["onceki_bit"] == date(2025, 12, 5)
    assert dec["edinme"]["ciro"] == 15_000.0 and dec["edinme"]["onceki_ciro"] == 10_000.0
    t = out["toplam"]
    # Edinme: Ocak–Şubat (tablo) + Ekim–Aralık = 5 ay; elde ve konsolide yalnız Ekim–Aralık.
    assert t["edinme"]["ay_sayisi"] == 5 and t["edinme"]["bas"] == date(2026, 1, 1) and t["edinme"]["kaynak"] == "gecmis"
    assert t["edinme"]["ciro"] == 125_000.0
    assert t["elde"]["ay_sayisi"] == 3 and t["elde"]["bas"] == date(2026, 10, 1) and t["elde"]["bit"] == TODAY
    assert t["ciro"]["onceki_ciro"] == 75_000.0


def test_year_over_year_leap_day() -> None:
    out = year_over_year({}, date(2028, 2, 29))
    feb = out["aylar"][-1]
    assert feb["onceki_bit"] == date(2027, 2, 28) and feb["edinme"]["degisim"] is None


def test_year_over_year_leads_and_findings() -> None:
    d = deals(
        d2025_11_10=[4, 100_000.0, 1, 10_000.0],
        d2026_11_20=[3, 90_000.0, 3, 40_000.0],
    )
    leads = {date(2025, 11, 3): 200.0, date(2026, 11, 4): 100.0, date(2025, 9, 1): 999.0}
    out = year_over_year(d, TODAY, None, leads)
    nov = out["aylar"][10]
    assert nov["lead"] == {"sayi": 100, "onceki": 200, "degisim": -50.0}
    # Lead kaydı Ekim 2025'te başlar: Eylül 2026'nın geçen yılı ölçülemez.
    assert out["aylar"][8]["lead"]["onceki"] is None
    ld = out["toplam"]["lead"]
    assert (ld["donusum"], ld["onceki_donusum"], ld["lead_basi"], ld["onceki_lead_basi"]) == (3.0, 2.0, 900.0, 500.0)
    found = {f["baslik"]: f for f in out["tespitler"]}
    assert "Gelen lead %50 azaldı" in found
    conv = found["Lead'den satışa dönüşüm %2,0 → %3,0"]
    assert conv["ton"] == "good" and "~2 satış" in conv["metin"] and "kendiliğinden" in conv["metin"]
    assert "Satış adedi %25 az" in found and found["Satış adedi %25 az"]["ton"] == "bad"
    assert found["Re-Co yenileme cirosu 4,0 katına çıktı"]["kisim"] == "elde"
    assert "Artışın kaynağı Re-Co" in found["Toplam (edinme + Re-Co) %18 önde"]["metin"]


def test_history_cut_month_and_note() -> None:
    sheet = {
        date(2025, 6, 1): (10.0, 300_000.0, None, "tablo"),
        date(2025, 7, 1): (6.0, 200_000.0, None, "verimor"),
        date(2025, 8, 1): (5.0, 150_000.0, date(2025, 8, 21), "verimor"),
    }
    assert history_note(sheet) == (
        "Haziran 2025 satış takip tablosundan, Temmuz–21 Ağustos 2025 Verimor CRM'den; "
        "22 Ağustos–30 Eylül 2025 ölçülemedi."
    )
    d = deals(d2026_8_10=[1, 40_000.0, 0, 0.0], d2026_8_25=[1, 99_000.0, 0, 0.0])
    out = year_over_year(d, TODAY, sheet)
    aug = out["aylar"][7]
    # Ağustos 2025 kaydı 21'inde bitiyor: 2026 da 1–21 Ağustos (25'indeki satış sayılmaz).
    assert aug["kesik"] and aug["bit"] == date(2026, 8, 21) and aug["onceki_bit"] == date(2025, 8, 21)
    assert aug["edinme"]["ciro"] == 40_000.0 and aug["edinme"]["onceki_ciro"] == 150_000.0
    assert aug["edinme"]["kaynak"] == "verimor" and out["aylar"][5]["edinme"]["kaynak"] == "tablo"
    assert out["toplam"]["edinme"]["kaynak"] == "gecmis" and out["gecmis_notu"].startswith("Haziran 2025")
    assert "Verimor" in out["tespitler"][0]["metin"]
