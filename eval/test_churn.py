"""Churn: vade olayları ve aylık oran (saf)."""

from datetime import date

from pusula.churn import MEASURE_START, due_events, monthly_churn, period_churn, plus_months

TODAY = date(2026, 10, 13)


def test_plus_months_clamps_month_end() -> None:
    assert plus_months(date(2025, 10, 31), 12) == date(2026, 10, 31)
    assert plus_months(date(2026, 1, 31), 1) == date(2026, 2, 28)


def test_early_renewal_extends_from_sale_date() -> None:
    ev = due_events([date(2025, 10, 5), date(2026, 9, 20)], TODAY)
    assert ev == [
        {"vade": date(2026, 10, 5), "sonuc": "yeniledi", "geri_kazanildi": False},
        {"vade": date(2027, 9, 20), "sonuc": "bekliyor", "geri_kazanildi": False},
    ]


def test_no_grace_lost_then_win_back() -> None:
    ev = due_events([date(2025, 9, 1), date(2026, 9, 10)], TODAY)
    assert ev[0] == {"vade": date(2026, 9, 1), "sonuc": "kaybedildi", "geri_kazanildi": True}
    assert ev[1]["sonuc"] == "bekliyor"
    assert due_events([date(2025, 8, 1)], TODAY) == [
        {"vade": date(2026, 8, 1), "sonuc": "kaybedildi", "geri_kazanildi": False}
    ]


def test_extra_purchase_early_in_term_is_not_renewal() -> None:
    # Aynı ay ikinci paket: yenileme değil; vade ilk satıştan 12 ay.
    ev = due_events([date(2025, 9, 1), date(2025, 9, 15)], TODAY)
    assert ev == [{"vade": date(2026, 9, 1), "sonuc": "kaybedildi", "geri_kazanildi": False}]


def test_monthly_rate_uses_decided_only() -> None:
    events = [
        {"vade": date(2026, 9, 3), "sonuc": "yeniledi"},
        {"vade": date(2026, 9, 9), "sonuc": "kaybedildi", "geri_kazanildi": True},
        {"vade": date(2026, 9, 20), "sonuc": "yeniledi"},
        {"vade": date(2026, 10, 2), "sonuc": "kaybedildi"},
        {"vade": date(2026, 10, 25), "sonuc": "bekliyor"},
        {"vade": date(2026, 11, 20), "sonuc": "yeniledi"},
    ]
    rows = {r["ay"]: r for r in monthly_churn(events, TODAY)}
    sep, oct_ = rows[date(2026, 9, 1)], rows[date(2026, 10, 1)]
    assert (sep["vadesi_gelen"], sep["kaybedildi"], sep["churn"], sep["geri_kazanildi"]) == (3, 1, 33.3, 1)
    assert (oct_["vadesi_gelen"], oct_["bekliyor"], oct_["churn"]) == (2, 1, 100.0)
    assert date(2027, 1, 1) in rows and date(2027, 2, 1) not in rows
    # Gelecek ay: erken yenileme sayılır ama oran verilmez.
    assert rows[date(2026, 11, 1)]["yeniledi"] == 1 and rows[date(2026, 11, 1)]["churn"] is None
    assert period_churn([sep, oct_])["churn"] == 50.0


def test_action_lists_split_upcoming_and_lost() -> None:
    from pusula.churn import action_lists

    today = date(2026, 10, 14)
    contacts = {
        # Vadesi 20 Kasım: yaklaşan (37 gün).
        "a": {"name": "Ali", "owner": "Nihat Kemer", "sales": [(date(2025, 11, 20), "Rexven-Premium")]},
        # Vadesi 1 Ekim geçti, yenileme yok: kaybedilen (13 gün).
        "b": {"name": "Banu", "owner": None, "sales": [(date(2025, 10, 1), "Rexven-Plus")]},
        # Vadesi 2027'de: listede yok.
        "c": {"name": "Can", "owner": None, "sales": [(date(2026, 9, 1), "Re-Co-Premium")]},
        # Vadeden önce yeniledi, yeni vade uzak: listede yok.
        "d": {"name": "Deniz", "owner": None, "sales": [(date(2025, 10, 5), "Rexven-Premium"), (date(2026, 9, 30), "Re-Co-Premium")]},
    }
    out = action_lists(contacts, today)
    assert [(r["musteri"], r["kalan_gun"]) for r in out["yaklasan"]] == [("Ali", 37)]
    assert [(r["musteri"], r["gecen_gun"]) for r in out["kaybedilen"]] == [("Banu", 13)]
    assert out["yaklasan"][0]["sahip"] == "Nihat Kemer" and out["kaybedilen"][0]["paket"] == "Rexven-Plus"


def test_pre_crm_customers_from_subscription_dates() -> None:
    from pusula.churn import action_lists, monthly_churn, pre_crm_start

    today = date(2026, 10, 14)
    # Re-Co satışı Mart 2026: önceki dönemin vadesi o gün → Mart'a "yeniledi".
    reco = [(date(2026, 3, 10), "Re-Co-Premium")]
    start = pre_crm_start(reco, date(2025, 3, 10), date(2027, 3, 10))
    assert start == date(2025, 3, 10)
    events = due_events([start] + [d for d, _ in reco], today)
    assert events[0] == {"vade": date(2026, 3, 10), "sonuc": "yeniledi", "geri_kazanildi": False}
    # CRM'de satışı yok, aboneliği Mayıs 2026'da bitmiş → Mayıs'ta kaybedildi.
    gone = pre_crm_start([], date(2025, 5, 2), date(2026, 5, 2))
    assert due_events([gone], today) == [{"vade": date(2026, 5, 2), "sonuc": "kaybedildi", "geri_kazanildi": False}]
    # CRM'de yeni müşteri (Premium, Kasım 2025): CRM öncesi değil.
    assert pre_crm_start([(date(2025, 11, 20), "Rexven-Premium")], date(2025, 11, 20), date(2026, 11, 20)) is None
    # Tablo Ocak 2026'dan başlar.
    rows = monthly_churn(events + due_events([gone], today), today)
    assert rows[0]["ay"] == date(2026, 1, 1)
    by = {r["ay"]: r for r in rows}
    assert by[date(2026, 3, 1)]["yeniledi"] == 1 and by[date(2026, 5, 1)]["kaybedildi"] == 1
    # Kayıp listesinde CRM öncesi müşteri, paket müşteri kaydından.
    out = action_lists({"x": {"name": "Eski", "owner": None, "sales": [], "pre": date(2025, 8, 1),
                              "paket": "Inactive", "bas": date(2025, 8, 1)}}, today)
    assert out["kaybedilen"][0]["paket"] == "Inactive" and out["kaybedilen"][0]["crm_oncesi"]


def test_every_reco_sale_is_a_renewal() -> None:
    from pusula.churn import contact_events

    today = date(2026, 10, 15)
    # Vadeden 3 gün sonra Re-Co: kayıp / geri kazanma değil, vade ayına yeniledi.
    late = {"sales": [(date(2025, 10, 3), "Rexven-Premium"), (date(2026, 10, 6), "Re-Co-Premium")]}
    assert contact_events(late, today)[0] == {"vade": date(2026, 10, 3), "sonuc": "yeniledi", "geri_kazanildi": False}
    # Aynı gecikmede Premium alırsa eski kural: kaybedildi, geri kazanıldı.
    back = {"sales": [(date(2025, 10, 3), "Rexven-Premium"), (date(2026, 10, 6), "Rexven-Premium")]}
    assert contact_events(back, today)[0]["sonuc"] == "kaybedildi"
    # Dönem başında Re-Co da yenileme: dönemi kapatır, yeni dönem Re-Co'dan 12 ay.
    early = {"sales": [(date(2025, 11, 12), "Rexven-Plus"), (date(2026, 3, 31), "Re-Co-Premium")]}
    assert contact_events(early, today) == [
        {"vade": date(2026, 11, 12), "sonuc": "yeniledi", "geri_kazanildi": False},
        {"vade": date(2027, 3, 31), "sonuc": "bekliyor", "geri_kazanildi": False},
    ]


def test_reco_without_subscription_dates_renews_its_month() -> None:
    from pusula.churn import contact_events, pre_crm_start

    today = date(2026, 10, 15)
    info = {"sales": [(date(2026, 4, 14), "Re-Co-Premium")]}
    info["pre"] = pre_crm_start(info["sales"], None, None)
    assert contact_events(info, today)[0] == {"vade": date(2026, 4, 14), "sonuc": "yeniledi", "geri_kazanildi": False}


def test_free_package_means_not_renewed() -> None:
    from pusula.churn import action_lists, contact_events

    today = date(2026, 10, 15)
    # Vade Aralık'ta ama paket free'ye çekilmiş: açık dönem kaybedildi (vade ayına).
    info = {"name": "F", "owner": None, "sales": [], "pre": date(2025, 12, 5), "paket": "free", "bas": date(2025, 12, 5)}
    assert contact_events(info, today) == [
        {"vade": date(2026, 12, 5), "sonuc": "kaybedildi", "geri_kazanildi": False, "free": True}
    ]
    out = action_lists({"f": info}, today)
    assert not out["yaklasan"] and out["kaybedilen"][0]["free"]
    # Premium kalan aynı müşteri bekliyor.
    assert contact_events({**info, "paket": "Premium"}, today)[0]["sonuc"] == "bekliyor"


def test_free_switch_day_is_the_lost_month() -> None:
    from pusula.churn import action_lists, contact_events

    today = date(2026, 10, 15)
    # Free'ye geçtiği gün Re-Co yapmadığı gün: kayıp o aya yazılır.
    info = {"name": "F", "owner": None, "sales": [], "pre": date(2025, 12, 5), "paket": "free",
            "free_since": date(2026, 9, 2)}
    assert contact_events(info, today) == [
        {"vade": date(2026, 9, 2), "sonuc": "kaybedildi", "geri_kazanildi": False, "free": True}
    ]
    assert action_lists({"f": info}, today)["kaybedilen"][0]["gecen_gun"] == 43
    # Free'den sonra abonelik satışı varsa paket eskimiş: yok sayılır.
    stale = {"sales": [(date(2026, 5, 1), "Rexven-Premium")], "paket": "Free", "free_since": date(2026, 2, 1)}
    assert contact_events(stale, today)[-1]["sonuc"] == "bekliyor"


def test_free_since_from_timeline() -> None:
    from pusula.ingest.contact_profiles import free_since_from_timeline

    timeline = [
        {"audited_time": "2026-02-26T15:43:16+03:00", "field_history": [{"api_name": "Paket", "_value": {"new": "free", "old": None}}]},
        {"audited_time": "2026-02-23T10:33:16+03:00", "field_history": [{"api_name": "Paket", "_value": {"new": None, "old": "premium"}}]},
        {"audited_time": "2025-05-01T10:00:00+03:00", "field_history": [{"api_name": "Paket", "_value": {"new": "Free", "old": None}}]},
        {"audited_time": "2026-03-01T10:00:00+03:00", "field_history": [{"api_name": "Owner", "_value": {"new": "x"}}]},
    ]
    # Premium'dan çıkış günü (boşa çekildi), sonraki free yazımı değil.
    assert free_since_from_timeline(timeline) == date(2026, 2, 23)
    assert free_since_from_timeline([]) is None
    # free → Freemium ara değişikliği çıkış gününü kaydırmaz.
    moves = [{"audited_time": t, "field_history": [{"api_name": "Paket", "_value": {"old": o, "new": n}}]}
             for t, o, n in [("2026-03-01T10:00:00+03:00", "Premium", "free"), ("2026-05-01T10:00:00+03:00", "free", "Freemium")]]
    assert free_since_from_timeline(moves) == date(2026, 3, 1)


def test_only_premium_plus_are_active() -> None:
    from pusula.churn import contact_events, is_active, is_free

    today = date(2026, 10, 15)
    assert is_active("premium") and is_active("Plus") and is_active("Elite")
    assert is_free("Inactive") and is_free("Freemium") and not is_free(None) and not is_free("Premium")
    lapsed = {"sales": [(date(2025, 8, 1), "Rexven-Premium")]}
    # Zoho'da hâlâ Premium: vadesi geçse de yeniledi.
    assert contact_events({**lapsed, "paket": "Premium"}, today)[-1]["sonuc"] == "yeniledi"
    # Paket boş: satış tarihine göre (kaybedildi).
    assert contact_events({**lapsed, "paket": None}, today)[-1]["sonuc"] == "kaybedildi"
    # Inactive, vadeden (1 Ağustos) sonra çekilmiş: kayıp vade gününe (CRM geç güncellendi).
    out = contact_events({**lapsed, "paket": "Inactive", "free_since": date(2026, 9, 1)}, today)
    assert out[-1] == {"vade": date(2026, 8, 1), "sonuc": "kaybedildi", "geri_kazanildi": False, "free": True}


def test_emptied_package_is_free() -> None:
    from pusula.churn import contact_events
    from pusula.ingest.contact_profiles import free_since_from_timeline

    today = date(2026, 10, 15)
    # Premium'dan boşa çekilen paket free: boşaltıldığı gün kaybedildi.
    timeline = [{"audited_time": "2026-07-16T10:00:00+03:00",
                 "field_history": [{"api_name": "Paket", "_value": {"new": None, "old": "Premium"}}]},
                {"audited_time": "2026-02-25T10:00:00+03:00",
                 "field_history": [{"api_name": "Paket", "_value": {"new": "Premium", "old": None}}]}]
    since = free_since_from_timeline(timeline)
    assert since == date(2026, 7, 16)
    sold = {"sales": [(date(2025, 10, 10), "Rexven-Premium")], "paket": None}
    assert contact_events({**sold, "free_since": since}, today)[-1] == {
        "vade": date(2026, 7, 16), "sonuc": "kaybedildi", "geri_kazanildi": False, "free": True}
    # Hiç paket girilmemiş yeni satış: tarihe göre bekliyor.
    new = {"sales": [(date(2026, 9, 1), "Rexven-Premium")], "paket": None, "free_since": None}
    assert contact_events(new, today)[-1]["sonuc"] == "bekliyor"


def test_paid_and_full_churn_split() -> None:
    from pusula.churn import lost_state, monthly_churn, period_churn, sale_amount

    lost = {"sonuc": "kaybedildi", "geri_kazanildi": False, "vade": date(2026, 9, 1)}
    # Ücretsiz pakette satışa devam eden: ücretli churn ama tam churn değil.
    assert lost_state({"paket": "free", "son1": 40}, lost) == "ucretsiz"
    assert lost_state({"paket": None, "son1": 3}, lost) == "ucretsiz"
    # Satışı olmayan ya da Inactive: tamamen gitti.
    assert lost_state({"paket": "Freemium", "son1": 0}, lost) == "tamamen"
    assert lost_state({"paket": "Inactive", "son1": 90}, lost) == "tamamen"
    assert lost_state({"paket": "free", "son1": 5}, {**lost, "geri_kazanildi": True}) == "geri_kazanildi"
    info = {"amounts": [(date(2025, 3, 1), 30000.0), (date(2025, 9, 1), 44000.0)]}
    assert sale_amount(info, date(2026, 9, 1)) == 44000.0 and sale_amount(info, date(2025, 1, 1)) == 0.0
    today = date(2026, 10, 15)
    ev = [
        {**lost, "durum": "ucretsiz", "tutar": 44000.0},
        {**lost, "durum": "tamamen", "tutar": 40000.0},
        {"sonuc": "yeniledi", "vade": date(2026, 9, 5)},
        {"sonuc": "yeniledi", "vade": date(2026, 9, 9)},
    ]
    sep = next(r for r in monthly_churn(ev, today) if r["ay"] == date(2026, 9, 1))
    assert (sep["kaybedildi"], sep["ucretsiz"], sep["tamamen"], sep["churn"], sep["tam_churn"]) == (2, 1, 1, 50.0, 25.0)
    assert sep["kayip_ciro"] == 84000.0
    p = period_churn([sep])
    assert (p["churn"], p["tam_churn"], p["yenileme"], p["kayip_ciro"]) == (50.0, 25.0, 50.0, 84000.0)


def test_early_exit_keeps_switch_day() -> None:
    from pusula.churn import contact_events

    # Vadeden (1 Ağustos 2026) önce free'ye çekilmiş: erken çıkış, geçiş günü.
    info = {"sales": [(date(2025, 8, 1), "Rexven-Premium")], "paket": "free", "free_since": date(2026, 3, 10)}
    assert contact_events(info, date(2026, 10, 15))[-1]["vade"] == date(2026, 3, 10)


def test_measure_start_drops_unobservable_months():
    # Ekim 2026 öncesi vadeler (yenilemeyen CRM öncesi müşteri görünmez) tabloya girmez.
    today = date(2026, 12, 4)
    ev = [{"sonuc": "yeniledi", "vade": date(2026, 6, 5)}, {"sonuc": "kaybedildi", "vade": date(2026, 10, 9)}]
    rows = monthly_churn(ev, today, since=MEASURE_START)
    assert rows[0]["ay"] == date(2026, 10, 1)
    assert sum(r["yeniledi"] for r in rows) == 0 and rows[0]["churn"] == 100.0


def test_name_key_matches_turkish_and_spacing() -> None:
    from pusula.churn import name_key

    assert name_key("  Şükrü  ÖZTÜRK ") == name_key("sukru ozturk")
    assert name_key("İbrahim Işık") == "ibrahim isik"


def test_after_churn_margin_extra_over_premium_vs_subscription() -> None:
    from pusula.churn import after_churn_margin

    end = date(2026, 12, 10)
    vade = date(2026, 11, 10)  # 30 gün önce ≈ 1 ay
    lost = [
        # Kayıptan sonra maliyet 1000 $, satış 1250 $ (%25 marj): fazla = 1250 − 1100 = 150 $.
        {"contact_id": "a", "musteri": "A", "sahip": None, "vade": vade, "tutar": 12000, "seller_ids": [1]},
        # Kayıptan sonra hâlâ %10 marjla alıyor: premium fiyatında.
        {"contact_id": "b", "musteri": "B", "sahip": None, "vade": vade, "tutar": 24000, "seller_ids": [2]},
        {"contact_id": "c", "musteri": "C", "sahip": None, "vade": vade, "tutar": 12000, "seller_ids": []},
    ]
    orders = {
        1: [(date(2026, 11, 1), 110.0, 100.0, 3), (date(2026, 12, 1), 1250.0, 1000.0, 10)],
        2: [(date(2026, 12, 5), 1100.0, 1000.0, 8)],
    }
    out = after_churn_margin(lost, orders, try_per_usd=10.0, end=end)
    rows = {r["contact_id"]: r for r in out["satirlar"]}
    a = rows["a"]
    assert (a["siparis_once"], a["marj_once"], a["siparis"], a["marj_orani"]) == (3, 10.0, 10, 25.0)
    assert a["fazla"] == 1500 and a["abonelik_ay"] == 1000
    assert a["fazla_ay"] == round(1500 / (30 / 30.4)) and a["net_ay"] > 0
    assert not a["premium_fiyat"] and rows["b"]["premium_fiyat"] and rows["b"]["fazla"] == 0
    assert rows["c"]["eslesti"] is False and "net_ay" not in rows["c"]
    assert (out["musteri"], out["eslesen"], out["gonderen"], out["olculen"]) == (3, 2, 2, 2)
    assert out["abonelik_ay"] == 3000 and out["kazandiran"] == 1 and out["premium_fiyat"] == 1


def test_after_churn_margin_recent_loss_not_monthly() -> None:
    from pusula.churn import after_churn_margin

    end = date(2026, 12, 10)
    lost = [{"contact_id": "a", "musteri": "A", "sahip": None, "vade": date(2026, 12, 1), "tutar": 12000, "seller_ids": [1]}]
    out = after_churn_margin(lost, {1: [(date(2026, 12, 5), 130.0, 100.0, 1)]}, 10.0, end)
    r = out["satirlar"][0]
    assert r["fazla"] == 200 and r["net_ay"] is None and out["olculen"] == 0 and out["karsilama"] is None


def test_price_alert_text_lists_customers() -> None:
    from pusula.churn import price_alert_text

    rows = [{"contact_id": "9", "musteri": "A B", "sahip": "Burcu Özkan", "vade": date(2026, 10, 14), "siparis_son": 40, "marj_son": 11.2}]
    text = price_alert_text(rows, "https://panel")
    assert text.startswith("*1 eski abone hâlâ premium fiyatından")
    assert "[A B](https://crm.zoho.com/crm/tab/Contacts/9) · Burcu Özkan · paket bitti 14.10 · son 30 gün 40 sipariş, marj %11.2" in text
    assert text.endswith("[Elde tutma › Churn](https://panel/#/elde-tutma)")
