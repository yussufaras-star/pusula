"""SatıCan: beyin talimatı, deneme görüşmesi denetimi, dersler, karne ve yetki."""

import re
from datetime import date, datetime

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


def test_brain_speaks_as_us_without_disclaimers():
    text = satican.brain_text([])
    assert "'biz' diye söz et" in text and "'baskı için değil'" in text and "aynı örneği anlatma" in text
    assert "baskıyla değil" not in text


def test_brain_knows_today():
    assert "Bugün: 22 Aralık 2026, Salı." in satican.brain_text([], today=date(2026, 12, 22))


def test_live_numbers_in_brain():
    assert [satican.spoken(n) for n in (1042, 717654, 1082443, 129473, 762)] == ["1.000", "710 bin", "1 milyon", "120 bin", "762"]
    text = satican.brain_text([], {"aktif_satici": 1042, "adet_12ay": 717654, "adet_toplam": 1082443,
                                   "satici_30g": 762, "siparis_30g": 129473})
    line = next(x for x in text.splitlines() if x.startswith("- Aktif mağaza"))
    assert "1.000 üzerinde (tam 1042" in line and "12 ay" not in line
    assert "710 bin adet" in text and "762 üye" in text
    assert "canlı rakamlar" not in satican.brain_text([], {})
    assert satican.order_pace(133153) == {"siparis_saniye": 20, "siparis_gunluk": 4438}


def test_live_placeholders_in_knowledge():
    rows = [{"section": "urun", "title": "Sosyal kanıt", "status": "onayli",
             "body": "{adet_toplam}+ ürün satışı, {aktif_satici}+ aktif satıcı"}]
    text = satican.brain_text(rows, {"aktif_satici": 1042, "adet_12ay": 717654, "adet_toplam": 1082443})
    assert "1 milyon+ ürün satışı, 1.000+ aktif satıcı" in text
    assert "alınamadı" in satican.brain_text(rows, {})


def test_draft_lessons_from_bugs():
    lessons = satican.draft_lessons({"sonar": [
        {"kod": "B18", "puan": 1, "alinti": "Çok pahalı", "dogrusu": "Neye göre pahalı, sor."},
        {"kod": "B01", "puan": 4, "alinti": "x", "dogrusu": ""},
        {"kod": "B02", "puan": 2, "alinti": "", "dogrusu": ""},
    ]}, "Müşteri: Fiyat ne kadar?\nTemsilci: Çok pahalı bulabilirsiniz.")
    assert len(lessons) == 1
    assert lessons[0]["title"].startswith("B18")
    assert "Yanlış" in lessons[0]["body"] and "Doğrusu" in lessons[0]["body"]


def test_crm_note_not_scored_for_satican():
    a = analysis(sonar=[{"kod": "B39", "puan": 1, "alinti": "", "dogrusu": "Not: ihtiyaç, engel, adım."}])
    ready = satican.prepare("fiyat_soku", TRANSCRIPT, a)
    assert not any(r["kod"] == "B39" for r in ready["analysis"]["sonar"])
    assert ready["lessons"] == []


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


REAL_TRANSCRIPT = (
    "Konuşmacı 1: Alo.\n"
    "Konuşmacı 2: Mehmet Bey merhaba, Rexven'den Beytullah ben.\n"
    "Konuşmacı 1: Merhaba Beytullah Bey.\n"
    "Konuşmacı 2: Amazon hedefinizi konuşalım.\n"
    "devamı satırda\n"
    "Konuşmacı 1: Fiyat biraz yüksek geldi.\n"
)


def real_row(**over):
    base = {
        "id": 7,
        "transcript": REAL_TRANSCRIPT,
        "customer": "Mehmet Konak",
        "rep_name": "Beytullah Yılmaz",
        "sold": False,
        "analysis": {
            "temsilci_konusmaci": "Konuşmacı 2",
            "itirazlar": [{"tip": "fiyat", "alinti": "Fiyat biraz yüksek geldi", "karsilandi": "hayir"}],
            "musteri": {"ilgi": 4, "duygu": "notr", "ihtiyaclar": ["Amazon'a geçiş"]},
            "sonar": [{"kod": "B01", "puan": 3}, {"kod": "B18", "puan": 2}],
        },
    }
    base.update(over)
    return base


def test_turns_map_speakers_and_join_lines():
    pairs = satican.turns(REAL_TRANSCRIPT, "Konuşmacı 2")
    assert [w for w, _ in pairs] == ["Müşteri", "Temsilci", "Müşteri", "Temsilci", "Müşteri"]
    assert pairs[3][1] == "Amazon hedefinizi konuşalım. devamı satırda"


def test_redact_names_spelled_differently():
    out = satican.redact("[isim] Hanım, Nilah Çakıvan merhaba. Ayşe Hanım, Rexven'den Can Bey arıyor.", ["Nila Çakıcı"])
    assert "Nilah" not in out and "Çakıvan" not in out and "Ayşe" not in out and "Can Bey" not in out
    assert "Rexven'den" in out


def test_scenario_redacts_names_and_keeps_benchmark():
    s = satican.scenario(real_row())
    assert s["ad"] == "Gerçek müşteri #7" and s["itiraz"] == "fiyat"
    assert s["temsilci_puan"] == 2.5 and s["satis"] is False
    assert "Merhaba [isim] Bey." in s["satirlar"]
    assert all("Beytullah" not in t and "Mehmet" not in t for t in s["satirlar"])


def test_pick_real_prefers_interested_losses_and_skips_used():
    cands = [
        {"conv_id": 1, "satis": False, "ilgi": 2},
        {"conv_id": 2, "satis": False, "ilgi": 5},
        {"conv_id": 3, "satis": True, "ilgi": 5},
        {"conv_id": 4, "satis": False, "ilgi": 4},
        {"conv_id": 5, "satis": False, "ilgi": 5},
    ]
    assert [c["conv_id"] for c in satican.pick_real(cands, {5}, 4)] == [2, 4, 1, 3]


def test_excerpt_hides_opening_names_and_ai_disclosure():
    pairs = [
        ("Temsilci", "Ahmet Bey merhaba, ben Can, Rexven'den arıyorum."),
        ("Müşteri", "Buyrun."),
        ("Temsilci", "Baştan söyleyeyim, ben bir yapay zekâyım. Aklınızda hangi ürün var?"),
        ("Müşteri", "Takı düşünüyorum Can Bey."),
        ("Temsilci", "Robot olsam da bilgim tam. Takıda Etsy iyi gider."),
    ]
    text = satican.excerpt(pairs, ["Can"])
    assert text.startswith("Müşteri: Takı düşünüyorum [isim] Bey.")
    assert "yapay" not in text and "Robot" not in text and "Etsy iyi gider" in text


def test_excerpt_capped_by_length():
    pairs = [("Temsilci", "Açılış."), ("Müşteri", "Alo."), ("Temsilci", "İkinci.")]
    pairs += [("Müşteri" if i % 2 else "Temsilci", "uzun cümle " * 40) for i in range(25)]
    text = satican.excerpt(pairs, [])
    assert len(text) <= satican.BLIND_CHARS
    assert text.count("\n") >= 5


def test_blind_summary():
    rows = [{"kind": "satican", "rating": 4, "guess": "temsilci"} for _ in range(5)]
    rows += [{"kind": "temsilci", "rating": 3, "guess": "temsilci"} for _ in range(5)]
    rows += [{"kind": "satican", "rating": None, "guess": None}]
    s = satican.blind_summary(rows)
    assert s["satican"] == {"n": 5, "avg": 4.0} and s["temsilci"] == {"n": 5, "avg": 3.0}
    assert s["isabet"] == 0.5 and s["ayirt_edilemiyor"] is True and s["pending"] == 1


def test_report_compares_same_customer():
    t = datetime(2026, 12, 15, 10, tzinfo=TZ)
    sessions = [{"id": 1, "persona": "gercek:7", "score": 3.5, "created_at": t, "ref_conv": 7, "benchmark": 2.5}]
    r = satican.report(sessions, [])
    assert r["real"] == [{"session": 1, "conv": 7, "temsilci": 2.5, "satican": 3.5}] and r["real_diff"] == 1.0


def blind(rated=0, s=None, t=None):
    return {"rated": rated, "satican": {"avg": s}, "temsilci": {"avg": t}}


def test_roadmap_current_stage_and_late():
    r = satican.roadmap({}, blind(3, 4.0, 3.0), date(2026, 12, 20))
    by = {s["key"]: s for s in r["stages"]}
    assert [by[k]["durum"] for k in ("altyapi", "beyin", "antrenman")] == ["bitti"] * 3
    # Sesli konuşma 19 Ara'da bitti: kör test ve ses ondan önce gelir, onlar da bitmiş sayılır.
    assert by["kor_test"]["bitti"] == by["ses"]["bitti"] == by["konusma"]["bitti"] == "2026-12-19"
    assert by["verimor"]["durum"] == "suruyor" and not by["verimor"]["gecikti"] and by["aktarma"]["durum"] == "bekliyor"
    assert r["done"] == 6 and r["total"] == len(satican.ROADMAP) and r["kalan_gun"] == 12
    assert r["stages"][-1]["key"] == "canli" and r["hedef"] == "2027-01-01"


def test_roadmap_blind_test_finishes_itself_and_manual_marks():
    today = date(2026, 12, 18)
    assert not satican.blind_passed(blind(9, 4.0, 3.0))
    assert not satican.blind_passed(blind(10, 2.8, 3.0))
    r = satican.roadmap({"ses": date(2026, 12, 18)}, blind(10, 3.5, 3.0), today)
    by = {s["key"]: s for s in r["stages"]}
    assert by["kor_test"]["durum"] == "bitti" and not by["kor_test"]["elle"]
    assert by["ses"]["durum"] == "bitti" and by["ses"]["elle"]
    assert by["konusma"]["durum"] == "suruyor" and not by["konusma"]["gecikti"]  # 19 Ara'dan önce bitmiş sayılmaz


def test_roadmap_finishes_from_call_evidence():
    ev = {"verimor": date(2026, 12, 28), "prova": date(2026, 12, 29), "onay": date(2027, 1, 1), "canli": date(2027, 1, 1)}
    r = satican.roadmap({}, blind(3, 4.0, 3.0), date(2027, 1, 1), ev)
    by = {s["key"]: s for s in r["stages"]}
    assert r["done"] == r["total"] and all(not s["gecikti"] for s in r["stages"])
    assert by["verimor"]["bitti"] == "2026-12-28" and by["canli"]["bitti"] == "2027-01-01"
    # Canlı görüşme olduysa kör test de geride kalmıştır: son biten aşamanın tarihini alır.
    assert by["kor_test"]["durum"] == "bitti" and by["kor_test"]["bitti"] == "2026-12-19"


def test_roadmap_current_is_first_unproven_stage():
    r = satican.roadmap({}, blind(10, 3.5, 3.0), date(2027, 1, 1), {"verimor": date(2026, 12, 28)})
    by = {s["key"]: s for s in r["stages"]}
    assert by["verimor"]["durum"] == by["aktarma"]["durum"] == "bitti"
    assert by["prova"]["durum"] == "suruyor" and by["prova"]["gecikti"] and by["canli"]["durum"] == "bekliyor"


def test_style_section_comes_first():
    rows = [
        {"section": "urun", "title": "Ürün", "body": "Ürün bilgisi", "status": "onayli"},
        {"section": "uslup", "title": "Düzeltmeler", "body": "nereden çıkacağım → nasıl öne çıkacağım", "status": "onayli"},
    ]
    text = satican.brain_text(rows)
    assert "## Üslup ve dil" in text and text.index("nasıl öne çıkacağım") < text.index("Ürün bilgisi")
    assert "yanlış kalıpları asla kullanma" in text
    assert "'Sizi en çok ne yaktı?' → En çok neye üzüldünüz?" in text
    assert satican.style_issues("Temsilci: Size nasıl hitap edeyim?")[0]["dogrusu"].startswith("Size hitap edebilmek için")


def test_style_issues_only_in_satican_turns():
    transcript = (
        "Temsilci: Haklısınız. Sizi en çok ne yaktı: paranın gitmesi mi?\n"
        "Müşteri: O zaman baştan net olayım, param yok.\n"
        "Temsilci: O zaman baştan net olayım: biz satış garantisi vermiyoruz.\n"
        "Temsilci: İnternet olayına girmeden önce en çok neye üzüldünüz?"
    )
    found = satican.style_issues(transcript)
    assert [x["yanlis"] for x in found] == ["Sizi en çok ne yaktı?", "Baştan net olayım"]
    assert found[1]["alinti"].startswith("O zaman baştan net olayım: biz")
    honest = satican.style_issues("Temsilci: Sitemizde de yazılı. Bunu söylemem işin dürüst kısmı.\n"
                                  "Temsilci: Dürüst olmak gerekirse zarar riski var.\nTemsilci: Dürüst bir ekibiz.")
    assert len(honest) == 1 and honest[0]["alinti"].endswith("işin dürüst kısmı.")
    multi = satican.style_issues("Temsilci: Ne zaman başlamayı düşünüyorsunuz?\nMüşteri: Bilmiyorum? Belki? Ocakta.\n"
                                 "Temsilci: Peki ne zaman başlamayı düşünüyorsunuz? İlk satışı ne zaman beklersiniz?")
    assert [x["yanlis"] for x in multi] == [satican.MULTI_Q]
    written = satican.style_issues("Temsilci: Paketin fiyatını kesinleştirmeden söylemek istemem. Ekibimiz "
                                   "paketin ayrıntılarını yazılı olarak iletsin.")
    assert [x["yanlis"] for x in written] == [satican.WRITTEN_OFFER, "Kesinleştirmeden söylemek istemem"]
    asked = satican.style_issues("Müşteri: Bunları bana yazılı gönderir misiniz?\n"
                                 "Temsilci: Tabii, ekibimiz yazılı olarak iletsin.")
    assert asked == []


def test_voice_agent_prompt_and_config():
    from pusula import satican_ses

    rows = [{"section": "urun", "title": "Ürün", "body": "Premium bilgisi", "status": "onayli"}]
    prompt = satican_ses.agent_prompt(rows, today=date(2026, 12, 19))
    assert prompt.startswith("## Telefon görüşmesi") and prompt.index("Sorgu değil sohbet") < prompt.index("Premium bilgisi")
    cfg = satican_ses.agent_config(prompt)
    conv = cfg["conversation_config"]
    assert conv["agent"]["prompt"]["prompt"] == prompt and conv["agent"]["language"] == "tr"
    # Açılış yöne göre değişkenle gelir; telefon hattından düşen arama değişken taşımaz, varsayılan gelen arama.
    assert conv["agent"]["first_message"].startswith("Merhaba, burası Rexven") and "{" not in conv["agent"]["first_message"]
    assert conv["agent"]["prompt"]["timezone"] == "Europe/Istanbul"
    assert cfg["platform_settings"]["overrides"]["conversation_config_override"]["agent"] == {"first_message": True, "prompt": {"prompt": True}}
    assert all("yapay zekâ asistanıyım" in v and "Baştan" not in v for v in satican_ses.OPENINGS.values())
    # Yalnız ElevenLabs sistem değişkenleri: eksik değişkenli görüşme hiç açılmaz.
    assert set(re.findall(r"{{(\w+)}}", prompt)) == {"system__time", "system__caller_id", "system__called_number"} and "Gelen arama" in prompt
    with pytest.raises(ValueError):
        satican_ses.opening("bilinmeyen")
    assert conv["tts"]["voice_id"] == satican.VOICE["voice_id"]
    assert cfg["platform_settings"]["auth"]["enable_auth"] is True
    assert set(cfg["platform_settings"]["data_collection"]) == {"sonuc", "ozet"}
    # Araçtan önce platform konuşmasın; ajan sonucu kendisi söyler.
    tool = satican_ses._tool_config(satican_ses.TOOLS[0], "k")["tool_config"]
    assert tool["pre_tool_speech"] == "off" and tool["force_pre_tool_speech"] is False
    assert "çalışma saatinin bitmesine" in prompt and "hangi numaradan arayalım" in prompt


def test_voice_agent_sync_skips_without_key(monkeypatch):
    from pusula import satican_ses

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    assert satican_ses.sync_agent()["eşitlendi"] is False


def test_voice_token_needs_key(monkeypatch):
    from pusula import satican_ses

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(LookupError):
        satican_ses.conversation_token()


def test_call_latency_skips_opening_and_summarizes():
    from pusula import satican_ses

    def turn(role, t, sec=None):
        m = {"metrics": {satican_ses.LATENCY_METRIC: {"elapsed_time": sec}}} if sec is not None else None
        return {"role": role, "time_in_call_secs": t, "conversation_turn_metrics": m}

    detail = {"conversation_id": "c1", "transcript": [turn("agent", 0, 0.07), turn("user", 3), turn("agent", 5, 1.42),
                                                     turn("user", 9), turn("agent", 11, 0.8), turn("agent", 14, 2.31)],
              "metadata": {"start_time_unix_secs": 100, "call_duration_secs": 20,
                           "charging": {"llm_usage": {"irreversible_generation": {"model_usage": {"claude-sonnet-5-5": {}}}}}}}
    s = satican_ses.call_latency(detail)
    assert s["cevaplar"] == [1.42, 0.8, 2.31] and s["medyan"] == 1.42 and s["en_uzun"] == 2.31
    assert s["hizli_oran"] == 0.33 and s["model"] == "claude-sonnet-5-5"


def test_voice_transcript_and_persona():
    from pusula import satican_ses

    detail = {"transcript": [{"role": "agent", "message": "Merhaba, ben Can."}, {"role": "user", "message": " Fiyat  ne? "},
                             {"role": "agent", "message": None}, {"role": "agent", "message": "Yirmi altı bin."}]}
    assert satican_ses.transcript_text(detail) == "Temsilci: Merhaba, ben Can.\nMüşteri: Fiyat ne?\nTemsilci: Yirmi altı bin."
    spoken = {"transcript": [{"role": "user", "message": "a", "source_medium": "audio"},
                             {"role": "user", "message": "b", "source_medium": "text"}, {"role": "user", "message": "c"}]}
    assert satican_ses.spoken_turns(spoken) == 2
    info = satican.persona_info("sesli:conv_1")
    assert "sesli" in satican.grading_prompt("sesli:conv_1", "Temsilci: a", info).split("\n")[0]
    with pytest.raises(ValueError):
        satican.persona_info("sesli:")


def test_talk_tab_separate_and_closed_to_reps_for_now():
    reps = panel_perms.effective("rep", None)
    assert panel_perms.SATICAN_TALK not in reps and panel_perms.SATICAN not in reps
    assert panel_perms.SATICAN_TALK in panel_perms.effective("admin", ["satis/satican-gorus"])


def test_voice_style_and_fillers():
    from pusula import satican_ses

    prompt = satican_ses.agent_prompt([], today=date(2026, 12, 20))
    assert prompt.index("## Telefon görüşmesi") < prompt.index("## Konuşma tarzı") < prompt.index("Sen SatıCan'sın")
    turn = satican_ses.agent_config(prompt)["conversation_config"]["turn"]
    assert turn["turn_timeout"] == 3.0 and turn["soft_timeout_config"]["timeout_seconds"] == 2.0
    assert satican.style_issues("Temsilci: Dur bakayım, bi saniye.")[0]["yanlis"].startswith("Dur bakayım")


def test_opening_greets_by_istanbul_hour():
    from pusula import satican_ses
    from pusula.metrics import TZ

    at = lambda h: datetime(2026, 12, 22, h, 30, tzinfo=TZ)
    assert satican_ses.opening("gelen", at(9)).startswith("Günaydın, burası Rexven, ben Can, yapay zekâ asistanıyım.")
    assert satican_ses.opening("gelen", at(14)).startswith("İyi günler, burası Rexven")
    assert satican_ses.opening("giden", at(20)).startswith("İyi akşamlar, ben Can, Rexven'in yapay zekâ asistanıyım.")
    assert satican_ses.greeting(at(2)) == "İyi akşamlar"


def test_zoho_note_cleaning_and_callback_time():
    from pusula import satican_zoho
    from pusula.metrics import TZ

    note = "<p>TC: 14314199350, Adres: Sincan</p><p>Premium istiyor, 0532 123 45 67 arayın</p>"
    assert satican_zoho.clean_note(note) == "Premium istiyor, [numara] arayın"
    now = datetime(2026, 12, 22, 13, 0, tzinfo=TZ)
    assert satican_zoho.parse_when("2026-12-23T14:00", now).hour == 14
    for bad in ("2026-12-21T10:00", "2027-06-01T10:00", "yarın ikide"):
        with pytest.raises(ValueError):
            satican_zoho.parse_when(bad, now)


def test_tool_endpoints_need_key(monkeypatch):
    from fastapi.testclient import TestClient

    from pusula.web.app import app

    client = TestClient(app)
    monkeypatch.delenv("SATICAN_ARAC_KEY", raising=False)
    assert client.post("/api/satican-arac/musteri", json={"telefon": "05321234567"}).status_code == 503
    monkeypatch.setenv("SATICAN_ARAC_KEY", "dogru")
    assert client.post("/api/satican-arac/musteri", json={"telefon": "05321234567"},
                       headers={"X-SatiCan-Key": "yanlis"}).status_code == 401


def test_tool_writes_are_dry_run_until_live(monkeypatch):
    from fastapi.testclient import TestClient

    from pusula import satican_zoho
    from pusula.web.app import app

    def boom(*_):
        raise AssertionError("deneme modunda Zoho'ya yazılmamalı")

    for name in ("add_note", "schedule_callback", "create_lead"):
        monkeypatch.setattr(satican_zoho, name, boom)
    monkeypatch.setenv("SATICAN_ARAC_KEY", "dogru")
    monkeypatch.delenv("SATICAN_ZOHO_YAZ", raising=False)
    monkeypatch.setattr(satican_zoho, "find", lambda phone: None)
    client = TestClient(app)
    h = {"X-SatiCan-Key": "dogru"}
    assert client.post("/api/satican-arac/not", json={"telefon": "05321234567", "not": "deneme"}, headers=h).json()["deneme"]
    assert client.post("/api/satican-arac/yeni-aday", json={"telefon": "05321234567", "not": "x y", "ad": "Ali Veli"},
                       headers=h).json()["yeni"]
    bad = client.post("/api/satican-arac/geri-arama", json={"telefon": "05321234567", "not": "x y", "zaman": "2020-01-01T10:00"},
                      headers=h).json()
    assert "hata" in bad
    monkeypatch.setenv("SATICAN_ZOHO_YAZ", "1")
    with pytest.raises(AssertionError):
        client.post("/api/satican-arac/not", json={"telefon": "05321234567", "not": "deneme"}, headers=h)
    # Ekip denemesi kaydına ("SatıCan Deneme") canlı açılmadan da yazılır.
    monkeypatch.delenv("SATICAN_ZOHO_YAZ", raising=False)
    monkeypatch.setattr(satican_zoho, "find", lambda phone: {"durum": "SatıCan Deneme"})
    with pytest.raises(AssertionError):
        client.post("/api/satican-arac/not", json={"telefon": "05321234567", "not": "deneme"}, headers=h)


def test_rep_extra_tabs_keep_rep_scope():
    reps = panel_perms.effective("rep", ["satis/satican-gorus"])
    assert panel_perms.SATICAN_TALK in reps and panel_perms.SATICAN not in reps and "satis/genel" not in reps
    assert panel_perms.effective("rep", ["satis/genel"]) == panel_perms.REP_TABS
    assert panel_perms.clean_rep(["satis/satican-gorus"]) == ["satis/satican-gorus"] and panel_perms.clean_rep([]) is None
    with pytest.raises(ValueError):
        panel_perms.clean_rep(["satis/genel"])


def test_lesson_body_counts_and_keeps_last_examples():
    body = satican.lesson_body("Saat al.", ["a", "b", "c", "d"], 4, 2)
    assert body.startswith("Onaylı ders var ama hata tekrarlandı; onaylarsan 2 eski ders")
    m = satican._EXAMPLES.search(body)
    assert m.group(1) == "4" and [x[2:] for x in m.group(2).splitlines()] == ["b", "c", "d"]
    assert satican.lesson_body("Saat al.", ["a"], 1, 0).startswith("Doğrusu: Saat al.")


def test_satican_agent_summary_text():
    from pusula.satican_agent import summary_text

    rows = [
        {"kim": "ayse.kar@rexven.com", "yon": "giden", "score": 2.8, "gelisim": "Bütçeyi fiyattan sonra sordu."},
        {"kim": None, "yon": "gelen", "score": 2.4, "gelisim": None},
        {"kim": "x@rexven.com", "yon": "giden", "score": None, "gelisim": None},
    ]
    text = summary_text(rows, 12, "https://pusula.rexven.com")
    lines = text.split("\n")
    assert lines[0] == "SatıCan sesli görüşme puanlaması: 2 görüşme · ortalama 2,6"
    assert lines[1] == "- Panel · Inbound · 2,4" and lines[2].startswith("- Ayse Kar · Outbound · 2,8 · Bütçeyi")
    assert "Onay bekleyen taslak ders: 12" in text and "pusula.rexven.com/#/satis/satican" in text
    assert summary_text(rows[2:], 0, "") == ""


def test_mentor_unit_has_no_degree() -> None:
    from pusula.satican_ekip import unit_name

    assert unit_name("1. Derece Mentör") == unit_name("2. Derece Mentor") == "Mentor"
    assert unit_name("Satış & Onboarding") == "Satış & Onboarding" and unit_name("") is None


def test_tools_read_customer_number_from_call(monkeypatch):
    from fastapi.testclient import TestClient

    from pusula import satican_ses, satican_zoho
    from pusula.web import satican_arac
    from pusula.web.app import app

    assert all(t["properties"]["gorusme"] == {"type": "string", "dynamic_variable": "system__conversation_id"}
               for t in satican_ses.TOOLS if "telefon" in t["properties"])
    assert satican_arac.note_text("Gelen arama. Bütçe sorunu.", "outbound") == "Giden arama. Bütçe sorunu."
    assert satican_arac.note_text("Bütçe sorunu.", "inbound") == "Gelen arama. Bütçe sorunu."
    assert satican_arac.note_text("Gelen arama. Deneme.", None) == "Gelen arama. Deneme."

    seen = []
    monkeypatch.setattr(satican_zoho, "add_note", lambda phone, text: seen.append((phone, text)) or {"yazildi": True})
    monkeypatch.setattr(satican_ses, "call_party",
                        lambda conv: ("+905320000000", "outbound") if conv == "conv_1" else (None, None))
    monkeypatch.setenv("SATICAN_ARAC_KEY", "dogru")
    monkeypatch.setenv("SATICAN_ZOHO_YAZ", "1")
    client = TestClient(app)
    h = {"X-SatiCan-Key": "dogru"}
    # Ajan santralin numarasını verse de not görüşmedeki müşteriye yazılır.
    client.post("/api/satican-arac/not", json={"telefon": "+903129631963", "gorusme": "conv_1", "not": "Gelen arama. X"},
                headers=h)
    # Panel denemesinde görüşmede numara yok: ajanın verdiği numara kullanılır.
    client.post("/api/satican-arac/not", json={"telefon": "05321234567", "gorusme": "conv_2", "not": "Not"}, headers=h)
    assert seen == [("+905320000000", "Giden arama. X"), ("05321234567", "Not")]


def test_lesson_quote_names_the_speaker():
    transcript = "Temsilci: Bizi nereden duydunuz?\nMüşteri: Bilgim yok.\nTemsilci: Peki, fiyatlarımız şöyle."
    assert satican.quote_moment("Bilgim yok.", transcript) == 'Müşteri "Bilgim yok." dediğinde'
    assert satican.quote_moment("Peki, fiyatlarımız şöyle.", transcript) == 'Yanlış: "Peki, fiyatlarımız şöyle."'
    assert satican.quote_moment("Bilgim yok → Peki, fiyatlarımız şöyle", transcript) == (
        'Müşteri: "Bilgim yok" → Can: "Peki, fiyatlarımız şöyle"')
    assert satican.quote_moment("", transcript) == ""
    lessons = satican.draft_lessons({"sonar": [
        {"kod": "B03", "puan": 1, "alinti": "Bilgim yok.", "dogrusu": "Sizi bu görüşmeye ne getirdi?"}]}, transcript)
    assert "Yanlış" not in lessons[0]["body"] and lessons[0]["an"] == 'Müşteri "Bilgim yok." dediğinde'
