"""Destek asistanı API'si (/api/destek-ajani/*).

Claude'un bulut rutini veritabanına doğrudan bağlanamaz (yalnız HTTPS çıkışı
var); talepleri bu uçlardan işler. Oturumla değil PUSULA_AGENT_TOKEN ile
korunur ve yalnız talep okuma, aşama/yanıt, görüldü ve yönetici özeti açar.
"""

from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from pusula import ticket_agent, tickets


def require_agent(authorization: str | None = Header(default=None)) -> None:
    """'Authorization: Bearer <PUSULA_AGENT_TOKEN>'."""
    expected = os.environ.get("PUSULA_AGENT_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="PUSULA_AGENT_TOKEN yapılandırılmamış")
    if not hmac.compare_digest(authorization or "", f"Bearer {expected}"):
        raise HTTPException(status_code=401, detail="Asistan yetkisi geçersiz")


router = APIRouter(prefix="/api/destek-ajani", dependencies=[Depends(require_agent)])


class ActBody(BaseModel):
    status: str | None = None
    note: str | None = Field(default=None, max_length=5000)


class SummaryBody(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


def _found(ticket_id: int) -> dict[str, Any]:
    ticket = ticket_agent.detail(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Talep bulunamadı")
    return ticket


@router.get("/bekleyen")
def pending() -> Any:
    return jsonable_encoder([ticket_agent.detail(i) for i in ticket_agent.pending()])


@router.get("/{ticket_id}")
def detail(ticket_id: int) -> Any:
    return jsonable_encoder(_found(ticket_id))


@router.get("/{ticket_id}/gorsel")
def image(ticket_id: int) -> Response:
    found = tickets.get_image(ticket_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Ekran görüntüsü yok")
    data, media = found
    return Response(content=data, media_type=media)


@router.get("/{ticket_id}/gorsel/{image_id}")
def ticket_image(ticket_id: int, image_id: int) -> Response:
    found = tickets.get_ticket_image(ticket_id, image_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Görsel bulunamadı")
    data, media = found
    return Response(content=data, media_type=media)


@router.post("/{ticket_id}/islem")
def act(ticket_id: int, body: ActBody) -> Any:
    try:
        return jsonable_encoder(ticket_agent.act(ticket_id, status=body.status, note=body.note))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Talep bulunamadı") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{ticket_id}/gordum")
def seen(ticket_id: int) -> Any:
    _found(ticket_id)
    ticket_agent.mark_seen(ticket_id)
    return {"ok": True}


@router.post("/ozet")
def summary(body: SummaryBody) -> Any:
    return {"delivered": len(ticket_agent.send_summary(body.text))}
