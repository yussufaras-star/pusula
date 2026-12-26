"""Mentor primi API'si (/api/mentor-prim): satış sekmesi "satis/mentor-prim" (yönetici)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder

from pusula.mentor_prim import load_mentor_prim
from pusula.panel_perms import MENTOR_PRIM
from pusula.web import cache
from pusula.web.auth import need

router = APIRouter(prefix="/api/mentor-prim", dependencies=[Depends(need(MENTOR_PRIM))])
_TZ = ZoneInfo("Europe/Istanbul")
TTL = 300


@router.get("")
def mentor_prim(month: str | None = None) -> Any:
    """Ayın ekip hedefi, kademesi, havuzu ve mentor başına prim / ay sonu tahmini."""
    now = datetime.now(_TZ)
    try:
        chosen = date.fromisoformat(f"{month}-01") if month else now.date().replace(day=1)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ay YYYY-AA olmalı") from exc
    return cache.cached(
        ("mentor-prim", chosen.isoformat(), now.strftime("%Y-%m-%d %H")),
        TTL,
        lambda: jsonable_encoder(load_mentor_prim(chosen, now)),
    )
