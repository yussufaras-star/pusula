"""SatıCan giden arama listesi: mesai dışı, arama penceresi, numara ve eleme kuralları (saf)."""

from datetime import datetime

import pytest

from pusula import satican_arama as sa
from pusula.metrics import TZ


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def test_off_hours_follow_working_hours():
    assert sa.off_hours(at(28, 8, 59))          # pazartesi sabah
    assert not sa.off_hours(at(28, 9))
    assert not sa.off_hours(at(28, 17, 59))
    assert sa.off_hours(at(28, 18))
    assert not sa.off_hours(at(26, 14, 59))     # cumartesi
    assert sa.off_hours(at(26, 15))
    assert sa.off_hours(at(27, 12))             # pazar


def test_next_slot_keeps_calls_in_window():
    assert sa.next_slot(at(28, 12)) == at(28, 12)
    assert sa.next_slot(at(28, 7)) == at(28, 9, 30)
    assert sa.next_slot(at(28, 22)) == at(29, 9, 30)
    assert sa.next_slot(at(28, 21)) == at(29, 9, 30)


def test_phone_only_turkish_numbers():
    assert sa.phone_e164("+90 532 123 45 67") == "905321234567"
    assert sa.phone_e164("05321234567") == "905321234567"
    assert sa.phone_e164("5321234567") == "905321234567"
    assert sa.phone_e164("+358404492805") is None
    assert sa.phone_e164("123") is None


class FakeConn:
    def __init__(self, recent=()):
        self.recent = set(recent)
        self.inserted = []

    def execute(self, sql, params=None):
        if sql.lstrip().startswith("SELECT telefon"):
            return type("R", (), {"fetchall": lambda _self: [(p,) for p in params[1] if p in self.recent]})()
        if sql.lstrip().startswith("INSERT"):
            self.inserted.append(params)
        return None


def test_add_skips_do_not_call_foreign_and_recent():
    conn = FakeConn(recent={"905320000003"})
    items = [
        {"telefon": "05320000001", "ad": "A", "lead_id": "1"},
        {"telefon": "05320000002", "ad": "B", "lead_id": "2", "etiketler": ["Aranmamalı"]},
        {"telefon": "+358404492805", "ad": "C", "lead_id": "3"},
        {"telefon": "05320000003", "ad": "D", "lead_id": "4"},
        {"telefon": "+905320000001", "ad": "A2", "lead_id": "5"},
    ]
    out = sa.add(conn, items, kaynak="etiket", created_by="y", etiket="Etsy eğitimi")
    assert out == {"eklendi": 1, "atlandi_etiket": 1, "atlandi_numara": 1, "atlandi_tekrar": 1}
    assert conn.inserted[0][1] == "905320000001"


def test_dispatch_does_nothing_until_line_is_open(monkeypatch):
    monkeypatch.delenv("SATICAN_ARAMA", raising=False)
    assert sa.dispatch()["gonderilen"] == 0


def test_notify_team_goes_to_owner(monkeypatch):
    from pusula import satican_zoho

    monkeypatch.delenv("PUSULA_SHADOW_EMAIL", raising=False)
    monkeypatch.setattr(satican_zoho, "find", lambda _p: {"module": "Leads", "id": "9", "ad": "Ali Veli", "sahip": "Deniz Yıldız",
                                                          "sahip_eposta": "deniz.yildiz@example.com"})
    sent = []
    out = satican_zoho.notify_team("05321234567", "Premium'u sordu.", send=lambda text, to: sent.append((text, to)))
    assert out["kime"] == "Deniz Yıldız" and sent[0][1] == "deniz.yildiz@example.com"
    assert sent[0][0].startswith("SatıCan: Ali Veli (+905321234567) sizinle görüşmek istiyor.\nPremium'u sordu.")


def test_rule_leaves_morning_calls_to_team():
    class Rows:
        def fetchall(self):
            return [("1", at(26, 16)), ("2", at(26, 12))]

    conn = type("C", (), {"execute": lambda self, *a: Rows()})()
    assert sa.rule_candidates(conn, at(26, 19)) == ["1"]   # cumartesi akşam: yalnız mesai dışı kayıt
    assert sa.rule_candidates(conn, at(28, 22)) == []      # pazartesi gece: arama salı 09:30'a, mesaiye düşer
    assert sa.rule_candidates(conn, at(27, 8)) == ["1"]    # pazar sabahı: ekip yok


def test_status_filter_criteria_and_skips():
    assert sa.criteria("Düşünmek İstiyor", None) == "(Lead_Status:equals:Düşünmek İstiyor)"
    assert sa.criteria("A (b), c", "Etsy eğitimi") == r"((Lead_Status:equals:A \(b\)\, c)and(Tag:equals:Etsy eğitimi))"
    with pytest.raises(ValueError):
        sa.criteria(None, None)
    assert sa.filter_label("Satış Fırsatı", "Kamp formu") == "Satış Fırsatı · #Kamp formu"


def test_team_phone_from_people(monkeypatch):
    from pusula import satican_ekip as se

    monkeypatch.delenv(se.MAIN_NUMBER_ENV, raising=False)
    assert se.member_phone({"Mobile": "90-5320000001", "Work_phone": ""}) == "905320000001"
    # Santralin ana numarası kişi numarası değil; yurt dışı aranmaz.
    assert se.member_phone({"Mobile": "", "Work_phone": "903129631963"}) is None
    assert se.member_phone({"Mobile": "49-15100000000", "Work_phone": "0532 000 00 02"}) == "905320000002"
    rows = se.people_members([
        {"1": [{"EmailID": "Deniz@Ornek.com", "FirstName": "Deniz", "LastName": "Yıldız", "Employeestatus": "Active",
                "Department": "Satış", "Mobile": "05320000001"}]},
        {"2": [{"EmailID": "eski@ornek.com", "FirstName": "Eski", "Employeestatus": "Resigned"}]},
    ])
    assert rows == [{"eposta": "deniz@ornek.com", "ad": "Deniz Yıldız", "birim": "Satış", "telefon": "905320000001", "hitap": None}]
    assert "satıcan deneme" in sa.SKIP_TAGS and se.TAG.lower() in sa.SKIP_TAGS


def test_team_intro_is_short_and_context_knows_the_callee():
    from pusula import satican_ekip as se

    at = datetime(2026, 12, 28, 14, 0, tzinfo=TZ)
    sales = {"ad": "Deniz Yıldız", "hitap": "Bey", "birim": se.SALES_UNIT}
    other = {"ad": "Ece Kaya", "hitap": None, "birim": "Destek"}
    assert se.intro_message(sales, at).startswith("İyi günler Deniz Bey, ben Can")
    assert se.intro_message(sales, at).endswith("Nasılsınız?")
    assert "aynı ekipteyiz" in se.team_context(sales, "tanisma") and "'Deniz Bey'" in se.team_context(sales, "tanisma")
    assert "aynı ekipteyiz" not in se.team_context(other, "tanisma") and "'Ece'" in se.team_context(other, "tanisma")
    assert "satış denemesi" in se.team_context(other, "satis")
    assert se.people_members([{"1": [{"EmailID": "a@b.c", "FirstName": "Ece", "Employeestatus": "Active",
                                      "Gender": "Kadın"}]}])[0]["hitap"] == "Hanım"


def test_guest_needs_name_and_turkish_number():
    from pusula import satican_ekip as se

    with pytest.raises(ValueError):
        se.add_guest("", "05320000001")
    with pytest.raises(ValueError):
        se.add_guest("Deniz", "+49 151 0000000")


def test_recording_byte_range():
    from pusula.satican_ses import byte_range

    assert byte_range(None, 1000, 400) == (0, 399)
    assert byte_range("bytes=0-", 1000, 400) == (0, 399)
    assert byte_range("bytes=400-", 1000, 400) == (400, 799)
    assert byte_range("bytes=900-950", 1000, 400) == (900, 950)
    assert byte_range("bytes=-100", 1000, 400) == (900, 999)
    with pytest.raises(ValueError):
        byte_range("bytes=1000-", 1000, 400)


def test_share_link_signature():
    from pusula.satican_ses import share_ok, share_sig

    secret = b"x" * 32
    sig = share_sig("conv_abc123def456", 2000, secret)
    assert share_ok("conv_abc123def456", 2000, sig, secret, 1999)
    assert not share_ok("conv_abc123def456", 2000, sig, secret, 2001)
    assert not share_ok("conv_other1234567", 2000, sig, secret, 1999)


def test_late_calls_matched_by_person_and_time():
    from pusula import satican_ekip as se

    at = datetime(2026, 12, 28, 19, 44, tzinfo=TZ)
    rows = [{"id": 1, "created_by": "ekip:deniz@ornek.com", "planlanan": at},
            {"id": 2, "created_by": "ekip:ece@ornek.com", "planlanan": at}]
    ts = int(at.timestamp())
    convs = [{"conversation_id": "conv_a", "user_id": "deniz@ornek.com", "start_time_unix_secs": ts + 20},
             {"conversation_id": "conv_b", "user_id": "ece@ornek.com", "start_time_unix_secs": ts + 900}]
    assert se.match_calls(rows, convs) == {1: "conv_a"}


def test_after_call_status_ladder_and_outcomes():
    from pusula import satican_sonrasi as ss

    assert ss.next_status("ulasilamadi", None) == "1.Arama-Ulaşılamadı"
    assert ss.next_status("ulasilamadi", "1.Arama-Ulaşılamadı") == "2.Arama-Ulaşılamadı"
    # Ekip sırası: 2.Arama'dan sonra Aging; Aging'deki aday 1.Arama'ya geri çekilmez.
    assert ss.next_status("ulasilamadi", "2.Arama-Ulaşılamadı") == "Aging"
    assert ss.next_status("ulasilamadi", "3.Arama-Ulaşılamadı") == "Aging"
    assert ss.next_status("ulasilamadi", "Aging") is None
    # İlerlemiş adayın durumu ulaşılamadı yüzünden geri çekilmez.
    assert ss.next_status("ulasilamadi", "Satış Fırsatı") is None
    assert ss.next_status("dusunecek", "Yeni Müşteri Adayı") == "Düşünmek İstiyor"
    assert ss.next_status("randevu", "Randevu") is None
    assert ss.next_status("mevcut_uye", "Aging") is None
    answered = {"metadata": {"call_duration_secs": 90, "phone_call": {"call_result": "answered"}},
                "transcript": [{"role": "user", "message": "Çok pahalı."}],
                "analysis": {"data_collection_results": {"sonuc": {"value": "Fiyat"}, "ozet": {"value": "Bütçe yok."}}}}
    assert ss.outcome(answered) == ("fiyat", "Bütçe yok.")
    # Açıp hiç konuşmadan kapatan ulaşılamadı sayılır.
    silent = {**answered, "transcript": [{"role": "user", "message": "..."}, {"role": "agent", "message": "Alo?"}]}
    assert ss.outcome(silent)[0] == "ulasilamadi"
    assert ss.outcome({"metadata": {"call_duration_secs": 0}, "analysis": {}})[0] == "ulasilamadi"
    assert ss.notified({"transcript": [{"tool_calls": [{"tool_name": "ekibe_haber"}]}]})
    text = ss.note_text(at=datetime(2026, 12, 29, 20, 5, tzinfo=TZ), direction="outbound", seconds=125, code="fiyat",
                        summary="Bütçe yok.", link="https://x", suggested="Almadı-Fiyat Şoku/Bütçe Yetersizliği")
    assert text.startswith("SatıCan giden görüşme · 29.12.2026 20:05 · 2:05") and "Önerilen durum" in text


def test_trial_opening_and_context_use_the_name():
    from pusula import satican_ekip as se
    from pusula.satican_arama import _opening

    at = datetime(2026, 12, 29, 12, 0, tzinfo=TZ)
    assert _opening({"kaynak": "kural"}, at, "Deniz Bey").startswith("İyi günler Deniz Bey, ben Can")
    assert _opening({"kaynak": "elle", "neden": "Deneme"}, at, "Ece").startswith("İyi günler Ece, ben Can")
    assert _opening({"kaynak": "kural"}, at).startswith("İyi günler, ben Can")
    ctx = se.team_context({"ad": "Deniz Yıldız", "hitap": "Bey", "birim": se.SALES_UNIT}, "satis")
    assert "3-4 cevapta bir" in ctx and "en fazla iki" not in ctx


def test_customer_name_used_only_when_clean():
    from pusula import satican_ad as sa
    from pusula.satican_arama import _agent_override

    assert sa.address("ahmet yılmaz") == "Ahmet Bey"
    assert sa.address("AYSE KAYA") == "Ayşe Hanım"
    assert sa.address("i\u0307brahim") == "İbrahim Bey"
    assert sa.address("omer") == "Ömer Bey"
    for bad in ("Deniz Yıldız", "Umut", "test", "asd asd", "ahmet123", ".", "", None):
        assert sa.address(bad) == ""
    assert not set(map(sa._fold, sa.MALE)) & set(map(sa._fold, sa.FEMALE))
    at = datetime(2026, 12, 29, 20, 0, tzinfo=TZ)
    named = _agent_override({"kaynak": "kural"}, at, "Ece Hanım", "TALIMAT")
    assert named["first_message"].startswith("İyi akşamlar Ece Hanım, ben Can")
    assert named["prompt"]["prompt"].endswith("TALIMAT") and "'Ece Hanım'" in named["prompt"]["prompt"]
    plain = _agent_override({"kaynak": "kural"}, at, "", "")
    assert plain["first_message"].startswith("İyi akşamlar, ben Can") and "prompt" not in plain


def test_official_holiday_is_off_hours():
    from pusula.satican_arama import off_hours

    assert off_hours(datetime(2027, 1, 1, 12, 0, tzinfo=TZ))  # Yılbaşı, cuma
    assert not off_hours(datetime(2027, 1, 4, 12, 0, tzinfo=TZ))  # pazartesi


def test_dispatch_waits_for_call_window_and_state_from_conversation(monkeypatch):
    monkeypatch.setenv("SATICAN_ARAMA", "1")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    monkeypatch.setenv("ELEVENLABS_SATICAN_PHONE_ID", "p")
    night = datetime(2027, 1, 2, 23, 0, tzinfo=TZ)
    assert sa.dispatch(night) == {"gonderilen": 0, "neden": "arama saati dışı"}
    assert sa.in_window(datetime(2027, 1, 2, 9, 30, tzinfo=TZ)) and not sa.in_window(night)
    answered = {"status": "done", "metadata": {"call_duration_secs": 80, "phone_call": {"call_result": "answered"}},
                "transcript": [{"role": "user", "message": "Efendim?"}]}
    assert sa.call_state(answered) == "arandi"
    assert sa.call_state({"status": "failed", "metadata": {"call_duration_secs": 0}}) == "ulasilamadi"
    assert sa.call_state({"status": "in-progress", "metadata": {}}) is None


def test_new_year_wish_only_on_january_first():
    from pusula.satican_arama import _opening

    first = datetime(2027, 1, 1, 14, 0, tzinfo=TZ)
    assert _opening({"kaynak": "elle", "neden": ""}, first, "Deniz Bey").startswith(
        "İyi günler Deniz Bey, yeni yılınız kutlu olsun, ben Can")
    assert _opening({"kaynak": "kural"}, first).startswith("İyi günler, yeni yılınız kutlu olsun, ben Can")
    assert "yeni yıl" not in _opening({"kaynak": "kural"}, datetime(2027, 1, 2, 14, 0, tzinfo=TZ))


def test_openings_introduce_ai_assistant_and_success_notice():
    from pusula import satican_sonrasi as ss
    from pusula.satican_arama import _opening

    at = datetime(2027, 1, 2, 11, 0, tzinfo=TZ)
    rule = _opening({"kaynak": "kural"}, at, "Deniz Bey")
    assert rule.startswith("İyi günler Deniz Bey, ben Can, Rexven'in yapay zekâ asistanıyım.") and "tanımak" in rule
    manual = _opening({"kaynak": "elle", "neden": "Geçen hafta size ulaşamadık"}, at)
    assert "asistanıyım. Geçen hafta size ulaşamadık. Size en uygun" in manual
    text = ss.success_text(who="Ece Kaya", phone="0555 000 00 00", at=at, direction="outbound", seconds=185,
                           code="dusunecek", summary="Eşiyle konuşacak.", link="https://k", zoho=None)
    assert text.splitlines() == ["SatıCan giden görüşme: Ece Kaya (0555 000 00 00) · 11:00 · 3:05",
                                 "Sonuç: Düşünecek", "Özet: Eşiyle konuşacak.", "[Kaydı dinle](https://k)"]


def test_dial_failure_counts_as_unreached():
    assert sa.dial_failed("dial failed with 486 Busy Here (SIP 486)")
    assert sa.dial_failed("Dial failed with 480 Temporarily Unavailable (SIP 480)")
    assert not sa.dial_failed("batch_calling_agreement_required")
    assert not sa.dial_failed(None)



def test_ladder_drops_leads_the_team_moved():
    rows = [{"id": 1, "kaynak": "etiket", "etiket": "1.Arama-Ulaşılamadı", "lead_id": "a"},
            {"id": 2, "kaynak": "etiket", "etiket": "1.Arama-Ulaşılamadı", "lead_id": "b"},
            {"id": 3, "kaynak": "etiket", "etiket": "2.Arama-Ulaşılamadı", "lead_id": "c"},
            {"id": 4, "kaynak": "etiket", "etiket": "Aging · #kampanya", "lead_id": "d"},
            {"id": 5, "kaynak": "elle", "etiket": "Tanışma", "lead_id": "e"},
            {"id": 6, "kaynak": "etiket", "etiket": "1.Arama-Ulaşılamadı", "lead_id": "f"}]
    live = {"a": "1.Arama-Ulaşılamadı", "b": "Randevu", "c": "Aging", "d": "Randevu", "e": "Randevu"}
    # f Zoho'dan okunamadı: atlanmaz (kayıt silindiyse arama sonrası zaten yazılmaz).
    assert sa.ladder_mismatch(rows, live) == [2, 3]


def test_new_leads_paused_and_second_call_window():
    assert sa.NEW_LEADS_PAUSED and sa.add_rule() == {"beklemede": True}
    assert sa.SECOND_AFTER < sa.SECOND_BY == sa.timedelta(hours=48)
