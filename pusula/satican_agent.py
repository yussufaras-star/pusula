"""SatıCan sesli görüşmelerini puanlayan bulut rutininin işleri (/api/satican-ajani).

Bulut rutini veritabanına ve ElevenLabs'a bağlanamaz; puanlanmamış sesli görüşmeleri
buradan alır, SONAR-41 analizini buraya yazar. Transkript ve yön sunucuda ElevenLabs'tan
yeniden okunur: rutin yalnız analiz gönderir. Tur sonunda yöneticiye Cliq'ten özet gider.
"""

from __future__ import annotations

from typing import Any

from pusula import conversations, satican, satican_ses
from pusula.config import panel_url

# Bir turda en fazla bu kadar görüşme (ElevenLabs'tan tek tek okunur; Vercel 60 sn).
PENDING_LIMIT = 40
PANEL_PATH = "/#/satis/satican"
CREATED_BY = "claude-rutin"


def instructions() -> dict[str, Any]:
    return {"system": conversations.ANALYSIS_SYSTEM, "schema": conversations.ANALYSIS_SCHEMA}


def _pending() -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in satican_ses.pending_calls(PENDING_LIMIT)}


def pending() -> list[dict[str, Any]]:
    """Puanlanacak görüşmeler: hakem girdisi (prompt) ile; en eskisi önce."""
    out = []
    for c in reversed(list(_pending().values())):
        persona = f"{satican.VOICE_PERSONA}{c['id']}"
        info = {**satican.persona_info(persona), "yon": c["yon"]}
        out.append({"id": c["id"], "yon": c["yon"], "sure_sn": c["sure_sn"],
                    "prompt": satican.grading_prompt(persona, c["metin"], info)})
    return out


def save(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Analizleri kaydeder; hatalılar ve artık bekleyen listesinde olmayanlar ayrı döner."""
    calls = _pending()
    report: dict[str, Any] = {"yazildi": {}, "atlandi": [], "hatali": {}}
    for conv_id, analysis in results.items():
        call = calls.get(conv_id)
        if call is None:
            report["atlandi"].append(conv_id)
            continue
        try:
            saved = satican.save_session(f"{satican.VOICE_PERSONA}{conv_id}", call["metin"], analysis,
                                         created_by=CREATED_BY, direction=call["yon"])
        except ValueError as exc:
            report["hatali"][conv_id] = str(exc)
            continue
        report["yazildi"][conv_id] = saved
    return report


def summary_text(rows: list[dict[str, Any]], drafts: int, base: str) -> str:
    """Saf: tur özeti. rows: {kim, yon, score, gelisim}; puansız (ses denemesi) satırlar sayılmaz."""
    scored = [r for r in rows if r.get("score") is not None]
    if not scored:
        return ""
    avg = sum(float(r["score"]) for r in scored) / len(scored)
    lines = [f"SatıCan sesli görüşme puanlaması: {len(scored)} görüşme · ortalama {avg:.1f}".replace(".", ",")]
    for r in sorted(scored, key=lambda r: float(r["score"])):
        who = (r.get("kim") or "panel").split("@")[0].replace(".", " ").title()
        line = f"- {who} · {'Inbound' if r.get('yon') == 'gelen' else 'Outbound'} · {float(r['score']):.1f}".replace(".", ",")
        if r.get("gelisim"):
            line += f" · {r['gelisim']}"
        lines.append(line)
    lines.append(f"Onay bekleyen taslak ders: {drafts}")
    lines.append(f"[SatıCan · Gelişim]({base}{PANEL_PATH})")
    return "\n".join(lines)


def finish(ids: list[str], *, send: bool = True) -> dict[str, Any]:
    """Tur sonu: kaydedilen görüşmelerin özeti yöneticiye Cliq'ten."""
    from pusula.block_share import apply_shadow, post_cliq
    from pusula.conv_agent import recipients

    wanted = set(ids)
    sessions = {s["persona"][len(satican.VOICE_PERSONA):]: s for s in satican.load_sessions(200)
                if s["persona"].startswith(satican.VOICE_PERSONA)}
    calls = {c["id"]: c for c in satican_ses.recent_calls(PENDING_LIMIT) if c["id"] in wanted}
    rows = []
    for conv_id in ids:
        s = sessions.get(conv_id)
        if not s:
            continue
        full = satican.load_session(s["id"]) or {}
        gelisim = ((full.get("analysis") or {}).get("gelisim") or [{}])[0].get("madde")
        call = calls.get(conv_id, {})
        rows.append({"kim": call.get("kim"), "yon": call.get("yon"), "score": s.get("score"), "gelisim": gelisim})
    drafts = sum(1 for k in satican.load_knowledge("ders") if k.get("status") == "taslak")
    text = summary_text(rows, drafts, panel_url())
    delivered = False
    if send and text:
        to = recipients()
        body, shadow, is_shadow = apply_shadow(text, to)
        post_cliq(body, shadow if is_shadow else to)
        delivered = True
    return {"puanlanan": len(rows), "ozet": delivered}
