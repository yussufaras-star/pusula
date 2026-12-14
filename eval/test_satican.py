"""SatıCan: beyin talimatı, deneme görüşmesi denetimi, dersler, karne ve yetki."""

from datetime import datetime

import pytest

from pusula import conversations, panel_perms, satican
from pusula.metrics import TZ

TRANSCRIPT = "Temsilci: Merhaba, Rexven'den Can ben. Amazon hedefinizi konuşabilir miyiz?\nMüşteri: Çok pahalı geldi açıkçası."


def blank(schema):
    """Şemanın zorunlu alanlarını boş ama geçerli değerlerle doldurur."""
    kind = schema.get("type")
    if "enum" in schema:
        return schema["enum"][0]
    if kind == "object":
        return {k: blank(schema["properties"][k]) for k in schema.get("required", [])}
    return {"array": [], "string": "", "boolean": False, "integer": 0, "number": 0}[kind]


def analysis(**over):
    base = blank(conversations.ANALYSIS_SCHEMA)
    base |= {
        "analiz_edilebilir": True,
        "ozet": "Fiyat itirazı karşılanmadı.",
        "sonar": [
            {"kod": "B01", "puan": 4, "alinti": "Rexven'den Can ben", "dogrusu": ""},
            {"kod": "B18", "puan": 1, "alinti": "Çok pahalı geldi", "dogrusu": "Önce fiyatın neye göre pahalı geldiğini sor."},
        ],
        "guclu": [],
        "gelisim": [],
        "sonraki_adim": {"var": False, "tarih_net": False, "aciklama": ""},
        "riskler": [],
    }
    base.update(over)
    return base


def test_brain_only_approved_and_rules():
    rows = [
        {"section": "fiyat", "title": "Premium", "body": "Onaylı fiyat bilgisi", "status": "onayli"},
        {"section": "fiyat", "title": "Taslak", "body": "Onaysız bilgi", "status": "taslak"},
    ]
    text = satican.brain_text(rows)
    assert "Onaylı fiyat bilgisi" in text and "Onaysız bilgi" not in text
    assert "yapay zekâ" in text and "uydurma" in text
    assert "B41" in text  # SONAR-41 oyun kitabı


def test_live_numbers_in_brain():
    assert [satican.spoken(n) for n in (1042, 717654, 1082443, 129473, 762)] == ["1.000", "710 bin", "1 milyon", "120 bin", "762"]
    text = satican.brain_text([], {"aktif_satici": 1042, "adet_12ay": 717654, "adet_toplam": 1082443,
                                   "satici_30g": 762, "siparis_30g": 129473})
    assert "Aktif satıcı: 1.000 üzerinde (tam 1042" in text
    assert "710 bin adet" in text and "762 üye" in text
    assert "canlı rakamlar" not in satican.brain_text([], {})


def test_draft_lessons_from_bugs():
    lessons = satican.draft_lessons({"sonar": [
        {"kod": "B18", "puan": 1, "alinti": "Çok pahalı", "dogrusu": "Neye göre pahalı, sor."},
        {"kod": "B01", "puan": 4, "alinti": "x", "dogrusu": ""},
        {"kod": "B02", "puan": 2, "alinti": "", "dogrusu": ""},
    ]})
    assert len(lessons) == 1
    assert lessons[0]["title"].startswith("B18")
    assert "Yanlış" in lessons[0]["body"] and "Doğrusu" in lessons[0]["body"]


def test_prepare_scores_and_rejects_invented_quotes():
    ready = satican.prepare("fiyat_soku", TRANSCRIPT, analysis())
    assert ready["score"] == 2.5
    assert len(ready["lessons"]) == 1
    bad = analysis(sonar=[{"kod": "B01", "puan": 4, "alinti": "transkriptte olmayan cümle", "dogrusu": ""}])
    with pytest.raises(ValueError, match="transkriptte yok"):
        satican.prepare("fiyat_soku", TRANSCRIPT, bad)
    with pytest.raises(ValueError, match="müşteri tipi"):
        satican.prepare("yok", TRANSCRIPT, analysis())


def test_report_by_persona():
    t = datetime(2026, 12, 14, 10, tzinfo=TZ)
    sessions = [
        {"persona": "fiyat_soku", "score": 2.0, "created_at": t},
        {"persona": "fiyat_soku", "score": 4.0, "created_at": t.replace(hour=11)},
    ]
    knowledge = [{"section": "ders", "status": "taslak"}, {"section": "urun", "status": "onayli"}]
    r = satican.report(sessions, knowledge)
    fiyat = next(p for p in r["personas"] if p["key"] == "fiyat_soku")
    assert fiyat == {"key": "fiyat_soku", "ad": "Fiyat şoku", "count": 2, "last": 4.0, "avg": 3.0}
    assert r["avg"] == 3.0 and r["pending_lessons"] == 1 and r["approved"] == 1


def test_satican_tab_admin_only():
    assert panel_perms.SATICAN in panel_perms.SALES
    assert panel_perms.SATICAN not in panel_perms.REP_TABS
