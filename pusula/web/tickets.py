"""Destek talepleri API'si (/api/tickets/*).

Oturumu olan herkes talep açar ve kendi taleplerini görür; çözülen
talebini yeniden açabilir. Kullanıcı yönetimi yetkisi olan tümünü görür,
aşamayı ve önceliği değiştirir.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from pusula import panel_perms, tickets
from pusula.panel_auth import AuthUser
from pusula.web.auth import current_user, user_perms

router = APIRouter(prefix="/api/tickets")

Kind = Literal["hata", "istek"]
Priority = Literal["dusuk", "normal", "yuksek"]
Status = Literal["yeni", "inceleniyor", "calisiliyor", "cozuldu", "reddedildi"]


class ImageBody(BaseModel):
    type: str
    data: str  # base64, "data:" öneki olmadan


class TicketBody(BaseModel):
    kind: Kind = "hata"
    priority: Priority = "normal"
    page: str | None = Field(default=None, max_length=80)
    title: str = Field(min_length=3, max_length=160)
    body: str = Field(min_length=3, max_length=5000)
    image: ImageBody | None = None


class NoteBody(BaseModel):
    body: str | None = Field(default=None, max_length=5000)
    status: Status | None = None
    priority: Priority | None = None
    # Notun ardından yüklenecek görsel sayısı: yazısız not yalnız görselle de gönderilebilir.
    images: int = Field(default=0, ge=0, le=tickets.MAX_IMAGES)


class ImageUpload(BaseModel):
    image: ImageBody
    note_id: int | None = None


def is_staff(user: AuthUser) -> bool:
    return panel_perms.USERS in user_perms(user)


def _image(raw: ImageBody | None) -> tuple[bytes | None, str | None]:
    if raw is None:
        return None, None
    if raw.type not in tickets.IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Ekran görüntüsü PNG, JPEG, WEBP ya da GIF olmalı")
    if len(raw.data) > tickets.MAX_IMAGE_BYTES * 4 // 3 + 4:
        raise HTTPException(status_code=413, detail="Ekran görüntüsü en çok 3 MB olabilir")
    try:
        data = base64.b64decode(raw.data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Ekran görüntüsü okunamadı") from exc
    return data, raw.type


def _emails(raw: str) -> set[str]:
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def _visible(ticket_id: int, user: AuthUser) -> dict[str, Any]:
    ticket = tickets.get_ticket(ticket_id)
    if ticket is None or (not is_staff(user) and ticket["created_by"] != user.email.strip().lower()):
        raise HTTPException(status_code=404, detail="Talep bulunamadı")
    return ticket


@router.get("")
def list_all(user: AuthUser = Depends(current_user)) -> Any:
    staff = is_staff(user)
    return jsonable_encoder({"staff": staff, "tickets": tickets.list_tickets(None if staff else user.email)})


@router.post("")
def create(body: TicketBody, user: AuthUser = Depends(current_user)) -> Any:
    image, image_type = _image(body.image)
    ticket_id = tickets.create_ticket(
        email=user.email,
        name=user.full_name,
        kind=body.kind,
        priority=body.priority,
        page=(body.page or "").strip() or None,
        title=body.title.strip(),
        body=body.body.strip(),
        image=image,
        image_type=image_type,
    )
    ticket = tickets.get_ticket(ticket_id)
    if ticket is not None:
        tickets.notify(ticket, "yeni", tickets.recipients(), by=user.full_name or user.email)
        if ticket["created_by"] not in _emails(tickets.recipients()):
            tickets.notify(ticket, "alindi", ticket["created_by"])
    return jsonable_encoder(ticket)


@router.get("/{ticket_id}")
def detail(ticket_id: int, user: AuthUser = Depends(current_user)) -> Any:
    return jsonable_encoder(_visible(ticket_id, user))


@router.get("/{ticket_id}/image")
def image(ticket_id: int, user: AuthUser = Depends(current_user)) -> Response:
    _visible(ticket_id, user)
    found = tickets.get_image(ticket_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Ekran görüntüsü yok")
    data, media = found
    return Response(content=data, media_type=media, headers={"Cache-Control": "private, max-age=86400"})


@router.post("/{ticket_id}/notes")
def add_note(ticket_id: int, body: NoteBody, user: AuthUser = Depends(current_user)) -> Any:
    """Yanıt yazar; yönetici aşama / öncelik de değiştirir. Sahibi çözülen talebi yeniden açar."""
    staff = is_staff(user)
    before = _visible(ticket_id, user)
    text = (body.body or "").strip() or None
    mine = before["created_by"] == user.email.strip().lower()
    reopen = mine and before["status"] == "cozuldu" and body.status == "inceleniyor" and not body.priority
    if not staff and (body.status or body.priority) and not reopen:
        raise HTTPException(status_code=403, detail="Aşamayı yalnız Pusula yöneticisi değiştirir")
    if not text and body.images:
        text = "📎 Görsel ekledi"
    if not text and not body.status and not body.priority:
        raise HTTPException(status_code=400, detail="Yanıt ya da değişiklik gerekli")
    note_id = tickets.add_note(
        ticket_id,
        email=user.email,
        name=user.full_name,
        staff=staff,
        body=text,
        status=body.status,
        priority=body.priority,
    )
    after = tickets.get_ticket(ticket_id) or before
    if reopen:
        tickets.notify(after, "tekrar", tickets.recipients(), by=user.full_name or user.email, note=text)
    elif not mine:
        if after["status"] != before["status"]:
            tickets.notify(after, "durum", before["created_by"], note=text)
        elif text:
            tickets.notify(after, "yanit", before["created_by"], by=user.full_name or user.email, note=text)
    elif text:
        tickets.notify(after, "yanit", tickets.recipients(), by=user.full_name or user.email, note=text)
    return jsonable_encoder({**after, "note_id": note_id})


@router.post("/{ticket_id}/images")
def add_image(ticket_id: int, body: ImageUpload, user: AuthUser = Depends(current_user)) -> Any:
    """Talebe ya da kendi notuna tek görsel ekler; birden fazlası ayrı isteklerle (Vercel gövde sınırı)."""
    _visible(ticket_id, user)
    data, media = _image(body.image)
    if data is None or media is None:
        raise HTTPException(status_code=400, detail="Görsel gerekli")
    try:
        image_id = tickets.add_image(ticket_id, data, media, email=user.email, note_id=body.note_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Talep bulunamadı") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Görsel yalnız kendi notunuza eklenir") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": image_id}


@router.get("/{ticket_id}/images/{image_id}")
def ticket_image(ticket_id: int, image_id: int, user: AuthUser = Depends(current_user)) -> Response:
    _visible(ticket_id, user)
    found = tickets.get_ticket_image(ticket_id, image_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Görsel bulunamadı")
    data, media = found
    return Response(content=data, media_type=media, headers={"Cache-Control": "private, max-age=86400"})
