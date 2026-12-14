"""Görüşme Analizleri API'si (/api/conversations/*).

Yönetici tüm ekibi ve ekip yorumunu görür. Temsilci yalnız kendi
görüşmelerini, kendi haftalık yorumunu ve ekip sayılarını görür.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from pusula import conv_agent, conversations, panel_perms
from pusula.praise import load_praise
from pusula.scoreboard import PERIODS, load_scoreboard
from pusula.sonar_validity import load_validity
from pusula.block_share import post_cliq
from pusula.db.identity import normalize_phone
from pusula.metrics import TZ
from pusula.panel_auth import AuthUser
from pusula.web import cache
from pusula.web.auth import admin_user, sales_user, user_perms
from pusula.web.reports import selected_rep

TTL = 2 * 60

router = APIRouter(prefix="/api/conversations")


def _week(raw: str | None) -> date:
    today = datetime.now(TZ).date()
    if not raw:
        return conversations.week_start_of(today)
    try:
        chosen = date.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Hafta YYYY-AA-GG olmalı") from exc
    if chosen > today:
        raise HTTPException(status_code=400, detail="Gelecek hafta seçilemez")
    return conversations.week_start_of(chosen)


def _team(ekip: str, user: AuthUser) -> str:
    """edinme (varsayılan) ya da elde; elde tutma görüşmeleri kendi sekmesinin yetkisiyle."""
    if ekip not in conversations.TEAMS:
        raise HTTPException(status_code=400, detail="Ekip edinme ya da elde olmalı")
    if ekip == conversations.ELDE and panel_perms.RETENTION_CALLS not in user_perms(user):
        raise HTTPException(status_code=403, detail="Elde tutma görüşme analizleri yetkisi gerekli")
    return ekip


def _rep(user: AuthUser, requested: str | None, team: str) -> str | None:
    """selected_rep, ekibe göre: elde tutmada seçilebilen temsilciler satış sonrası ekip."""
    if team == conversations.EDINME or user.role == "rep" or requested in (None, "", "team"):
        return selected_rep(user, requested)
    if requested not in {rid for rid, _ in conversations.team_reps(team)}:
        raise HTTPException(status_code=404, detail="Temsilci bulunamadı")
    return requested


@router.get("/weeks")
def weeks(ekip: str = conversations.EDINME, user: AuthUser = Depends(sales_user)) -> Any:
    team = _team(ekip, user)
    return cache.cached(
        ("conv-weeks", team),
        TTL,
        lambda: jsonable_encoder(
            {"weeks": conversations.load_weeks(team=team), "setup": conversations.setup_status()}
        ),
    )


@router.get("")
def week(
    week: str | None = None, rep: str | None = None, ekip: str = conversations.EDINME,
    user: AuthUser = Depends(sales_user),
) -> Any:
    start = _week(week)
    team = _team(ekip, user)
    rep_id = _rep(user, rep, team)
    # Temsilci için rep_id hep dolu: load_week ekip yorumunu çıkarır.
    data = cache.cached(
        ("conv-week", start.isoformat(), rep_id, team),
        TTL,
        lambda: jsonable_encoder(conversations.load_week(start, rep_id, team)),
    )
    # Yapay zekâ maliyeti yalnız yöneticiye.
    return data if user.role == "admin" else {k: v for k, v in data.items() if k != "maliyet"}


class ShareBody(BaseModel):
    week: str
    rep_id: str


@router.post("/share")
def share(body: ShareBody, user: AuthUser = Depends(admin_user)) -> Any:
    """Temsilcinin haftalık değerlendirmesini kendisine Cliq'ten gönderir. Buton = onay."""
    start = _week(body.week)
    row = conversations.load_share(start, body.rep_id)
    if row is None or not row["narrative"]:
        raise HTTPException(status_code=404, detail="Bu hafta için temsilci değerlendirmesi yok")
    if not row["email"]:
        raise HTTPException(status_code=400, detail="Temsilcinin Cliq e-postası yok")
    text = conversations.share_text(row["name"], start, row["stats"] or {}, row["narrative"])
    try:
        post_cliq(text, row["email"])
    except Exception as exc:  # noqa: BLE001 — Cliq hatası kullanıcıya dönsün
        raise HTTPException(status_code=502, detail=f"Cliq'e gönderilemedi: {exc}") from exc
    conversations.mark_sent(start, body.rep_id, user.email)
    cache.clear()
    return {"ok": True}


class RequestBody(BaseModel):
    phone: str
    days: int = 90


@router.get("/trend")
def trend(rep: str | None = None, ekip: str = conversations.EDINME, user: AuthUser = Depends(sales_user)) -> Any:
    """SONAR-41 gelişimi: haftalık seriler. Temsilci yalnız kendi serisini görür."""
    team = _team(ekip, user)
    rep_id = _rep(user, rep, team)
    return cache.cached(
        ("conv-trend", rep_id, team), TTL, lambda: jsonable_encoder(conversations.load_trend(rep_id, team))
    )


@router.get("/scoreboard")
def scoreboard(week: str | None = None, donem: str = "hafta", user: AuthUser = Depends(admin_user)) -> Any:
    """Puan tablosu (K1-K5, gelişim ve puan sıralaması): seçilen haftayı içeren hafta, ay ya da
    çeyrek. Yalnız yönetici."""
    if donem not in PERIODS:
        raise HTTPException(status_code=400, detail="Dönem hafta, ay ya da ceyrek olmalı")
    start = _week(week)
    return cache.cached(
        ("conv-scoreboard", start.isoformat(), donem), TTL, lambda: jsonable_encoder(load_scoreboard(start, donem))
    )


@router.get("/praise")
def praise(week: str | None = None, user: AuthUser = Depends(admin_user)) -> Any:
    """Haftanın tebrikleri: haftanın her iş günü panele giren temsilciler ve somut gelişimleri."""
    start = _week(week)
    return cache.cached(("conv-praise", start.isoformat()), TTL, lambda: jsonable_encoder(load_praise(start)))


@router.get("/validity")
def validity(user: AuthUser = Depends(sales_user)) -> Any:
    """SONAR-41 tutarlılık analizi: satışlı / satışsız görüşmelerin puanı. Ekip geneli, isim yok."""
    return cache.cached(("conv-validity",), TTL, lambda: jsonable_encoder(load_validity()))


@router.get("/requests")
def requests(user: AuthUser = Depends(admin_user)) -> Any:
    return jsonable_encoder({"requests": conversations.load_requests()})


@router.post("/requests")
def create_request(body: RequestBody, user: AuthUser = Depends(admin_user)) -> Any:
    """Telefon numarasının kayıtlı görüşmelerini özel analize alır. Analiz gece işinde
    (talep edilenler önce) ya da gece işi elle tetiklenince yapılır."""
    phone = normalize_phone(body.phone)
    if phone is None:
        raise HTTPException(status_code=400, detail="Telefon numarası geçersiz")
    if body.days not in (30, 90, 180, 365):
        raise HTTPException(status_code=400, detail="Süre 30, 90, 180 ya da 365 gün olmalı")
    result = conversations.create_request(phone, body.days, user.email)
    if not result["kayitli"]:
        raise HTTPException(status_code=404, detail=f"{phone} ile son {body.days} günde kayıtlı görüşme yok")
    cache.clear()
    return {**result, "phone": phone}


@router.get("/item/{item_id}")
def item(item_id: int, user: AuthUser = Depends(sales_user)) -> Any:
    row = conversations.load_item(item_id)
    if row is None or (user.role != "admin" and row.get("rep_id") != user.rep_id):
        raise HTTPException(status_code=404, detail="Görüşme bulunamadı")
    if user.rep_id and row.get("rep_id") == user.rep_id:
        conv_agent.mark_seen(item_id, user.rep_id)
    return jsonable_encoder(row)
