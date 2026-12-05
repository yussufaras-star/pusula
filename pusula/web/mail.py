"""Elde tutma toplu mail API'si (/api/mail/*). Bkz. pusula/mail_campaigns.py.

Sekme yetkisi satis/elde-mail. /api/mail/lifecycle/*: yaşam döngüsü adımları
(pusula/mail_lifecycle.py); gönderimi saatlik akış yapar. Her kişi yalnız kendi bağlantısıyla ve kendi
gönderimlerini yönetir; kullanıcı yönetimi yetkisi olan tüm gönderimleri görür.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from pusula import mail_campaigns as mc
from pusula import mail_lifecycle as ml
from pusula import panel_perms
from pusula.churn import load_churn
from pusula.metrics import TZ
from pusula.panel_auth import AuthUser
from pusula.panel_data import connect
from pusula.reco import load_reco
from pusula.web.auth import need, user_perms

TAB = "satis/elde-mail"
router = APIRouter(prefix="/api/mail")
# Zoho onay dönüşü: tarayıcı Zoho'dan gelir, strict oturum çerezi taşımaz; tek
# kullanımlık state (veritabanında, 15 dk) doğrular.
oauth_router = APIRouter()

Audience = Literal["yaklasan", "kaybedilen", "reco"]


def _me(user: AuthUser) -> str:
    return user.email.strip().lower()


def _http() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0))


def _fail(exc: mc.MailError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _link(user: AuthUser) -> dict[str, Any]:
    with connect() as conn:
        link = mc.connection(conn, _me(user))
    if link is None:
        raise HTTPException(status_code=409, detail="Önce Zoho hesabınızı bağlayın")
    return link


def _template(http: httpx.Client, user: AuthUser, link: dict[str, Any], template_id: str) -> dict[str, Any]:
    found = next((t for t in mc.templates(http, _me(user), link) if t["id"] == template_id), None)
    if found is None:
        raise HTTPException(status_code=400, detail="Şablon Zoho'da bulunamadı")
    return found


@router.get("/state")
def state(user: AuthUser = Depends(need(TAB))) -> Any:
    with connect() as conn:
        link = mc.connection(conn, _me(user))
    return {
        "ayarli": mc.configured(),
        "bagli": link is not None,
        "gonderen": {"email": link["email"], "name": link["name"]} if link else None,
        "en_cok": mc.MAX_RECIPIENTS,
    }


@router.post("/connect")
def connect_zoho(user: AuthUser = Depends(need(TAB))) -> dict[str, str]:
    try:
        with connect() as conn:
            return {"url": mc.start_connect(conn, _me(user))}
    except mc.MailError as exc:
        raise _fail(exc) from exc


@oauth_router.get("/api/mail/zoho/callback", include_in_schema=False)
def zoho_callback(state: str = "", code: str = "", error: str = "", accounts_server: str = Query(default="", alias="accounts-server")) -> RedirectResponse:
    result = "hata"
    if code and state and not error:
        try:
            with connect() as conn, _http() as http:
                mc.finish_connect(conn, http, state, code, accounts_server)
            result = "ok"
        except mc.MailError:
            result = "hata"
    return RedirectResponse(f"/#/elde-mail?zoho={result}", status_code=303)


@router.post("/disconnect")
def disconnect(user: AuthUser = Depends(need(TAB))) -> dict[str, bool]:
    with connect() as conn:
        mc.disconnect(conn, _me(user))
    return {"ok": True}


@router.get("/templates")
def list_templates(user: AuthUser = Depends(need(TAB))) -> Any:
    link = _link(user)
    try:
        with _http() as http:
            return mc.templates(http, _me(user), link)
    except mc.MailError as exc:
        raise _fail(exc) from exc


@router.get("/audience")
def audience(kind: Audience = "yaklasan", owner: str | None = None, user: AuthUser = Depends(need(TAB))) -> Any:
    """Seçilebilir kişiler: churn yaklaşan vadeler / kaybedilenler, Re-Co fırsatları."""
    today = datetime.now(TZ).date()
    if kind == "reco":
        data = load_reco(today, owner or None)
        rows = [
            {"contact_id": str(r["contact_id"]), "name": r["name"], "owner": r["owner"],
             "detail": f"abonelik bitişi {r['abonelik_bit']}" if r.get("abonelik_bit") else "abonelik bitişi yok",
             "tarih": r.get("abonelik_bit")}
            for r in data.get("liste") or []
        ]
    else:
        data = load_churn(today, owner or None)
        rows = [
            {"contact_id": str(r["contact_id"]), "name": r["musteri"], "owner": r.get("sahip"),
             "detail": (f"{r['kalan_gun']} gün kaldı" if kind == "yaklasan" else f"{r['gecen_gun']} gün önce"),
             "tarih": r["vade"], "durum": r.get("durum")}
            for r in data.get(kind) or []
        ]
    return jsonable_encoder(rows)


class Recipient(BaseModel):
    contact_id: str = Field(pattern=r"^\d{5,25}$")
    name: str | None = Field(default=None, max_length=200)


class CampaignBody(BaseModel):
    template_id: str = Field(pattern=r"^\d{5,25}$")
    scheduled_at: datetime | None = None
    audience: Audience | None = None
    recipients: list[Recipient] = Field(min_length=1, max_length=mc.MAX_RECIPIENTS)


@router.post("/campaigns")
def create(body: CampaignBody, user: AuthUser = Depends(need(TAB))) -> Any:
    link = _link(user)
    now = datetime.now(TZ)
    when = body.scheduled_at or now
    if when.tzinfo is None:
        when = when.replace(tzinfo=TZ)
    if when < now - mc.SCHEDULE_MIN_AHEAD:
        raise HTTPException(status_code=400, detail="Gönderim saati geçmişte olamaz")
    try:
        with _http() as http:
            template = _template(http, user, link, body.template_id)
        with connect() as conn:
            cid = mc.create_campaign(
                conn, user_email=_me(user), link=link, template=template,
                recipients=[r.model_dump() for r in body.recipients], scheduled_at=when, audience=body.audience or "",
            )
    except mc.MailError as exc:
        raise _fail(exc) from exc
    return {"id": cid}


@router.post("/campaigns/{campaign_id}/push")
def push(campaign_id: int, user: AuthUser = Depends(need(TAB))) -> Any:
    try:
        with _http() as http:
            return mc.push(http, campaign_id, _me(user), datetime.now(TZ))
    except mc.MailError as exc:
        raise _fail(exc) from exc


class TestBody(BaseModel):
    template_id: str = Field(pattern=r"^\d{5,25}$")
    contact_id: str = Field(pattern=r"^\d{5,25}$")


@router.post("/test")
def test(body: TestBody, user: AuthUser = Depends(need(TAB))) -> Any:
    link = _link(user)
    try:
        with _http() as http:
            template = _template(http, user, link, body.template_id)
            return mc.send_test(http, _me(user), template, body.contact_id)
    except mc.MailError as exc:
        raise _fail(exc) from exc


def _scope(user: AuthUser) -> str | None:
    return None if panel_perms.USERS in user_perms(user) else _me(user)


@router.get("/campaigns")
def campaigns(user: AuthUser = Depends(need(TAB))) -> Any:
    with connect() as conn:
        return jsonable_encoder(mc.history(conn, _scope(user)))


@router.get("/campaigns/{campaign_id}")
def campaign_detail(campaign_id: int, user: AuthUser = Depends(need(TAB))) -> Any:
    try:
        with connect() as conn:
            return jsonable_encoder(mc.recipients(conn, campaign_id, _scope(user)))
    except mc.MailError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# --- yaşam döngüsü adımları -------------------------------------------------------------------


class StepBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    anchor: Literal["baslangic", "bitis"]
    days: int = Field(ge=0, le=ml.MAX_DAYS)
    audience: Literal["hepsi", "yeni", "yenileyen"] = "hepsi"
    owner_name: str | None = Field(default=None, max_length=120)
    template_id: str = Field(pattern=r"^\d{5,25}$")
    active: bool = True


@router.get("/lifecycle")
def lifecycle(user: AuthUser = Depends(need(TAB))) -> Any:
    """Adımlar, sonuç sayıları ve önümüzdeki 14 günde düşecek müşteriler."""
    today = datetime.now(TZ).date()
    with connect() as conn:
        rows = ml.steps(conn, _scope(user))
        stats = ml.step_stats(conn, [r["id"] for r in rows])
    coming = ml.upcoming(rows, ml.load_periods(today), today) if rows else {}
    out = []
    for r in rows:
        out.append({**r, "zaman": ml.describe(r), "sonuc": stats.get(r["id"]) or {"teslim": 0, "atlandi": 0, "hata": 0, "son": None},
                    "yaklasan": coming.get(r["id"], [])[:50], "yaklasan_sayi": len(coming.get(r["id"], []))})
    return jsonable_encoder({"adimlar": out, "gun": ml.GRACE_DAYS})


def _step_data(http: httpx.Client, user: AuthUser, link: dict[str, Any], body: StepBody) -> dict[str, Any]:
    template = _template(http, user, link, body.template_id)
    return {**body.model_dump(), "template_name": template.get("name"), "subject": template.get("subject")}


@router.post("/lifecycle")
def create_step(body: StepBody, user: AuthUser = Depends(need(TAB))) -> Any:
    link = _link(user)
    try:
        with _http() as http:
            data = _step_data(http, user, link, body)
        with connect() as conn:
            return {"id": ml.save_step(conn, _me(user), data)}
    except mc.MailError as exc:
        raise _fail(exc) from exc


@router.put("/lifecycle/{step_id}")
def update_step(step_id: int, body: StepBody, user: AuthUser = Depends(need(TAB))) -> Any:
    link = _link(user)
    try:
        with _http() as http:
            data = _step_data(http, user, link, body)
        with connect() as conn:
            return {"id": ml.save_step(conn, _me(user), data, step_id, scope=_scope(user))}
    except mc.MailError as exc:
        raise _fail(exc) from exc


class ActiveBody(BaseModel):
    active: bool


@router.post("/lifecycle/{step_id}/active")
def step_active(step_id: int, body: ActiveBody, user: AuthUser = Depends(need(TAB))) -> Any:
    try:
        with connect() as conn:
            ml.set_active(conn, step_id, body.active, _scope(user))
    except mc.MailError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


@router.delete("/lifecycle/{step_id}")
def remove_step(step_id: int, user: AuthUser = Depends(need(TAB))) -> Any:
    with connect() as conn:
        ml.delete_step(conn, step_id, _scope(user))
    return {"ok": True}


@router.get("/lifecycle/{step_id}/sends")
def step_sends(step_id: int, user: AuthUser = Depends(need(TAB))) -> Any:
    with connect() as conn:
        return jsonable_encoder(ml.sends(conn, step_id, _scope(user)))
