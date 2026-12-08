"""Zaman kaydı API'si (/api/time-entries/*, /api/zaman/karar).

Temsilci kendi gününe mola, eğitim, kesinti ve telafi girer; eğitim, kesinti ve
telafi yöneticiye Cliq'ten onaya düşer. Yöneticinin girdiği kayıt onaylı başlar.
Cliq bağlantısı oturumsuz açılan imzalı karar sayfasıdır; karar sayfadaki
düğmeyle (POST) verilir. Telafi karar anında ölçülür, ölçülen dolu süre kadar
sayılır; veri telafinin bitişini kapsamıyorsa onaylanamaz (reddedilebilir).
"""

from __future__ import annotations

import html
import os
from datetime import date, datetime, time
from typing import Any, Literal
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from pusula import time_entries as te
from pusula.metrics import TZ
from pusula.panel_auth import ADMIN_EMAIL, AuthUser
from pusula.panel_data import load_reps
from pusula.web import cache
from pusula.web.auth import admin_user, sales_user

router = APIRouter()

Kind = Literal["mola", "egitim", "kesinti", "telafi"]


class EntryBody(BaseModel):
    kind: Kind
    day: str
    start: str
    end: str
    note: str | None = Field(default=None, max_length=te.NOTE_MAX)
    # Telafinin kaybını kapatacağı gün (aynı hafta); boşsa kaydın günü.
    for_day: str | None = None
    # Yalnız yönetici başkası adına girer; temsilci her zaman kendisine.
    rep_id: str | None = None


class VerdictBody(BaseModel):
    approve: bool


def _require_database() -> None:
    if not (os.environ.get("DATABASE_URL_POOLED") or os.environ.get("DATABASE_URL")):
        raise HTTPException(status_code=503, detail="DATABASE_URL_POOLED / DATABASE_URL yapılandırılmamış")


def _names() -> dict[str, str]:
    return {rep.rep_id: rep.full_name for rep in load_reps()}


def _base_url(request: Request) -> str:
    """Kaydın girildiği adres; Vercel'in arkasında şema http görünebilir."""
    base = os.environ.get("PUSULA_API_URL", "").strip() or str(request.base_url)
    host = request.url.hostname or ""
    if base.startswith("http://") and host not in ("localhost", "127.0.0.1", "testserver"):
        base = "https://" + base[len("http://"):]
    return base


def _rep_email(rep_id: str) -> str:
    from pusula.block_share import load_sales_reps

    return next((r.email for r in load_sales_reps() if r.rep_id == rep_id), "")


@router.get("/api/time-entries/pending")
def list_pending(user: AuthUser = Depends(admin_user)) -> Any:
    _require_database()
    names = _names()
    out = []
    for e in te.pending():
        item = {**e.as_json(), "rep_id": e.rep_id, "name": names.get(e.rep_id, e.rep_id), "day": e.day}
        if e.kind == "telafi":
            item["olcum"] = te.measure(e).as_json(e)
        out.append(item)
    return jsonable_encoder(out)


@router.post("/api/time-entries")
def add(body: EntryBody, request: Request, user: AuthUser = Depends(sales_user)) -> Any:
    _require_database()
    admin = user.role == "admin"
    rep_id = (body.rep_id if admin else user.rep_id) or ""
    names = _names()
    if rep_id not in names:
        raise HTTPException(status_code=404, detail="Temsilci bulunamadı")
    try:
        day = date.fromisoformat(body.day)
        start = time.fromisoformat(body.start)
        end = time.fromisoformat(body.end)
        for_day = date.fromisoformat(body.for_day) if body.for_day else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Tarih YYYY-AA-GG, saat SS:DD olmalı") from exc
    try:
        entry = te.add_entry(
            rep_id, day, body.kind, start, end, body.note, by=user.email, now=datetime.now(TZ), for_day=for_day
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if entry.status == "bekliyor":
        if admin:
            entry = te.decide(entry.id, True, by=user.email) or entry
        else:
            te.notify_approval(entry, names[rep_id], _base_url(request))
    cache.clear()
    return jsonable_encoder(entry.as_json())


@router.delete("/api/time-entries/{entry_id}")
def remove(entry_id: int, user: AuthUser = Depends(sales_user)) -> Any:
    _require_database()
    if not te.delete_entry(entry_id, rep_id=None if user.role == "admin" else user.rep_id):
        raise HTTPException(status_code=404, detail="Kayıt bulunamadı ya da onaylandığı için silinemez")
    cache.clear()
    return {"id": entry_id}


@router.post("/api/time-entries/{entry_id}/decision")
def decide_in_panel(entry_id: int, body: VerdictBody, user: AuthUser = Depends(admin_user)) -> Any:
    _require_database()
    return jsonable_encoder(_decide(entry_id, body.approve, user.email).as_json())


def _decide(entry_id: int, approve: bool, by: str) -> te.TimeEntry:
    before = te.get_entry(entry_id)
    if before is None:
        raise HTTPException(status_code=404, detail="Kayıt bulunamadı")
    credited = None
    if approve and before.kind == "telafi" and before.status == "bekliyor":
        measured = te.measure(before)
        if not measured.complete:
            raise HTTPException(
                status_code=409,
                detail="Veri henüz telafinin bitişini kapsamıyor; sabahki senkrondan sonra tekrar dene",
            )
        credited = measured.credit(before)
    entry = te.decide(entry_id, approve, by=by, credited_min=credited) or before
    if before.status == "bekliyor":
        te.notify_decision(entry, _rep_email(entry.rep_id))
        cache.clear()
    return entry


# --- Cliq karar sayfası -------------------------------------------------------------

_PAGE = """<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Zaman kaydı onayı</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:#f6f7f9;color:#111827;margin:0;padding:24px 16px}}
main{{max-width:420px;margin:0 auto;background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:20px}}
h1{{font-size:18px;margin:0 0 12px}} p{{margin:6px 0;line-height:1.45}} .muted{{color:#6b7280;font-size:14px}}
form{{display:flex;gap:10px;margin-top:16px}} button{{flex:1;font-size:16px;padding:12px;border-radius:8px;border:0;cursor:pointer}}
.ok{{background:#4f46e5;color:#fff}} .no{{background:#fee2e2;color:#991b1b}}
.warn{{background:#fef3c7;color:#92400e;padding:8px 10px;border-radius:8px}} .calls{{font-size:13px;margin:4px 0;padding-left:18px}}
button:disabled{{opacity:.45;cursor:not-allowed}}
@media (prefers-color-scheme: dark){{body{{background:#0b0d12;color:#e5e7eb}} main{{background:#151821;border-color:#262b36}}}}
</style></head><body><main>{body}</main></body></html>"""


def _card(entry: te.TimeEntry, name: str) -> str:
    rows = [
        f"<h1>{html.escape(te.KINDS.get(entry.kind, entry.kind))} · {html.escape(name)}</h1>",
        f"<p>{entry.day:%d.%m.%Y} · {entry.start:%H:%M}–{entry.end:%H:%M} ({round(entry.minutes)} dk)</p>",
    ]
    if entry.target_day != entry.day:
        rows.append(f"<p>→ {entry.target_day:%d.%m.%Y} kaybını kapatacak</p>")
    if entry.note:
        rows.append(f"<p class='muted'>Not: {html.escape(entry.note)}</p>")
    return "".join(rows)


def _measure_html(entry: te.TimeEntry, m: te.Measure) -> str:
    total = round(entry.minutes)
    parts = [
        f"<p><b>Ölçülen dolu süre: {round(m.dolu_min)} / {total} dk</b> "
        f"(%{round(100 * m.dolu_min / total) if total else 0})</p>",
        f"<p class='muted'>{len(m.calls)} arama · {m.whatsapp} WhatsApp · {m.meetings} toplantı · {m.crm} CRM işlemi</p>",
    ]
    if m.calls:
        items = "".join(f"<li>{at:%H:%M} · {sec // 60} dk {sec % 60} sn</li>" for at, sec in m.calls[:30])
        more = f"<li>… {len(m.calls) - 30} arama daha</li>" if len(m.calls) > 30 else ""
        parts.append(f"<ul class='muted calls'>{items}{more}</ul>")
    if not m.complete:
        seen = f"{m.data_as_of.astimezone(TZ):%d.%m %H:%M}" if m.data_as_of else "yok"
        parts.append(
            f"<p class='warn'>Veri henüz gelmedi (son senkron {seen}). Bu aralıktaki aramalar sabahki "
            "senkronla gelir; onay o zaman açılır.</p>"
        )
    else:
        parts.append(f"<p>Onaylarsan <b>{round(m.credit(entry))} dk</b> telafi sayılır.</p>")
    return "".join(parts)


def _signed(entry_id: int, imza: str) -> te.TimeEntry:
    _require_database()
    try:
        ok = te.verify(entry_id, imza)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    entry = te.get_entry(entry_id) if ok else None
    if entry is None:
        raise HTTPException(status_code=404, detail="Bağlantı geçersiz")
    return entry


@router.get("/api/zaman/karar", response_class=HTMLResponse)
def decision_page(id: int, imza: str) -> HTMLResponse:
    entry = _signed(id, imza)
    body = _card(entry, _names().get(entry.rep_id, entry.rep_id))
    if entry.status == "bekliyor":
        can_approve = True
        if entry.kind == "telafi":
            measured = te.measure(entry)
            body += _measure_html(entry, measured)
            can_approve = measured.complete
        hidden = f"<input type='hidden' name='id' value='{entry.id}'><input type='hidden' name='imza' value='{html.escape(imza)}'>"
        body += (
            f"<form method='post'>{hidden}"
            f"<button class='ok' name='karar' value='onay'{'' if can_approve else ' disabled'}>Onayla</button>"
            "<button class='no' name='karar' value='red'>Reddet</button></form>"
        )
    else:
        body += f"<p><b>{html.escape(te.STATUSES.get(entry.status, entry.status))}</b></p>"
    return HTMLResponse(_PAGE.format(body=body))


@router.post("/api/zaman/karar", response_class=HTMLResponse)
async def decide_from_link(request: Request) -> HTMLResponse:
    # python-multipart yok; form gövdesi elle çözülür.
    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    try:
        id = int(form["id"][0])
        imza, karar = form["imza"][0], form["karar"][0]
    except (KeyError, IndexError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Form eksik") from exc
    if karar not in ("onay", "red"):
        raise HTTPException(status_code=400, detail="Karar onay ya da red olmalı")
    entry = _signed(id, imza)
    was = entry.status
    try:
        entry = _decide(id, karar == "onay", os.environ.get("PUSULA_TIME_APPROVER", "").strip() or ADMIN_EMAIL)
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        body = _card(entry, _names().get(entry.rep_id, entry.rep_id)) + f"<p class='warn'>{html.escape(exc.detail)}</p>"
        return HTMLResponse(_PAGE.format(body=body), status_code=409)
    verdict = te.STATUSES.get(entry.status, entry.status)
    if entry.kind == "telafi" and entry.status == "onayli" and entry.credited_min is not None:
        verdict += f" · {round(entry.credited_min)} dk sayıldı"
    note = "" if was == "bekliyor" else " (daha önce karar verilmişti)"
    body = _card(entry, _names().get(entry.rep_id, entry.rep_id)) + f"<p><b>{html.escape(verdict)}</b>{note}</p>"
    return HTMLResponse(_PAGE.format(body=body))
