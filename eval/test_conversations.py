"""Görüşme Analizleri: kayıt seçimi, transkript biçimi, haftalık sayılar (veritabanısız)."""

from collections import Counter
from datetime import date, datetime, timezone

from pusula import conversations as cv
from pusula import sonar41
from pusula.metrics import TZ
from pusula.recordings import call_uuid
from pusula.transcribe import _elevenlabs_turns, fix_brand, speaker_lines

UUID = "ba6693bf-e3ad-4682-a6d5-72aae688785d"
T0 = datetime(2026, 10, 14, 15, 0, tzinfo=TZ)


def event(**meta):
    base = {
        "voice_recording_url": f"https://phonebridge.zoho.com/phonebridge/recording/{UUID}?serviceID=892038563",
        "duration_sec": 2053,
        "what_id": {"id": "L1", "name": "İrfan Esen"},
        "call_result": "Sunum Yapıldı",
    }
    base.update(meta)
    return {"id": 7, "rep_id": "r1", "thread_id": "t1", "direction": "outbound", "occurred_at": T0, "meta": base}


def test_verimor_uuid_from_crm_recording_url() -> None:
    assert call_uuid(event()["meta"]["voice_recording_url"]) == UUID
    assert call_uuid(None) is None
    assert call_uuid("https://example.com/kayit.mp3") is None


def test_call_row_links_rep_lead_and_outcome() -> None:
    row = cv.call_row(event())
    assert row is not None
    assert row["source_ref"] == UUID and row["kind"] == "call"
    assert row["rep_id"] == "r1" and row["lead_id"] == "L1" and row["customer"] == "İrfan Esen"
    assert row["crm_outcome"] == "Sunum Yapıldı" and row["duration_sec"] == 2053


def test_short_or_unrecorded_calls_are_skipped() -> None:
    assert cv.call_row(event(duration_sec=cv.MIN_CALL_SEC - 1)) is None
    assert cv.call_row(event(voice_recording_url=None)) is None


def test_week_bounds_are_istanbul_monday_to_monday() -> None:
    assert cv.week_start_of(date(2026, 10, 18)) == date(2026, 10, 12)  # pazar → o haftanın pazartesisi
    assert cv.week_start_of(date(2026, 10, 19)) == date(2026, 10, 19)
    start, end = cv.week_bounds(date(2026, 10, 12))
    assert start == datetime(2026, 10, 12, 0, 0, tzinfo=TZ)
    assert (end - start).days == 7


def test_speaker_lines_merges_runs_and_renumbers() -> None:
    text = speaker_lines([("spk_7", "Merhaba"), ("spk_7", "nasılsınız?"), (0, "İyiyim"), ("spk_7", " ")])
    assert text == "Konuşmacı 1: Merhaba nasılsınız?\nKonuşmacı 2: İyiyim"


def test_fix_brand_repairs_misheard_rexven() -> None:
    text = "Rexvan pilavı, Rexfine'da indirim, REKSMEN ekibi; rekabet ve Reksenden aynı kalır."
    assert fix_brand(text) == "Rexven pilavı, Rexven'da indirim, Rexven ekibi; rekabet ve Reksenden aynı kalır."


def test_elevenlabs_words_become_turns() -> None:
    body = {
        "words": [
            {"text": "Merhaba", "type": "word", "speaker_id": "a"},
            {"text": " ", "type": "spacing", "speaker_id": "a"},
            {"text": "efendim", "type": "word", "speaker_id": "a"},
            {"text": "(gülme)", "type": "audio_event", "speaker_id": "b"},
            {"text": "Buyurun", "type": "word", "speaker_id": "b"},
        ]
    }
    assert _elevenlabs_turns(body) == [("a", "Merhaba efendim"), ("b", "Buyurun")]


def test_word_count_ignores_speaker_labels() -> None:
    assert cv.word_count("Konuşmacı 1: bir iki üç\nKonuşmacı 2: dört") == 4


def test_normalize_clamps_sonar_drops_unknown_and_zero_crm_without_note() -> None:
    out = cv.normalize_analysis({
        "sonar": [
            {"kod": "B29", "puan": 9, "alinti": "a"},
            {"kod": "B29", "puan": 1, "alinti": "tekrar"},  # ilk kayıt geçerli
            {"kod": "B99", "puan": 3, "alinti": "yok"},
            {"kod": "B01", "puan": 0, "alinti": "uygulanmaz"},
            {"kod": "B03", "puan": 2, "alinti": "c", "dogrusu": "Formu neden doldurdunuz?"},
        ],
        "crm": {"not_var": False, "puanlar": {"C1": 4}},
        "musteri": {"ilgi": "4"},
        "tur": "x",
    })
    assert out["sonar"] == [
        {"kod": "B03", "puan": 2, "alinti": "c", "dogrusu": "Formu neden doldurdunuz?"},
        {"kod": "B29", "puan": 5, "alinti": "a", "dogrusu": ""},
    ]
    assert out["crm"]["puanlar"] == {k: 0 for k in sonar41.CRM_KEYS}
    assert out["musteri"]["ilgi"] == 4 and out["tur"] == "diger"


def test_dim_scores_average_behaviors_per_dimension() -> None:
    a = {"sonar": [{"kod": "B01", "puan": 4}, {"kod": "B03", "puan": 2}, {"kod": "B29", "puan": 1}]}
    assert cv.dim_scores(a) == {"K1": 3.0, "K4": 1.0}


def test_sonar_framework_is_complete() -> None:
    assert len(sonar41.CODES) == 41 and sonar41.DIM_KEYS == ("K1", "K2", "K3", "K4", "K5")
    assert {b["dim"] for b in sonar41.BEHAVIORS.values()} == set(sonar41.DIM_KEYS)
    assert sonar41.CRM_KEYS == ("C1", "C2", "C3", "C4", "C5", "C6")
    assert "B29 Net sonraki adım önerme" in sonar41.rubric_text()


def test_note_row_cleans_html_and_links_lead_and_author() -> None:
    row = cv.note_row({
        "id": "n1",
        "Note_Title": None,
        "Note_Content": "trendyol<br>50800 dedim.&nbsp;indirim yok<br><span><br></span>",
        "Parent_Id": {"module": {"api_name": "Leads", "id": "6847"}, "id": "L9"},
        "Created_By": {"name": "Aras", "id": "r7"},
        "Created_Time": "2026-10-19T14:05:00+03:00",
    })
    assert row["parent_module"] == "Leads" and row["parent_id"] == "L9" and row["rep_id"] == "r7"
    assert row["content"] == "trendyol / 50800 dedim.\xa0indirim yok"
    assert row["created_at"] == datetime(2026, 10, 19, 14, 5, tzinfo=TZ)


def test_prompt_includes_this_call_note_and_history() -> None:
    item = {"kind": "call", "direction": "outbound", "occurred_at": T0, "duration_sec": 300,
            "rep_name": "Serkan", "customer": "Ece", "transcript": "Konuşmacı 1: Merhaba"}
    text = cv._prompt(item, {"bu": ["14.10 15:10 Şahin: yarın 14'te ara"], "onceki": []})
    assert "Temsilcinin bu görüşme için CRM notu:\n14.10 15:10 Şahin: yarın 14'te ara" in text
    assert "(önceki not yok)" in text
    assert "planladığı takip araması (planlanan zaman · konu):\n(yok)" in text
    planned = cv._prompt(item, {"bu": [], "onceki": [], "plan": ["16.10.2026 14:00 · Call scheduled with Ece"]})
    assert "planladığı takip araması (planlanan zaman · konu):\n16.10.2026 14:00 · Call scheduled with Ece" in planned


def test_planli_arama_takip_kaydi_sayilir() -> None:
    raw = {"analiz_edilebilir": True, "musaitlik": {"musait_degil": True, "tutma": "birakti"},
           "sonar": [{"kod": "B01", "puan": 2}, {"kod": "B39", "puan": 1}], "crm": {"not_var": False},
           "sonraki_adim": {"var": True, "tarih_net": False, "aciklama": "cuma aranacak"}}
    short = cv.normalize_analysis(raw, 80, None, planned=True)
    assert [r["kod"] for r in short["sonar"]] == ["B01"] and short["crm"]["gerekmez"]
    assert short["sonraki_adim"]["tarih_net"] is True
    long = cv.normalize_analysis(raw, 300, None, planned=True)
    assert [r["kod"] for r in long["sonar"]] == ["B01", "B39"] and long["sonraki_adim"]["tarih_net"]
    none = cv.normalize_analysis({**raw, "sonraki_adim": {"var": False, "tarih_net": False}}, 300, None, True)
    assert none["sonraki_adim"]["tarih_net"] is False
    assert cv.normalize_analysis(raw, 300)["sonraki_adim"]["tarih_net"] is False
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "CRM'de planlı takip araması, sonraki adımın tarihli CRM kaydıdır" in system


def analysed(kind="call", seconds=600, sonar=None, crm=None, **a):
    base = {
        "analiz_edilebilir": True,
        "tur": "sunum",
        "sonar": sonar if sonar is not None else [
            {"kod": "B01", "puan": 4}, {"kod": "B05", "puan": 2}, {"kod": "B29", "puan": 3},
        ],
        "crm": crm or {"not_var": False, "puanlar": {}, "yorum": ""},
        "musteri": {"ilgi": 4},
        "itirazlar": [],
        "riskler": [],
        "sonraki_adim": {"var": True, "tarih_net": False},
    }
    base.update(a)
    return {"kind": kind, "duration_sec": seconds, "analysis": base}


def test_aggregate_dimensions_behaviors_crm_and_objections() -> None:
    items = [
        analysed(),
        analysed(
            kind="meeting",
            seconds=1800,
            sonar=[{"kod": "B01", "puan": 2}, {"kod": "B20", "puan": 3}, {"kod": "B29", "puan": 1}],
            crm={"not_var": True, "puanlar": {"C1": 4, "C2": 2, "C3": 0}, "yorum": "x"},
            itirazlar=[{"tip": "fiyat", "karsilandi": "evet"}, {"tip": "fiyat", "karsilandi": "kismen"},
                       {"tip": "zaman", "karsilandi": "hayir"}],
            sonraki_adim={"var": False, "tarih_net": False},
            riskler=[{"tip": "baski"}],
        ),
        {"kind": "call", "duration_sec": 90, "analysis": {"analiz_edilebilir": False}},
    ]
    s = cv.aggregate(items)
    assert s["gorusme"] == 3 and s["analiz"] == 2
    assert s["telefon"] == 1 and s["toplanti"] == 1 and s["dakika"] == 40.0
    # K1: görüşme 1 = (4+2)/2 = 3, görüşme 2 = 2 → 2,5; K3 yalnız ikinci görüşmede.
    assert s["puanlar"] == {"K1": 2.5, "K2": None, "K3": 3.0, "K4": 2.0, "K5": None}
    assert s["davranislar"]["B01"] == {"ort": 3.0, "adet": 2, "zayif": 1}
    assert s["davranislar"]["B29"] == {"ort": 2.0, "adet": 2, "zayif": 1}
    assert s["crm"]["notlu"] == 1 and s["crm"]["oran"] == 50.0
    assert s["crm"]["puanlar"]["C1"] == 4.0 and s["crm"]["puanlar"]["C3"] is None
    assert s["sonraki_adim_orani"] == 50.0 and s["tarihli_adim_orani"] == 0.0
    assert s["itirazlar"]["fiyat"] == {"adet": 2, "karsilandi": 1, "kismen": 1, "oran": 75.0}
    assert list(s["itirazlar"]) == ["fiyat", "zaman"]
    assert s["riskler"] == {"baski": 1}
    assert [w["kod"] for w in cv.weakest(s)] == ["B29", "B01"]  # tek gözlemli B05/B20 sayılmaz


def test_score_spread_and_bug_rows() -> None:
    items = [
        {"id": 1, "rep_id": "r1", "analysis": {"analiz_edilebilir": True, "sonar": [
            {"kod": "B01", "puan": 5, "alinti": "a"},
            {"kod": "B03", "puan": 1, "alinti": "b", "dogrusu": "c"},
            {"kod": "B29", "puan": 2, "alinti": "d"},
            {"kod": "B39", "puan": 1, "alinti": "İyi günler."},
        ], "crm": {"not_var": False}}},
        {"id": 2, "rep_id": "r2", "analysis": {"analiz_edilebilir": False, "sonar": [{"kod": "B01", "puan": 1}]}},
    ]
    spread = cv.score_spread(items)
    assert spread["K1"] == [1, 0, 0, 0, 1] and spread["K4"] == [0, 1, 0, 0, 0] and spread["K2"] == [0] * 5
    bugs = cv.bug_rows(items)
    assert [(b["kod"], b["puan"], b["dogrusu"], b["item_id"]) for b in bugs][:2] == [("B03", 1, "c", 1), ("B29", 2, "", 1)]
    # B39'da alıntı (son cümle) değil not durumu gösterilir.
    assert bugs[2]["alinti"] == "" and bugs[2]["ihlal"] == "Görüşmeden sonra CRM notu yazılmadı."


def test_example_calls_need_enough_strong_moments_and_sort_by_score() -> None:
    def item(i, scores):
        codes = ["B29", "B01", "B03", "B10", "B11", "B20", "B30", "B34", "B05"]
        return {"id": i, "rep_id": "r", "analysis": {"analiz_edilebilir": True, "sonar": [
            {"kod": k, "puan": p, "alinti": k} for k, p in zip(codes, scores)]}}
    good = item(1, [5, 4, 4, 3, 3, 3, 3, 3])
    better = item(2, [5, 5, 4, 4, 3, 3, 3, 3])
    few = item(3, [5, 5, 5, 5])  # 8'den az davranış
    weak = item(4, [4, 4, 3, 3, 3, 3, 3, 3])  # 3'ten az güçlü an
    out = cv.example_calls([good, better, few, weak])
    assert [e["item_id"] for e in out] == [2, 1]
    # Güçlü anlar görüşme akışı sırasıyla (B01 → B29).
    assert [m["kod"] for m in out[1]["anlar"]] == ["B01", "B03", "B29"]


def _q(i, rep, day, sec, *, kind="call", status="atlandi", kota="aday", outcome=None, talep=False):
    return {"id": i, "rep_id": rep, "kind": kind, "occurred_at": datetime(2026, 10, 19 + day, 12, tzinfo=TZ),
            "duration_sec": sec, "status": status, "kota": kota, "talep": talep, "outcome": outcome,
            "call_status": "connected", "source_ref": f"s{i}"}


def test_plan_quota_takes_every_long_call_and_one_short() -> None:
    rows = [_q(i, "r1", i % 3, 300) for i in range(1, 31)] + [_q(100, "r1", 0, 45), _q(101, "r1", 1, 50, outcome="callback")]
    plan = cv.plan_quota(rows, elapsed_days=3, closed=False)
    # Anlık analiz: 2 dk üstü görüşmelerin hepsi + 1 kısa (geri arama önce).
    assert len(plan["secilen"]) == 31 and 101 in plan["secilen"] and plan["sirada"] == [100]
    done = [_q(i, "r1", 0, 90, status="analiz_edildi", kota=None) for i in range(1, 14)]
    done += [_q(i, "r1", 1, 300, status="analiz_edildi", kota=None) for i in (14, 15)]
    extra = [_q(20, "r1", 2, 300, status="yazildi", kota="secildi"), _q(21, "r1", 2, 300)]
    # Önceden analiz edilmiş kısalar uzunlara yer kaptırmaz.
    plan = cv.plan_quota(done + extra, elapsed_days=7, closed=True)
    assert plan["secilen"] == [21] and plan["disi"] == []


def test_plan_quota_paces_long_calls_and_takes_one_short(monkeypatch) -> None:
    monkeypatch.setattr(cv, "QUOTA_LONG", 14)
    rows = [_q(i, "r1", i % 3, 300) for i in range(1, 31)] + [_q(100, "r1", 0, 45), _q(101, "r1", 1, 50, outcome="callback")]
    plan = cv.plan_quota(rows, elapsed_days=3, closed=False)
    # 3 iş günü geçti: 14 * 3/6 = 7 uzun + 1 kısa (geri arama önce); kalanlar sırada.
    assert len(plan["secilen"]) == 8 and 101 in plan["secilen"] and 100 not in plan["secilen"]
    assert len(plan["sirada"]) == len(rows) - 8 and not plan["disi"]
    # Günlere yayılır: 3 günün her birinden en az 2.
    days = Counter(r["occurred_at"].day for r in rows if r["id"] in plan["secilen"] and r["duration_sec"] >= 120)
    assert min(days.values()) >= 2


def test_plan_quota_counts_done_items_prioritises_meetings_and_closes_week(monkeypatch) -> None:
    monkeypatch.setattr(cv, "QUOTA_LONG", 14)
    done = [_q(i, "r1", 0, 300, status="analiz_edildi", kota=None) for i in range(1, 13)]
    pool = [_q(20, "r1", 1, 300), _q(21, "r1", 1, 300), _q(22, "r1", 2, 1800, kind="meeting"),
            _q(23, "r1", 2, 300, talep=True)]
    plan = cv.plan_quota(done + pool, elapsed_days=7, closed=True)
    assert 22 in plan["secilen"] and len(plan["secilen"]) == 2  # 14 - 12 = 2; toplantı önce
    assert plan["disi"] == [r for r in (20, 21) if r not in plan["secilen"]]
    assert 23 not in plan["secilen"] + plan["disi"]  # talep kotaya girmez


def test_cost_usd_batch_halves_and_cache_pricing() -> None:
    from pusula import llm
    tokens = {"input": 1_000_000, "output": 100_000, "cache_read": 1_000_000, "cache_write": 0}
    assert llm.cost_usd("claude-opus-5-5", tokens) == 4.0 + 2.0 + 0.2
    assert llm.cost_usd("claude-opus-5-5", tokens, batch=True) == 3.1
    assert llm.cost_usd("bilinmeyen", tokens) is None


def test_normalize_musaitlik() -> None:
    out = cv.normalize_analysis({"musaitlik": {"musait_degil": False, "tutma": "tuttu"}})
    assert out["musaitlik"]["tutma"] == "uygulanmaz"
    s = cv.aggregate([{"kind": "call", "duration_sec": 50, "analysis": {
        "analiz_edilebilir": True, "musaitlik": {"musait_degil": True, "tutma": "birakti", "geri_arama_net": False}}}])
    assert s["musaitlik"] == {"adet": 1, "tuttu": 0, "kismen": 0, "birakti": 1, "net_geri_arama": 0, "temsilci_sordu": 0}



def test_short_unavailable_call_needs_no_crm_note() -> None:
    raw = {"analiz_edilebilir": True, "musaitlik": {"musait_degil": True, "tutma": "birakti"},
           "sonar": [{"kod": "B01", "puan": 2}, {"kod": "B39", "puan": 1}], "crm": {"not_var": False}}
    short = cv.normalize_analysis(raw, 80, "Randevu Alındı")
    assert [r["kod"] for r in short["sonar"]] == ["B01"] and short["crm"]["gerekmez"]
    # Geri arama CRM'e işlenmediyse, uzun görüşmede ya da müşteri müsaitken not beklenir.
    assert [r["kod"] for r in cv.normalize_analysis(raw, 80, None)["sonar"]] == ["B01", "B39"]
    assert [r["kod"] for r in cv.normalize_analysis(raw, 200, "Geri Dönüş")["sonar"]] == ["B01", "B39"]
    available = {**raw, "musaitlik": {"musait_degil": False}}
    assert "gerekmez" not in cv.normalize_analysis(available, 80, "Randevu Alındı")["crm"]
    assert len(cv.normalize_analysis(raw)["sonar"]) == 2
    noted = cv.normalize_analysis({**raw, "musaitlik": {}, "crm": {"not_var": True}}, 300)
    s = cv.aggregate([{"kind": "call", "duration_sec": 80, "analysis": short},
                      {"kind": "call", "duration_sec": 300, "analysis": noted}])
    assert s["crm"]["notlu"] == 1 and s["crm"]["oran"] == 100.0

def test_plan_quota_total_cap_counts_short_analysed_and_drops_extras(monkeypatch) -> None:
    monkeypatch.setattr(cv, "QUOTA_LONG", 14)
    # Kotadan önce analiz edilmiş 13 kısa (1-2 dk) + 2 uzun görüşme: toplam 15, yeni seçim yok.
    done = [_q(i, "r1", 0, 90, status="analiz_edildi", kota=None) for i in range(1, 14)]
    done += [_q(i, "r1", 1, 300, status="analiz_edildi", kota=None) for i in (14, 15)]
    extra = [_q(20, "r1", 2, 300, status="yazildi", kota="secildi"), _q(21, "r1", 2, 300)]
    plan = cv.plan_quota(done + extra, elapsed_days=7, closed=True)
    assert plan["secilen"] == [] and sorted(plan["disi"]) == [20, 21]


def test_trend_points_weekly_shares_and_rates() -> None:
    def item(day, scores, sordu=False):
        codes = ["B01", "B28", "B34", "B39"]
        return {"occurred_at": datetime(2026, 10, day, 12, tzinfo=TZ), "kind": "call", "duration_sec": 300,
                "analysis": {"analiz_edilebilir": True, "musaitlik": {"temsilci_sordu": sordu},
                             "sonar": [{"kod": k, "puan": p} for k, p in zip(codes, scores)]}}
    pts = cv.trend_points([item(13, [4, 1, 2, 3], True), item(14, [5, 3, 3, 3]), item(20, [2, 2, 4, 4])])
    assert [p["week_start"] for p in pts] == [date(2026, 10, 12), date(2026, 10, 19)]
    first = pts[0]
    assert first["n"] == 2 and first["hedef_payi"] == 25.0 and first["bug_payi"] == 25.0
    assert first["davranislar"]["B28"] == 2.0 and first["musait_sordu_orani"] == 50.0
    assert pts[1]["hedef_payi"] == 50.0


def test_aggregate_empty_week() -> None:
    s = cv.aggregate([])
    assert s["analiz"] == 0 and s["puan_ort"] is None and s["sonraki_adim_orani"] is None
    assert s["davranislar"] == {} and s["crm"]["oran"] is None


def test_share_text_has_focus_code_quote_scores_and_link() -> None:
    stats = cv.aggregate([analysed(), analysed()])
    narrative = {
        "ozet": "İki görüşme.",
        "odak": {"kod": "B29", "baslik": "Tarihli adım", "neden": "Takip yok.", "alinti": "nasıl isterseniz",
                 "nasil": "Saat sor."},
        "guclu": ["Açılış iyi."],
        "dikkat": [],
    }
    text = cv.share_text("Serkan Şahin", date(2026, 10, 19), stats, narrative)
    assert text.startswith("*Görüşme değerlendirmen · 19.10 – 25.10.2026*")
    assert "Merhaba Serkan, bu hafta analiz edilen 2 görüşmenin" in text
    assert "*Bu haftanın odağı: B29 · Tarihli adım*" in text and "> “nasıl isterseniz”" in text
    assert "• Açılış iyi." in text and "*Dikkat*" not in text
    assert "Karşılama ve Teşhis 3,0" in text and "İtiraz ve Müzakere" not in text
    assert "CRM notu yazılan görüşme: %0,0" in text
    assert "\n\n\n" not in text


def test_examples_by_rep_one_each_and_none_when_missing() -> None:
    def item(i, rep, scores):
        codes = ["B29", "B01", "B03", "B10", "B11", "B20", "B30", "B34"]
        return {"id": i, "rep_id": rep, "analysis": {"analiz_edilebilir": True, "sonar": [
            {"kod": k, "puan": p, "alinti": k} for k, p in zip(codes, scores)]}}
    items = [item(1, "a", [5, 4, 4, 3, 3, 3, 3, 3]), item(2, "a", [5, 5, 4, 4, 3, 3, 3, 3]),
             item(3, "b", [4, 4, 3, 3, 3, 3, 3, 3])]  # b'de 3 güçlü an yok
    out = cv.examples_by_rep(items, [("a", "Ayşe"), ("b", "Beytullah"), ("c", "Can")])
    assert [(r["rep_name"], r["ornek"]["item_id"] if r["ornek"] else None) for r in out] == [
        ("Ayşe", 2), ("Beytullah", None), ("Can", None)]


# --- elde tutma ekibi ---------------------------------------------------------------

NIHAT = "6847331000000615001"


def test_elde_tutma_cercevesi_ayni_kodlar_farkli_tanimlar() -> None:
    dims, behaviors, crm = sonar41.framework(sonar41.ELDE)
    assert tuple(dims) == sonar41.DIM_KEYS and tuple(behaviors) == sonar41.CODES and tuple(crm) == sonar41.CRM_KEYS
    assert all(behaviors[c]["dim"] == sonar41.BEHAVIORS[c]["dim"] for c in sonar41.CODES)
    assert behaviors["B12"]["name"] != sonar41.BEHAVIORS["B12"]["name"]
    assert sonar41.framework("edinme")[1] is sonar41.BEHAVIORS


def test_ekip_ayrimi() -> None:
    assert cv.team_of(NIHAT) == cv.ELDE and cv.team_of("r1") == cv.EDINME and cv.team_of(None) == cv.EDINME
    assert cv.team_scope(cv.EDINME) == "team" and cv.team_scope(cv.ELDE) == "team:elde"
    assert NIHAT in cv.team_only(cv.ELDE) and cv.team_only(cv.EDINME).startswith("NOT coalesce(")
    assert cv.analysis_system(cv.EDINME) == cv.ANALYSIS_SYSTEM
    elde = cv.analysis_system(cv.ELDE)
    assert "elde tutma" in elde and sonar41.RETENTION_BEHAVIORS["B12"]["name"] in elde
    assert sonar41.BEHAVIORS["B12"]["name"] not in elde



def test_elde_aday_gorusmesi_satis_olcusuyle() -> None:
    class Conn:
        def __init__(self, found: bool) -> None:
            self.found, self.calls = found, 0

        def execute(self, sql: str, params: tuple) -> "Conn":
            self.calls += 1
            return self

        def fetchone(self) -> tuple | None:
            return (1,) if self.found else None

    item = {"rep_id": NIHAT, "org_id": "rexven", "lead_id": "L1"}
    assert cv.analysis_team(Conn(True), item) == cv.ELDE
    assert cv.analysis_team(Conn(False), item) == cv.EDINME
    sales = Conn(False)
    assert cv.analysis_team(sales, {**item, "rep_id": "r1"}) == cv.EDINME and sales.calls == 0
    assert cv.analysis_team(Conn(False), {**item, "lead_id": None}) == cv.ELDE

def test_elde_tutma_cagrisi_crm_kaydindan() -> None:
    record = {
        "id": "c1",
        "Owner": {"name": "Kemer", "id": NIHAT},
        "Call_Start_Time": "2026-12-01T17:04:16+03:00",
        "Call_Type": "Giden",
        "Call_Duration_in_seconds": 1532,
        "Call_Duration": "25:32",
        "Call_Purpose": "Profesyonel Hizmetler",
        "Subject": "Cem Öztürk kişisine giden Arama",
        "Who_Id": {"name": "Cem Öztürk", "id": "C9"},
        "What_Id": None,
        "Voice_Recording__s": f"https://phonebridge.zoho.com/phonebridge/recording/{UUID}?serviceID=892038563",
        "Description": "Yenileme konuşuldu, cuma tekrar aranacak.",
    }
    row = cv.retention_call_row(record)
    assert row is not None
    assert row["meta"]["description"] == "Yenileme konuşuldu, cuma tekrar aranacak."
    assert (row["source_ref"], row["rep_id"], row["lead_id"], row["customer"]) == (UUID, NIHAT, "C9", "Cem Öztürk")
    assert row["direction"] == "outbound" and row["duration_sec"] == 1532 and row["event_id"] is None
    assert cv.retention_call_row({**record, "Call_Duration_in_seconds": 5, "Call_Duration": "00:05"}) is None
    assert cv.retention_call_row({**record, "Voice_Recording__s": None}) is None


def test_scoring_rules_shared_with_retention_team() -> None:
    # Yönetici (4 Aralık 2026): SONAR-41 puanlama düzeltmeleri elde tutmaya da uygulanır.
    rules = [line for line in cv.ANALYSIS_SYSTEM.splitlines() if line.startswith(("- ", "  * "))]
    replaced = ("- musteri.ilgi", "- Transkript satış görüşmesi değilse")
    missing = [r for r in rules if not r.startswith(replaced) and r not in cv.ANALYSIS_SYSTEM_ELDE]
    assert missing == []


def test_serkan_objection_rules_in_both_teams() -> None:
    # Serkan Şahin itirazları (8 Aralık 2026): isim yazımı, önceden onaylı indirim, hedef dışı müşteri.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "temsilcinin hatası değildir" in system
        assert "Önceden verilmiş teklif" in system
        assert "yalnız tedarik sistemini (stoksuz üretim)" in system


def test_line_drop_and_whole_call_rules_in_both_teams() -> None:
    # Destek #25 (16 Aralık 2026): hat kopması, karışmış konuşmacı, görüşmeyi bütün okuma.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "Görüşmeyi bütün olarak oku" in system
        assert "Bağlantı kopması:" in system
        assert "Konuşmacı karışması:" in system


def test_natural_turkish_rule_in_both_teams() -> None:
    # Yönetici (15 Aralık 2026): önerilen cümleler çeviri kokmasın, Türkçede karşılığı olsun.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "çevrilmiş gibi durmasın" in system
        # 16 Aralık: "baskı için değil" gibi kendini savunan cümle yok; Rexven'den "biz" diye söz et.
        assert "Baskı için değil" in system and '"biz"' in system


def test_product_mastery_rule_in_both_teams() -> None:
    # Yönetici (15 Aralık 2026): Rexven bilgisinde "sanırım" B12 hatası; müşteri hakkında tahmin değil.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "Ürün hakimiyeti (B12)" in system
        assert "müşteri hakkında tahmin" in system
    assert "ürün hakimiyeti" in sonar41.BEHAVIORS["B12"]["name"]


def test_installment_bank_and_package_rules_in_both_teams() -> None:
    # Destek #44–48 (19 Aralık 2026): bütçeye göre ödeme planı yok (taksit yalnız kartla), bankayı
    # bilemeyiz ("netleştirip dönüyorum" tutulamaz), yeni başlayana Premium, doğrusu aynı anı düzeltir.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "Ödeme planı müşterinin bütçesine göre kurulmaz" in system
        assert "hangi bankanın kaç taksit yaptığını Rexven bilmez" in system
        assert "Paket önerisi (B10)" in system
        assert '"dogrusu" alıntıdaki anı düzeltir' in system
        assert "taksit sayısını ve aylık tutarı müşteriyle netleştirmek" not in system
    for team in (cv.EDINME, cv.ELDE):
        _, behaviors, _ = sonar41.framework(team)
        assert "ödeme planı beklentisi" not in behaviors["B06"]["def"]


def test_destek_34_43_rules_in_both_teams() -> None:
    # Destek #34–43 (19 Aralık 2026): bütçe paket mi sermaye mi (yöneticinin kararı: yeni başlayana
    # Premium + kartla taksit), süren takipte tanıtım ve keşif, dış engel, piyasa kıyası, katalog dışı
    # ürün, sert müşteri, hedef dışıya mentorluk sözü, taksit sayısı ve rakam tanıma hatası.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "Bütçe ve sermaye (B06, B10)" in system
        assert "Süren takip:" in system
        assert "bu\n  soru yüzünden en fazla 2'dir (musaitlik kuralı)" in system
        assert "Müşterinin elindeki dış engel" in system
        assert "Piyasa kıyası fiyat itirazı değildir" in system
        assert "Katalog dışı ürün:" in system
        assert "Sert ya da sabırsız müşteri:" in system
        assert "mentorluk ya da danışmanlık vaat etmesi B12 hatasıdır" in system
        assert "Rakamları da bozar" in system


def test_taksit_sayisi_karta_gore_degisir() -> None:
    # 19 Aralık 2026 (yönetici): kartta en fazla kaç taksit çıkacağı bilinmez, karta göre değişir.
    # #449/#450'deki "en fazla 6" kuralı kalktı; doğrusu sayı vermez, temsilcinin sayısı hata sayılmaz.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "en fazla kaç\n    taksit çıkacağı bilinmez" in system
        assert "6 taksite kadar," not in system
        assert "en\n    fazla 6" not in system
        assert "6'dan fazla taksit" not in system
        assert "yalnız bu yüzden B12 hatası" in system


def test_butcesi_olmayan_musteride_kapanis_puanlanmaz() -> None:
    # Destek #72–74 (26 Aralık 2026): müşteri tutar söylemeden "şu an bütçem yok" dedi, taksit
    # sunulduktan sonra da kararını korudu; kapanış puanlanmaz, B34 bütçenin netleşeceği döneme bağlı.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "Müşteri tutar söylemeden şu an bu\n  işe ayıracak bütçesi olmadığını" in system
        assert "taksiti \"dogrusu\"nda yeniden önerme" in system
        assert "Bütçeniz ne zaman netleşir?" in system


def test_deneyimli_saticiya_yeni_baslayan_sorusu_onerilmez() -> None:
    # Destek #59 (26 Aralık 2026): Etsy mağazası kapanmış müşteriye "haftada ne kadar vakit
    # ayırabilirsiniz" önerilmez; B05 müşterinin kendi sorununa göre, açıkça söylediyse karşılanmış.
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "- Deneyimli satıcı:" in system
        assert "B05 fırsatı karşılanmıştır, 1 verme" in system


def test_kart_baskasindaysa_crm_notu_beklenmez() -> None:
    """Destek #29: satıştan sonra kart başka birime geçer; temsilci nota erişemez."""
    raw = {"analiz_edilebilir": True, "musaitlik": {}, "crm": {"not_var": False},
           "sonar": [{"kod": "B34", "puan": 2}, {"kod": "B39", "puan": 1}]}
    other = cv.normalize_analysis(raw, 240, None, card_elsewhere=True)
    assert [r["kod"] for r in other["sonar"]] == ["B34"]
    assert other["crm"]["gerekmez"] and other["crm"]["gerekmez_neden"] == "kart"
    own = cv.normalize_analysis(raw, 240, None)
    assert [r["kod"] for r in own["sonar"]] == ["B34", "B39"] and "gerekmez" not in own["crm"]
    short = cv.normalize_analysis({**raw, "musaitlik": {"musait_degil": True}}, 80, "Randevu Alındı")
    assert short["crm"]["gerekmez_neden"] == "kisa"


class _OwnerConn:
    def __init__(self, owner: str | None) -> None:
        self.owner = owner

    def execute(self, sql: str, params: tuple) -> "_OwnerConn":
        return self

    def fetchone(self) -> tuple:
        return (self.owner,)


def test_kart_sahibi_karsilastirmasi() -> None:
    item = {"rep_id": "satis-1", "thread_id": "t1", "lead_id": None}
    assert cv.card_elsewhere(_OwnerConn("satis-2"), item)
    assert not cv.card_elsewhere(_OwnerConn("satis-1"), item)
    assert not cv.card_elsewhere(_OwnerConn(None), item)
    assert not cv.card_elsewhere(_OwnerConn("satis-2"), {**item, "thread_id": None})
    elde = next(iter(cv.AFTER_SALES_IDS))
    assert not cv.card_elsewhere(_OwnerConn("satis-2"), {**item, "rep_id": elde})


class _CategoryConn:
    """Kart sahibi sorgusu sahibi, reps sorgusu kategoriyi döner."""

    def __init__(self, owner: str, category: str | None) -> None:
        self.owner, self.category, self._last = owner, category, ""

    def execute(self, sql: str, params: tuple) -> "_CategoryConn":
        self._last = sql
        return self

    def fetchone(self) -> tuple | None:
        if "FROM reps" in self._last:
            return (self.category,) if self.category else None
        return (self.owner,)


def test_kart_satis_temsilcisindeyse_satis_puanlanmaz() -> None:
    # Destek #68 (26 Aralık 2026, yönetici onayı): kart başka bir satış temsilcisindeyse fırsat
    # onundur; sunum, itiraz, kapanış ve takip tarihi puanlanmaz. Mentor/muhasebe sahibi sayılmaz.
    item = {"rep_id": "satis-1", "thread_id": "t1", "lead_id": None}
    assert cv.card_with_sales_rep(_CategoryConn("satis-2", "sales"), item)
    assert not cv.card_with_sales_rep(_CategoryConn("mentor-1", "consultancy"), item)
    assert not cv.card_with_sales_rep(_CategoryConn("satis-1", "sales"), item)
    raw = {"analiz_edilebilir": True, "musaitlik": {}, "crm": {"not_var": False},
           "sonar": [{"kod": k, "puan": 1} for k in ("B01", "B05", "B12", "B13", "B15", "B20", "B29", "B34", "B39", "B41")],
           "gelisim": [{"kod": "B29", "madde": "x"}, {"kod": "B05", "madde": "y"}],
           "riskler": [{"kod": "B13", "madde": "kanıtsız kazanç"}]}
    out = cv.normalize_analysis(raw, 240, None, card_elsewhere=True, card_sales=True)
    assert [r["kod"] for r in out["sonar"]] == ["B01", "B05", "B12", "B41"]
    assert [g["kod"] for g in out["gelisim"]] == ["B05"] and len(out["riskler"]) == 1
    own = cv.normalize_analysis(raw, 240, None, card_elsewhere=True)
    assert "B29" in [r["kod"] for r in own["sonar"]]
    for system in (cv.ANALYSIS_SYSTEM, cv.ANALYSIS_SYSTEM_ELDE):
        assert "Kart başka bir satış\n  temsilcisindeyse" in system


def test_kart_baskasindaysa_istem_soyler() -> None:
    item = {"kind": "call", "occurred_at": datetime(2026, 12, 1, 8, 33, tzinfo=timezone.utc),
            "rep_name": "Temsilci", "transcript": "Konuşmacı 1: Merhaba"}
    text = cv._prompt(item, {"bu": [], "onceki": [], "kart": ["başka bir çalışanda"]})
    assert "Müşteri kartı: başka bir çalışanda" in text
    assert "Müşteri kartı" not in cv._prompt(item, {"bu": [], "onceki": []})


def test_quote_speaker_uses_rep_label():
    from pusula.conversations import mark_speakers, quote_speaker

    transcript = "Konuşmacı 1: Merhaba, nasıl yardımcı olayım?\nKonuşmacı 2: Fiyat ne kadar?\nKonuşmacı 1: Paket 100."
    assert quote_speaker("Fiyat ne kadar?", transcript, "Konuşmacı 1") == "musteri"
    assert quote_speaker("Paket 100", transcript, "Konuşmacı 1") == "temsilci"
    assert quote_speaker("Fiyat ne kadar → Paket 100", transcript, "Konuşmacı 1") == "ikisi"
    assert quote_speaker("Fiyat ne kadar?", transcript, "belirsiz") == ""
    a = mark_speakers({"temsilci_konusmaci": "Konuşmacı 1", "sonar": [{"kod": "B18", "alinti": "Fiyat ne kadar?"}]},
                      transcript)
    assert a["sonar"][0]["konusan"] == "musteri"
