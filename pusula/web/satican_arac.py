"""SatıCan araç uçları (/api/satican-arac/*): ElevenLabs ses ajanı görüşme sırasında çağırır, Zoho'ya okur ve yazar.

Kullanıcı oturumu yok; ajan 'X-SatiCan-Key: <SATICAN_ARAC_KEY>' başlığıyla gelir. Hata ajanın anlayacağı
Türkçe cümleyle 200 döner ("hata"): 4xx gelince ajan ne olduğunu bilmeden susuyor.

Deneme modu (24 Ara): SATICAN_ZOHO_YAZ=1 değilse yazan araçlar Zoho'ya dokunmaz, başarılı gibi döner.
Panel denemelerinde ekip kurgu müşteri oynuyor; sahte aday, gerçek kayda not ve yöneticiye düşen geri
arama görevi oluşuyordu. Telefon hattı canlıya geçince açılır. Okuma (musteri) her zaman çalışır.
"""

from __future__ import annotations

import hmac
import logging
import os
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from pusula import satican_zoho
from pusula.satican_sonrasi import TRIAL_STATUS
from pusula.zoho.crm import ZohoCrmError

log = logging.getLogger(__name__)


def require_tool_key(x_satican_key: str | None = Header(default=None)) -> None:
    expected = os.environ.get("SATICAN_ARAC_KEY")
    if not expected:
        raise HTTPException(status_code=503, detail="SATICAN_ARAC_KEY yapılandırılmamış")
    if not hmac.compare_digest(x_satican_key or "", expected):
        raise HTTPException(status_code=401, detail="Araç anahtarı geçersiz")


router = APIRouter(prefix="/api/satican-arac", dependencies=[Depends(require_tool_key)])


class PhoneBody(BaseModel):
    telefon: str = Field(min_length=7, max_length=30)


class NoteBody(PhoneBody):
    not_: str = Field(alias="not", min_length=2, max_length=4000)


class CallbackBody(NoteBody):
    zaman: str = Field(min_length=10, max_length=40)


class NotifyBody(NoteBody):
    kisi: str = Field(default="", max_length=120)


class LeadBody(NoteBody):
    ad: str = Field(min_length=2, max_length=120)


def writes_enabled(phone: str | None = None) -> bool:
    """Canlıda (SATICAN_ZOHO_YAZ=1) her kayda; kapalıyken yalnız "SatıCan Deneme" kaydına (ekip denemesi) yazılır."""
    if os.environ.get("SATICAN_ZOHO_YAZ", "").strip() == "1":
        return True
    if not phone:
        return False
    try:
        record = satican_zoho.find(phone)
    except (ValueError, ZohoCrmError):
        return False
    return bool(record) and record.get("durum") == TRIAL_STATUS


def _run(fn, *args: Any) -> Any:
    try:
        return fn(*args)
    except (ValueError, LookupError) as exc:
        return {"hata": str(exc)}
    except ZohoCrmError:
        log.exception("SatıCan aracı Zoho'ya ulaşamadı")
        return {"hata": "Kayıt sistemine şu an ulaşılamadı; müşteriye not aldığını söyle, görüşmeye devam et."}


@router.post("/musteri")
def customer(body: PhoneBody) -> Any:
    return _run(satican_zoho.customer, body.telefon)


@router.post("/not")
def note(body: NoteBody) -> Any:
    if not writes_enabled(body.telefon):
        return {"yazildi": True, "deneme": True}
    return _run(satican_zoho.add_note, body.telefon, body.not_)


@router.post("/geri-arama")
def callback(body: CallbackBody) -> Any:
    if not writes_enabled(body.telefon):
        # Saat yine denetlenir: ajanın geçmiş ya da mesai dışı saat vermesi denemede de görünsün.
        return _run(lambda when: {"planlandi": True, "deneme": True,
                                  "saat": satican_zoho.parse_when(when).strftime("%d.%m %H:%M")}, body.zaman)
    return _run(satican_zoho.schedule_callback, body.telefon, body.zaman, body.not_)


@router.post("/yeni-aday")
def new_lead(body: LeadBody) -> Any:
    if not writes_enabled():
        return {"yeni": True, "deneme": True}
    return _run(satican_zoho.create_lead, body.ad, body.telefon, body.not_)


@router.post("/haber")
def notify(body: NotifyBody) -> Any:
    if not writes_enabled(body.telefon):
        return {"iletildi": True, "deneme": True, "kime": body.kisi or "sorumlu temsilci"}
    return _run(satican_zoho.notify_team, body.telefon, body.not_, body.kisi)
