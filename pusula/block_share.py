"""Panelden Cliq'e blok özeti. Yalnız butonla; yöneticiye kopya env'den (PUSULA_SHADOW_EMAIL)."""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from psycopg.types.json import Json

from pusula.blocks import PLANNED_BLOCKS
from pusula.config import get_org_id
from pusula.panel_data import (
    Rep,
    connect,
    fmt_day,
    fmt_num,
    fmt_pct,
    today_blocks,
)

logger = logging.getLogger(__name__)
_TZ = ZoneInfo("Europe/Istanbul")
NUDGE_TYPE = "blok_ozeti"
TEAM_REP_ID = "team"
_CHANNEL = "cliq"


@dataclass(frozen=True)
class SalesRep:
    rep_id: str
    full_name: str
    email: str


@dataclass(frozen=True)
class ShareResult:
    sent_at: datetime
    body: str
    intended: str
    dest_is_shadow: bool
    repeat: bool


def shadow_email() -> str | None:
    """Doluysa gönderimlerin kopyası bu adrese de gider (asıl alıcıya gitmeye devam eder). Boş = kopya yok."""
    raw = os.environ.get("PUSULA_SHADOW_EMAIL")
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def _webhook_url() -> str:
    raw = os.environ.get("CLIQ_WEBHOOK_URL")
    if not raw or not str(raw).strip():
        raise RuntimeError("CLIQ_WEBHOOK_URL yok")
    return str(raw).strip()


def _message_url() -> str:
    """Botun mesaj adresi. /incoming botun webhook betiğine gider ve alıcıyı
    yok sayıp webhook sahibine (yöneticiye) iletir; /message userids'e gönderir."""
    return _webhook_url().replace("/incoming?", "/message?")


def post_cliq(
    text: str,
    userids: str,
    *,
    card: dict[str, Any] | None = None,
    slides: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Kişiye bot mesajı (userids virgülle birden çok olabilir). card/slides verilirse
    Cliq kartı olarak gider. Cliq'in ulaştırdığı kullanıcı numaralarını döner;
    alıcıların hiçbirine ulaşmadıysa hata fırlatır."""
    payload: dict[str, Any] = {"text": text, "userids": userids, "broadcast": False}
    if card:
        payload["card"] = card
    if slides:
        payload["slides"] = slides
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        _message_url(),
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    try:
        delivered = [str(u) for u in (json.loads(raw or b"{}").get("users") or [])]
    except ValueError:
        delivered = []
    if not delivered:
        raise RuntimeError(f"Cliq mesajı kimseye ulaşmadı: {userids}")
    return delivered


def copy_text(body: str, intended: str) -> str:
    return f"[kopya] {intended} kişisine gitti\n{body}"


def _addresses(userids: str) -> set[str]:
    return {a.strip().lower() for a in userids.split(",") if a.strip()}


def send_copy(body: str, intended: str, *, post: Any = None, **kw: Any) -> bool:
    """Yöneticiye kopya (PUSULA_SHADOW_EMAIL). Alıcı zaten oysa ya da adres boşsa göndermez; kopya
    gitmezse asıl gönderim bozulmasın diye yalnız günlüğe yazar."""
    copy = shadow_email()
    if not copy or copy.lower() in _addresses(intended):
        return False
    try:
        (post or post_cliq)(copy_text(body, intended), copy, **kw)
    except Exception:  # noqa: BLE001
        logger.exception("yönetici kopyası gönderilemedi (%s)", intended)
        return False
    return True


def send_with_copy(body: str, userids: str, *, post: Any = None, **kw: Any) -> Any:
    """Asıl alıcıya gönderir, yöneticiye kopyasını bırakır. Gölge yok: eskiden yalnız yöneticiye
    "normalde giderdi" diye düşen mesajlar artık alıcıya da gider (Yusuf, 2 Oca 2027; kopya
    "bana gönderme" diyene dek PUSULA_SHADOW_EMAIL ile sürer)."""
    if not userids:
        raise RuntimeError("Cliq alıcısı yok")
    out = (post or post_cliq)(body, userids, **kw)
    send_copy(body, userids, post=post, **kw)
    return out


def load_sales_reps() -> list[SalesRep]:
    org_id = get_org_id()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT rep_id, full_name, email
            FROM reps
            WHERE org_id = %s
              AND category = 'sales'
              AND active = true
            ORDER BY full_name
            """,
            (org_id,),
        ).fetchall()
    out: list[SalesRep] = []
    for row in rows:
        email = str(row[2]).strip() if row[2] else ""
        out.append(
            SalesRep(rep_id=str(row[0]), full_name=str(row[1]), email=email)
        )
    return out


def _block_lines(block: dict[str, Any]) -> list[str]:
    today = block.get("today") or {}
    return [
        str(block.get("label") or ""),
        f"giden arama {fmt_num(today.get('arama'))}",
        f"ulaşılan görüşme {fmt_num(today.get('ulasilan'))}",
        f"ulaşma oranı {fmt_pct(today.get('ulasma_orani'))}",
        f"randevu {fmt_num(today.get('randevu'))}",
    ]


def format_block_message(day: date, blocks: list[dict[str, Any]]) -> str:
    """Ekip veya tek kişi. İsim ve kıyas yok."""
    planned_keys = {item.key for item in PLANNED_BLOCKS}
    parts: list[str] = [fmt_day(day)]
    for block in blocks:
        if str(block.get("key")) not in planned_keys:
            continue
        parts.append("")
        parts.extend(_block_lines(block))
    return "\n".join(parts).strip()


def last_sent_at(*, rep_id: str, day: date) -> datetime | None:
    org_id = get_org_id()
    with connect() as conn:
        row = conn.execute(
            """
            SELECT max(sent_at)
            FROM nudges
            WHERE org_id = %s
              AND rep_id = %s
              AND nudge_type = %s
              AND payload->>'day' = %s
            """,
            (org_id, rep_id, NUDGE_TYPE, day.isoformat()),
        ).fetchone()
    if not row or row[0] is None:
        return None
    value = row[0]
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=_TZ)
        return value.astimezone(_TZ)
    return None


def _insert_send(
    *,
    rep_id: str,
    day: date,
    intended: str,
    body: str,
    dest_is_shadow: bool,
) -> datetime:
    org_id = get_org_id()
    payload: dict[str, Any] = {
        "day": day.isoformat(),
        "scope": "team" if rep_id == TEAM_REP_ID else "person",
        "intended": intended,
        "shadow": dest_is_shadow,
        "body": body,
    }
    sent_at = datetime.now(_TZ)
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO nudges (
                org_id, rep_id, nudge_type, thread_id, lead_id,
                commitment_id, sent_at, channel, payload
            )
            VALUES (
                %s, %s, %s, %s, NULL,
                NULL, %s, %s, %s
            )
            """,
            (
                org_id,
                rep_id,
                NUDGE_TYPE,
                f"blok_ozeti:{day.isoformat()}:{rep_id}",
                sent_at,
                _CHANNEL,
                Json(payload),
            ),
        )
        conn.commit()
    return sent_at


def _send(
    *,
    rep_id: str,
    day: date,
    body: str,
    intended: str,
    live_userids: str,
) -> ShareResult:
    repeat = last_sent_at(rep_id=rep_id, day=day) is not None
    text, dest_is_shadow = body, False
    if not live_userids:
        raise RuntimeError(f"Cliq alıcı yok: {intended}")
    send_with_copy(text, live_userids)
    sent_at = _insert_send(
        rep_id=rep_id,
        day=day,
        intended=intended,
        body=text,
        dest_is_shadow=dest_is_shadow,
    )
    return ShareResult(
        sent_at=sent_at,
        body=text,
        intended=intended,
        dest_is_shadow=dest_is_shadow,
        repeat=repeat,
    )


def send_team(day: date) -> ShareResult:
    data = today_blocks(None, day)
    body = format_block_message(day, list(data.get("blocks") or []))
    reps = load_sales_reps()
    emails = [item.email for item in reps if item.email]
    if not emails:
        raise RuntimeError("satış grubu: reps.email yok")
    return _send(
        rep_id=TEAM_REP_ID,
        day=day,
        body=body,
        intended="satış grubu",
        live_userids=",".join(emails),
    )


def send_person(rep: Rep | SalesRep, day: date) -> ShareResult:
    sales = {item.rep_id: item for item in load_sales_reps()}
    found = sales.get(rep.rep_id)
    if found is None:
        raise RuntimeError(f"reps eşlemesi yok: {rep.full_name}")
    if not found.email:
        raise RuntimeError(f"email yok: {found.full_name}")
    data = today_blocks(found.rep_id, day)
    body = format_block_message(day, list(data.get("blocks") or []))
    other_names = [
        item.full_name
        for item in sales.values()
        if item.rep_id != found.rep_id
    ]
    for name in other_names:
        if name and name in body:
            raise RuntimeError("kişi mesajında başka temsilci var")
    return _send(
        rep_id=found.rep_id,
        day=day,
        body=body,
        intended=found.full_name,
        live_userids=found.email,
    )


def fmt_sent_clock(value: datetime) -> str:
    local = value if value.tzinfo is not None else value.replace(tzinfo=_TZ)
    return local.astimezone(_TZ).strftime("%H:%M")


def webhook_host() -> str:
    """Doğrulama çıktısı için host; sır sızdırmaz."""
    try:
        parsed = urlparse(_webhook_url())
    except RuntimeError:
        return "yok"
    return parsed.netloc or "yok"
