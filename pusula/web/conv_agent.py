"""Görüşme analizi asistanı API'si (/api/gorusme-ajani/*).

Bulut rutini veritabanına doğrudan bağlanamaz; analiz bekleyen görüşmeleri bu uçlardan
alır, analizleri buraya yazar. Destek asistanı gibi PUSULA_AGENT_TOKEN ile korunur.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from pusula import conv_agent
from pusula.web.ticket_agent import require_agent

router = APIRouter(prefix="/api/gorusme-ajani", dependencies=[Depends(require_agent)])


class SaveBody(BaseModel):
    results: dict[str, dict[str, Any]]
    model: str = Field(default=conv_agent.MODEL, max_length=100)


class FinishBody(BaseModel):
    ids: list[int] = Field(max_length=500)


@router.get("/talimat")
def instructions() -> Any:
    return conv_agent.instructions()


@router.get("/bekleyen")
def pending(limit: int = Query(default=40, ge=1, le=100)) -> Any:
    return jsonable_encoder(conv_agent.pending(limit))


@router.post("/kaydet")
def save(body: SaveBody) -> Any:
    return conv_agent.save(body.results, body.model)


@router.post("/bitti")
def finish(body: FinishBody) -> Any:
    return conv_agent.finish(body.ids)
