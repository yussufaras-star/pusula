"""Mentorluk ve Re-Co primi API'leri: mentor canlı (/api/mentor-canli, Cliq'e gönder), mentor primi (/api/mentor-prim), mentor KPI'ları
(/api/mentor-kpi), iş geliştirme (/api/katalog), Re-Co primi (/api/reco-prim)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from pusula import katalog, mentor_cliq
from pusula.mentor_kpi import ESIK, load_mentor_kpi
from pusula.mentor_prim import load_mentor_live, load_mentor_prim
from pusula.panel_perms import KATALOG, MENTOR_CANLI, MENTOR_KPI, MENTOR_PRIM, RECO_PRIM, USERS
from pusula.reco_prim import load_reco_prim
from pusula.web import cache
from pusula.web.auth import AuthUser, need, user_perms

router = APIRouter()
_TZ = ZoneInfo("Europe/Istanbul")
TTL = 300


def _month(month: str | None, now: datetime) -> date:
    try:
        return date.fromisoformat(f"{month}-01") if month else now.date().replace(day=1)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ay YYYY-AA olmalı") from exc


def _cached(name: str, chosen: date, now: datetime, load: Any) -> Any:
    return cache.cached((name, chosen.isoformat(), now.strftime("%Y-%m-%d %H")), TTL, lambda: jsonable_encoder(load(chosen, now)))


@router.get("/api/mentor-prim", dependencies=[Depends(need(MENTOR_PRIM, MENTOR_CANLI))])
def mentor_prim(month: str | None = None) -> Any:
    """Ayın senaryosu, mentor başına ürün, prim ve ay sonu tahmini; son günlerin günlük tablosu."""
    now = datetime.now(_TZ)
    return _cached("mentor-prim", _month(month, now), now, load_mentor_prim)


@router.get("/api/mentor-canli", dependencies=[Depends(need(MENTOR_CANLI))])
def mentor_canli() -> Any:
    """Bugünün saatlik ürünü, dünle ve geçen ayla kıyas, bir üst senaryoya kalan, mentor eğrileri."""
    now = datetime.now(_TZ)
    # Yerel iş saat başı yazar; 5 dk önbellek yeni görüntüyü en geç 5 dk sonra gösterir.
    return cache.cached(("mentor-canli", now.strftime("%Y-%m-%d %H")), TTL, lambda: jsonable_encoder(load_mentor_live(now)))


@router.get("/api/mentor-canli/cliq", dependencies=[Depends(need(MENTOR_CANLI))])
def mentor_canli_preview() -> Any:
    """Mentor grubuna gidecek metin (gönderimden önce gösterilir)."""
    now = datetime.now(_TZ)
    return {"kanal": mentor_cliq.channel(), "metin": mentor_cliq.group_text(load_mentor_live(now), now)}


@router.post("/api/mentor-canli/cliq", dependencies=[Depends(need(MENTOR_CANLI))])
def mentor_canli_send() -> Any:
    """Canlı özeti mentor grubunun Cliq kanalına gönderir."""
    try:
        return mentor_cliq.send_group(datetime.now(_TZ))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Cliq'e gönderilemedi: {exc}") from exc


@router.get("/api/mentor-kpi", dependencies=[Depends(need(MENTOR_KPI))])
def mentor_kpi(esik: int = ESIK) -> Any:
    """Mentor başına mağaza, paket churn'ü, eşik altı ve siparişsiz ücretli mağazalar."""
    if not 0 <= esik <= 10_000:
        raise HTTPException(status_code=400, detail="Eşik 0–10.000 olmalı")
    today = datetime.now(_TZ).date()
    return cache.cached(("mentor-kpi", esik, today.isoformat()), TTL, lambda: jsonable_encoder(load_mentor_kpi(today, esik)))


@router.get("/api/katalog")
def katalog_view(month: str | None = None, user: AuthUser = Depends(need(KATALOG))) -> Any:
    """İş geliştirme: prim, Rexven ürünü, satılan ürünler ve yeni ürün adayları."""
    now = datetime.now(_TZ)
    data = _cached("katalog", _month(month, now), now, katalog.load_katalog)
    # Yeni ürün kararını yalnız tam yetkili verir (kişi kendi primini onaylamaz).
    return {**data, "karar_verebilir": USERS in user_perms(user)}


class Decision(BaseModel):
    durum: str
    tur: str | None = None
    notes: str | None = None


@router.post("/api/katalog/yeni/{product_id}")
def katalog_decide(product_id: int, body: Decision, user: AuthUser = Depends(need(KATALOG))) -> Any:
    if USERS not in user_perms(user):
        raise HTTPException(status_code=403, detail="Yeni ürün kararını yönetici verir")
    try:
        found = katalog.decide(product_id, body.durum, body.tur, (body.notes or "").strip() or None, user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not found:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı")
    cache.clear()
    return {"ok": True}


@router.get("/api/reco-prim", dependencies=[Depends(need(RECO_PRIM))])
def reco_prim(month: str | None = None) -> Any:
    """Re-Co cirosu, senaryo, prim ve ay sonu tahmini."""
    now = datetime.now(_TZ)
    return _cached("reco-prim", _month(month, now), now, load_reco_prim)
