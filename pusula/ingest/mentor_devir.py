"""Satıştan mentora devir → mentor_devir (yönetici, 29 Aralık 2026).

Akış Zoho CRM Tasks'ta: satış kapanınca Burcu görevi açar (durum "Onboarding", konu paket adı, Who_Id müşteri).
Nihat onboarding'i yapınca durumu "Mentor Eşleme" yapar, Mentor alanını doldurur ve görevi mentora atar.
Mentor: görevin Mentor alanı, yoksa devirde görevin atandığı mentor (geçmişte Owner / Mentor değişikliği),
o da yoksa müşterinin mağazalarının bugünkü mentoru (Zoho Stores). Görevin açılışı satış anı sayılır (çoğu aynı gün; deal'de yalnız tarih var), "Mentor Eşleme"ye ilk geçiş
onboarding'in bittiği ve müşterinin mentora devredildiği an. Geçiş zamanı görevin geçmişinden
(__timeline) okunur; Nihat'ın onboarding görüşmelerinin çoğu Bookings / Zoho Meeting'den geçmez.

Günde bir kez mentor temas senkronuyla çalışır. Görevler son 180 günden; geçmişi okunmuş ve devredilmiş görev
yeniden okunmaz; devredilmemiş görevin geçmişi durumu değiştikçe yeniden okunur (90 güne kadar).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.ingest import bookings
from pusula.ingest.crm_actions import parse_zoho_time
from pusula.panel_data import connect
from pusula.zoho.crm import ZohoCrmError, _request, coql

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mentor_devir (
    org_id         text NOT NULL DEFAULT 'rexven',
    task_id        text NOT NULL,
    contact_id     text,
    paket          text,
    satis_at       timestamptz NOT NULL,
    devir_at       timestamptz,
    mentor_rep_id  text,
    durum          text,
    checked_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, task_id)
);
ALTER TABLE mentor_devir ENABLE ROW LEVEL SECURITY;
"""

LOOKBACK_DAYS = 180
RECHECK_DAYS = 90
ONBOARDING = "Onboarding"
MENTOR_ESLEME = "Mentor Eşleme"


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


def handover_at(timeline: list[dict[str, Any]]) -> datetime | None:
    """Saf: görev geçmişinde durumun "Mentor Eşleme"ye ilk geçtiği an."""
    times = [
        parse_zoho_time(e.get("audited_time"))
        for e in timeline
        for f in e.get("field_history") or []
        if f.get("api_name") == "Status" and (f.get("_value") or {}).get("new") == MENTOR_ESLEME
    ]
    times = [t for t in times if t]
    return min(times) if times else None


def handover_mentor(timeline: list[dict[str, Any]], mentors: dict[str, str]) -> str | None:
    """Saf: devirde görevin atandığı mentor: Owner ya da Mentor alanının mentor adına değiştiği ilk kayıt.
    mentors: katlanmış ad → rep_id."""
    for e in sorted(timeline, key=lambda e: str(e.get("audited_time") or "")):
        for f in e.get("field_history") or []:
            if f.get("api_name") in ("Owner", "Mentor"):
                rep = mentors.get(bookings._name_key(str((f.get("_value") or {}).get("new") or "")))
                if rep:
                    return rep
    return None


def _timeline(task_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        params = {"per_page": 100, **({"page_token": page_token} if page_token else {})}
        resp = _request("GET", f"/crm/v6/Tasks/{task_id}/__timeline", params=params)
        if resp.status_code == 204:
            return out
        body = resp.json()
        out += body.get("__timeline") or []
        info = body.get("info") or {}
        page_token = info.get("next_page_token")
        if not info.get("more_records") or not page_token:
            return out


def sync_devir(now: datetime) -> dict[str, Any]:
    org = get_org_id()
    since = (now - timedelta(days=LOOKBACK_DAYS)).isoformat(timespec="seconds")
    tasks = list(coql(f"SELECT Subject, Status, Created_Time, Who_Id, Mentor FROM Tasks WHERE Created_Time >= '{since}'"))
    with connect() as conn:
        ensure_schema(conn)
        known = {
            str(r[0]): (r[1], r[2] is not None)
            for r in conn.execute("SELECT task_id, durum, devir_at FROM mentor_devir WHERE org_id = %s", (org,)).fetchall()
        }
        mentors = {
            bookings._name_key(str(name)): str(rep)
            for rep, name in conn.execute(
                """SELECT r.rep_id, r.full_name FROM mentor_prim_mentors m
                   JOIN reps r ON r.org_id = m.org_id AND r.rep_id = m.rep_id WHERE m.org_id = %s""",
                (org,),
            ).fetchall()
        }
    # Görevde mentor yoksa müşterinin mağazalarının bugünkü mentoru (Zoho Stores).
    with connect() as conn:
        store_mentor = {
            str(r[0]): str(r[1])
            for r in conn.execute(
                """SELECT s.contact_id, mode() WITHIN GROUP (ORDER BY s.owner_rep_id) FROM crm_stores s
                   JOIN mentor_prim_mentors m ON m.org_id = s.org_id AND m.rep_id = s.owner_rep_id
                   WHERE s.org_id = %s AND s.contact_id IS NOT NULL GROUP BY 1""",
                (org,),
            ).fetchall()
        }
    report = {"gorev": len(tasks), "okunan": 0, "devredilen": 0, "hata": 0}
    rows = []
    for t in tasks:
        created = parse_zoho_time(t.get("Created_Time"))
        if not created or not t.get("id"):
            continue
        task_id = str(t["id"])
        mentor = mentors.get(bookings._name_key(str(t.get("Mentor") or "")))
        devir = None
        # Geçmiş yalnız yeni ya da durumu değişmiş, henüz devredilmemiş görevde okunur; onboarding'deki
        # görevde geçiş yoktur.
        old = known.get(task_id)
        fresh = old is None or (not old[1] and old[0] != t.get("Status"))
        if fresh and t.get("Status") != ONBOARDING and now - created < timedelta(days=RECHECK_DAYS):
            try:
                tl = _timeline(task_id)
                devir = handover_at(tl)
                mentor = mentor or handover_mentor(tl, mentors)
                report["okunan"] += 1
            except ZohoCrmError as exc:
                logger.warning("Görev geçmişi alınamadı (%s): %s", task_id, exc)
                report["hata"] += 1
        report["devredilen"] += bool(devir)
        contact = (t.get("Who_Id") or {}).get("id")
        rows.append((org, task_id, contact, t.get("Subject"), created, devir, mentor or store_mentor.get(contact), t.get("Status")))
    with connect() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO mentor_devir (org_id, task_id, contact_id, paket, satis_at, devir_at, mentor_rep_id, durum, checked_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                   ON CONFLICT (org_id, task_id) DO UPDATE SET
                       contact_id = EXCLUDED.contact_id, paket = EXCLUDED.paket, satis_at = EXCLUDED.satis_at,
                       devir_at = coalesce(mentor_devir.devir_at, EXCLUDED.devir_at),
                       mentor_rep_id = coalesce(EXCLUDED.mentor_rep_id, mentor_devir.mentor_rep_id),
                       durum = EXCLUDED.durum, checked_at = now()""",
                rows,
            )
    return report
