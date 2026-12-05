"""Yaşam döngüsü mailleri: abonelik dönemi, adım günü, kaçırılan gün ve tekrar."""

from datetime import date

from pusula.mail_lifecycle import describe, due, open_periods, upcoming

TODAY = date(2026, 12, 5)


def _step(id_: int, anchor: str, days: int, **kw):
    return {"id": id_, "name": f"adım {id_}", "anchor": anchor, "days": days, "audience": "hepsi",
            "owner_name": None, "template_id": "123456", "active": True, **kw}


def _contacts():
    return {
        # Yeni müşteri: 5 Aralık'ta Premium aldı.
        "1": {"name": "Yeni", "owner": "Nihat Kemer", "sales": [(date(2026, 12, 5), "Rexven-Premium")], "pre": None},
        # 6 Ocak 2026 başlangıçlı: bitişe 32 gün.
        "2": {"name": "Bitecek", "owner": "Burcu Özkan", "sales": [(date(2026, 1, 6), "Rexven-Plus")], "pre": None},
        # Erken yenileyen: dönem yeni satıştan başlar, eski bitiş sayılmaz.
        "3": {"name": "Yeniledi", "owner": "Nihat Kemer",
              "sales": [(date(2026, 1, 4), "Rexven-Premium"), (date(2026, 11, 20), "Re-Co-Premium")], "pre": None},
        # Paketi free'ye çekilmiş: dönem kapalı.
        "4": {"name": "Free", "owner": "Nihat Kemer", "sales": [(date(2026, 6, 1), "Rexven-Premium")],
              "pre": None, "paket": "free"},
        # Süresi dolmuş, yenilememiş.
        "5": {"name": "Kayıp", "owner": "Nihat Kemer", "sales": [(date(2025, 11, 1), "Rexven-Premium")], "pre": None},
    }


def test_open_periods_follow_churn_rules() -> None:
    periods = {p["contact_id"]: p for p in open_periods(_contacts(), TODAY)}
    assert set(periods) == {"1", "2", "3"}
    assert periods["1"]["start"] == date(2026, 12, 5) and periods["1"]["yeni"]
    assert periods["2"]["end"] == date(2027, 1, 6)
    assert periods["3"]["start"] == date(2026, 11, 20) and not periods["3"]["yeni"]


def test_due_onboarding_and_renewal_offer() -> None:
    periods = open_periods(_contacts(), TODAY)
    onboarding = _step(1, "baslangic", 0, audience="yeni")
    offer = _step(2, "bitis", 30)
    got = {(s["id"], p["contact_id"]) for s, p in due([onboarding, offer], periods, TODAY, set())}
    # Yenileyen (3) onboarding almaz; Bitecek'in 30-gün günü 7 Aralık, henüz değil.
    assert got == {(1, "1")}
    later = {(s["id"], p["contact_id"]) for s, p in due([onboarding, offer], periods, date(2026, 12, 7), set())}
    assert (2, "2") in later


def test_missed_day_within_grace_then_never_again() -> None:
    periods = open_periods(_contacts(), TODAY)
    offer = _step(2, "bitis", 30)
    assert due([offer], periods, date(2026, 12, 14), set())  # 7 gün geç: yine gider
    assert not due([offer], periods, date(2026, 12, 15), set())  # daha eskisi gitmez
    sent = {(2, "2", date(2027, 1, 6))}
    assert not due([offer], periods, date(2026, 12, 8), sent)  # dönemde bir kez


def test_owner_filter_inactive_and_preview() -> None:
    periods = open_periods(_contacts(), TODAY)
    checkin = _step(3, "baslangic", 15, owner_name="Nihat Kemer")
    assert not due([{**checkin, "active": False}], periods, date(2026, 12, 20), set())
    coming = upcoming([checkin], periods, TODAY, days=30)[3]
    # 1: 20 Aralık; 3 (Re-Co 20 Kas): 5 Aralık. Burcu'nun müşterisi yok.
    assert [r["contact_id"] for r in coming] == ["3", "1"]
    assert describe(checkin) == "başlangıçtan 15 gün sonra"
    assert describe(_step(4, "bitis", 0)) == "abonelik bittiği gün"
