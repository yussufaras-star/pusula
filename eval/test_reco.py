"""Re-Co analizi: gruplar ve iş listesi önceliği (saf)."""

from datetime import date

from pusula.ingest.contact_profiles import row_from_record
from pusula.reco import priority, segment, summarize

TODAY = date(2026, 10, 13)


def row(cid: str, son1: int | None, reco_n: int, bit: date | None, ciro: float = 0.0) -> dict:
    return {"contact_id": cid, "full_name": cid, "owner_name": "Nihat Kemer", "paket": "Premium",
            "abonelik_bit": bit, "son1_satis": son1, "toplam_satis": son1, "reco_n": reco_n, "reco_ciro": ciro}


def test_segments_follow_manager_definitions() -> None:
    assert segment(12, False) == "satiyor_yenilememis"
    assert segment(12, True) == "satiyor_yenilemis"
    assert segment(0, True) == "satmiyor"
    assert segment(None, False) == "satmiyor"


def test_priority_puts_renewal_window_first() -> None:
    rows = [
        row("uzak", 50, 0, date(2027, 6, 1)),
        row("yakinda", 50, 0, date(2026, 10, 20)),
        row("yeni_bitti", 50, 0, date(2026, 10, 1)),
        row("tarihsiz", 50, 0, None),
        row("eski_bitti", 50, 0, date(2026, 3, 1)),
    ]
    out = summarize(rows, TODAY)
    assert [x["contact_id"] for x in out["liste"]] == ["yakinda", "yeni_bitti", "eski_bitti", "uzak", "tarihsiz"]
    assert out["liste"][0]["gun"] == 7
    assert priority(None, TODAY) == (2, 0, 0)


def test_summary_counts() -> None:
    rows = [
        row("a", 10, 0, date(2026, 10, 30)),
        row("b", 30, 1, date(2027, 10, 1), 15000.0),
        row("c", 0, 0, date(2026, 9, 1)),
        row("d", None, 1, None, 9000.0),
    ]
    seg = {s["key"]: s for s in summarize(rows, TODAY)["segments"]}
    assert seg["satiyor_yenilememis"]["musteri"] == 1 and seg["satiyor_yenilememis"]["bitis_30"] == 1
    assert seg["satiyor_yenilemis"]["reco_ciro"] == 15000.0 and seg["satiyor_yenilemis"]["medyan_son1"] == 30
    assert seg["satmiyor"]["musteri"] == 2 and seg["satmiyor"]["abonelik_bitmis"] == 1
    assert seg["satmiyor"]["abonelik_yok"] == 1 and seg["satmiyor"]["reco_satis"] == 1


def test_contact_row_parsing() -> None:
    rec = {"id": 5, "Full_Name": " Ali Veli ", "Owner": {"id": "9", "name": "Nihat Kemer"}, "Paket": "Premium",
           "Abonelik_Biti": "2027-01-31", "Son_1_Y_ll_k_Sat": 120, "Total_Sat": 300}
    r = row_from_record(rec)
    assert r[:4] == ("5", "Ali Veli", "9", "Nihat Kemer")
    assert r[6] == date(2027, 1, 31) and r[7] == 120 and r[8] == 300


def test_tarih_araligi_ve_grup_listesi() -> None:
    rows = [
        row("ekim", 50, 0, date(2026, 10, 25)),
        row("kasim", 50, 0, date(2026, 11, 10)),
        row("eylul", 50, 0, date(2026, 9, 20)),
        row("tarihsiz", 50, 0, None),
        row("yenilemis", 50, 1, date(2026, 10, 15)),
    ]
    out = summarize(rows, TODAY, bit_from=date(2026, 9, 1), bit_to=date(2026, 10, 31))
    # Aralıkta biten, bitiş tarihine göre; tarihsiz ve aralık dışı yok.
    assert [x["contact_id"] for x in out["liste"]] == ["eylul", "ekim"]
    assert out["liste_toplam"] == 2 and out["liste_grup"] == "satiyor_yenilememis"
    other = summarize(rows, TODAY, "satiyor_yenilemis", bit_from=date(2026, 10, 1))
    assert [x["contact_id"] for x in other["liste"]] == ["yenilemis"]
    # Özet tablo filtreden etkilenmez.
    assert {s["key"]: s["musteri"] for s in out["segments"]}["satiyor_yenilememis"] == 4



# Örnek fiyatlar (gerçek kademeler veritabanında).
TIERS = [{"ust": 100, "indirim": 50, "tutar": 1000}, {"ust": 500, "indirim": 25, "tutar": 2000}]
MARKUP = {"freemium": 0.3, "plus": 0.2, "premium": 0.1}


def test_renewal_offer_tiers() -> None:
    from pusula.reco import renewal_offer

    assert renewal_offer(None, TIERS) == {"indirim": 50, "tutar": 1000}
    assert renewal_offer(100, TIERS) == {"indirim": 50, "tutar": 1000}
    assert renewal_offer(101, TIERS) == {"indirim": 25, "tutar": 2000}
    assert renewal_offer(501, TIERS) is None


def test_premium_advantage_annualizes_short_data() -> None:
    from pusula.reco import premium_advantage

    # 1.000 $ maliyet 73 günde → yılda 5.000 $; kur 40 → 200.000 TL üretim.
    out = premium_advantage(1000.0, 73, 40.0, MARKUP)
    assert out == {"uretim": 200000, "freemium_fark": 40000, "plus_fark": 20000}
    assert premium_advantage(1000.0, 400, 40.0, MARKUP)["uretim"] == 40000
    assert premium_advantage(0.0, 73, 40.0, MARKUP) is None


def test_validate_pricing_sorts_and_rejects() -> None:
    import pytest

    from pusula.reco import validate_pricing

    out = validate_pricing({"tiers": list(reversed(TIERS)), "markup": MARKUP})
    assert [t["ust"] for t in out["tiers"]] == [100, 500]
    with pytest.raises(ValueError):
        validate_pricing({"tiers": [], "markup": MARKUP})
    with pytest.raises(ValueError):
        validate_pricing({"tiers": TIERS, "markup": {"freemium": 0.1, "plus": 0.2, "premium": 0.1}})
    with pytest.raises(ValueError):
        validate_pricing({"tiers": TIERS + [{"ust": 100, "indirim": 1, "tutar": 5}], "markup": MARKUP})
