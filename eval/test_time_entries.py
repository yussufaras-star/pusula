"""Temsilcinin girdiği zaman kayıtları: doluluk etkisi, kurallar, Cliq metinleri (veritabanısız)."""

from datetime import date, datetime

import pytest

from pusula import time_entries as te
from pusula.metrics import TZ, finish
from pusula.occupancy import aggregate, day_timeline, gaps_report

MONDAY = date(2026, 12, 7)
SUNDAY = date(2026, 12, 6)


def at(hour: int, minute: int = 0, day: date = MONDAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


def entry(kind: str, start: datetime, end: datetime, status: str = "onayli", rep: str = "r1", note=None, id=1):
    return te.TimeEntry(id, rep, start.date(), kind, start, end, note, status)


# --- doluluk -------------------------------------------------------------------------


def test_entered_break_replaces_automatic_break() -> None:
    # 09-11 dolu, 11-12 boş, 12-14 dolu, 14-15:30 boş, 15:30-18 dolu.
    busy = [(at(9), at(11)), (at(12), at(14)), (at(15, 30), at(18))]
    auto = day_timeline(busy, MONDAY, at(23))
    # Otomatik: en uzun boşluktan (90 dk) 75 dk mola.
    assert auto.total("mola") == pytest.approx(75)
    t = day_timeline(busy, MONDAY, at(23), breaks=[(at(11), at(12))])
    # Girilen 60 dk mola; diğer 90 dk boşluk kayıp.
    assert t.total("mola") == pytest.approx(60)
    assert t.total("kayip") == pytest.approx(90)


def test_entered_break_over_limit_is_lost() -> None:
    busy = [(at(9), at(12)), (at(14), at(18))]
    t = day_timeline(busy, MONDAY, at(23), breaks=[(at(12), at(14))])
    assert t.total("mola") == pytest.approx(75)
    assert t.total("kayip") == pytest.approx(45)
    assert [s.kind for s in t.segments if s.start >= at(12)][:2] == ["mola", "kayip"]


def test_entered_break_does_not_cover_activity() -> None:
    busy = [(at(9), at(18))]
    t = day_timeline(busy, MONDAY, at(23), breaks=[(at(12), at(13))])
    assert t.total("mola") == 0
    assert t.total("dolu") == pytest.approx(540)


def test_outage_is_lost_but_shown_separately() -> None:
    # 10-11 elektrik kesintisi; 12-13:15 boşluk mola olur.
    busy = [(at(9), at(10)), (at(11), at(12)), (at(13, 15), at(18))]
    t = day_timeline(busy, MONDAY, at(23), outages=[(at(10), at(11))])
    assert t.total("kesinti") == pytest.approx(60)
    assert t.total("mola") == pytest.approx(75)
    assert t.total("kayip") == 0
    row = finish(aggregate({("r1", MONDAY): t}, "rep")[0])
    assert row["kesinti_dk"] == pytest.approx(60)
    assert row["kayip_dk"] == pytest.approx(60)
    assert any(g["kind"] == "kesinti" for g in gaps_report(t))


def test_outage_is_not_used_as_break() -> None:
    # Tek boşluk 10-12, tamamı kesinti: mola düşülmez.
    busy = [(at(9), at(10)), (at(12), at(18))]
    t = day_timeline(busy, MONDAY, at(23), outages=[(at(10), at(12))])
    assert t.total("mola") == 0
    assert t.total("kesinti") == pytest.approx(120)


def test_makeup_closes_outage_first_then_longest_loss() -> None:
    busy = [(at(9), at(10)), (at(11), at(12)), (at(13, 15), at(14)), (at(14, 30), at(18))]
    t = day_timeline(busy, MONDAY, at(23), outages=[(at(10), at(11))], makeup_min=80)
    # 60 dk kesinti + 20 dk (14:00-14:30 kaybından) telafi.
    assert t.total("telafi") == pytest.approx(80)
    assert t.total("kesinti") == 0
    assert t.total("kayip") == pytest.approx(10)
    row = finish(aggregate({("r1", MONDAY): t}, "rep")[0])
    assert row["telafi_dk"] == pytest.approx(80)
    assert row["kayip_dk"] == pytest.approx(10)
    assert row["dolu_dk"] == pytest.approx(t.total("dolu") + 80)
    assert all(g["kind"] != "telafi" for g in gaps_report(t))


def test_makeup_larger_than_loss_stops_at_zero() -> None:
    busy = [(at(9), at(12)), (at(13, 30), at(18))]
    t = day_timeline(busy, MONDAY, at(23), makeup_min=120)
    assert t.total("telafi") == pytest.approx(15)
    assert t.total("kayip") == 0
    assert t.total("mola") == pytest.approx(75)


def test_entries_reach_timelines_for() -> None:
    from pusula.metrics import Span
    from pusula.occupancy import timelines_for

    worked = {("r1", MONDAY): [(at(9), at(10), "dolu"), (at(12), at(18), "dolu")]}
    items = [entry("mola", at(10), at(10, 30)), entry("kesinti", at(10, 30), at(12), id=2)]
    out = timelines_for(
        Span.day(MONDAY), at(23), rep_ids=["r1"], intervals=worked, leaves=set(), excused={},
        entries={("r1", MONDAY): items},
    )
    t = out[("r1", MONDAY)]
    assert t.total("mola") == pytest.approx(30)
    assert t.total("kesinti") == pytest.approx(90)


# --- kurallar ------------------------------------------------------------------------


def test_validate_rules() -> None:
    ok = dict(today=MONDAY, others=[])
    assert te.validate("mola", MONDAY, at(12), at(13), **ok) is None
    assert te.validate("uyku", MONDAY, at(12), at(13), **ok)
    assert "sonra" in te.validate("mola", MONDAY, at(13), at(12), **ok)
    assert "mesai içinde" in te.validate("kesinti", MONDAY, at(8), at(10), **ok)
    assert "mesai dışında" in te.validate("telafi", MONDAY, at(17), at(19), **ok)
    assert te.validate("telafi", MONDAY, at(18), at(19, 30), **ok) is None
    assert "4 saat" in te.validate("telafi", MONDAY, at(18), at(23), **ok)
    # Pazar mesai yok: telafi olur (haftanın bir gününü kapatır), mola olmaz.
    sun = dict(today=MONDAY, others=[])
    assert te.validate(
        "telafi", SUNDAY, at(10, day=SUNDAY), at(12, day=SUNDAY), for_day=date(2026, 12, 5), **sun
    ) is None
    assert "hangi günün" in te.validate("telafi", SUNDAY, at(10, day=SUNDAY), at(12, day=SUNDAY), **sun)
    assert "mesai yok" in te.validate("mola", SUNDAY, at(10, day=SUNDAY), at(11, day=SUNDAY), today=MONDAY, others=[])
    assert "İleri" in te.validate("mola", MONDAY, at(12), at(13), today=SUNDAY, others=[])
    assert "gün öncesine" in te.validate("mola", MONDAY, at(12), at(13), today=date(2026, 12, 12), others=[])


def test_validate_rejects_overlap() -> None:
    other = entry("egitim", at(10), at(11), status="bekliyor")
    msg = te.validate("kesinti", MONDAY, at(10, 30), at(12), today=MONDAY, others=[other])
    assert msg and "eğitim" in msg
    assert te.validate("kesinti", MONDAY, at(11), at(12), today=MONDAY, others=[other]) is None


def test_only_break_skips_approval() -> None:
    assert te.NEEDS_APPROVAL == {"egitim", "kesinti", "telafi"}


# --- Cliq ----------------------------------------------------------------------------


def test_signature_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUSULA_SESSION_SECRET", "x" * 40)
    sig = te.sign(7)
    assert te.verify(7, sig)
    assert not te.verify(8, sig)
    assert not te.verify(7, "")
    assert te.decision_url("https://p.example/", 7) == f"https://p.example/api/zaman/karar?id=7&imza={sig}"


def test_approval_text_mentions_activity() -> None:
    telafi = entry("telafi", at(18), at(19, 30), status="bekliyor", note="kesinti telafisi")
    text = te.approval_text(telafi, "Ayşe", "https://x/karar", 12)
    assert "Telafi: 07.12 18:00–19:30 (1 sa 30 dk)" in text
    assert "karar anında ölçülür" in text and "kesinti telafisi" in text and "(https://x/karar)" in text
    assert "kaydı var" not in text  # telafide anlık sayı yazılmaz (akşam verisi sabah gelir)
    kesinti = entry("kesinti", at(10), at(11), status="bekliyor")
    assert "Dikkat" in te.approval_text(kesinti, "Ayşe", "u", 3)
    assert "kayıt var" not in te.approval_text(kesinti, "Ayşe", "u", 0)


def test_digest_groups_by_rep_and_lists_missing() -> None:
    items = [
        entry("mola", at(12), at(13), rep="r1"),
        entry("kesinti", at(10), at(10, 40), status="bekliyor", rep="r1", note="elektrik", id=2),
        entry("egitim", at(15), at(16), status="reddedildi", rep="r2", id=3),
    ]
    text = te.digest_text(MONDAY, items, {"r1": "Ayşe", "r2": "Burak", "r3": "Cem"})
    assert text is not None
    assert "*Ayşe* — Mola 1 sa · Kesinti 40 dk" in text
    assert "⏳ Kesinti 10:00–10:40 (40 dk) — elektrik · onay bekliyor" in text
    assert "*Burak*\n✗ Eğitim" in text
    assert "Kayıt girmeyen: Cem" in text
    assert te.digest_text(MONDAY, [], {"r1": "Ayşe"}) is None


# --- API -----------------------------------------------------------------------------

SECRET = "test-session-secret-that-is-longer-than-32-characters"


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient

    from pusula.panel_data import Rep
    from pusula.web import app as web_app
    from pusula.web import time_entries as route

    monkeypatch.setenv("PUSULA_SESSION_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL_POOLED", "postgres://test")
    store: dict[int, te.TimeEntry] = {}
    sent: list[tuple[str, object]] = []

    def add_entry(rep_id, day, kind, start, end, note, *, by, now, for_day=None):
        item = te.TimeEntry(
            len(store) + 1, rep_id, day, kind, datetime.combine(day, start, tzinfo=TZ),
            datetime.combine(day, end, tzinfo=TZ), note, "bekliyor" if kind in te.NEEDS_APPROVAL else "onayli",
            for_day=for_day,
        )
        store[item.id] = item
        return item

    def decide(entry_id, approve, *, by, credited_min=None):
        item = store[entry_id]
        if item.status == "bekliyor":
            item = store[entry_id] = te.TimeEntry(
                item.id, item.rep_id, item.day, item.kind, item.start, item.end, item.note,
                "onayli" if approve else "reddedildi", for_day=item.for_day, credited_min=credited_min,
            )
        return item

    measured = {"m": te.Measure(47.0, True, None, [(datetime(2026, 12, 7, 18, 5, tzinfo=TZ), 300)], 2, 0, 1)}

    monkeypatch.setattr(route, "load_reps", lambda: [Rep("r1", "Ayşe")])
    monkeypatch.setattr(route, "_rep_email", lambda rep_id: "ayse@x")
    monkeypatch.setattr(te, "add_entry", add_entry)
    monkeypatch.setattr(te, "get_entry", lambda i: store.get(i))
    monkeypatch.setattr(te, "decide", decide)
    monkeypatch.setattr(te, "notify_approval", lambda e, name, base: sent.append(("onay", (e.id, name, base))))
    monkeypatch.setattr(te, "notify_decision", lambda e, email: sent.append(("karar", (e.status, email))))
    monkeypatch.setattr(te, "measure", lambda e: measured["m"])
    client = TestClient(web_app.app)
    client.measured = measured
    return client, store, sent


def login(client, role: str = "rep") -> None:
    from pusula.panel_auth import AuthUser
    from pusula.web.auth import encode_session

    user = AuthUser("ayse@x" if role == "rep" else "yusuf.aras@rexven.com", role, "r1" if role == "rep" else None, "Ayşe")
    client.cookies.set("pusula_session", encode_session(user))


def test_rep_entry_goes_to_approval_and_link_decides(api) -> None:
    client, store, sent = api
    login(client)
    res = client.post("/api/time-entries", json={"kind": "kesinti", "day": "2026-12-07", "start": "10:00", "end": "10:40", "rep_id": "baska"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "bekliyor"
    assert store[1].rep_id == "r1"  # temsilci başkası adına giremez
    assert sent == [("onay", (1, "Ayşe", "http://testserver/"))]

    client.cookies.clear()
    bad = client.get("/api/zaman/karar", params={"id": 1, "imza": "yanlis"})
    assert bad.status_code == 404
    page = client.get("/api/zaman/karar", params={"id": 1, "imza": te.sign(1)})
    assert page.status_code == 200 and "Onayla" in page.text and store[1].status == "bekliyor"
    done = client.post("/api/zaman/karar", content=f"id=1&imza={te.sign(1)}&karar=onay",
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert done.status_code == 200 and "Onaylandı" in done.text
    assert store[1].status == "onayli"
    assert sent[-1] == ("karar", ("onayli", "ayse@x"))
    again = client.post("/api/zaman/karar", content=f"id=1&imza={te.sign(1)}&karar=red",
                        headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert "daha önce" in again.text and store[1].status == "onayli"


def test_break_needs_no_approval_and_admin_entry_is_approved(api) -> None:
    client, store, sent = api
    login(client)
    res = client.post("/api/time-entries", json={"kind": "mola", "day": "2026-12-07", "start": "12:00", "end": "13:00"})
    assert res.json()["status"] == "onayli" and sent == []
    login(client, "admin")
    res = client.post("/api/time-entries", json={"kind": "egitim", "day": "2026-12-07", "start": "14:00", "end": "15:00", "rep_id": "r1"})
    assert res.json()["status"] == "onayli"
    assert not [s for s in sent if s[0] == "onay"]


# --- geçmiş günün kaybını kapatan telafi -----------------------------------------------

WEDNESDAY = date(2026, 12, 9)


def test_makeup_closes_the_chosen_day_not_the_entry_day() -> None:
    from pusula.metrics import Span
    from pusula.occupancy import timelines_for

    worked = {
        ("r1", MONDAY): [(at(9), at(10), "dolu"), (at(11), at(18), "dolu")],
        ("r1", WEDNESDAY): [(at(9, day=WEDNESDAY), at(18, day=WEDNESDAY), "dolu")],
    }
    makeup = te.TimeEntry(
        5, "r1", WEDNESDAY, "telafi", at(18, day=WEDNESDAY), at(19, day=WEDNESDAY), None, "onayli",
        for_day=MONDAY,
    )
    outage = entry("kesinti", at(10), at(11), id=6)
    out = timelines_for(
        Span.days(MONDAY, WEDNESDAY), at(23, day=WEDNESDAY), rep_ids=["r1"], intervals=worked, leaves=set(),
        excused={}, entries={("r1", MONDAY): [outage], ("r1", WEDNESDAY): [makeup]},
    )
    assert out[("r1", MONDAY)].total("telafi") == pytest.approx(60)
    assert out[("r1", MONDAY)].total("kesinti") == 0
    assert out[("r1", WEDNESDAY)].total("telafi") == 0


def test_makeup_target_day_rules() -> None:
    kw = dict(today=WEDNESDAY, others=[])
    wed = lambda h, m=0: at(h, m, day=WEDNESDAY)  # noqa: E731
    assert te.validate("telafi", WEDNESDAY, wed(18), wed(19), for_day=MONDAY, **kw) is None
    assert "ileriki" in te.validate("telafi", MONDAY, at(18), at(19), for_day=WEDNESDAY, **kw)
    # Önceki haftanın cumartesisi (5 Aralık) olmaz.
    assert "aynı haftanın" in te.validate("telafi", WEDNESDAY, wed(18), wed(19), for_day=date(2026, 12, 5), **kw)
    # Pazar girilen telafi aynı haftanın günlerini kapatır; pazarın kendisinde mesai yok.
    sunday = date(2026, 12, 13)
    sun = lambda h: datetime(2026, 12, 13, h, tzinfo=TZ)  # noqa: E731
    assert te.validate("telafi", sunday, sun(10), sun(12), today=sunday, others=[], for_day=WEDNESDAY) is None
    assert "mesai yok" in te.validate("telafi", sunday, sun(10), sun(12), today=sunday, others=[], for_day=sunday)


def test_approval_and_digest_name_the_target_day() -> None:
    makeup = te.TimeEntry(
        5, "r1", WEDNESDAY, "telafi", at(18, day=WEDNESDAY), at(19, day=WEDNESDAY), "pzt kesintisi", "bekliyor",
        for_day=MONDAY,
    )
    text = te.approval_text(makeup, "Ayşe", "u", 9, (80, 60))
    assert "→ 07.12 Pzt kaybını kapatacak" in text
    assert "O günün şu anki kaybı: 1 sa 20 dk (kesinti 1 sa)" in text
    same = te.TimeEntry(6, "r1", MONDAY, "telafi", at(18), at(19), None, "bekliyor")
    assert "→ aynı günün kaybını kapatacak" in te.approval_text(same, "Ayşe", "u", 0)
    digest = te.digest_text(WEDNESDAY, [makeup], {"r1": "Ayşe"})
    assert "→ 07.12 Pzt kaybı için — pzt kesintisi" in digest
    assert makeup.as_json()["for_day"] == MONDAY
    assert same.as_json()["for_day"] is None


# --- telafi ölçümü -----------------------------------------------------------------------


def test_busy_minutes_merges_and_fills_short_gaps() -> None:
    lo, hi = at(18), at(19)
    spans = [(at(17, 50), at(18, 10)), (at(18, 5), at(18, 20)), (at(18, 23), at(18, 30)), (at(18, 50), at(19, 30))]
    # 18:00-18:20 (20) + 3 dk akış + 18:23-18:30 (7) + 18:50-19:00 (10); 20 dk boşluk sayılmaz.
    assert te.busy_minutes(spans, lo, hi) == pytest.approx(40)
    assert te.busy_minutes([], lo, hi) == 0


def test_measured_credit_closes_only_measured_loss() -> None:
    from pusula.metrics import Span
    from pusula.occupancy import timelines_for

    worked = {("r1", MONDAY): [(at(9), at(10), "dolu"), (at(12), at(18), "dolu")]}
    makeup = te.TimeEntry(9, "r1", MONDAY, "telafi", at(18), at(19), None, "onayli", credited_min=20.0)
    out = timelines_for(
        Span.day(MONDAY), at(23), rep_ids=["r1"], intervals=worked, leaves=set(), excused={},
        entries={("r1", MONDAY): [makeup]},
    )
    # 120 dk boşluk: 75 mola, 45 kayıp; ölçülen 20 dk telafi.
    assert out[("r1", MONDAY)].total("telafi") == pytest.approx(20)
    assert out[("r1", MONDAY)].total("kayip") == pytest.approx(25)
    assert makeup.credit == 20.0
    assert te.TimeEntry(10, "r1", MONDAY, "telafi", at(18), at(19), None, "onayli").credit == 60


def test_makeup_approval_counts_measured_minutes_and_waits_for_data(api) -> None:
    client, store, sent = api
    login(client)
    client.post("/api/time-entries", json={"kind": "telafi", "day": "2026-12-07", "start": "18:00", "end": "19:00"})
    client.cookies.clear()
    form = {"Content-Type": "application/x-www-form-urlencoded"}

    client.measured["m"] = te.Measure(47.0, False, datetime(2026, 12, 7, 18, 7, tzinfo=TZ), [], 0, 0, 0)
    page = client.get("/api/zaman/karar", params={"id": 1, "imza": te.sign(1)})
    assert "Veri henüz gelmedi" in page.text and "value='onay' disabled" in page.text
    blocked = client.post("/api/zaman/karar", content=f"id=1&imza={te.sign(1)}&karar=onay", headers=form)
    assert blocked.status_code == 409 and "sabahki" in blocked.text and store[1].status == "bekliyor"

    client.measured["m"] = te.Measure(47.0, True, None, [(datetime(2026, 12, 7, 18, 5, tzinfo=TZ), 300)], 2, 0, 1)
    page = client.get("/api/zaman/karar", params={"id": 1, "imza": te.sign(1)})
    assert "47 / 60 dk" in page.text and "18:05 · 5 dk 0 sn" in page.text and "value='onay' disabled" not in page.text
    done = client.post("/api/zaman/karar", content=f"id=1&imza={te.sign(1)}&karar=onay", headers=form)
    assert "47 dk sayıldı" in done.text
    assert store[1].status == "onayli" and store[1].credited_min == 47.0
