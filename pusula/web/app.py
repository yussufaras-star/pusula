"""Pusula API. React arayüzü public/ altından statik servis edilir."""

from __future__ import annotations

import base64
import binascii
import logging
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from pusula.compare import (
    AVG,
    MAX_SPAN_DAYS,
    TEAM,
    Side,
    load_side,
    series_group,
    side_cut,
)
from pusula import llm
from pusula.commentary import commentary
from pusula import praise
from pusula.card_share import post_channel_image, validate_png
from pusula.commission import deals_sync_state, load_commission, load_rep_deals
from pusula import contest as contests
from pusula.contest import load_contest
from pusula.churn import load_churn
from pusula.config import get_org_id
from pusula.paket import load_paket
from pusula.kamp_premium import load_kamp_premium
from pusula.reco import SEGMENTS as RECO_SEGMENTS, get_pricing, load_reco, save_pricing, validate_pricing
from pusula.hourly_nudges import run_hourly_nudges
from pusula.lead_ciro import GRANS, load_lead_ciro
from pusula.lead_channels import DIMS as CHANNEL_DIMS, load_lead_channels
from pusula.lead_flow import WEEK_CHOICES, load_lead_flow
from pusula.leaves import add_excused, delete_excused, set_leave
from pusula.live import data_as_of, history_by_rep_hour, load_live
from pusula.live_ingest import run_live_ingest
from pusula.metrics import TZ, Span
from pusula.pace_nudges import QueueError, decide, list_queue, run_pace_nudges
from pusula.panel_auth import (
    ADMIN_EMAIL,
    AuthUser,
    lookup_secret_password,
    normalize_login_email,
    password_matches,
    resolve_user,
)
from pusula import panel_passwords, panel_perms, panel_usage
from pusula.panel_data import DateWindow, load_rep_by_email, load_reps
from pusula.panel_profile import PROFILE_WARNING, performance_profiles
from pusula.web import cache
from pusula.web.auth import (
    forget_access,
    viewer_is_admin,
    COOKIE_NAME,
    SESSION_SECONDS,
    VIEW_SECONDS,
    admin_user,
    current_user,
    encode_session,
    finance_allowed,
    need,
    passwords,
    perms_for,
    require_cron,
    sales_user,
    user_perms,
    users_admin,
)
from pusula.marketing import load_marketing
from pusula.sales_bridge import aligned_ranges, build_bridge, clock_cuts, mix_rows, sonar_stats, won_by_package
from pusula.sales_overview import SPANS as OVERVIEW_SPANS, load_ciro_lead, load_sales_overview, load_year_over_year
from pusula.sales_report import REPORT_START, SOURCE_DIMS, build_sales_report, source_yield
from pusula.web.ceo import router as ceo_router
from pusula.web.conversations import router as conversations_router
from pusula.web.finance import cron_router as finance_cron_router
from pusula.web.finance import oauth_router as finance_oauth_router
from pusula.web.mail import oauth_router as mail_oauth_router
from pusula.web.mail import router as mail_router
from pusula.web.mentor_prim import router as mentor_prim_router
from pusula.web.finance import router as finance_router
from pusula.web.okr import router as okr_router
from pusula.web.reports import build_reports, selected_rep
from pusula.web.satican import router as satican_router
from pusula.web.satican import calls_router as satican_calls_router, share_router as satican_share_router
from pusula.web.satican import talk_router as satican_talk_router
from pusula.web.satican_arac import router as satican_arac_router
from pusula.web.seyir import router as seyir_router
from pusula.web.conv_agent import router as conv_agent_router
from pusula.web.satican_agent import router as satican_agent_router
from pusula.web.ticket_agent import router as ticket_agent_router
from pusula.web.tickets import router as tickets_router
from pusula.web.time_entries import router as time_entries_router

load_dotenv()

logger = logging.getLogger(__name__)
LIVE_TTL = 60
HISTORY_TTL = 6 * 60 * 60
REPORT_TTL = 5 * 60
MAX_LOOKBACK_DAYS = 400
MANUAL_INGEST_MIN_GAP = 60
PUBLIC_DIR = Path(__file__).resolve().parents[2] / "public"

app = FastAPI(title="Pusula", docs_url=None, redoc_url=None)
app.include_router(seyir_router)
app.include_router(finance_router)
app.include_router(finance_cron_router)
app.include_router(finance_oauth_router)
app.include_router(okr_router)
app.include_router(conversations_router)
app.include_router(ceo_router)
app.include_router(tickets_router)
app.include_router(ticket_agent_router)
app.include_router(satican_agent_router)
app.include_router(conv_agent_router)
app.include_router(time_entries_router)
app.include_router(mail_router)
app.include_router(mail_oauth_router)
app.include_router(satican_router)
app.include_router(satican_talk_router)
app.include_router(satican_calls_router)
app.include_router(satican_share_router)
app.include_router(satican_arac_router)
app.include_router(mentor_prim_router)


class LoginBody(BaseModel):
    email: str
    password: str


class PasswordBody(BaseModel):
    current: str
    new: str


class UserBody(BaseModel):
    email: str


class ActivityBody(BaseModel):
    page: str


class AddUserBody(BaseModel):
    email: str
    role: str
    # Yönetici için: ["*"] tam yetki ya da seçilen sekmeler; None eski kaydı aynen korur.
    perms: list[str] | None = None


class LeaveBody(BaseModel):
    rep_id: str
    day: str
    on: bool


class ShareCardBody(BaseModel):
    kart: str
    baslik: str
    png: str  # base64
    # Haftalık kartın dönemi (YYYY-AA-GG); verilirse gönderim kaydedilir, otomatik iş tekrar göndermez.
    donem: str | None = None


class ExcusedBody(BaseModel):
    rep_id: str
    day: str
    start: str  # SS:DD
    end: str
    reason: str | None = None


class DecisionBody(BaseModel):
    approve: bool
    text: str | None = None


def _now() -> datetime:
    return datetime.now(TZ)


def require_database() -> None:
    if not (os.environ.get("DATABASE_URL_POOLED") or os.environ.get("DATABASE_URL")):
        raise HTTPException(
            status_code=503,
            detail="DATABASE_URL_POOLED / DATABASE_URL yapılandırılmamış",
        )


def parse_day(raw: str | None, today: date) -> date:
    if not raw:
        return today
    try:
        chosen = date.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Tarih YYYY-AA-GG olmalı") from exc
    if chosen > today or chosen < today - timedelta(days=MAX_LOOKBACK_DAYS):
        raise HTTPException(status_code=400, detail="Tarih aralık dışında")
    return chosen


def scope_live(payload: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    """Temsilci yalnız kendi kartını, toplantılarını ve ekip toplamını görür."""
    if user.role == "admin":
        return payload
    own = [card for card in payload["reps"] if card["rep_id"] == user.rep_id]
    meetings = payload.get("meetings") or {"items": [], "by_rep": {}}
    own_meetings = {
        "items": [m for m in meetings["items"] if m["rep_id"] == user.rep_id],
        "by_rep": {k: v for k, v in meetings["by_rep"].items() if k == user.rep_id},
    }
    portfolio = payload.get("portfolio")
    own_portfolio = (
        {
            **portfolio,
            "by_status": [r for r in portfolio["by_status"] if r["rep_id"] == user.rep_id],
            "untouched": [r for r in portfolio["untouched"] if r["rep_id"] == user.rep_id],
        }
        if portfolio
        else None
    )
    return {**payload, "reps": own, "meetings": own_meetings, "portfolio": own_portfolio}


# --- oturum ---------------------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, Any]:
    required = (
        "DATABASE_URL_POOLED",
        "PUSULA_PASSWORDS_JSON",
        "PUSULA_SESSION_SECRET",
        "CRON_SECRET",
        "CLIQ_WEBHOOK_URL",
    )
    missing = [key for key in required if not os.environ.get(key)]
    return {"ok": not missing, "missing_configuration": missing, "ai": llm.enabled()}


@app.post("/api/login")
def login(body: LoginBody, response: Response, request: Request) -> dict[str, str]:
    email = normalize_login_email(body.email)
    # Panelde kaydı olan kişi: kapatıldıysa giremez; şifresi varsa yalnız o geçer.
    stored = None
    if email != ADMIN_EMAIL and _db_configured():
        stored = panel_passwords.lookup(email)
    if stored is not None and not stored.active:
        raise HTTPException(status_code=401, detail="Kullanıcı adı veya şifre hatalı")
    if stored is not None and stored.password_hash:
        ok = panel_passwords.verify_password(body.password, stored.password_hash)
    else:
        expected = lookup_secret_password(passwords(), email)
        ok = expected is not None and password_matches(body.password, expected)
    if not ok:
        raise HTTPException(status_code=401, detail="Kullanıcı adı veya şifre hatalı")
    user = _login_user(email, stored)
    if user is None:
        raise HTTPException(status_code=401, detail="Kullanıcı adı veya şifre hatalı")
    if _db_configured():
        try:
            panel_usage.record_login(email, request.headers.get("user-agent"))
        except Exception:  # noqa: BLE001 — kayıt yüzünden giriş düşmesin
            logger.exception("giriş kaydı yazılamadı")
    response.set_cookie(
        COOKIE_NAME,
        encode_session(user),
        max_age=SESSION_SECONDS,
        httponly=True,
        secure=bool(os.environ.get("VERCEL")),
        samesite="strict",
        path="/",
    )
    return {"email": user.email, "role": user.role}


def _db_configured() -> bool:
    return bool(os.environ.get("DATABASE_URL_POOLED") or os.environ.get("DATABASE_URL"))


def _login_user(email: str, stored: panel_passwords.Stored | None) -> AuthUser | None:
    """Şifre doğrulandıktan sonra oturum kullanıcısı: ana yönetici, eklenen yönetici ya da temsilci."""
    if email == ADMIN_EMAIL:
        return AuthUser(email=email, role="admin", rep_id=None, full_name=None)
    require_database()
    if stored is not None and stored.role == "admin":
        who = panel_passwords.person(email)
        return AuthUser(email=email, role="admin", rep_id=None, full_name=(who or {}).get("full_name"))
    rep = load_rep_by_email(email)
    return AuthUser(email=email, role="rep", rep_id=rep.rep_id, full_name=rep.full_name) if rep else None


@app.post("/api/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="strict")
    return {"ok": "true"}


@app.get("/api/me")
def me(request: Request, user: AuthUser = Depends(current_user)) -> dict[str, Any]:
    # Panel açılışı: çerezle (şifresiz) açılan oturum da giriş sayılır.
    if not user.viewer and _db_configured():
        try:
            panel_usage.record_visit(user.email, request.headers.get("user-agent"))
        except Exception:  # noqa: BLE001 — kayıt yüzünden panel açılışı düşmesin
            logger.exception("açılış kaydı yazılamadı")
    return {
        "email": user.email,
        "role": user.role,
        "rep_id": user.rep_id,
        "full_name": user.full_name,
        "org_id": get_org_id(),
        "finance": finance_allowed(user),
        "perms": sorted(user_perms(user)),
        "must_change": False if user.viewer else _must_change(user),
        # Ana yöneticinin şifresi Vercel'de; diğer herkes panelden değiştirir.
        "own_password": user.email != ADMIN_EMAIL and not user.viewer,
        "viewer": user.viewer,
    }


def _must_change(user: AuthUser) -> bool:
    if user.email == ADMIN_EMAIL:
        return False
    try:
        stored = panel_passwords.lookup(user.email)
    except Exception:  # noqa: BLE001 — /api/me şifre tablosu yüzünden düşmesin
        logger.exception("şifre durumu okunamadı")
        return False
    return bool(stored and stored.must_change)


@app.post("/api/me/password")
def change_password(body: PasswordBody, user: AuthUser = Depends(current_user)) -> dict[str, str]:
    """Temsilci kendi şifresini değiştirir. Yönetici şifresi Vercel'de kalır."""
    if user.email == ADMIN_EMAIL:
        raise HTTPException(status_code=400, detail="Ana yönetici şifresi Vercel'deki PUSULA_PASSWORDS_JSON ayarından değişir")
    require_database()
    stored = panel_passwords.lookup(user.email)
    if stored is not None:
        ok = panel_passwords.verify_password(body.current, stored.password_hash)
    else:
        expected = lookup_secret_password(passwords(), user.email)
        ok = expected is not None and password_matches(body.current, expected)
    if not ok:
        raise HTTPException(status_code=400, detail="Mevcut şifre hatalı")
    problem = panel_passwords.validate_new(body.new)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if body.new == body.current:
        raise HTTPException(status_code=400, detail="Yeni şifre eskisiyle aynı olamaz")
    panel_passwords.set_password(user.email, body.new, must_change=False, by=user.email)
    return {"ok": "true"}


def _set_session(response: Response, user: AuthUser) -> None:
    response.set_cookie(
        COOKIE_NAME,
        encode_session(user),
        max_age=VIEW_SECONDS if user.viewer else SESSION_SECONDS,
        httponly=True,
        secure=bool(os.environ.get("VERCEL")),
        samesite="strict",
        path="/",
    )


@app.post("/api/view-as")
def view_as(body: UserBody, response: Response, user: AuthUser = Depends(users_admin)) -> dict[str, str]:
    """Yönetici temsilcinin panelini onun gördüğü gibi açar (salt görüntüleme, 2 saat)."""
    require_database()
    rep = load_rep_by_email(normalize_login_email(body.email))
    if rep is None:
        raise HTTPException(status_code=404, detail="Aktif satış temsilcisi bulunamadı")
    _set_session(response, AuthUser(normalize_login_email(body.email), "rep", rep.rep_id, rep.full_name, viewer=user.email))
    return {"ok": "true"}


@app.post("/api/view-as/stop")
def view_as_stop(response: Response, user: AuthUser = Depends(current_user)) -> dict[str, str]:
    """Yönetici ekranına döner."""
    if not user.viewer or not viewer_is_admin(user.viewer):
        raise HTTPException(status_code=400, detail="Temsilci gibi görüntüleme açık değil")
    name = None if user.viewer == ADMIN_EMAIL else (panel_passwords.person(user.viewer) or {}).get("full_name")
    _set_session(response, AuthUser(user.viewer, "admin", None, name))
    return {"ok": "true"}


@app.post("/api/activity")
def activity(body: ActivityBody, user: AuthUser = Depends(current_user)) -> dict[str, str]:
    """Açık ve kullanılan sekmeden dakikada bir sinyal: panelde geçen aktif süre."""
    if user.viewer or not _db_configured():
        return {"ok": "skip"}
    try:
        panel_usage.heartbeat(user.email, body.page)
    except Exception:  # noqa: BLE001 — sinyal yazılamazsa panel etkilenmesin
        logger.exception("kullanım sinyali yazılamadı")
    return {"ok": "true"}


@app.get("/api/usage")
def usage(days: int = 7, user: AuthUser = Depends(users_admin)) -> Any:
    """Kim ne zaman girdi, panelde ne kadar aktif zaman geçirdi."""
    require_database()
    if days not in (1, 7, 30, 90):
        raise HTTPException(status_code=400, detail="days 1, 7, 30 ya da 90 olmalı")
    return jsonable_encoder(panel_usage.summary(days, datetime.now(TZ)))


@app.get("/api/users")
def users(user: AuthUser = Depends(users_admin)) -> Any:
    """Kullanıcılar ve eklenebilecek Zoho kullanıcıları. kaynak: panel | vercel | None."""
    require_database()
    try:
        env = passwords()
    except HTTPException:
        env = {}
    data = panel_passwords.list_users(ADMIN_EMAIL)
    for row in data["users"]:
        if row["ana"]:
            row["kaynak"] = "vercel"
        elif not row["active"]:
            row["kaynak"] = None
        else:
            row["kaynak"] = "panel" if row["panel"] else "vercel" if lookup_secret_password(env, row["email"]) else None
        # Açık hali: eski yönetici kaydında finans PUSULA_FINANCE_EMAILS'a göre.
        row["effective"] = sorted(perms_for(row["email"], row["role"], row["perms"])) if row["active"] else []
    return jsonable_encoder(data)


def _target(email: str, user: AuthUser) -> dict[str, Any]:
    """Değiştirilecek kişi. Kimse kendinden geniş yetkili birine dokunamaz."""
    email = normalize_login_email(email)
    if email in (ADMIN_EMAIL, user.email):
        raise HTTPException(status_code=400, detail="Ana yöneticiyi ve kendinizi buradan değiştiremezsiniz")
    who = panel_passwords.person(email)
    if who is None:
        raise HTTPException(status_code=404, detail="Zoho'da aktif kullanıcı bulunamadı")
    stored = panel_passwords.lookup(email)
    if stored is not None and stored.active and not perms_for(email, stored.role, stored.perms) <= user_perms(user):
        raise HTTPException(status_code=403, detail="Bu kişinin sizde olmayan yetkileri var; ana yönetici değiştirebilir")
    return {**who, "email": email}


def _access(body: AddUserBody, who: dict[str, Any], user: AuthUser) -> list[str] | None:
    """Kaydedilecek yetki. Temsilci yalnız satış ekibinden; kimse sahip olmadığı sekmeyi veremez."""
    if body.role not in panel_passwords.ROLES:
        raise HTTPException(status_code=400, detail="Rol temsilci ya da yönetici olmalı")
    if body.role == "rep":
        if who["category"] != "sales":
            raise HTTPException(status_code=400, detail="Temsilci rolü yalnız Zoho'da satış ekibindeki kişiye verilir")
        try:
            extras = panel_perms.clean_rep(body.perms)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if extras and not panel_perms.can_grant(user_perms(user), frozenset(extras)):
            raise HTTPException(status_code=403, detail="Sizde olmayan bir yetkiyi veremezsiniz")
        return extras
    try:
        perms = None if body.perms is None else panel_perms.clean(body.perms)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not panel_perms.can_grant(user_perms(user), perms_for(who["email"], "admin", perms)):
        raise HTTPException(status_code=403, detail="Sizde olmayan bir yetkiyi veremezsiniz")
    return perms


@app.post("/api/users")
def add_user(body: AddUserBody, user: AuthUser = Depends(users_admin)) -> dict[str, str]:
    """Kullanıcı ekler (ya da geri açar) ve ilk şifreyi üretir; düz şifre yalnız bu yanıtta."""
    require_database()
    who = _target(body.email, user)
    perms = _access(body, who, user)
    password = panel_passwords.generate_password()
    panel_passwords.grant(who["email"], body.role, password, perms=perms, by=user.email)
    forget_access(who["email"])
    return {"email": who["email"], "full_name": who["full_name"], "password": password}


@app.post("/api/users/access")
def change_access(body: AddUserBody, user: AuthUser = Depends(users_admin)) -> dict[str, str]:
    """Rolü ve sekme yetkisini değiştirir; şifre aynı kalır. Rol değişirse açık oturum kapanır."""
    require_database()
    who = _target(body.email, user)
    stored = panel_passwords.lookup(who["email"])
    if stored is not None and not stored.active:
        raise HTTPException(status_code=400, detail="Erişimi kapalı; önce yeniden ekleyin")
    if stored is None and who["category"] != "sales":
        raise HTTPException(status_code=400, detail="Bu kişi kullanıcı değil; önce ekleyin")
    perms = _access(body, who, user)
    panel_passwords.set_access(who["email"], body.role, perms, by=user.email)
    forget_access(who["email"])
    return {"ok": "true"}


@app.post("/api/users/remove")
def remove_user(body: UserBody, user: AuthUser = Depends(users_admin)) -> dict[str, str]:
    """Erişimi kapatır: giriş ve açık oturum biter (en geç 1 dk)."""
    require_database()
    who = _target(body.email, user)
    panel_passwords.revoke(who["email"], by=user.email)
    forget_access(who["email"])
    return {"ok": "true"}


@app.post("/api/users/password")
def reset_password(body: UserBody, user: AuthUser = Depends(users_admin)) -> dict[str, str]:
    """Yeni ilk şifre üretir; rol değişmez. Düz şifre yalnız bu yanıtta döner."""
    require_database()
    who = _target(body.email, user)
    stored = panel_passwords.lookup(who["email"])
    if stored is not None and not stored.active:
        raise HTTPException(status_code=400, detail="Erişimi kapalı; önce yeniden ekleyin")
    if stored is None and who["category"] != "sales":
        raise HTTPException(status_code=400, detail="Bu kişi kullanıcı değil; önce ekleyin")
    password = panel_passwords.generate_password()
    panel_passwords.set_password(who["email"], password, must_change=True, by=user.email)
    forget_access(who["email"])
    return {"email": who["email"], "full_name": who["full_name"], "password": password}


@app.get("/api/reps")
def representatives(user: AuthUser = Depends(admin_user)) -> Any:
    require_database()
    return jsonable_encoder(load_reps())


# --- canlı kokpit -----------------------------------------------------------


def live_payload(chosen: date, now: datetime) -> dict[str, Any]:
    history = cache.cached(
        ("history", chosen.isoformat()),
        HISTORY_TTL,
        lambda: history_by_rep_hour(chosen, now),
    )
    is_today = chosen == now.date()
    # Bugün için anahtar veri damgasını içerir: başka örnekte yapılan
    # güncelleme de önbelleği anında geçersiz kılar.
    as_of = data_as_of() if is_today else None
    return cache.cached(
        ("live", chosen.isoformat(), as_of.isoformat() if as_of else None),
        LIVE_TTL if is_today else HISTORY_TTL,
        lambda: jsonable_encoder(load_live(chosen, now, history=history)),
    )


@app.get("/api/live")
def live(day: str | None = None, user: AuthUser = Depends(sales_user)) -> Any:
    require_database()
    now = _now()
    return scope_live(live_payload(parse_day(day, now.date()), now), user)


@app.post("/api/commentary")
def live_commentary(day: str | None = None, user: AuthUser = Depends(admin_user)) -> Any:
    """Yöneticiye kısa AI yorumu. Aynı veri damgası için bir kez üretilir."""
    require_database()
    if not llm.enabled():
        raise HTTPException(status_code=503, detail="Yapay zekâ anahtarı (ANTHROPIC_API_KEY) tanımlı değil")
    now = _now()
    chosen = parse_day(day, now.date())
    payload = live_payload(chosen, now)
    key = ("commentary", chosen.isoformat(), payload.get("data_as_of"))
    text = cache.cached(key, HISTORY_TTL, lambda: commentary(payload))
    if text is None:  # None önbelleğe isabet sayılmaz; sonraki tık yeniden dener
        raise HTTPException(status_code=502, detail="Yorum üretilemedi, biraz sonra tekrar deneyin")
    return {"text": text, "data_as_of": payload.get("data_as_of"), "at": now}


# --- karşılaştırma ----------------------------------------------------------

SUBJECT_LABELS = {TEAM: "Ekip toplamı", AVG: "Temsilci ortalaması"}


def compare_subject(raw: str, user: AuthUser, names: dict[str, str]) -> str:
    """Temsilci yalnız kendisini, ekip toplamını ve ortalamayı seçebilir."""
    if raw in SUBJECT_LABELS:
        return raw
    if user.role == "rep" and raw != user.rep_id:
        raise HTTPException(status_code=403, detail="Yalnız kendi verinizi kıyaslayabilirsiniz")
    if raw not in names:
        raise HTTPException(status_code=404, detail="Temsilci bulunamadı")
    return raw


def compare_side(first: str, last: str, subject: str, today: date) -> Side:
    start = parse_day(first, today)
    end = parse_day(last, today)
    if end < start:
        raise HTTPException(status_code=400, detail="Bitiş başlangıçtan önce olamaz")
    if (end - start).days >= MAX_SPAN_DAYS:
        raise HTTPException(status_code=400, detail="Dönem en fazla bir yıl olabilir")
    return Side(start, end, subject)


@app.get("/api/compare")
def compare(
    a_from: str,
    a_to: str,
    b_from: str,
    b_to: str,
    a_subject: str = TEAM,
    b_subject: str = TEAM,
    align: bool = True,
    user: AuthUser = Depends(sales_user),
) -> Any:
    require_database()
    now = _now()
    today = now.date()
    reps = load_reps()
    names = {rep.rep_id: rep.full_name for rep in reps}
    sides = (
        compare_side(a_from, a_to, compare_subject(a_subject, user, names), today),
        compare_side(b_from, b_to, compare_subject(b_subject, user, names), today),
    )
    touches_today = any(side.last >= today for side in sides)
    # Bugün ölçümü veri tazeliğinde biter; çekilmemiş dakikalar kayıp sayılmaz.
    as_of = data_as_of() if touches_today else None
    edge = min(now, as_of) if as_of else now
    own_cuts = [side_cut(side, edge) for side in sides]
    cuts = (
        [side_cut(sides[0], edge, other=sides[1]), side_cut(sides[1], edge, other=sides[0])]
        if align
        else own_cuts
    )
    group = series_group(*sides)

    def build() -> Any:
        payload = [
            load_side(
                side,
                cut,
                rep_ids=list(names),
                label=SUBJECT_LABELS.get(side.subject) or names[side.subject],
                group=group,
                aligned=cut < own,
            )
            for side, cut, own in zip(sides, cuts, own_cuts)
        ]
        return jsonable_encoder({"now": now, "a": payload[0], "b": payload[1]})

    key = ("compare", *sides, align, today.isoformat())
    return cache.cached(key, LIVE_TTL if touches_today else HISTORY_TTL, build)


# --- izin -----------------------------------------------------------------------


@app.post("/api/leaves")
def mark_leave(body: LeaveBody, user: AuthUser = Depends(admin_user)) -> dict[str, Any]:
    """Temsilci-gününü izinli işaretler / geri alır. İleri tarih de olabilir."""
    require_database()
    try:
        day = date.fromisoformat(body.day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Tarih YYYY-AA-GG olmalı") from exc
    if body.rep_id not in {rep.rep_id for rep in load_reps()}:
        raise HTTPException(status_code=404, detail="Temsilci bulunamadı")
    set_leave(body.rep_id, day, body.on, by=user.email)
    cache.clear()
    return {"rep_id": body.rep_id, "day": day, "on": body.on}


@app.post("/api/share-card")
def share_card(body: ShareCardBody, user: AuthUser = Depends(admin_user)) -> dict[str, Any]:
    """Kartın görselini ekip Cliq kanalına gönderir. Buton = onay."""
    try:
        data = base64.b64decode(body.png.split(",", 1)[-1], validate=True)
        validate_png(data)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Görsel geçersiz: {exc}") from exc
    stamp = _now().strftime("%d.%m %H:%M")
    slug = "".join(c for c in body.kart.lower() if c.isalnum() or c == "-")[:40] or "kart"
    try:
        ids = post_channel_image(data, f"pusula-{slug}.png", f"{body.baslik} · {stamp}")
    except Exception as exc:  # noqa: BLE001 — Cliq hatası kullanıcıya dönsün
        logger.exception("Kart paylaşımı başarısız")
        raise HTTPException(status_code=502, detail=f"Cliq'e gönderilemedi: {exc}") from exc
    if body.kart == praise.KART and body.donem:
        try:
            praise.mark_shared(date.fromisoformat(body.donem), user.email)
        except Exception:  # noqa: BLE001 — görsel gitti; kayıt hatası kullanıcıya dönmesin
            logger.exception("tebrik gönderimi kaydedilemedi")
    return {"ok": True, "message_ids": ids}


@app.post("/api/excused")
def add_excused_time(body: ExcusedBody, user: AuthUser = Depends(admin_user)) -> dict[str, Any]:
    """Muaf süre ekler (eğitim vb.): aralığın tamamı muaf, içindeki faaliyet onu bölmez."""
    require_database()
    try:
        day = date.fromisoformat(body.day)
        start = time.fromisoformat(body.start)
        end = time.fromisoformat(body.end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Tarih YYYY-AA-GG, saat SS:DD olmalı") from exc
    if end <= start:
        raise HTTPException(status_code=400, detail="Bitiş başlangıçtan sonra olmalı")
    if body.rep_id not in {rep.rep_id for rep in load_reps()}:
        raise HTTPException(status_code=404, detail="Temsilci bulunamadı")
    reason = (body.reason or "").strip()[:80] or None
    row_id = add_excused(body.rep_id, day, start, end, reason, by=user.email)
    cache.clear()
    return {"id": row_id}


@app.delete("/api/excused/{row_id}")
def remove_excused_time(row_id: int, user: AuthUser = Depends(admin_user)) -> dict[str, Any]:
    require_database()
    if not delete_excused(row_id):
        raise HTTPException(status_code=404, detail="Kayıt bulunamadı")
    cache.clear()
    return {"id": row_id}


# --- dürtmeler ------------------------------------------------------------------


@app.get("/api/nudges")
def nudges(day: str | None = None, user: AuthUser = Depends(admin_user)) -> Any:
    require_database()
    now = _now()
    return jsonable_encoder(list_queue(parse_day(day, now.date()), now))


@app.post("/api/nudges/{row_id}")
def nudge_decision(row_id: int, body: DecisionBody, user: AuthUser = Depends(admin_user)) -> Any:
    require_database()
    try:
        status = decide(row_id, approve=body.approve, text=body.text, by=user.email, now=_now())
    except QueueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"id": row_id, "status": status}


# --- raporlar (eski panel analizleri) ----------------------------------------


@app.get("/api/reports")
def reports(
    days: int = 90,
    rep_id: str | None = None,
    user: AuthUser = Depends(sales_user),
) -> Any:
    if days not in (30, 90, 365):
        raise HTTPException(status_code=400, detail="days 30, 90 veya 365 olmalı")
    require_database()
    chosen_rep = selected_rep(user, rep_id)
    today = _now().date()
    return cache.cached(
        ("reports", user.role, user.email, chosen_rep, days, today.isoformat()),
        REPORT_TTL,
        lambda: jsonable_encoder(build_reports(user, chosen_rep, days, today)),
    )


def scope_report(payload: dict[str, Any], user: AuthUser) -> dict[str, Any]:
    """Temsilci yalnız kendi satırını, ekip toplamını ve ortalamayı görür."""
    if user.role == "admin":
        return payload
    out = {**payload, "reps": [r for r in payload["reps"] if r["rep_id"] == user.rep_id]}
    trend = payload.get("ciro_trend")
    if trend:
        mine = {k: v for k, v in trend["temsilci"].items() if k == user.rep_id}
        out["ciro_trend"] = {**trend, "temsilci": mine}
    return out


@app.get("/api/sales-report")
def sales_report(
    start: str, end: str, user: AuthUser = Depends(sales_user)
) -> Any:
    require_database()
    now = _now()
    today = now.date()
    first = max(parse_day(start, today), REPORT_START)
    last = parse_day(end, today)
    if last < first:
        raise HTTPException(status_code=400, detail="Bitiş başlangıçtan önce olamaz")
    # Anahtar son senkrona bağlı: "Verileri güncelle" ya da saatlik çekimden sonra
    # her Vercel örneğinde rapor yeniden kurulur (cache.clear yalnız kendi örneğini siler).
    as_of = data_as_of()
    payload = sales_payload(first, last, now, as_of)
    return {**scope_report(payload, user), "data_as_of": as_of}


def sales_payload(
    first: date, last: date, now: datetime, as_of: Any, cut: datetime | None = None
) -> Any:
    """Raporlar yükü; Raporlar ve ciro köprüsü aynı önbelleği paylaşır. cut: gün içi kesim."""
    today = now.date()
    return cache.cached(
        ("sales-report", first.isoformat(), last.isoformat(), today.isoformat(), as_of, cut),
        REPORT_TTL if last >= today or cut is not None else HISTORY_TTL,
        lambda: jsonable_encoder(build_sales_report(first, last, now, cut)),
    )


@app.get("/api/sales-bridge")
def sales_bridge(
    a_from: str,
    a_to: str,
    b_from: str,
    b_to: str,
    subject: str = TEAM,
    align: bool = True,
    user: AuthUser = Depends(sales_user),
) -> Any:
    """Ciro farkının kaynağı: iki dönem huni çarpanlarına ayrıştırılır."""
    require_database()
    now = _now()
    today = now.date()
    names = {rep.rep_id: rep.full_name for rep in load_reps()}
    subject = compare_subject(subject, user, names)
    sides = [compare_side(f, t, subject, today) for f, t in ((a_from, a_to), (b_from, b_to))]
    a, b = aligned_ranges(
        (max(sides[0].first, REPORT_START), sides[0].last),
        (max(sides[1].first, REPORT_START), sides[1].last),
        today,
        align=align,
    )
    if a[1] < a[0] or b[1] < b[0]:
        raise HTTPException(status_code=400, detail="Dönemde tamamlanmış gün yok")
    as_of = data_as_of()
    # Bugün süren gün veri tazeliğinde biter; geçen haftanın aynı günü de aynı saatte kesilir.
    cuts = clock_cuts(a, b, today, min(now, as_of) if as_of else now, align=align)
    pa, pb = (sales_payload(*r, now, as_of, cut) for r, cut in zip((a, b), cuts))
    if subject in (TEAM, AVG):
        rows = (pa["team"], pb["team"])
    else:
        rows = tuple(
            next((r for r in p["reps"] if r["rep_id"] == subject), {"work_days": p["work_days"]})
            for p in (pa, pb)
        )
    show_reps = user.role == "admin" and subject in (TEAM, AVG)
    owners = list(names) if subject in (TEAM, AVG) else [subject]

    def build() -> Any:
        mix = mix_rows(won_by_package(*a, owners, cuts[0]), won_by_package(*b, owners, cuts[1]))
        bridge = build_bridge(
            a,
            b,
            *rows,
            a_reps=pa["reps"] if show_reps else (),
            b_reps=pb["reps"] if show_reps else (),
            mix=mix,
            sonar_a=sonar_stats(*a, owners, cuts[0]),
            sonar_b=sonar_stats(*b, owners, cuts[1]),
        )
        # Lead kanalları ekip düzeyinde; tek temsilcide pazarlama kartı yok.
        bridge["pazarlama"] = load_marketing(a, b, today, cuts) if subject in (TEAM, AVG) else None
        bridge["kesim"] = cuts[0] or cuts[1]
        return jsonable_encoder(bridge)

    key = ("sales-bridge", a, b, subject, show_reps, today.isoformat(), as_of, cuts)
    payload = cache.cached(key, REPORT_TTL if a[1] >= today or b[1] >= today else HISTORY_TTL, build)
    return {**payload, "data_as_of": as_of}


@app.get("/api/source-yield")
def source_yield_api(
    start: str,
    end: str,
    dim: str = "lead_source",
    rep_id: str | None = None,
    user: AuthUser = Depends(sales_user),
) -> Any:
    """Kaynak verimi: dönemde atanan lead'ler kaynak bazında işlenme, ulaşma, satış, lead başı ciro."""
    if dim not in SOURCE_DIMS:
        raise HTTPException(status_code=400, detail="Bilinmeyen kaynak alanı")
    require_database()
    chosen = selected_rep(user, rep_id)
    today = _now().date()
    span = Span.days(parse_day(start, today), parse_day(end, today))
    key = ("source-yield", dim, chosen, start, end, today.isoformat(), data_as_of())
    return cache.cached(
        key, REPORT_TTL, lambda: jsonable_encoder(source_yield(dim, rep_id=chosen, span=span))
    )


@app.get("/api/sales-overview")
def sales_overview(span: str = "6", user: AuthUser = Depends(need(panel_perms.SALES_OVERVIEW))) -> Any:
    """Satış genel bakışı: edinme + elde tutma cirosu, gelen lead, churn ve uyarılar tek panoda."""
    if span not in OVERVIEW_SPANS:
        raise HTTPException(status_code=400, detail="span 3, 6, 12 veya yil olmalı")
    require_database()
    today = _now().date()
    return cache.cached(
        ("sales-overview", span, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_sales_overview(span, today)),
    )


@app.get("/api/sales-yoy")
def sales_yoy(user: AuthUser = Depends(need(panel_perms.SALES_OVERVIEW))) -> Any:
    """Satış genel bakışı · geçen yılla: aylık edinme (Premium/Plus/Premium-Kamp) ve Re-Co."""
    require_database()
    today = _now().date()
    return cache.cached(
        ("sales-yoy", today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_year_over_year(today)),
    )


@app.get("/api/ciro-lead")
def ciro_lead(span: str = "6", user: AuthUser = Depends(sales_user)) -> Any:
    """Raporlar'daki birleşik kart: haftalık edinme cirosu (Re-Co hariç) ve gelen lead, ekip."""
    if span not in OVERVIEW_SPANS:
        raise HTTPException(status_code=400, detail="span 3, 6, 12 veya yil olmalı")
    require_database()
    today = _now().date()
    return cache.cached(
        ("ciro-lead", span, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_ciro_lead(span, today)),
    )


@app.get("/api/lead-ciro")
def lead_ciro(gran: str = "hafta", user: AuthUser = Depends(sales_user)) -> Any:
    """Yeni lead adedi ↔ yeni satış cirosu (Re-Co hariç), dönem bazında korelasyon."""
    if gran not in GRANS:
        raise HTTPException(status_code=400, detail="gran gun, hafta, ay veya yil olmalı")
    require_database()
    today = _now().date()
    return cache.cached(
        ("lead-ciro", gran, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_lead_ciro(gran, today)),
    )


@app.get("/api/lead-flow")
def lead_flow(weeks: int = 12, user: AuthUser = Depends(sales_user)) -> Any:
    """Haftalık gelen lead ve temsilci başı atanan lead, önceki haftaya göre % değişim."""
    if weeks not in WEEK_CHOICES:
        raise HTTPException(status_code=400, detail="weeks 8, 12 veya 26 olmalı")
    require_database()
    today = _now().date()
    payload = cache.cached(
        ("lead-flow", weeks, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_lead_flow(weeks, today)),
    )
    if user.role == "admin" or not payload.get("available"):
        return payload
    # Temsilci ekip serisini ve yalnız kendi satırını görür.
    return {**payload, "temsilciler": [r for r in payload["temsilciler"] if r["rep_id"] == user.rep_id]}


@app.get("/api/lead-channels")
def lead_channels(dim: str = "kanal", weeks: int = 12, user: AuthUser = Depends(sales_user)) -> Any:
    """Gelen lead'in kanal / kampanya / form kırılımı: haftalık adet, % değişim, kalite (pazarlama)."""
    if dim not in CHANNEL_DIMS or weeks not in WEEK_CHOICES:
        raise HTTPException(status_code=400, detail="dim kanal, kampanya veya form; weeks 8, 12 veya 26 olmalı")
    require_database()
    today = _now().date()
    return cache.cached(
        ("lead-channels", dim, weeks, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_lead_channels(dim, weeks, today)),
    )


def commission_asof(day: str | None, today: date) -> date | None:
    """Paneldeki geçmiş gün: kart ay başından o güne kadar. Bugün/gelecek: None."""
    if not day:
        return None
    chosen = parse_day(day, today)
    return chosen if chosen < today else None


@app.get("/api/commission")
def commission(
    month: str | None = None, day: str | None = None, user: AuthUser = Depends(sales_user)
) -> Any:
    """Aylık prim hedefi (Premium/Plus adedi, kademe, prim, ay sonu tahmini).
    day: paneldeki geçmiş gün; ay o günün ayı, satışlar o güne kadar."""
    require_database()
    now = _now()
    asof = commission_asof(day, now.date())
    if asof:
        month = asof.strftime("%Y-%m")
    if month:
        try:
            chosen = date.fromisoformat(f"{month}-01")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Ay YYYY-AA olmalı") from exc
    else:
        chosen = now.date().replace(day=1)
    # Anahtar son değişen deal'e bağlı: yeni satış gelince her Vercel örneğinde
    # önbellek kendiliğinden geçersiz olur (cache.clear yalnız kendi örneğini siler).
    changed, checked = deals_sync_state()
    payload = cache.cached(
        ("commission", chosen.isoformat(), asof, now.strftime("%Y-%m-%d %H"), changed),
        REPORT_TTL,
        lambda: jsonable_encoder(load_commission(chosen, now, asof)),
    )
    payload = {**payload, "satis_kontrol": checked}
    if user.role == "admin":
        return payload
    return {**payload, "reps": [r for r in payload["reps"] if r["rep_id"] == user.rep_id]}


@app.get("/api/commission/deals")
def commission_deals(
    month: str | None = None,
    rep_id: str | None = None,
    day: str | None = None,
    user: AuthUser = Depends(sales_user),
) -> Any:
    """Prim kartı teşhisi: temsilcinin bu ayki deal'leri ve neden sayılıp sayılmadığı.
    rep_id boş (yönetici): bu ay kazanılan ama sahibi satış ekibinde olmayan deal'ler."""
    require_database()
    try:
        chosen = date.fromisoformat(f"{month}-01") if month else _now().date().replace(day=1)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ay YYYY-AA olmalı") from exc
    if user.role != "admin":
        rep_id = user.rep_id
    asof = commission_asof(day, _now().date())
    if asof:
        chosen = asof.replace(day=1)
    return jsonable_encoder(load_rep_deals(chosen, rep_id or None, asof))


@app.get("/api/contest")
def contest(day: str | None = None, user: AuthUser = Depends(sales_user)) -> Any:
    """Aylık satış yarışması: takım skorları, fark, yarış eğrisi. Herkes tüm takımları görür.
    day: paneldeki geçmiş gün; skor o güne kadar."""
    require_database()
    now = _now()
    asof = commission_asof(day, now.date())
    chosen = (asof or now.date()).replace(day=1)
    deals_changed, contests_changed = contests.cache_state()
    return cache.cached(
        ("contest", chosen.isoformat(), asof, now.strftime("%Y-%m-%d %H"), deals_changed, contests_changed),
        REPORT_TTL,
        lambda: jsonable_encoder(load_contest(chosen, now, asof)),
    )


class ContestBody(BaseModel):
    ad: str
    odul: str
    takimlar: list[dict[str, Any]]


@app.get("/api/contests")
def contest_list(user: AuthUser = Depends(admin_user)) -> Any:
    """Yarışma yönetimi: tanımlı aylar, renkler, seçilebilir satış ekibi."""
    require_database()
    return jsonable_encoder(
        {
            "yarismalar": contests.list_contests(),
            "renkler": contests.RENKLER,
            "en_az": contests.MIN_TEAMS,
            "en_fazla": contests.MAX_TEAMS,
            "temsilciler": contests.contest_reps(),
        }
    )


@app.put("/api/contests/{month}")
def contest_save(month: str, body: ContestBody, user: AuthUser = Depends(admin_user)) -> Any:
    """Ayın yarışmasını kurar ya da değiştirir. Kayıt anında Canlı panelde görünür."""
    require_database()
    try:
        chosen = contests.parse_month(month)
        reps = {r.rep_id: r.full_name for r in contests.contest_reps()}
        game = contests.validate(body.model_dump(), reps)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    contests.save_contest(chosen, game, user.email)
    cache.clear()
    return {"ok": True, "month": month}


@app.delete("/api/contests/{month}")
def contest_delete(month: str, user: AuthUser = Depends(admin_user)) -> Any:
    require_database()
    try:
        chosen = contests.parse_month(month)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not contests.delete_contest(chosen, user.email):
        raise HTTPException(status_code=404, detail="Bu ay için yarışma yok")
    cache.clear()
    return {"ok": True}


@app.get("/api/reco")
def reco(
    owner: str | None = None,
    segment: str = "satiyor_yenilememis",
    bit_from: date | None = None,
    bit_to: date | None = None,
    mentor: str | None = None,
    user: AuthUser = Depends(admin_user),
) -> Any:
    """Re-Co yenileme analizi (yönetici): satıyor/yeniledi grupları ve seçilen grubun listesi.
    bit_from / bit_to: abonelik bitiş tarihi aralığı (abonelik süresi takibi)."""
    require_database()
    if segment not in RECO_SEGMENTS:
        raise HTTPException(status_code=400, detail="Bilinmeyen grup")
    if bit_from and bit_to and bit_from > bit_to:
        raise HTTPException(status_code=400, detail="Başlangıç tarihi bitişten sonra olamaz")
    today = _now().date()
    return cache.cached(
        ("reco", owner, segment, bit_from, bit_to, mentor, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_reco(today, owner or None, segment, bit_from, bit_to, mentor or None)),
    )


@app.get("/api/reco/fiyat")
def reco_pricing(user: AuthUser = Depends(admin_user)) -> Any:
    """Yenileme teklif kademeleri ve paket payları (yönetici panelden girer)."""
    require_database()
    return jsonable_encoder({"fiyat": get_pricing()})


@app.put("/api/reco/fiyat")
def reco_pricing_save(body: dict[str, Any], user: AuthUser = Depends(admin_user)) -> Any:
    require_database()
    try:
        pricing = validate_pricing(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    save_pricing(pricing, user.email)
    cache.clear()
    return {"ok": True}


@app.get("/api/churn")
def churn(owner: str | None = None, user: AuthUser = Depends(admin_user)) -> Any:
    """Aylık / yıllık churn (vadesi dolup yenilemeyen), geri kazanılan, iade oranı."""
    require_database()
    today = _now().date()
    return cache.cached(
        ("churn", owner, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_churn(today, owner or None)),
    )


@app.get("/api/paket")
def paket(owner: str | None = None, user: AuthUser = Depends(admin_user)) -> Any:
    """Paket bazlı müşteri dağılımı: aktif / pasif (churn) / girilmemiş, aylık çıkışlar."""
    require_database()
    today = _now().date()
    return cache.cached(
        ("paket", owner, today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_paket(today, owner or None)),
    )


@app.get("/api/kamp-premium")
def kamp_premium(user: AuthUser = Depends(admin_user)) -> Any:
    """Kamp ile kişiye dönüp sonra Premium alanlar: temsilci ve kişi bazında, almama nedeni."""
    require_database()
    today = _now().date()
    names = {rep.rep_id: rep.full_name for rep in load_reps()}
    return cache.cached(
        ("kamp-premium", today.isoformat(), data_as_of()),
        REPORT_TTL,
        lambda: jsonable_encoder(load_kamp_premium(today, names)),
    )


@app.get("/api/profiles")
def profiles(days: int = 90, user: AuthUser = Depends(admin_user)) -> Any:
    if days not in (30, 90, 365):
        raise HTTPException(status_code=400, detail="days 30, 90 veya 365 olmalı")
    require_database()
    today = _now().date()
    window = DateWindow(start=today - timedelta(days=days), end=today)
    return cache.cached(
        ("profiles", days, today.isoformat()),
        15 * 60,
        lambda: jsonable_encoder(
            {"warning": PROFILE_WARNING, "profiles": performance_profiles(window)}
        ),
    )


# --- zamanlanmış işler -------------------------------------------------------


@app.get("/api/cron/hourly-nudges", dependencies=[Depends(require_cron)])
def hourly_nudges() -> Any:
    require_database()
    return jsonable_encoder(run_hourly_nudges(_now()))


@app.get("/api/cron/pace-nudges", dependencies=[Depends(require_cron)])
def pace_nudges() -> Any:
    """Tempo dürtmesi. Saatlik ingest sonrası GitHub Actions'tan da çalışır."""
    require_database()
    return jsonable_encoder(run_pace_nudges(_now()))


@app.get("/api/cron/meeting-nudges", dependencies=[Depends(require_cron)])
def meeting_nudges() -> Any:
    """Randevu dürtmeleri (5 dk). GitHub Actions'tan da çalışır."""
    require_database()
    from pusula.meeting_nudges import run_meeting_nudges

    return jsonable_encoder(run_meeting_nudges(_now()))


@app.post("/api/ingest")
def ingest_now(user: AuthUser = Depends(admin_user)) -> Any:
    """Paneldeki 'Verileri güncelle' butonu. Dakikada en fazla bir kez."""
    require_database()
    now = _now()
    last = data_as_of()
    if last is not None and (now - last).total_seconds() < MANUAL_INGEST_MIN_GAP:
        return {"skipped": "yeni_guncellendi", "data_as_of": last}
    # Mesai dışında da çalışır; pencereli kaynaklar çeyrek saat kuralına uyar
    # ki istek Vercel'in 60 sn sınırına sığsın.
    report = run_live_ingest(now, force=True)
    cache.clear()
    return jsonable_encoder(report)


@app.get("/api/cron/live-ingest", dependencies=[Depends(require_cron)])
def live_ingest() -> Any:
    """Harici tetikleyici (ör. cron-job.org, 5 dk). Vercel 60 sn sınırında kalır."""
    require_database()
    report = run_live_ingest(_now())
    cache.clear()
    return jsonable_encoder(report)


# --- arayüz ------------------------------------------------------------------

_FALLBACK_HTML = """<!doctype html><meta charset="utf-8"><title>Pusula</title>
<p style="font-family:system-ui;padding:2rem">Arayüz derlenmemiş:
<code>npm --prefix web run build</code></p>"""


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index() -> Any:
    page = PUBLIC_DIR / "index.html"
    if page.is_file():
        return FileResponse(page, headers={"Cache-Control": "no-cache"})
    return HTMLResponse(_FALLBACK_HTML)


if (PUBLIC_DIR / "assets").is_dir() and not os.environ.get("VERCEL"):
    # Vercel public/ klasörünü CDN'den verir; yerelde FastAPI verir.
    app.mount("/assets", StaticFiles(directory=PUBLIC_DIR / "assets"), name="assets")
