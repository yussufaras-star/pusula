"""Destek talepleri: panel kullanıcılarının hata bildirimi ve istekleri.

Herkes (temsilci dahil) talep açar, kendi taleplerini ve yazışmasını görür.
Kullanıcı yönetimi yetkisi olan (panel_perms.USERS) tüm talepleri görür,
aşamayı ve önceliği değiştirir. Her aşama değişikliği ve yanıt
panel_ticket_notes'a satır olarak düşer; talebin geçmişi oradan okunur.

Aşamalar (STAGES): Alındı → İnceleniyor → Üzerinde çalışılıyor → Çözüldü.
"Alındı" talep açılınca kendiliğinden olur; Reddedildi ayrı bir çıkıştır.
Çözülen talebi sahibi "sorun devam ediyor" diyerek yeniden açabilir.

Bildirim: yeni talep, sahibin yanıtı ve yeniden açma PUSULA_TICKET_CLIQ_USERS
(virgülle e-posta; yoksa ana yönetici) adresine; talebin alındığı, her aşama
değişikliği ve yöneticinin yanıtı talep sahibine Cliq'ten gider. Cliq hatası
talebi düşürmez.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from psycopg.rows import dict_row

from pusula.config import get_org_id, panel_url
from pusula.panel_auth import ADMIN_EMAIL
from pusula.panel_data import connect

logger = logging.getLogger(__name__)

KINDS = {"hata": "Hata", "istek": "İstek"}
PRIORITIES = {"dusuk": "Düşük", "normal": "Normal", "yuksek": "Yüksek"}
STATUSES = {
    "yeni": "Alındı",
    "inceleniyor": "İnceleniyor",
    "calisiliyor": "Üzerinde çalışılıyor",
    "cozuldu": "Çözüldü",
    "reddedildi": "Reddedildi",
}
STAGES = ("yeni", "inceleniyor", "calisiliyor", "cozuldu")
OPEN = ("yeni", "inceleniyor", "calisiliyor")
# Aşamaya geçince talep sahibine giden ilk satır.
STAGE_HEADLINE = {
    "inceleniyor": "🔍 Talebine bakıyoruz",
    "calisiliyor": "🛠️ Talebin üzerinde çalışıyoruz",
    "cozuldu": "🎉 Talebin çözüldü",
    "reddedildi": "Talebin kapatıldı",
    "yeni": "Talebin yeniden sıraya alındı",
}
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
MAX_IMAGE_BYTES = 3 * 1024 * 1024
# Talep başına görsel (açılışta ve notlarda toplam); her biri ayrı istekle yüklenir (Vercel 4,5 MB).
MAX_IMAGES = 10

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS panel_tickets (
    id            bigserial PRIMARY KEY,
    org_id        text NOT NULL DEFAULT 'rexven',
    created_by    text NOT NULL,
    created_name  text,
    kind          text NOT NULL DEFAULT 'hata',
    priority      text NOT NULL DEFAULT 'normal',
    status        text NOT NULL DEFAULT 'yeni',
    page          text,
    title         text NOT NULL,
    body          text NOT NULL,
    image         bytea,
    image_type    text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    closed_at     timestamptz
);
CREATE INDEX IF NOT EXISTS panel_tickets_org_status ON panel_tickets (org_id, status, updated_at);
CREATE INDEX IF NOT EXISTS panel_tickets_org_by ON panel_tickets (org_id, created_by, updated_at);
CREATE TABLE IF NOT EXISTS panel_ticket_notes (
    id           bigserial PRIMARY KEY,
    ticket_id    bigint NOT NULL REFERENCES panel_tickets (id) ON DELETE CASCADE,
    author       text NOT NULL,
    author_name  text,
    staff        boolean NOT NULL DEFAULT false,
    body         text,
    status       text,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS panel_ticket_notes_ticket ON panel_ticket_notes (ticket_id, created_at);
CREATE TABLE IF NOT EXISTS panel_ticket_images (
    id          bigserial PRIMARY KEY,
    ticket_id   bigint NOT NULL REFERENCES panel_tickets (id) ON DELETE CASCADE,
    note_id     bigint REFERENCES panel_ticket_notes (id) ON DELETE CASCADE,
    image       bytea NOT NULL,
    image_type  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS panel_ticket_images_ticket ON panel_ticket_images (ticket_id, id);
ALTER TABLE panel_ticket_images ENABLE ROW LEVEL SECURITY;
ALTER TABLE panel_tickets ENABLE ROW LEVEL SECURITY;
ALTER TABLE panel_ticket_notes ENABLE ROW LEVEL SECURITY;
"""

_ready = False

TICKET_COLS = """
    t.id, t.created_by, t.created_name, t.kind, t.priority, t.status, t.page, t.title, t.body,
    t.image IS NOT NULL AS has_image,
    (SELECT count(*) FROM panel_ticket_images i WHERE i.ticket_id = t.id) AS image_count, t.created_at, t.updated_at, t.closed_at,
    (SELECT count(*) FROM panel_ticket_notes n WHERE n.ticket_id = t.id AND n.body IS NOT NULL) AS notes,
    (SELECT n.staff FROM panel_ticket_notes n WHERE n.ticket_id = t.id AND n.body IS NOT NULL
      ORDER BY n.created_at DESC, n.id DESC LIMIT 1) AS last_staff
"""


def _ensure(conn: Any) -> None:
    global _ready
    if not _ready:
        conn.execute(SCHEMA_SQL)
        conn.commit()
        _ready = True


def _norm(email: str) -> str:
    return email.strip().lower()


def recipients() -> str:
    return os.environ.get("PUSULA_TICKET_CLIQ_USERS", "").strip() or ADMIN_EMAIL


def list_tickets(email: str | None) -> list[dict[str, Any]]:
    """email None: tüm talepler (yönetici); aksi halde yalnız kişinin açtıkları."""
    where, args = "t.org_id = %s", [get_org_id()]
    if email is not None:
        where += " AND t.created_by = %s"
        args.append(_norm(email))
    with connect() as conn:
        _ensure(conn)
        with conn.cursor(row_factory=dict_row) as cur:
            return cur.execute(
                f"SELECT {TICKET_COLS} FROM panel_tickets t WHERE {where} "
                "ORDER BY (t.status IN ('yeni', 'inceleniyor', 'calisiliyor')) DESC, t.updated_at DESC LIMIT 500",
                args,
            ).fetchall()


def get_ticket(ticket_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        _ensure(conn)
        with conn.cursor(row_factory=dict_row) as cur:
            row = cur.execute(
                f"SELECT {TICKET_COLS} FROM panel_tickets t WHERE t.org_id = %s AND t.id = %s",
                (get_org_id(), ticket_id),
            ).fetchone()
            if row is None:
                return None
            row["history"] = cur.execute(
                "SELECT id, author, author_name, staff, body, status, created_at FROM panel_ticket_notes "
                "WHERE ticket_id = %s ORDER BY created_at, id",
                (ticket_id,),
            ).fetchall()
            # Eski talepte tek görsel panel_tickets.image'da (has_image); yenileri burada.
            row["images"] = cur.execute(
                "SELECT id, note_id FROM panel_ticket_images WHERE ticket_id = %s ORDER BY id", (ticket_id,)
            ).fetchall()
    return row


def get_image(ticket_id: int) -> tuple[bytes, str] | None:
    with connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT image, image_type FROM panel_tickets WHERE org_id = %s AND id = %s AND image IS NOT NULL",
            (get_org_id(), ticket_id),
        ).fetchone()
    return (bytes(row[0]), row[1]) if row else None


def get_ticket_image(ticket_id: int, image_id: int) -> tuple[bytes, str] | None:
    with connect() as conn:
        _ensure(conn)
        row = conn.execute(
            """
            SELECT i.image, i.image_type FROM panel_ticket_images i
            JOIN panel_tickets t ON t.id = i.ticket_id
            WHERE t.org_id = %s AND i.ticket_id = %s AND i.id = %s
            """,
            (get_org_id(), ticket_id, image_id),
        ).fetchone()
    return (bytes(row[0]), row[1]) if row else None


def add_image(ticket_id: int, data: bytes, image_type: str, *, email: str, note_id: int | None = None) -> int:
    """Talebe (note_id yoksa açılışa) görsel ekler. Not, ekleyenin kendi notu olmalı.
    Talep yoksa LookupError, not başkasınınsa PermissionError, sınır dolduysa ValueError."""
    with connect() as conn:
        _ensure(conn)
        if conn.execute(
            "SELECT 1 FROM panel_tickets WHERE org_id = %s AND id = %s FOR UPDATE", (get_org_id(), ticket_id)
        ).fetchone() is None:
            raise LookupError(ticket_id)
        if note_id is not None and conn.execute(
            "SELECT 1 FROM panel_ticket_notes WHERE id = %s AND ticket_id = %s AND author = %s",
            (note_id, ticket_id, _norm(email)),
        ).fetchone() is None:
            raise PermissionError(note_id)
        count = conn.execute("SELECT count(*) FROM panel_ticket_images WHERE ticket_id = %s", (ticket_id,)).fetchone()[0]
        if count >= MAX_IMAGES:
            raise ValueError(f"Bir talebe en çok {MAX_IMAGES} görsel eklenebilir")
        row = conn.execute(
            "INSERT INTO panel_ticket_images (ticket_id, note_id, image, image_type) VALUES (%s, %s, %s, %s) RETURNING id",
            (ticket_id, note_id, data, image_type),
        ).fetchone()
        conn.execute("UPDATE panel_tickets SET updated_at = now() WHERE id = %s", (ticket_id,))
        conn.commit()
    return int(row[0])


def create_ticket(
    *,
    email: str,
    name: str | None,
    kind: str,
    priority: str,
    page: str | None,
    title: str,
    body: str,
    image: bytes | None = None,
    image_type: str | None = None,
) -> int:
    with connect() as conn:
        _ensure(conn)
        row = conn.execute(
            """
            INSERT INTO panel_tickets (org_id, created_by, created_name, kind, priority, page, title, body, image, image_type)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
            """,
            (get_org_id(), _norm(email), name, kind, priority, page, title, body, image, image_type if image else None),
        ).fetchone()
        conn.commit()
    return int(row[0])


def add_note(
    ticket_id: int,
    *,
    email: str,
    name: str | None,
    staff: bool,
    body: str | None,
    status: str | None = None,
    priority: str | None = None,
) -> int | None:
    """Yanıt ve/veya durum değişikliği. Durum değişmediyse geçmişe durum yazılmaz.
    Yazılan notun id'si döner (görseller ona bağlanır); not yazılmadıysa None."""
    with connect() as conn:
        _ensure(conn)
        current = conn.execute(
            "SELECT status FROM panel_tickets WHERE org_id = %s AND id = %s FOR UPDATE",
            (get_org_id(), ticket_id),
        ).fetchone()
        if current is None:
            raise LookupError(ticket_id)
        changed = status if status and status != current[0] else None
        note_id = None
        if body or changed:
            note_id = conn.execute(
                "INSERT INTO panel_ticket_notes (ticket_id, author, author_name, staff, body, status) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (ticket_id, _norm(email), name, staff, body, changed),
            ).fetchone()[0]
        conn.execute(
            """
            UPDATE panel_tickets SET
                status = COALESCE(%s::text, status),
                priority = COALESCE(%s::text, priority),
                closed_at = CASE WHEN %s::text IS NULL THEN closed_at WHEN %s::text IN ('yeni', 'inceleniyor', 'calisiliyor') THEN NULL ELSE now() END,
                updated_at = now()
            WHERE org_id = %s AND id = %s
            """,
            (changed, priority, changed, changed, get_org_id(), ticket_id),
        )
        conn.commit()
    return int(note_id) if note_id is not None else None


def progress(status: str) -> str:
    """Aşama çizgisi: "✓ Alındı → ✓ İnceleniyor → ● Üzerinde çalışılıyor → ○ Çözüldü"."""
    if status not in STAGES:
        return ""
    at = STAGES.index(status)
    marks = ["✓" if i < at or status == "cozuldu" else "●" if i == at else "○" for i in range(len(STAGES))]
    return " → ".join(f"{m} {STATUSES[s]}" for m, s in zip(marks, STAGES))


def notify_text(ticket: dict[str, Any], event: str, by: str | None, note: str | None, panel_url: str) -> str:
    """Cliq mesajı. event: yeni (yöneticiye) / alindi, durum (sahibine) / yanit / tekrar (yeniden açıldı)."""
    head = f"#{ticket['id']} {ticket['title']}"
    if event == "yeni":
        lines = [f"*Yeni {KINDS.get(ticket['kind'], 'talep').lower()} bildirimi* · {head}"]
        lines.append(f"{by or ticket['created_by']} · öncelik {PRIORITIES.get(ticket['priority'], ticket['priority']).lower()}")
        if ticket.get("page"):
            lines.append(f"Sekme: {ticket['page']}")
        lines.append(_short(ticket["body"]))
    elif event == "alindi":
        lines = [f"*✅ Talebin alındı* · {head}", progress("yeni"), "Her aşamada buradan haber vereceğiz."]
    elif event == "durum":
        lines = [f"*{STAGE_HEADLINE.get(ticket['status'], 'Talebin güncellendi')}* · {head}"]
        if ticket["status"] in STAGES:
            lines.append(progress(ticket["status"]))
        if note:
            lines.append(f"Not: {_short(note)}")
        if ticket["status"] == "cozuldu":
            lines.append("Sorun devam ederse talepte \"Sorun devam ediyor\" deyin, yeniden bakalım.")
    elif event == "tekrar":
        lines = [f"*↩️ Talep yeniden açıldı* · {head}", f"{by}: sorun devam ediyor."]
        if note:
            lines.append(_short(note))
    else:
        lines = [f"*Destek talebine yanıt* · {head}", f"{by}: {_short(note or '')}"]
    if panel_url:
        lines.append(f"[Talebi aç]({panel_url.rstrip('/')}/#/destek)")
    return "\n".join(lines)


def _short(text: str, limit: int = 400) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def notify(ticket: dict[str, Any], event: str, to: str, *, by: str | None = None, note: str | None = None) -> None:
    """Cliq'e kişisel mesaj; hata olursa yalnız günlüğe yazılır."""
    from pusula.block_share import post_cliq

    try:
        post_cliq(notify_text(ticket, event, by, note, panel_url()), to)
    except Exception:  # noqa: BLE001 — bildirim yüzünden talep düşmesin
        logger.exception("destek talebi bildirimi gönderilemedi (#%s)", ticket.get("id"))
