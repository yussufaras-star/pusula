"""Mentorluk ve Re-Co primi API'leri: mentor canlı (/api/mentor-canli, Cliq'e gönder), mentor primi (/api/mentor-prim), mentor KPI'ları
(/api/mentor-kpi), mentor verimliliği (/api/mentor-verim), iş geliştirme (/api/katalog), Re-Co primi (/api/reco-prim)."""

from __future__ import annotations

import base64
import binascii

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from pusula import katalog, mentor_cliq
from pusula.card_share import validate_png
from pusula.mentor_kpi import ESIK, load_mentor_kpi
from pusula import mentor_verim
from pusula.mentor_prim import company_live, load_mentor_live, load_mentor_prim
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


class PanelImage(BaseModel):
    png: str


@router.post("/api/mentor-canli/cliq", dependencies=[Depends(need(MENTOR_CANLI))])
def mentor_canli_send(body: PanelImage) -> Any:
    """Canlı panelin görüntüsünü mentor grubunun Cliq kanalına gönderir (buton = onay)."""
    try:
        data = base64.b64decode(body.png.split(",", 1)[-1], validate=True)
        validate_png(data)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Görsel geçersiz: {exc}") from exc
    try:
        return mentor_cliq.send_image(data, datetime.now(_TZ))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Cliq'e gönderilemedi: {exc}") from exc


@router.get("/api/mentor-kpi", dependencies=[Depends(need(MENTOR_KPI))])
def mentor_kpi(esik: int = ESIK) -> Any:
    """Mentor başına mağaza, paket churn'ü, eşik altı ve siparişsiz ücretli mağazalar."""
    if not 0 <= esik <= 10_000:
        raise HTTPException(status_code=400, detail="Eşik 0–10.000 olmalı")
    today = datetime.now(_TZ).date()
    return cache.cached(("mentor-kpi", esik, today.isoformat()), TTL, lambda: jsonable_encoder(load_mentor_kpi(today, esik)))


@router.get("/api/mentor-verim", dependencies=[Depends(need(MENTOR_KPI))])
def mentor_verim_view(esik: int = mentor_verim.ESIK) -> Any:
    """Mentor verimliliği (prime bağlı değil): aktif müşteri oranı, müşteri başı ürün, görüşme, mail, süre, kapsama."""
    if esik not in mentor_verim.ESIKLER:
        raise HTTPException(status_code=400, detail=f"Eşik {', '.join(map(str, mentor_verim.ESIKLER))} olmalı")
    now = datetime.now(_TZ)
    return cache.cached(
        ("mentor-verim", esik, now.strftime("%Y-%m-%d %H")), TTL, lambda: jsonable_encoder(mentor_verim.load_mentor_verim(now, esik))
    )


@router.get("/api/katalog")
def katalog_view(month: str | None = None, user: AuthUser = Depends(need(KATALOG))) -> Any:
    """İş geliştirme: prim, Rexven ürünü, satılan ürünler ve yeni ürün adayları."""
    now = datetime.now(_TZ)
    chosen = _month(month, now)
    data = _cached("katalog", chosen, now, katalog.load_katalog)
    # Bu ay: bugünün saatlik ürünü ve senaryoya kalan (mentor canlıyla aynı veri).
    live = (
        cache.cached(("katalog-canli", now.strftime("%Y-%m-%d %H")), TTL, lambda: jsonable_encoder(company_live(load_mentor_live(now))))
        if chosen == now.date().replace(day=1)
        else None
    )
    # Yeni ürün kararını yalnız tam yetkili verir (kişi kendi primini onaylamaz).
    return {**data, "canli": live, "karar_verebilir": USERS in user_perms(user)}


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


class NewProduct(BaseModel):
    month: str
    tur: str = "tip"


@router.post("/api/katalog/ekle/{product_id}")
def katalog_add(product_id: int, body: NewProduct, user: AuthUser = Depends(need(KATALOG))) -> Any:
    """Satılan ürünlerden birini seçilen aydan itibaren yeni ürün say (yalnız yönetici)."""
    if USERS not in user_perms(user):
        raise HTTPException(status_code=403, detail="Yeni ürün kararını yönetici verir")
    try:
        month = date.fromisoformat(body.month[:7] + "-01")
        found = katalog.add_new(product_id, month, body.tur, user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not found:
        raise HTTPException(status_code=404, detail="Ürün bu ay satılmamış")
    cache.clear()
    return {"ok": True}


@router.get("/api/reco-prim", dependencies=[Depends(need(RECO_PRIM))])
def reco_prim(month: str | None = None) -> Any:
    """Re-Co cirosu, senaryo, prim ve ay sonu tahmini."""
    now = datetime.now(_TZ)
    return _cached("reco-prim", _month(month, now), now, load_reco_prim)
