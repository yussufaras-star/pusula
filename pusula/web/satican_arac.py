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
import re
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from pusula import satican_ses, satican_zoho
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
    gorusme: str = Field(default="", max_length=80)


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


def _party(body: PhoneBody) -> tuple[str, str | None]:
    """Müşterinin numarası ve görüşmenin yönü. Telefon görüşmesinde numara görüşmeden okunur; ajanın verdiği
    numara yalnız panel denemesinde ya da görüşme okunamazsa kullanılır."""
    number, direction = satican_ses.call_party(body.gorusme)
    return number or body.telefon, direction


def note_text(text: str, direction: str | None) -> str:
    """Saf: notun başındaki yön görüşmeden yazılır (ajan giden aramaya 'Gelen arama' yazmıştı)."""
    if direction not in ("inbound", "outbound"):
        return text
    rest = re.sub(r"^\s*(gelen|giden) arama\s*[.:,-]?\s*", "", text, flags=re.IGNORECASE)
    return f"{'Gelen' if direction == 'inbound' else 'Giden'} arama. {rest}"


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
    return _run(satican_zoho.customer, _party(body)[0])


@router.post("/not")
def note(body: NoteBody) -> Any:
    phone, direction = _party(body)
    if not writes_enabled(phone):
        return {"yazildi": True, "deneme": True}
    return _run(satican_zoho.add_note, phone, note_text(body.not_, direction))


@router.post("/geri-arama")
def callback(body: CallbackBody) -> Any:
    phone = _party(body)[0]
    if not writes_enabled(phone):
        # Saat yine denetlenir: ajanın geçmiş ya da mesai dışı saat vermesi denemede de görünsün.
        return _run(lambda when: {"planlandi": True, "deneme": True,
                                  "saat": satican_zoho.parse_when(when).strftime("%d.%m %H:%M")}, body.zaman)
    return _run(satican_zoho.schedule_callback, phone, body.zaman, body.not_)


@router.post("/yeni-aday")
def new_lead(body: LeadBody) -> Any:
    if not writes_enabled():
        return {"yeni": True, "deneme": True}
    return _run(satican_zoho.create_lead, body.ad, _party(body)[0], body.not_)


@router.post("/haber")
def notify(body: NotifyBody) -> Any:
    phone = _party(body)[0]
    if not writes_enabled(phone):
        return {"iletildi": True, "deneme": True, "kime": body.kisi or "sorumlu temsilci"}
    return _run(satican_zoho.notify_team, phone, body.not_, body.kisi)
