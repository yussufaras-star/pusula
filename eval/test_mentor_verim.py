"""Mentor verimliliği ve temas senkronu (ağ / veritabanı yok)."""

from datetime import datetime, timedelta, timezone

from pusula.ingest.mentor_temas import booking_rows, classify, rows_for
from pusula.mentor_verim import active_rollup, meeting_minutes, meeting_rollup, mentor_row

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
MENTORS = {"okan.tiras@rexven.com": "okan"}


def mail(sender: str, to: list[str], time: str = "2026-12-20T10:00:00+03:00", mid: str = "m1") -> dict:
    return {"message_id": mid, "time": time, "from": {"email": sender}, "to": [{"email": t} for t in to], "cc": None}


ADR = {"musteri@gmail.com"}


def test_classify_direction_and_counterparty() -> None:
    assert classify(mail("okan.tiras@rexven.com", ["musteri@gmail.com"]), MENTORS, ADR) == ("okan", True)
    assert classify(mail("Musteri@Gmail.com", ["okan.tiras@rexven.com"]), MENTORS, ADR) == ("okan", False)
    # İç mailler, kargo bildirimleri ve başka müşteriyle yazışma bu müşteriye sayılmaz.
    assert classify(mail("nihat.kemer@rexven.com", ["okan.tiras@rexven.com"]), MENTORS, ADR) is None
    assert classify(mail("noreply@fedex.com", ["okan.tiras@rexven.com"]), MENTORS, ADR) is None
    assert classify(mail("okan.tiras@rexven.com", ["baska@gmail.com"]), MENTORS, ADR) is None
    # Başka çalışanın müşteriyle maili mentora yazılmaz.
    assert classify(mail("ayse.kar@rexven.com", ["musteri@gmail.com"]), MENTORS, ADR) is None


def test_rows_for_keeps_only_mentor_mails() -> None:
    rows = rows_for("c1", [mail("okan.tiras@rexven.com", ["m@x.com"]), mail("ayse.kar@rexven.com", ["m@x.com"], mid="m2")], MENTORS, {"m@x.com"})
    assert rows == [("m1", "c1", "okan", True, datetime.fromisoformat("2026-12-20T10:00:00+03:00"))]


def test_booking_rows_map_staff_and_contact() -> None:
    appts = [
        {"booking_id": "b1", "staff_name": "Okan TIRAŞ", "customer_email": "M@x.com", "iso_start_time": "2026-12-20T10:00:00+03:00", "status": "completed"},
        {"booking_id": "b2", "staff_name": "Ayşe Kar", "customer_email": "m@x.com", "iso_start_time": "2026-12-20T10:00:00+03:00", "status": "completed"},
        {"booking_id": "b3", "staff_name": "Okan Tıraş", "customer_email": "biri@rexven.com", "iso_start_time": "2026-12-20T10:00:00+03:00"},
        {"booking_id": "b4", "staff_name": "Okan Tıraş", "customer_email": "yeni@x.com", "iso_start_time": "2026-12-21T10:00:00+03:00", "status": "no_show"},
    ]
    rows = booking_rows(appts, {"okan tiras": "okan"}, {"m@x.com": "c1"})
    assert [(r[0], r[1], r[2], r[4]) for r in rows] == [("b1", "okan", "c1", "katildi"), ("b4", "okan", None, "katilmadi")]


def test_active_rollup_threshold_and_unmeasured() -> None:
    rows = [
        ("Okan", True, -1, 5, 0),
        ("Okan", True, 0, 2, 0),
        ("Okan", True, 10, 3, 60),
        ("Okan", True, 30, 4, 200),
        ("Okan", True, 100, 1, 150),
        ("Okan", False, 300, 9, 5000),  # ücretsiz müşteri orana girmez
    ]
    a = active_rollup(rows, 30)["Okan"]
    assert (a["olculen"], a["olculemeyen"], a["aktif"], a["urun"]) == (10, 5, 5, 410)
    assert a["aktif_oran"] == 50.0
    assert a["urun_musteri"] == 41.0
    assert active_rollup(rows, 100)["Okan"]["aktif"] == 1


def session(join_min: int, leave_min: int | None, customer_sec: float, c_join: int = 2, c_leave: int | None = None) -> dict:
    base = NOW - timedelta(days=1)
    return {
        "rep_id": "okan",
        "presenter_join": base + timedelta(minutes=join_min),
        "presenter_leave": None if leave_min is None else base + timedelta(minutes=leave_min),
        "customer_join": base + timedelta(minutes=c_join) if customer_sec else None,
        "customer_leave": None if c_leave is None else base + timedelta(minutes=c_leave),
        "customer_sec": customer_sec,
    }


def test_meeting_minutes_capped_when_room_left_open() -> None:
    # Normal: 30 dk birlikte + 2 dk bekleme.
    assert meeting_minutes(session(0, 32, 30 * 60, c_leave=32), NOW) == 32
    # Çıkışı kaydedilmemiş oturum bir gün boyunca sayılmaz: müşterinin süresi + 10 dk.
    assert meeting_minutes(session(0, None, 20 * 60), NOW) == 30


def test_meeting_rollup_counts_no_shows() -> None:
    out = meeting_rollup([session(0, 32, 30 * 60, c_leave=32), session(0, 10, 0)], NOW)["okan"]
    assert (out["gorusme"], out["gelmedi"], out["dk"]) == (1, 1, 32)


def test_mentor_row_per_customer_and_coverage() -> None:
    row = mentor_row(
        paid={"c1", "c2", "c3", "c4"},
        act=None,
        meet={"gorusme": 2, "gelmedi": 1, "dk": 60.0},
        mail={"giden": 10, "gelen": 10},
        touched={"c1", "c2", "x9"},  # ücretsiz müşteri kapsamaya girmez
    )
    assert row["mail_saat"] == round((10 * 3 + 10 * 1) / 60, 1)
    assert row["toplam_saat"] == round(100 / 60, 1)
    assert row["dk_musteri"] == 25.0
    assert row["gorusme_musteri"] == 0.5
    assert row["mail_musteri"] == 5.0
    assert (row["kapsanan"], row["kapsama"]) == (2, 50.0)
    assert row["aktif_oran"] is None
    assert mentor_row(paid=set(), act=None, meet=None, mail=None, touched=set())["dk_musteri"] is None


def test_handover_at_first_mentor_esleme_transition() -> None:
    from pusula.ingest.mentor_devir import handover_at

    tl = [
        {"audited_time": "2026-12-03T19:51:55+03:00", "field_history": [{"api_name": "Status", "_value": {"new": "Clemta Satış Datası", "old": "Mentor Eşleme"}}]},
        {"audited_time": "2026-12-03T19:50:43+03:00", "field_history": [{"api_name": "Status", "_value": {"new": "Mentor Eşleme", "old": "Onboarding"}}]},
        {"audited_time": "2026-12-02T12:48:54+03:00", "action": "task_assigned", "field_history": None},
    ]
    assert handover_at(tl) == datetime.fromisoformat("2026-12-03T19:50:43+03:00")
    assert handover_at(tl[2:]) is None


def test_first_meetings_after_handover() -> None:
    from pusula.mentor_verim import first_meetings

    d = NOW - timedelta(days=20)
    handovers = [("t1", "c1", "okan", d), ("t2", "c2", "okan", d), ("t3", "c3", "okan", NOW - timedelta(days=2)), ("t4", "c4", None, d)]
    visits = [
        ("okan", "c1", d - timedelta(days=30)),  # devirden çok önceki randevu sayılmaz
        ("okan", "c1", d + timedelta(days=3)),
        ("okan", "c1", d + timedelta(days=9)),
        ("zafer", "c2", d + timedelta(days=1)),  # başka mentorun görüşmesi sayılmaz
    ]
    m = first_meetings(handovers, visits, NOW)["okan"]
    assert m["devir"] == 3
    assert m["gunler"] == [3.0]
    assert (m["bekleyen"], m["geciken"]) == (2, 1)


def test_onboarding_stats_and_waiting() -> None:
    from pusula.mentor_verim import onboarding

    s = datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    out = onboarding([(s, s + timedelta(hours=12), "Mentor Eşleme"), (s, s + timedelta(days=3), "Mentor Eşleme"), (s, None, "Onboarding")], NOW)
    assert (out["satis"], out["adet"], out["bekleyen"]) == (3, 2, 1)
    assert out["ortanca"] == 1.8 and out["bir_gun"] == 1 and out["uc_gun"] == 2
    assert out["aylik"] == [{"ay": "2026-12", "adet": 2, "ortanca": 1.8}]
    assert out["bekleyen_durum"][0]["durum"] == "Onboarding"


def test_handover_mentor_from_owner_change() -> None:
    from pusula.ingest.mentor_devir import handover_mentor

    tl = [
        {"audited_time": "2026-12-03T19:51:55+03:00", "field_history": [{"api_name": "Owner", "_value": {"new": "Leila Mahmoudy", "old": "Oğuzhan Sandıkçı"}}]},
        {"audited_time": "2026-12-03T19:51:00+03:00", "field_history": [{"api_name": "Owner", "_value": {"new": "Oğuzhan Sandıkçı", "old": "Burcu Özkan"}}]},
    ]
    assert handover_mentor(tl, {"oguzhan sandikci": "oguz"}) == "oguz"
    assert handover_mentor(tl[:1], {"oguzhan sandikci": "oguz"}) is None
