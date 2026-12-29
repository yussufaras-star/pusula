"""Mentor teması: mail trafiği (mentor_mailler), Bookings randevuları (mentor_randevular) ve satıştan
mentora devir (pusula.ingest.mentor_devir); mentor verimliliği için (yönetici, 29 Aralık 2026).

Mentorlar mail atarken Zoho Mail'i (bazen Gmail'i) kullanır; posta kutusu CRM'e IMAP ile eşlenir ve
mail müşteri kaydının (Contact) Emails listesinde görünür. Ayrı bir mail yetkisi gerekmez; CRM
token'ı yeter. Kaynak: mentorların mağazalarının sahibi olan müşteriler (crm_stores.contact_id).

Yalnız tarih ve yön yazılır (konu, içerik, adres yazılmaz). Giden: göndereni bir mentor.
Gelen: alıcısı (to/cc) bir mentor. Karşı taraf müşterinin kendi adresi olmalı; başka çalışanların mailleri
(satış, Re-Co), kargo / sistem bildirimleri ve mentorların kendi test kayıtları (e-postası mentorun adresi)
yazılmaz.

Randevu: Bookings'te mentorun randevusu; müşteri e-postası CRM müşteri kaydına (identities) bağlanır.
Zoho Meeting oturumunda müşterinin e-postası yok, konu satırında çoğu zaman yalnız ilk adı var; bu yüzden
görüşülen müşteri Bookings'ten okunur. Yalnız tarih, durum ve müşteri numarası yazılır.

Günde bir kez çalışır (saatlik akışta, son senkrondan 20 saat geçmediyse atlar). İlk çalışma 60 gün,
sonra son 7 gün yazılır (randevular ilk çalışmada 180, sonra 35 gün).
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.ingest import bookings, mentor_devir
from pusula.panel_data import connect
from pusula.zoho.crm import ZohoCrmError, _request, coql

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mentor_mailler (
    org_id      text NOT NULL DEFAULT 'rexven',
    message_id  text NOT NULL,
    contact_id  text NOT NULL,
    rep_id      text NOT NULL,
    giden       boolean NOT NULL,
    at          timestamptz NOT NULL,
    PRIMARY KEY (org_id, message_id, contact_id)
);
CREATE INDEX IF NOT EXISTS mentor_mailler_at ON mentor_mailler (org_id, at);
ALTER TABLE mentor_mailler ENABLE ROW LEVEL SECURITY;
CREATE TABLE IF NOT EXISTS mentor_randevular (
    org_id      text NOT NULL DEFAULT 'rexven',
    booking_id  text NOT NULL,
    rep_id      text NOT NULL,
    contact_id  text,
    at          timestamptz NOT NULL,
    durum       text NOT NULL,
    PRIMARY KEY (org_id, booking_id)
);
CREATE INDEX IF NOT EXISTS mentor_randevular_at ON mentor_randevular (org_id, at);
ALTER TABLE mentor_randevular ENABLE ROW LEVEL SECURITY;
CREATE TABLE IF NOT EXISTS mentor_temas_sync (
    org_id     text PRIMARY KEY,
    synced_at  timestamptz NOT NULL
);
ALTER TABLE mentor_temas_sync ENABLE ROW LEVEL SECURITY;
"""

FIRST_DAYS = 60
OVERLAP_DAYS = 7  # IMAP mailleri bazen geç / eksik gelir; bir hafta yeniden yazılır
BOOKING_DAYS = 35
KEEP_DAYS = 180
EVERY = timedelta(hours=20)
PER_PAGE = 50
MAX_PAGES = 40
WORKERS = 3  # IMAP okuması yoğun istekte bir süre boş döner
INTERNAL_DOMAINS = ("@rexven.com", ".rexven.com", "viazohocrm.com")

CONTACTS_SQL = """
SELECT DISTINCT s.contact_id FROM crm_stores s
JOIN mentor_prim_mentors m ON m.org_id = s.org_id AND m.rep_id = s.owner_rep_id
WHERE s.org_id = %s AND s.contact_id IS NOT NULL
"""


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)
    mentor_devir.ensure_schema(conn)


def _email(who: Any) -> str:
    return str((who or {}).get("email") or "").strip().lower()


def internal(email: str) -> bool:
    """Şirket içi adres: mentorların kendi test müşteri kayıtlarına düşen iç mailler sayılmaz."""
    return not email or email.endswith(INTERNAL_DOMAINS)


def classify(mail: dict[str, Any], mentors: dict[str, str], addresses: set[str]) -> tuple[str, bool] | None:
    """Saf: (mentor rep_id, giden mi). Karşı taraf müşterinin kendi adreslerinden (addresses, şirket dışı) biri
    olmalı: CRM, mentorun posta kutusundaki her maili adres geçen her kayda bağlar (mentorların kendi test
    kayıtlarının e-postası mentorun adresi; kargo bildirimleri vb.)."""
    sender = _email(mail.get("from"))
    recipients = [_email(w) for w in [*(mail.get("to") or []), *(mail.get("cc") or [])]]
    if sender in mentors:
        return (mentors[sender], True) if any(r in addresses for r in recipients) else None
    if sender not in addresses:
        return None
    hit = next((r for r in recipients if r in mentors), None)
    return (mentors[hit], False) if hit else None


def contact_mails(contact_id: str, since: datetime) -> list[dict[str, Any]]:
    """Müşterinin `since` sonrası mailleri. Liste kaynak kaynak gelir (IMAP, CRM'den giden, iş akışı); her
    kaynak kendi içinde yeniden eskiye sıralı, kaynaklar arası değil. Bir kaynakta pencereden eski maile
    inilince o kaynak biter; sayfada yeni mail yoksa ve sayfadaki kaynakların hepsi bittiyse okuma durur
    (mentorların kendi test kayıtlarında binlerce iç bildirim var)."""
    out: list[dict[str, Any]] = []
    done: set[str] = set()
    index: str | None = None
    for _ in range(MAX_PAGES):
        params: dict[str, Any] = {"per_page": PER_PAGE}
        if index:
            params["index"] = index
        resp = _request("GET", f"/crm/v6/Contacts/{contact_id}/Emails", params=params)
        if resp.status_code == 204:
            return out
        body = resp.json()
        mails = [m for m in body.get("Emails") or [] if m.get("time")]
        fresh = [m for m in mails if datetime.fromisoformat(m["time"]) >= since]
        out += fresh
        done |= {str(m.get("source")) for m in mails if datetime.fromisoformat(m["time"]) < since}
        info = body.get("info") or {}
        if not info.get("more_records") or not info.get("next_index"):
            return out
        if not fresh and {str(m.get("source")) for m in mails} <= done:
            return out
        index = info["next_index"]
    return out


def contact_addresses(contacts: list[str]) -> dict[str, set[str]]:
    """Müşterilerin şirket dışı e-posta adresleri (Email, Secondary_Email); adresi olmayan (ör. mentorun kendi
    test kaydı) dönmez, mailleri okunmaz."""
    out: dict[str, set[str]] = {}
    for i in range(0, len(contacts), 50):
        chunk = contacts[i : i + 50]
        for r in coql(f"SELECT id, Email, Secondary_Email FROM Contacts WHERE id in ({','.join(chunk)})"):
            mails = {str(r.get(k) or "").strip().lower() for k in ("Email", "Secondary_Email")}
            mails = {m for m in mails if not internal(m)}
            if mails:
                out[str(r["id"])] = mails
    return out


def rows_for(contact_id: str, mails: list[dict[str, Any]], mentors: dict[str, str], addresses: set[str]) -> list[tuple[Any, ...]]:
    """Saf: mentor maillerinin satırları (message_id, contact_id, rep_id, giden, at)."""
    out = []
    for mail in mails:
        hit = classify(mail, mentors, addresses)
        if hit and mail.get("message_id"):
            out.append((str(mail["message_id"]), contact_id, hit[0], hit[1], datetime.fromisoformat(mail["time"])))
    return out


def booking_rows(
    appointments: list[dict[str, Any]], staff: dict[str, str], contact_of: dict[str, str]
) -> list[tuple[Any, ...]]:
    """Saf: mentorların randevuları (booking_id, rep_id, contact_id, at, durum). staff: katlanmış mentor
    adı → rep_id; contact_of: e-posta → CRM müşteri numarası."""
    out = []
    for a in appointments:
        rep = staff.get(bookings._name_key(str(a.get("staff_name") or "")))
        at = bookings._parse_start(a)
        if not rep or not at or not a.get("booking_id"):
            continue
        email = str(a.get("customer_email") or "").strip().lower()
        if internal(email):
            continue
        out.append((str(a["booking_id"]), rep, contact_of.get(email), at, bookings._map_status(a.get("status"))))
    return out


def _mentors(conn: Any, org: str) -> list[tuple[str, str, str]]:
    return [
        (str(r[0]), str(r[1]), str(r[2] or "").strip().lower())
        for r in conn.execute(
            """SELECT r.rep_id, r.full_name, r.email FROM mentor_prim_mentors m
               JOIN reps r ON r.org_id = m.org_id AND r.rep_id = m.rep_id WHERE m.org_id = %s""",
            (org,),
        ).fetchall()
    ]


def sync_bookings(now: datetime, mentors: list[tuple[str, str, str]], days: int = BOOKING_DAYS) -> list[tuple[Any, ...]]:
    """Son `days` günün Bookings randevularından mentorlarınki, müşteri numarasıyla."""
    appointments = bookings._fetch_all_appointments(
        bookings._format_bookings_time(now - timedelta(days=days)), bookings._format_bookings_time(now + timedelta(days=1))
    )
    staff = {bookings._name_key(name): rep for rep, name, _ in mentors}
    emails = sorted({str(a.get("customer_email") or "").strip().lower() for a in appointments} - {""})
    with connect() as conn:
        contact_of = dict(
            conn.execute(
                """SELECT e.id_value, min(z.id_value) FROM identities e
                   JOIN identities z ON z.org_id = e.org_id AND z.thread_id = e.thread_id AND z.id_type = 'zoho_contact'
                   WHERE e.org_id = %s AND e.id_type = 'email' AND e.id_value = ANY(%s) GROUP BY 1""",
                (get_org_id(), emails),
            ).fetchall()
        )
    return booking_rows(appointments, staff, contact_of)


def sync_mentor_temas(now: datetime, *, force: bool = False) -> dict[str, Any]:
    org = get_org_id()
    with connect() as conn:
        ensure_schema(conn)
        last = conn.execute("SELECT synced_at FROM mentor_temas_sync WHERE org_id = %s", (org,)).fetchone()
        if last and not force and now - last[0] < EVERY:
            return {"skipped": "bugun_yapildi", "son": last[0].isoformat()}
        mentor_list = _mentors(conn, org)
        contacts = [str(r[0]) for r in conn.execute(CONTACTS_SQL, (org,)).fetchall()]
    mentors = {email: rep for rep, _, email in mentor_list if email}
    since = now - timedelta(days=OVERLAP_DAYS if last else FIRST_DAYS)
    report: dict[str, Any] = {"musteri": len(contacts), "mail": 0, "hata": 0}

    addresses = contact_addresses(contacts)
    report["adressiz"] = len(contacts) - len(addresses)
    contacts = [c for c in contacts if c in addresses]

    def fetch(contact_id: str) -> list[tuple[Any, ...]]:
        try:
            return rows_for(contact_id, contact_mails(contact_id, since), mentors, addresses[contact_id])
        except ZohoCrmError as exc:
            logger.warning("Mailler alınamadı (%s): %s", contact_id, exc)
            report["hata"] += 1
            return []

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows = [r for chunk in pool.map(fetch, contacts) for r in chunk]
    report["mail"] = len(rows)
    try:
        visits = sync_bookings(now, mentor_list, BOOKING_DAYS if last else KEEP_DAYS)
    except Exception as exc:  # noqa: BLE001 — randevu okunamazsa mailler yine yazılsın
        logger.warning("Bookings randevuları alınamadı: %s", exc)
        visits = None
        report["randevu_hata"] = str(exc)[:200]
    try:
        report["devir"] = mentor_devir.sync_devir(now)
    except Exception as exc:  # noqa: BLE001 — devir okunamazsa temas yine yazılsın
        logger.warning("Mentor devri alınamadı: %s", exc)
        report["devir_hata"] = str(exc)[:200]
    if visits is not None:
        report["randevu"] = len(visits)
        report["randevu_musterisiz"] = sum(1 for v in visits if not v[2])
    with connect() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                if rows:
                    cur.executemany(
                        """INSERT INTO mentor_mailler (org_id, message_id, contact_id, rep_id, giden, at)
                           VALUES (%s, %s, %s, %s, %s, %s)
                           ON CONFLICT (org_id, message_id, contact_id) DO UPDATE
                           SET rep_id = EXCLUDED.rep_id, giden = EXCLUDED.giden, at = EXCLUDED.at""",
                        [(org, *r) for r in rows],
                    )
                if visits:
                    cur.executemany(
                        """INSERT INTO mentor_randevular (org_id, booking_id, rep_id, contact_id, at, durum)
                           VALUES (%s, %s, %s, %s, %s, %s)
                           ON CONFLICT (org_id, booking_id) DO UPDATE
                           SET rep_id = EXCLUDED.rep_id, contact_id = EXCLUDED.contact_id, at = EXCLUDED.at, durum = EXCLUDED.durum""",
                        [(org, *v) for v in visits],
                    )
            conn.execute("DELETE FROM mentor_mailler WHERE org_id = %s AND at < %s", (org, now - timedelta(days=KEEP_DAYS)))
            conn.execute("DELETE FROM mentor_randevular WHERE org_id = %s AND at < %s", (org, now - timedelta(days=KEEP_DAYS)))
            # Hata çoksa, randevular okunamadıysa ya da hiç mail gelmediyse (IMAP geçici boş döner) senkron
            # tamam sayılmaz; bir sonraki saat yeniden dener.
            if report["hata"] <= len(contacts) // 20 and visits is not None and (rows or not contacts):
                conn.execute(
                    """INSERT INTO mentor_temas_sync (org_id, synced_at) VALUES (%s, %s)
                       ON CONFLICT (org_id) DO UPDATE SET synced_at = EXCLUDED.synced_at""",
                    (org, now),
                )
    return report
