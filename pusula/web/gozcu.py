"""Gözcü API'si (/api/gozcu): tutarlılık denetiminin açık ve kapanan sorunları (yalnız yönetici)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder

from pusula import gozcu
from pusula.panel_data import connect
from pusula.web.auth import admin_user

router = APIRouter(prefix="/api/gozcu", dependencies=[Depends(admin_user)])


@router.get("")
def gozcu_view() -> Any:
    with connect() as conn:
        return jsonable_encoder(gozcu.view(conn, datetime.now(gozcu.TZ)))
