"""SatıCan puanlama rutini API'si (/api/satican-ajani/*).

Bulut rutini veritabanına ve ElevenLabs'a bağlanamaz; puanlanmamış sesli görüşmeleri bu
uçlardan alır, analizleri buraya yazar. Görüşme analizi rutini gibi PUSULA_AGENT_TOKEN ile korunur.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from pusula import satican_agent
from pusula.web.ticket_agent import require_agent

router = APIRouter(prefix="/api/satican-ajani", dependencies=[Depends(require_agent)])


class SaveBody(BaseModel):
    results: dict[str, dict[str, Any]] = Field(max_length=10)


class FinishBody(BaseModel):
    ids: list[str] = Field(max_length=satican_agent.PENDING_LIMIT)


@router.get("/talimat")
def instructions() -> Any:
    return satican_agent.instructions()


@router.get("/bekleyen")
def pending() -> Any:
    return jsonable_encoder(satican_agent.pending())


@router.post("/kaydet")
def save(body: SaveBody) -> Any:
    return jsonable_encoder(satican_agent.save(body.results))


@router.post("/bitti")
def finish(body: FinishBody) -> Any:
    return satican_agent.finish(body.ids)
