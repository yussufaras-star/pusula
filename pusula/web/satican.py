"""SatıCan API'si (/api/satican/*): satış sekmesi "satis/satican"."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from pusula import satican, satican_arama, satican_ekip, satican_ses
from pusula.panel_auth import AuthUser
from pusula.panel_data import connect
from pusula.panel_perms import SATICAN, SATICAN_CALLS, SATICAN_TALK
from pusula.web.auth import need

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/satican", dependencies=[Depends(need(SATICAN))])
log = logging.getLogger(__name__)


class KnowledgeBody(BaseModel):
    section: str
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=2, max_length=20000)
    source: str | None = Field(default=None, max_length=500)
    status: str = "taslak"


class ApproveBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class RoundBody(BaseModel):
    n: int = Field(default=10, ge=2, le=30)


class StageBody(BaseModel):
    done: bool


class TeamCallBody(BaseModel):
    eposta: str = Field(min_length=3, max_length=200)
    neden: str = Field(default="", max_length=200)
    tur: str = Field(default="satis", max_length=20)


class TeamPhoneBody(BaseModel):
    eposta: str = Field(min_length=3, max_length=200)
    telefon: str = Field(default="", max_length=30)


class FilterCallBody(BaseModel):
    durum: str = Field(default="", max_length=100)
    etiket: str = Field(default="", max_length=100)
    neden: str = Field(default="", max_length=200)


class RateBody(BaseModel):
    rating: int = Field(ge=1, le=5)
    guess: str


@router.get("")
def overview() -> Any:
    knowledge = satican.load_knowledge()
    sessions = satican.load_sessions()
    return jsonable_encoder({
        "sections": satican.SECTIONS,
        "personas": satican.PERSONAS,
        "knowledge": knowledge,
        "sessions": sessions,
        "report": satican.report(sessions, knowledge),
        "live": satican.live_stats(),
        "roadmap": satican.load_roadmap(),
    })


@router.post("/roadmap/{key}")
def stage(key: str, body: StageBody, user: AuthUser = Depends(need(SATICAN))) -> Any:
    try:
        satican.set_stage(key, body.done, user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return satican.load_roadmap()


@router.get("/brain")
def brain() -> Any:
    return {"text": satican.brain_text(satican.load_knowledge(), satican.live_stats())}


@router.post("/knowledge")
def create(body: KnowledgeBody, user: AuthUser = Depends(need(SATICAN))) -> Any:
    try:
        return {"id": satican.add_knowledge(**body.model_dump(), created_by=user.email)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _sync_agent() -> None:
    # Beyin değişince ses ajanı da güncellenir; hata panel işlemini bozmaz, her sabahki eşitleme yakalar.
    try:
        satican_ses.sync_agent()
    except Exception:  # noqa: BLE001
        log.exception("SatıCan ses ajanı eşitlenemedi")


@router.get("/agent/token")
def agent_token(yon: str = satican_ses.DEFAULT_DIRECTION) -> Any:
    try:
        first = satican_ses.opening(yon)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        return {"token": satican_ses.conversation_token(), "acilis": first}
    except LookupError as exc:
        raise HTTPException(status_code=503, detail="Sesli deneme için ELEVENLABS_API_KEY Vercel'e eklenmeli") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"ElevenLabs: {exc}") from exc


@router.get("/agent/calls")
def agent_calls() -> Any:
    try:
        # Metin panelde gösterilmez (puanlama oturumda okur); liste hafif kalır.
        calls = [{k: v for k, v in c.items() if k != "metin"} for c in satican_ses.recent_calls()]
        return {"calls": calls, "iyi": satican_ses.LATENCY_GOOD, "orta": satican_ses.LATENCY_OK}
    except LookupError as exc:
        raise HTTPException(status_code=503, detail="ELEVENLABS_API_KEY Vercel'e eklenmeli") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"ElevenLabs: {exc}") from exc


# SatıCan'la Görüş sekmesi: yalnız görüşme ve liste; beyin, antrenman ve karne uçlarına erişmez.
talk_router = APIRouter(prefix="/api/satican-gorus", dependencies=[Depends(need(SATICAN_TALK))])
talk_router.add_api_route("/token", agent_token, methods=["GET"])
talk_router.add_api_route("/calls", agent_calls, methods=["GET"])


@router.post("/agent/sync")
def agent_sync() -> Any:
    try:
        return satican_ses.sync_agent()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"ElevenLabs: {exc}") from exc


@router.patch("/knowledge/{item_id}")
def update(item_id: int, body: KnowledgeBody, tasks: BackgroundTasks) -> Any:
    try:
        satican.update_knowledge(item_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Bilgi bulunamadı") from exc
    tasks.add_task(_sync_agent)
    return {"ok": True}


@router.post("/knowledge/approve")
def approve(body: ApproveBody, tasks: BackgroundTasks) -> Any:
    tasks.add_task(_sync_agent)
    return {"approved": satican.approve(body.ids)}


@router.delete("/knowledge/{item_id}")
def remove(item_id: int, tasks: BackgroundTasks) -> Any:
    try:
        satican.remove_knowledge(item_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Bilgi bulunamadı") from exc
    tasks.add_task(_sync_agent)
    return {"ok": True}


@router.get("/blind")
def blind() -> Any:
    rows = satican.load_blind()
    # Puanlanmamış kesitin kimin olduğu gösterilmez (kör).
    items = [{k: v for k, v in r.items() if r["rating"] is not None or k not in ("kind", "ref_id")} for r in rows]
    return jsonable_encoder({"items": items, "summary": satican.blind_summary(rows)})


@router.post("/blind/round")
def blind_round(body: RoundBody) -> Any:
    try:
        return satican.new_round(body.n)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/blind/{item_id}")
def blind_rate(item_id: int, body: RateBody, user: AuthUser = Depends(need(SATICAN))) -> Any:
    try:
        return {"kind": satican.rate(item_id, body.rating, body.guess, user.email)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Kesit bulunamadı ya da zaten puanlandı") from exc


@router.get("/sessions/{session_id}")
def session(session_id: int) -> Any:
    row = satican.load_session(session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Görüşme bulunamadı")
    return jsonable_encoder(row)


# SatıCan · Aramalar (operasyon): Gelişim'den ayrı sayfa ve yetki.
calls_router = APIRouter(prefix="/api/satican-arama", dependencies=[Depends(need(SATICAN_CALLS))])


@calls_router.get("")
def call_queue() -> Any:
    """SatıCan'ın giden arama listesi: hat açık mı, durum sayıları, son kayıtlar."""
    return jsonable_encoder(satican_arama.load_queue())


@calls_router.get("/secenekler")
def call_options() -> Any:
    """Toplu arama filtresi: Lead Status'lar (aday sayısıyla) ve Zoho etiketleri."""
    with connect() as conn:
        statuses = satican_arama.lead_statuses(conn)
    return {"durumlar": statuses, "etiketler": satican_arama.lead_tags()}


@calls_router.post("/filtre")
def call_filter(body: FilterCallBody, user: AuthUser = Depends(need(SATICAN_CALLS))) -> Any:
    """Lead Status ve/veya etiketle toplu arama: adaylar listeye girer, hat açıksa hemen planlanır."""
    try:
        result = satican_arama.add_filter(body.durum.strip() or None, body.etiket.strip() or None, body.neden.strip(), user.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**result, "gonderim": satican_arama.dispatch()}


@calls_router.get("/ekip")
def team_list() -> Any:
    """Ekip denemesi: Zoho People'daki ekip, aranabilir numara ve son deneme araması."""
    try:
        satican_ekip.reconcile()
    except httpx.HTTPError:
        logger.warning("SatıCan deneme kaydı eşleşmedi", exc_info=True)
    return jsonable_encoder({"ekip": satican_ekip.load_team()})


@calls_router.post("/ekip/ara")
def team_call(body: TeamCallBody) -> Any:
    """Ekip üyesini SatıCan'a hemen aratır; görüşme bulut rutininde puanlanır."""
    try:
        return satican_ekip.call(body.eposta.strip().lower(), body.neden, tur=body.tur)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@calls_router.post("/ekip/numara")
def team_phone(body: TeamPhoneBody) -> Any:
    try:
        return {"telefon": satican_ekip.set_phone(body.eposta.strip().lower(), body.telefon)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _audio_response(conversation_id: str, request: Request) -> Response:
    """Görüşmenin ses kaydı. Vercel yanıtı ~4,5 MB ile sınırlı: tarayıcının istediği aralık parça parça verilir."""
    try:
        audio = satican_ses.call_audio(conversation_id)
        start, end = satican_ses.byte_range(request.headers.get("range"), len(audio))
    except ValueError as exc:
        raise HTTPException(status_code=416 if "aralık" in str(exc) else 400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Bu görüşmenin kaydı yok") from exc
    except (RuntimeError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=502, detail=f"ElevenLabs: {exc}") from exc
    whole = start == 0 and end == len(audio) - 1
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"}
    if not whole:
        headers["Content-Range"] = f"bytes {start}-{end}/{len(audio)}"
    return Response(audio[start:end + 1], status_code=200 if whole else 206, media_type="audio/mpeg", headers=headers)


@calls_router.get("/kayit/{conversation_id}")
def call_recording(conversation_id: str, request: Request) -> Response:
    return _audio_response(conversation_id, request)


@calls_router.post("/kayit/{conversation_id}/paylas")
def call_recording_share(conversation_id: str) -> Any:
    """Girişsiz dinleme bağlantısı; 7 gün geçerli, yalnız bu görüşme."""
    from pusula.config import panel_url
    from pusula.web.auth import _session_secret

    if not satican_ses._CONV_ID.match(conversation_id):
        raise HTTPException(status_code=400, detail="Geçersiz görüşme")
    expires = int(time.time()) + satican_ses.SHARE_DAYS * 86400
    sig = satican_ses.share_sig(conversation_id, expires, _session_secret())
    return {"url": f"{panel_url()}/api/kayit/{conversation_id}?e={expires}&s={sig}", "gun": satican_ses.SHARE_DAYS}


# Paylaşılan kayıt: girişsiz, imzalı ve süreli bağlantı (yalnız ses).
share_router = APIRouter(prefix="/api/kayit")


@share_router.get("/{conversation_id}")
def shared_recording(conversation_id: str, request: Request, e: int = 0, s: str = "") -> Response:
    from pusula.web.auth import _session_secret

    if not satican_ses.share_ok(conversation_id, e, s, _session_secret(), time.time()):
        raise HTTPException(status_code=403, detail="Bağlantının süresi dolmuş ya da geçersiz")
    return _audio_response(conversation_id, request)


@calls_router.post("/iptal")
def call_cancel() -> Any:
    """Henüz gönderilmemiş (bekleyen) aramaları iptal eder."""
    return {"iptal": satican_arama.cancel_pending()}
