"""Görüşme analizi asistanı: API anahtarı olmadan analiz.

Analizi Claude yapar — Claude Code oturumunda ya da günde iki kez çalışan bulut rutininde
(.claude/skills/gorusme-analizi). Yazıya dökülmüş görüşmeler buradan alınır, analizler buraya
yazılır. Yeni görüşmenin analizi temsilciye Cliq'ten hemen gider (yönetici, 14 Aralık 2026:
anlık analiz); tur sonunda yöneticiye dikkat isteyen görüşmelerin özeti gider.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime, timedelta
from typing import Any

from pusula import conversations as cv
from pusula.config import get_org_id, panel_url
from pusula.metrics import TZ
from pusula.panel_data import connect

logger = logging.getLogger(__name__)

MODEL = "claude-opus-5-5 (Claude Code oturumu)"
# Bundan eski görüşmenin analizi temsilciye gönderilmez (birikmiş eski kayıtlar). Cumartesi
# öğleden sonrası pazartesi 09:00 turunda işlenir.
FRESH = timedelta(hours=60)
# CRM notu (B39) görüşmeden sonra yazılır; notlar en son toplandığından bu kadar önce
# bitmeyen görüşme notu toplanınca (sonraki turda) analiz edilir.
NOTE_GRACE = timedelta(minutes=45)
# Yönetici özetinde dikkat: ortalama SONAR puanı bunun altında ya da risk işaretli.
LOW_SCORE = 2.0
SUMMARY_LIMIT = 10
PANEL_PATH = "/#/gorusmeler"


def instructions() -> dict[str, Any]:
    return {"system": cv.ANALYSIS_SYSTEM, "system_elde": cv.ANALYSIS_SYSTEM_ELDE, "schema": cv.ANALYSIS_SCHEMA}


def notes_through(conn: Any) -> datetime | None:
    """CRM notlarının en son toplandığı an (topla adımı biten son çalışmanın başlangıcı)."""
    row = conn.execute(
        """
        SELECT max(started_at) FROM conv_runs
        WHERE org_id = %s AND finished_at IS NOT NULL AND report ? 'topla'
        """,
        (get_org_id(),),
    ).fetchone()
    return row[0] if row else None


def _pending_rows(conn: Any, limit: int | None) -> list[dict[str, Any]]:
    """Analiz bekleyenler. Sıra: talep, haftalık akış, tutarlılık havuzu; her birinde en eski önce."""
    through = notes_through(conn)
    cur = conn.execute(
        f"""
        SELECT c.*, r.full_name AS rep_name, coalesce(e.body, c.meta->>'description') AS event_body
        FROM conv_items c
        LEFT JOIN reps r ON r.org_id = c.org_id AND r.rep_id = c.rep_id
        LEFT JOIN events e ON e.id = c.event_id
        WHERE c.org_id = %s AND c.status = 'yazildi'
          AND (%s::timestamptz IS NULL
               OR c.occurred_at + make_interval(secs => coalesce(c.duration_sec, 0)) <= %s::timestamptz)
        ORDER BY (c.meta ? 'talep') DESC, NOT {cv.weekly_only()}, c.occurred_at
        {"LIMIT %s" if limit else ""}
        """,
        (get_org_id(), through, through - NOTE_GRACE if through else None, *([limit] if limit else [])),
    )
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def pending(limit: int | None = None) -> list[dict[str, Any]]:
    """[{id, system: 'system' | 'system_elde', prompt}] — her kayıt kendi ekibinin talimatıyla."""
    with connect() as conn:
        return [
            {
                "id": i["id"],
                "system": "system_elde" if cv.analysis_team(conn, i) == cv.ELDE else "system",
                "prompt": cv._prompt(i, cv.call_notes(conn, i)),
            }
            for i in _pending_rows(conn, limit)
        ]


# --- denetim ---------------------------------------------------------------------------


def schema_errors(value: Any, schema: dict[str, Any] | None = None, path: str = "") -> list[str]:
    """Şemanın kullandığı alt küme için hafif denetim (type, required, enum, items, properties)."""
    schema = cv.ANALYSIS_SCHEMA if schema is None else schema
    out: list[str] = []
    kind = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
    if kind and not isinstance(value, types[kind]) or (kind in ("integer", "number") and isinstance(value, bool)):
        return [f"{path or '/'}: {kind} bekleniyor"]
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{path}: {value!r} izinli değil ({', '.join(map(str, schema['enum']))})")
    if kind == "object":
        for key in schema.get("required", []):
            if key not in value:
                out.append(f"{path}/{key}: eksik")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                out.extend(schema_errors(value[key], sub, f"{path}/{key}"))
    if kind == "array" and "items" in schema:
        for i, v in enumerate(value):
            out.extend(schema_errors(v, schema["items"], f"{path}[{i}]"))
    return out


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


def quote_errors(analysis: Any, prompt: str) -> list[str]:
    """Alıntılar transkriptten birebir olmalı. 'temsilci → müşteri' ve '...' ile bölünen
    parçaların her biri transkriptte geçmeli (noktalama ve büyük/küçük harf yok sayılır)."""
    transcript = _plain(prompt.split("<transkript>", 1)[-1])
    out: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, sub in value.items():
                if key == "alinti" and isinstance(sub, str) and sub.strip():
                    parts = [_plain(p) for p in re.split(r"→|\.\.\.|…", sub)]
                    if any(p and p not in transcript for p in parts):
                        out.append(f"{path}/alinti: transkriptte yok: {sub[:60]!r}")
                else:
                    walk(sub, f"{path}/{key}")
        elif isinstance(value, list):
            for i, sub in enumerate(value):
                walk(sub, f"{path}[{i}]")

    walk(analysis, "")
    return out


# --- kaydet ve bildir ------------------------------------------------------------------


def _item(conn: Any, item_id: int) -> dict[str, Any] | None:
    cur = conn.execute(
        """
        SELECT c.*, r.full_name AS rep_name, r.email AS rep_email FROM conv_items c
        LEFT JOIN reps r ON r.org_id = c.org_id AND r.rep_id = c.rep_id
        WHERE c.org_id = %s AND c.id = %s
        """,
        (get_org_id(), item_id),
    )
    row = cur.fetchone()
    return dict(zip([c.name for c in cur.description], row)) if row else None


def save(results: dict[str, Any], model: str = MODEL, *, notify: bool = True) -> dict[str, Any]:
    """{id: analiz} kaydeder. Yalnız hâlâ 'yazildi' olan kayıtlar yazılır (tekrar güvenli).
    Şemaya uymayan analiz yazılmaz, hatası döner. notify: yeni görüşme temsilciye gider."""
    report: dict[str, Any] = {"yazildi": [], "atlandi": [], "hatali": {}, "gonderildi": []}
    with connect() as conn:
        for key, analysis in results.items():
            item_id = int(key)
            problems = schema_errors(analysis)
            if problems:
                report["hatali"][str(item_id)] = problems[:10]
                continue
            row = conn.execute(
                "SELECT status FROM conv_items WHERE org_id = %s AND id = %s", (get_org_id(), item_id)
            ).fetchone()
            if not row or row[0] != "yazildi":
                report["atlandi"].append(item_id)
                continue
            cv._save_analysis(conn, item_id, analysis, {"model": model}, None)
            report["yazildi"].append(item_id)
            if notify:
                try:
                    if notify_rep(conn, item_id):
                        report["gonderildi"].append(item_id)
                except Exception:  # noqa: BLE001 — bildirim yüzünden kayıt düşmesin
                    logger.exception("görüşme analizi temsilciye gönderilemedi (#%s)", item_id)
    return report


def score(analysis: dict[str, Any]) -> float | None:
    """Görüşmenin ortalama SONAR puanı (puanlanan davranışlar)."""
    values = [r["puan"] for r in analysis.get("sonar") or [] if (r.get("puan") or 0) > 0]
    return round(sum(values) / len(values), 1) if values else None


def _num(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def rep_text(item: dict[str, Any], base: str) -> str:
    a = item.get("analysis") or {}
    when = item["occurred_at"].astimezone(TZ)
    minutes = round((item.get("duration_sec") or 0) / 60)
    kind = "toplantın" if item.get("kind") == "meeting" else "görüşmen"
    lines = [f"🎧 {item.get('customer') or 'Müşteri'} ile {when:%H:%M} {kind} ({minutes} dk) analiz edildi"]
    value = score(a)
    if value is not None:
        lines.append(f"SONAR puanı {_num(value)} / 5 (hedef 4)")
    if a.get("ozet"):
        lines.append(str(a["ozet"]))
    for row in (a.get("guclu") or [])[:1]:
        lines.append(f"✅ {row.get('madde')}")
    for row in (a.get("gelisim") or [])[:2]:
        lines.append(f"🔧 {row.get('madde')}")
    step = a.get("sonraki_adim") or {}
    if step.get("var") and step.get("aciklama"):
        lines.append(f"👉 Sonraki adım: {step['aciklama']}")
    elif not step.get("var"):
        lines.append("👉 Görüşme net bir sonraki adımla bitmedi.")
    lines.append(f"[Ayrıntı panelde]({base}{PANEL_PATH})")
    return "\n".join(lines)


def notify_rep(conn: Any, item_id: int, now: datetime | None = None) -> bool:
    """Taze görüşmenin analizini temsilciye bir kez gönderir (meta.anlik)."""
    from pusula.block_share import apply_shadow, post_cliq

    now = now or datetime.now(TZ)
    item = _item(conn, item_id)
    if (
        not item or not item.get("rep_email") or (item.get("meta") or {}).get("anlik")
        or not (item.get("analysis") or {}).get("analiz_edilebilir")
        or item["occurred_at"] < now - FRESH
    ):
        return False
    body, shadow, is_shadow = apply_shadow(rep_text(item, panel_url()), item["rep_email"])
    post_cliq(body, shadow if is_shadow else item["rep_email"])
    conn.execute(
        "UPDATE conv_items SET meta = coalesce(meta, '{}'::jsonb) || jsonb_build_object('anlik', %s::text) WHERE id = %s",
        (now.isoformat(), item_id),
    )
    conn.commit()
    return True


# --- tur sonu ---------------------------------------------------------------------------


def summary_text(items: list[dict[str, Any]], base: str, sent: int) -> str | None:
    """Yöneticiye tur özeti: temsilci ortalamaları ve dikkat isteyen görüşmeler."""
    rows = [i for i in items if (i.get("analysis") or {}).get("analiz_edilebilir")]
    if not rows:
        return None
    by_rep: dict[str, list[float]] = {}
    flagged: list[tuple[float, str]] = []
    for i in rows:
        a = i["analysis"]
        value = score(a)
        name = i.get("rep_name") or "Temsilci yok"
        if value is not None:
            by_rep.setdefault(name, []).append(value)
        risks = a.get("riskler") or []
        if (value is not None and value < LOW_SCORE) or risks:
            why = f"risk: {risks[0].get('aciklama')}" if risks else (a.get("ozet") or "")
            flagged.append((
                value if value is not None else 0.0,
                f"• {name} · {i.get('customer') or 'müşteri'} · {i['occurred_at'].astimezone(TZ):%d.%m %H:%M}"
                f" · {_num(value) if value is not None else '—'} — {why[:160]}",
            ))
    lines = [f"🎧 Görüşme analizi turu: {len(rows)} görüşme analiz edildi, {sent} analiz temsilciye gönderildi."]
    lines.append("Ortalama: " + " · ".join(
        f"{name} {_num(sum(v) / len(v))} ({len(v)})" for name, v in sorted(by_rep.items())
    ))
    if flagged:
        lines.append(f"Dikkat (puan {_num(LOW_SCORE)} altı ya da risk):")
        lines += [text for _, text in sorted(flagged)[:SUMMARY_LIMIT]]
        if len(flagged) > SUMMARY_LIMIT:
            lines.append(f"… ve {len(flagged) - SUMMARY_LIMIT} görüşme daha")
    lines.append(f"[Görüşme Analizleri]({base}{PANEL_PATH})")
    return "\n".join(lines)


def recipients() -> str:
    from pusula.panel_auth import ADMIN_EMAIL

    return os.environ.get("PUSULA_CONV_CLIQ_USERS", "").strip() or ADMIN_EMAIL


def finish(ids: list[int], *, send: bool = True) -> dict[str, Any]:
    """Tur sonu: analiz edilen kayıtların haftalık sayılarını yeniler (anlatı yazılmaz) ve
    yöneticiye özet gönderir. Yalnız koçluk haftaları yenilenir (eski havuz haftaları değil)."""
    from pusula.block_share import apply_shadow, post_cliq

    with connect() as conn:
        items = [i for i in (_item(conn, int(x)) for x in ids) if i and i["status"] == "analiz_edildi"]
        floor = cv.week_start_of(cv.COACHING_START)
        weeks: set[date] = {
            w for i in items if (w := cv.week_start_of(i["occurred_at"].astimezone(TZ).date())) >= floor
        }
        for week in sorted(weeks):
            cv.build_weekly(conn, week, narrate=False)
    sent = sum(1 for i in items if (i.get("meta") or {}).get("anlik"))
    text = summary_text(items, panel_url(), sent)
    delivered = False
    if send and text:
        to = recipients()
        body, shadow, is_shadow = apply_shadow(text, to)
        post_cliq(body, shadow if is_shadow else to)
        delivered = True
    return {"analiz": len(items), "hafta": [w.isoformat() for w in sorted(weeks)], "ozet": delivered}
