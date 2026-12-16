"""Destek asistanı: bekleyen talepleri bulur, aşama/yanıt yazar, yöneticiye özet atar.

Asistan (Claude rutini, bkz. .claude/skills/destek) talebi bu modül üzerinden
işler; panelde "Pusula Asistanı" adıyla yönetici notu olarak görünür ve talep
sahibine panelden yazılmış gibi aynı Cliq bildirimleri gider.

Bekleyen talep: asistanın hiç bakmadığı açık talep ya da asistan son baktıktan
sonra başkasının (sahibi ya da yönetici) not düştüğü talep. Asistan bir talebi
işleyince `mark_seen` ile o ana kadarki notları görülmüş sayar.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pusula import tickets
from pusula.block_share import post_cliq
from pusula.config import get_org_id
from pusula.panel_data import connect

AGENT_EMAIL = "asistan@pusula"
AGENT_NAME = "Pusula Asistanı"
IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS panel_ticket_agent (
    ticket_id     bigint PRIMARY KEY REFERENCES panel_tickets (id) ON DELETE CASCADE,
    seen_note_id  bigint NOT NULL DEFAULT 0,
    seen_at       timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE panel_ticket_agent ENABLE ROW LEVEL SECURITY;
"""

PENDING_SQL = """
SELECT t.id FROM panel_tickets t
LEFT JOIN panel_ticket_agent s ON s.ticket_id = t.id
WHERE t.org_id = %s AND (
    (s.ticket_id IS NULL AND t.status = ANY(%s))
    OR (s.ticket_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM panel_ticket_notes n
        WHERE n.ticket_id = t.id AND n.id > s.seen_note_id AND n.author <> %s
    ))
)
ORDER BY t.id
"""


def _ensure(conn: Any) -> None:
    tickets._ensure(conn)
    conn.execute(SCHEMA_SQL)
    conn.commit()


def pending() -> list[int]:
    with connect() as conn:
        _ensure(conn)
        rows = conn.execute(PENDING_SQL, (get_org_id(), list(tickets.OPEN), AGENT_EMAIL)).fetchall()
    return [int(r[0]) for r in rows]


def detail(ticket_id: int, image_dir: Path | None = None) -> dict[str, Any] | None:
    """Talep + geçmiş; görüntü varsa image_dir'e yazar ve yolunu `image_path`e (eski tek görsel),
    talep ve notlara eklenen görselleri `image_paths`e koyar."""
    ticket = tickets.get_ticket(ticket_id)
    if ticket is None:
        return None
    with connect() as conn:
        _ensure(conn)
        seen = conn.execute("SELECT seen_note_id FROM panel_ticket_agent WHERE ticket_id = %s", (ticket_id,)).fetchone()
    ticket["seen_note_id"] = int(seen[0]) if seen else None
    if image_dir is not None and ticket.get("has_image"):
        found = tickets.get_image(ticket_id)
        if found:
            data, media = found
            image_dir.mkdir(parents=True, exist_ok=True)
            path = image_dir / f"talep-{ticket_id}.{IMAGE_EXT.get(media, 'bin')}"
            path.write_bytes(data)
            ticket["image_path"] = str(path)
    if image_dir is not None:
        ticket["image_paths"] = []
        for img in ticket.get("images") or []:
            found = tickets.get_ticket_image(ticket_id, img["id"])
            if found:
                data, media = found
                image_dir.mkdir(parents=True, exist_ok=True)
                path = image_dir / f"talep-{ticket_id}-{img['id']}.{IMAGE_EXT.get(media, 'bin')}"
                path.write_bytes(data)
                ticket["image_paths"].append(str(path))
    return ticket


def mark_seen(ticket_id: int) -> None:
    with connect() as conn:
        _ensure(conn)
        conn.execute(
            """
            INSERT INTO panel_ticket_agent (ticket_id, seen_note_id, seen_at)
            VALUES (%s, COALESCE((SELECT max(id) FROM panel_ticket_notes WHERE ticket_id = %s), 0), now())
            ON CONFLICT (ticket_id) DO UPDATE SET seen_note_id = EXCLUDED.seen_note_id, seen_at = now()
            """,
            (ticket_id, ticket_id),
        )
        conn.commit()


def act(ticket_id: int, *, status: str | None = None, note: str | None = None) -> dict[str, Any]:
    """Asistan adına aşama değiştirir ve/veya yanıt yazar; sahibine Cliq'ten haber verir."""
    if status is not None and status not in tickets.STATUSES:
        raise ValueError(f"bilinmeyen aşama: {status}")
    text = (note or "").strip() or None
    if not text and not status:
        raise ValueError("yanıt ya da aşama gerekli")
    before = tickets.get_ticket(ticket_id)
    if before is None:
        raise LookupError(ticket_id)
    tickets.add_note(ticket_id, email=AGENT_EMAIL, name=AGENT_NAME, staff=True, body=text, status=status)
    after = tickets.get_ticket(ticket_id) or before
    if after["status"] != before["status"]:
        tickets.notify(after, "durum", before["created_by"], note=text)
    elif text:
        tickets.notify(after, "yanit", before["created_by"], by=AGENT_NAME, note=text)
    return after


def send_summary(text: str) -> list[str]:
    """Yöneticiye (PUSULA_TICKET_CLIQ_USERS) Cliq özeti."""
    return post_cliq(text.strip(), tickets.recipients())
