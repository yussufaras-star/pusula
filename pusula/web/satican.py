"""SatıCan API'si (/api/satican/*): satış sekmesi "satis/satican"."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from pusula import satican
from pusula.panel_auth import AuthUser
from pusula.panel_perms import SATICAN
from pusula.web.auth import need

router = APIRouter(prefix="/api/satican", dependencies=[Depends(need(SATICAN))])


class KnowledgeBody(BaseModel):
    section: str
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=2, max_length=20000)
    source: str | None = Field(default=None, max_length=500)
    status: str = "taslak"


class ApproveBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


@router.get("")
def overview() -> Any:
    knowledge = satican.load_knowledge()
    sessions = satican.load_sessions()
    return jsonable_encoder({
        "sections": satican.SECTIONS,
        "personas": satican.PERSONAS,
        "knowledge": knowledge,
        "sessions": sessions,
        "report": satican.report(sessions, knowledge),
        "live": satican.live_stats(),
    })


@router.get("/brain")
def brain() -> Any:
    return {"text": satican.brain_text(satican.load_knowledge(), satican.live_stats())}


@router.post("/knowledge")
def create(body: KnowledgeBody, user: AuthUser = Depends(need(SATICAN))) -> Any:
    try:
        return {"id": satican.add_knowledge(**body.model_dump(), created_by=user.email)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/knowledge/{item_id}")
def update(item_id: int, body: KnowledgeBody) -> Any:
    try:
        satican.update_knowledge(item_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Bilgi bulunamadı") from exc
    return {"ok": True}


@router.post("/knowledge/approve")
def approve(body: ApproveBody) -> Any:
    return {"approved": satican.approve(body.ids)}


@router.delete("/knowledge/{item_id}")
def remove(item_id: int) -> Any:
    try:
        satican.remove_knowledge(item_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Bilgi bulunamadı") from exc
    return {"ok": True}


@router.get("/sessions/{session_id}")
def session(session_id: int) -> Any:
    row = satican.load_session(session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Görüşme bulunamadı")
    return jsonable_encoder(row)
