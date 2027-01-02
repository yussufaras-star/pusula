"""SatıCan gün sonu ve canlı satır: sesli mesaj ayrımı, günün sayıları, durum, rapor metni ve yöneticiye kopya (saf)."""

from datetime import date, datetime

from pusula import block_share
from pusula import satican_rapor as sr
from pusula import satican_sonrasi as ss
from pusula.metrics import TZ


def call(result: str = "answered", secs: int = 40, user: list[str] | None = None, tools: list[str] | None = None,
         sonuc: str = "ilgisiz") -> dict:
    transcript = [{"role": "agent", "message": "İyi akşamlar, ben Can.",
                   "tool_calls": [{"tool_name": t} for t in tools or []]}]
    transcript += [{"role": "user", "message": m} for m in user or []]
    return {"status": "done", "transcript": transcript,
            "metadata": {"call_duration_secs": secs, "phone_call": {"call_result": result}},
            "analysis": {"data_collection_results": {"sonuc": {"value": sonuc}}}}


def test_voicemail_is_not_the_customer():
    box = call(secs=24, user=["...", "En uzun kayıt süresine ulaştınız. Mesajınız kaydedilmiştir."], sonuc="musait_degil")
    assert ss.call_kind(box) == "sesli_mesaj"
    assert ss.outcome(box)[0] == "ulasilamadi"  # 2 Oca: sekiz kutu "Müsait değil" diye yazılmıştı
    operator = call(secs=20, user=["Lütfen daha sonra tekrar deneyiniz. Sinyal sesinden sonra sesli mesaj bırakabilirsiniz."])
    assert ss.call_kind(operator) == "sesli_mesaj"
    assert ss.call_kind(call(secs=8, tools=["voicemail_detection"])) == "sesli_mesaj"
    assert ss.call_kind(call(secs=12, user=["..."])) == "sessiz"
    assert ss.call_kind(call(result="failed", secs=0)) == "baglanmadi"
    talk = call(user=["...", "Daha başlamadım."])
    assert ss.call_kind(talk) == "konustu"
    assert ss.outcome(talk)[0] == "ilgisiz"


def row(phone: str, hour: int, cevap: str | None, sure: int = 0, sonuc: str | None = None, durum: str = "arandi") -> dict:
    return {"telefon": phone, "planlanan": datetime(2027, 1, 2, hour, 5, tzinfo=TZ), "cevap": cevap, "sure": sure,
            "sonuc": sonuc, "durum": durum, "etiket": "1.Arama-Ulaşılamadı", "kaynak": "etiket"}


ROWS = [
    row("1", 10, "baglanmadi", durum="ulasilamadi"),
    row("2", 10, "sesli_mesaj", 24, "ulasilamadi", "ulasilamadi"),
    row("3", 11, "sessiz", 9, "ulasilamadi", "ulasilamadi"),
    row("4", 11, "konustu", 180, "randevu"),
    row("5", 12, "konustu", 12, "ilgisiz"),
    row("5", 13, "konustu", 60, "dusunecek"),
    row("6", 13, None, durum="gonderildi"),
]


def test_day_stats_counts_people_not_dials():
    s = sr.day_stats(ROWS)
    assert (s["arama"], s["kisi"]) == (7, 6)
    assert s["cevap"] == {"baglanmadi": 1, "sesli_mesaj": 1, "sessiz": 1, "konustu": 3, "suruyor": 1}
    assert (s["ulasilan"], s["ulasma_orani"]) == (2, 33.3)
    assert (s["acilan"], s["gorusme_30"]) == (3, 2)  # sesli mesaj hat açılmış sayılmaz
    assert s["sure_ort"] == 84 and s["konusma_sn"] == 252
    assert s["sicak"] == 1 and s["sonuc"]["randevu"] == 1
    assert {h["hour"]: h["arama"] for h in s["saat"]}[11] == 2


def test_status_speaks_the_rep_language():
    now = datetime(2027, 1, 2, 13, 8, tzinfo=TZ)
    assert sr.status(ROWS, now, True) == "aramada"
    assert sr.status(ROWS[:-1], now, True) == "aktif"
    assert sr.status(ROWS[:-1], datetime(2027, 1, 2, 15, 0, tzinfo=TZ), True) == "bosta"
    assert sr.status(ROWS, datetime(2027, 1, 2, 22, 0, tzinfo=TZ), True) == "mesai_disi"
    assert sr.status(ROWS, now, False) == "mesai_disi"


def test_report_text_compares_with_the_team():
    team = {"gun": 20, "acilan_orani": 38.7, "eski_acilan_orani": 30.9, "gorusme_30_orani": 31.3,
            "eski_gorusme_30_orani": 24.2}
    text = sr.report_text(date(2027, 1, 2), sr.day_stats(ROWS), team, {"ilk": 1500, "ikinci": 40, "yeni_bekleyen": 3},
                          "https://pusula.rexven.com")
    assert "Arama: 7 (6 kişi)" in text
    assert "Ulaşılan: 2 kişi (%33)" in text
    assert "sesli mesaj 1" in text and "sonucu bekleyen 1" in text
    assert "eski adayda %31" in text and "SatıCan'da %50" in text
    assert "ikinci aramayı bekleyen 40" in text
    assert "geri arama/randevu verdi 1" in text
    stats = sr.day_stats([row("7", 10, "konustu", 50, "ilgisiz")])
    assert "ilgilenmiyor 1" in sr.report_text(date(2027, 1, 2), stats, None, {"ilk": 0, "ikinci": 0, "yeni_bekleyen": 0}, "")
    assert "https://pusula.rexven.com/#/satis/satican" in text
    assert "Bugün arama yapılmadı." in sr.report_text(date(2027, 1, 3), sr.day_stats([]), None,
                                                       {"ilk": 0, "ikinci": 0, "yeni_bekleyen": 0}, "")


def test_send_with_copy_reaches_both(monkeypatch):
    sent = []
    monkeypatch.setattr(block_share, "shadow_email", lambda: "yonetici@example.com")
    post = lambda text, to, **kw: sent.append((to, text)) or [to]  # noqa: E731
    block_share.send_with_copy("Tempo düştü", "temsilci@example.com", post=post)
    assert sent[0] == ("temsilci@example.com", "Tempo düştü")
    assert sent[1][0] == "yonetici@example.com" and sent[1][1].startswith("[kopya] temsilci@example.com")
    sent.clear()
    block_share.send_with_copy("Özet", "Yonetici@example.com", post=post)
    assert sent == [("Yonetici@example.com", "Özet")]  # alıcı zaten yönetici: tek mesaj


def test_copy_failure_does_not_break_delivery(monkeypatch):
    monkeypatch.setattr(block_share, "shadow_email", lambda: "yonetici@example.com")

    def post(text, to, **kw):
        if to == "yonetici@example.com":
            raise RuntimeError("Cliq")
        return [to]

    assert block_share.send_with_copy("x", "temsilci@example.com", post=post) == ["temsilci@example.com"]


def test_queue_key_links_a_failed_dial_to_its_conversation():
    assert ss.queue_key({"conversation_initiation_client_data": {"user_id": "kuyruk:42"}}) == "kuyruk:42"
    assert ss.queue_key({"conversation_initiation_client_data": {"user_id": "ekip:ayse"}}) is None
    assert ss.queue_key({}) is None


def test_opening_ab_is_stable_short_and_discloses_ai():
    from pusula import satican_arama as sa

    at = datetime(2027, 1, 3, 12, 0, tzinfo=TZ)
    rows = [{"kaynak": "etiket", "etiket": sa.FIRST_TAG, "neden": "", "telefon": f"90532000{i:04d}"} for i in range(400)]
    groups = [sa.ab_group(r) for r in rows]
    assert 150 < groups.count("A") < 250  # numaraya göre yaklaşık yarı yarıya
    assert sa.ab_group({**rows[0], "etiket": sa.SECOND_TAG}) == groups[0]  # ikinci aramada aynı açılış
    assert sa.ab_group({**rows[0], "kaynak": "kural"}) is None
    assert sa.ab_group({**rows[0], "neden": sa.REQUEUE_REASON}) is None
    a = next(r for r, g in zip(rows, groups) if g == "A")
    b = next(r for r, g in zip(rows, groups) if g == "B")
    oa = sa._agent_override(a, at, "Ece Hanım", "TALIMAT")
    ob = sa._agent_override(b, at, "", "TALIMAT")
    assert oa["first_message"] == ("İyi günler Ece Hanım, Rexven'den Can, yapay zekâ asistanıyım. Daha önce size "
                                   "ulaşamamıştık, bir dakikanız var mı?")
    assert "yapay zekâ" not in ob["first_message"] and ob["first_message"].startswith("İyi günler, Rexven'den Can.")
    assert "Bu arada ben Rexven'in yapay zekâ asistanıyım" in ob["prompt"]["prompt"]
    assert "asla insan olduğunu söyleme" in ob["prompt"]["prompt"] and ob["prompt"]["prompt"].endswith("TALIMAT")


def test_ab_stats_and_line():
    rows = [{**row("1", 10, "konustu", 90, "randevu"), "acilis": "A"},
            {**row("2", 10, "sessiz", 8), "acilis": "A"},
            {**row("3", 11, "konustu", 20, "ilgisiz"), "acilis": "B"},
            {**row("4", 11, "baglanmadi"), "acilis": "B"},
            {**row("5", 11, "konustu", 50, "ilgisiz"), "acilis": None}]
    ab = sr.ab_stats(rows)
    assert ab["A"] == {"arama": 2, "acilan": 2, "konustu": 1, "konusma_orani": 50.0, "gorusme_30": 1, "sicak": 1}
    assert ab["B"]["acilan"] == 1 and ab["B"]["gorusme_30"] == 0
    assert "konuşan 1 (%50)" in sr.ab_line(ab)
    assert sr.ab_line(sr.ab_stats(rows[-1:])) is None
