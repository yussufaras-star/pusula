"""Seyir defteri API'si (/api/finance/seyir/*): finans sekmesi "finans/seyir"."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from pusula import seyir
from pusula.metrics import TZ
from pusula.panel_auth import AuthUser
from pusula.web.auth import finance_user

router = APIRouter(prefix="/api/finance/seyir", dependencies=[Depends(finance_user)])
EARLY_DAYS = 7


class TaskBody(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    cadence: seyir.Cadence
    day_from: int | None = None
    day_to: int | None = None
    note: str | None = Field(default=None, max_length=2000)
    owner: str | None = Field(default=None, max_length=200)
    calendar: Literal["tr", "us", "tr+us"] = "tr"


class MarkBody(BaseModel):
    due: date
    note: str | None = Field(default=None, max_length=1000)


def _today() -> date:
    return datetime.now(TZ).date()


def _clean(body: TaskBody) -> dict[str, Any]:
    return {
        "title": body.title.strip(),
        "cadence": body.cadence,
        "day_from": body.day_from,
        "day_to": body.day_to,
        "note": (body.note or "").strip() or None,
        "owner": (body.owner or "").strip().lower() or None,
        "calendar": body.calendar,
    }


@router.get("")
def overview(month: str | None = None) -> Any:
    today = _today()
    try:
        start = date.fromisoformat(f"{month}-01") if month else today.replace(day=1)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ay YYYY-AA olmalı") from exc
    return jsonable_encoder(seyir.view(start, today))


@router.post("/tasks")
def create(body: TaskBody, user: AuthUser = Depends(finance_user)) -> Any:
    try:
        return {"id": seyir.create_task(**_clean(body), created_by=user.email)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/tasks/{task_id}")
def update(task_id: int, body: TaskBody) -> Any:
    try:
        seyir.update_task(task_id, **_clean(body))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="İş bulunamadı") from exc
    return {"ok": True}


@router.delete("/tasks/{task_id}")
def archive(task_id: int) -> Any:
    try:
        seyir.archive_task(task_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="İş bulunamadı") from exc
    return {"ok": True}


@router.post("/tasks/{task_id}/done")
def mark(task_id: int, body: MarkBody, user: AuthUser = Depends(finance_user)) -> Any:
    # Erken yapılan iş (hafta sonundan Cuma'ya alınan, önden ödenen) bir hafta öncesinden işaretlenir.
    if (body.due - _today()).days > EARLY_DAYS:
        raise HTTPException(status_code=400, detail="Vadesine bir haftadan fazla olan iş işaretlenemez")
    try:
        seyir.mark(task_id, body.due, email=user.email, name=user.full_name, note=(body.note or "").strip() or None)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="İş bulunamadı") from exc
    return {"ok": True}


@router.delete("/tasks/{task_id}/done/{due}")
def unmark(task_id: int, due: date) -> Any:
    seyir.unmark(task_id, due)
    return {"ok": True}
