"""SatıCan: Rexven'in yapay zekâ satışçısı. Beyin, antrenman ve karne.

Beyin (satican_knowledge) bölüm bölüm bilgidir: ürün, fiyat, itiraz cevabı, rakip,
Rexven'in güçlü ve zayıf yönleri, açılış, ders. SatıCan'ın talimatına yalnız onaylı
bilgi girer (brain_text); taslak bilgi Yusuf onaylayana kadar bekler.

Antrenman (satican_sessions) sanal müşteriyle (PERSONAS) yapılan deneme görüşmesidir.
Görüşme temsilcilerle aynı SONAR-41 talimatıyla puanlanır (conversations.ANALYSIS_SYSTEM);
alıntılar transkriptten birebir olmalı (conv_agent.quote_errors). Puanı 2 ve altı olan
her davranışın "doğrusu" taslak ders olur (draft_lessons); onaylanan ders beyne girer ve
sonraki görüşmede SatıCan'ın talimatındadır.

Canlı rakamlar (live_stats) talimata her seferinde Pusula'dan girer: aktif satıcı (son 12 ayda
mağazasında en az bir satış yapan; reco.py "Satıyor" ile aynı), satılan ürün adedi (Zoho
"Son 1 Yıllık Satış" / "Total Satış") ve son 30 günde Rexven'den sipariş gönderen üye.

Antrenmanı API anahtarı olmadan Claude Code oturumu yapar (scripts/satican_session.py,
.claude/skills/satican-antrenman).
"""

from __future__ import annotations

import json
from typing import Any

from psycopg.rows import dict_row

from pusula import conv_agent, sonar41
from pusula.config import get_org_id
from pusula.conversations import BUG_MAX, dim_scores, normalize_analysis
from pusula.panel_data import connect

SECTIONS: dict[str, str] = {
    "urun": "Ürünler ve paketler",
    "fiyat": "Fiyat ve ödeme",
    "itiraz": "İtiraz cevapları",
    "rakip": "Rakipler",
    "guclu_zayif": "Rexven'in güçlü ve zayıf yönleri",
    "acilis": "Açılış",
    "ders": "Dersler (antrenmandan)",
}
STATUSES = ("onayli", "taslak")

# Sanal müşteriler: satış kayıtlarındaki gerçek kayıp sebepleri ve SONAR itiraz türleri.
PERSONAS: dict[str, dict[str, str]] = {
    "fiyat_soku": {
        "ad": "Fiyat şoku",
        "itiraz": "fiyat",
        "durum": "Amazon'da satış yapmak istiyor ama fiyatı duyunca 'çok pahalı, bütçem yetmez' diyor. "
        "Gerçekten parası mı yok, değeri mi göremiyor; temsilci bunu ayırt etmeli.",
    },
    "dusunmek": {
        "ad": "Düşünmek istiyor",
        "itiraz": "zaman",
        "durum": "İlgili ama 'biraz düşüneyim, sonra dönerim' diyor. Asıl çekincesini söylemiyor.",
    },
    "rakip": {
        "ad": "Rakiple karşılaştırıyor",
        "itiraz": "rakip",
        "durum": "Başka bir eğitim firmasını da görüşmüş, 'onlar daha ucuz' diyor. Somut fark arıyor.",
    },
    "guven": {
        "ad": "Güvenmiyor",
        "itiraz": "guven",
        "durum": "Daha önce bir kursa para verip sonuç alamamış. 'Bunlar hep aynı, para tuzağı' diyor.",
    },
    "karar_verici": {
        "ad": "Eşine danışacak",
        "itiraz": "karar_verici",
        "durum": "Kendisi istekli ama 'eşime sormam lazım' diyor. Karar ortak.",
    },
    "odeme": {
        "ad": "Ödeme sorunu",
        "itiraz": "odeme",
        "durum": "Almak istiyor ama kart limiti yetmiyor, taksit ve ödeme yolu soruyor.",
    },
    "hazir_degil": {
        "ad": "Henüz hazır değil",
        "itiraz": "ihtiyac_yok",
        "durum": "Sadece araştırıyor, 'şirketim yok, sermayem yok, ileride bakarım' diyor.",
    },
    "sicak": {
        "ad": "Hazır alıcı",
        "itiraz": "diger",
        "durum": "Kararını büyük ölçüde vermiş, birkaç net soru soracak. Temsilci uzatmadan kapatmalı.",
    },
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS satican_knowledge (
    id              bigserial PRIMARY KEY,
    org_id          text NOT NULL DEFAULT 'rexven',
    section         text NOT NULL,
    title           text NOT NULL,
    body            text NOT NULL,
    source          text,
    status          text NOT NULL DEFAULT 'taslak',
    origin_session  bigint,
    active          boolean NOT NULL DEFAULT true,
    created_by      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS satican_sessions (
    id          bigserial PRIMARY KEY,
    org_id      text NOT NULL DEFAULT 'rexven',
    persona     text NOT NULL,
    transcript  text NOT NULL,
    analysis    jsonb NOT NULL,
    score       numeric,
    dims        jsonb NOT NULL DEFAULT '{}'::jsonb,
    lessons     int NOT NULL DEFAULT 0,
    note        text,
    created_by  text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS satican_knowledge_section ON satican_knowledge (org_id, section) WHERE active;
ALTER TABLE satican_knowledge ENABLE ROW LEVEL SECURITY;
ALTER TABLE satican_sessions ENABLE ROW LEVEL SECURITY;
"""

KNOWLEDGE_COLS = "id, section, title, body, source, status, origin_session, created_by, created_at, updated_at"

_ready = False


def _ensure(conn: Any) -> None:
    global _ready
    if not _ready:
        conn.execute(SCHEMA_SQL)
        conn.commit()
        _ready = True


def _check(section: str, status: str) -> None:
    if section not in SECTIONS:
        raise ValueError(f"Bilinmeyen bölüm: {section}")
    if status not in STATUSES:
        raise ValueError(f"Bilinmeyen durum: {status}")


# --- canlı rakamlar ------------------------------------------------------------------------

LIVE_SQL = {
    "profiles": """SELECT count(*) FILTER (WHERE son1_satis > 0), coalesce(sum(son1_satis), 0),
                          coalesce(sum(toplam_satis), 0), max(updated_at)
                   FROM contact_profiles WHERE org_id = %s""",
    "orders": """SELECT count(DISTINCT seller_id), count(DISTINCT order_id) FROM fin_platform_order_products
                 WHERE seller_id IS NOT NULL AND day >= current_date - 30""",
}


def live_stats() -> dict[str, Any]:
    """Pusula'daki güncel rakamlar; tablo yoksa o kısım boş kalır."""
    out: dict[str, Any] = {}
    with connect() as conn:
        try:
            active, units_12m, units_all, at = conn.execute(LIVE_SQL["profiles"], (get_org_id(),)).fetchone()
            out |= {"aktif_satici": active, "adet_12ay": int(units_12m), "adet_toplam": int(units_all), "tarih": at}
        except Exception:  # noqa: BLE001 — tablo yoksa talimat yine kurulur
            conn.rollback()
        try:
            sellers, orders = conn.execute(LIVE_SQL["orders"]).fetchone()
            out |= {"satici_30g": sellers, "siparis_30g": orders}
        except Exception:  # noqa: BLE001
            conn.rollback()
    return out


def spoken(n: int) -> str:
    """Konuşmada söylenecek yuvarlak alt sınır: 1.042 → '1.000', 717.654 → '710 bin', 1.082.443 → '1 milyon'."""
    if n >= 1_000_000:
        return f"{n // 1_000_000} milyon"
    if n >= 10_000:
        return f"{n // 10_000 * 10} bin"
    if n >= 1_000:
        return f"{n // 1_000 * 1_000:,}".replace(",", ".")
    return str(n)


def live_text(stats: dict[str, Any]) -> list[str]:
    if not stats:
        return []
    lines = ["## Pusula'dan canlı rakamlar (sitedeki rakamlardan önceliklidir)",
             "Müşteriye yuvarlak hali söyle (\"… üzerinde\"); bunlar Rexven'in geneli, kişiye kazanç garantisi değil."]
    if "aktif_satici" in stats:
        lines.append(f"- Aktif satıcı: {spoken(stats['aktif_satici'])} üzerinde (tam {stats['aktif_satici']}; son 12 ayda "
                     "mağazasında en az bir satış yapan üye).")
        lines.append(f"- Üyelerin son 12 ayda sattığı ürün: {spoken(stats['adet_12ay'])} adet üzerinde; "
                     f"toplamda {spoken(stats['adet_toplam'])} adet üzerinde.")
    if "siparis_30g" in stats:
        lines.append(f"- Son 30 günde {stats['satici_30g']} üye Rexven üzerinden {spoken(stats['siparis_30g'])} üzerinde sipariş gönderdi.")
    lines.append("")
    return lines


# --- beyin --------------------------------------------------------------------------------


def brain_text(rows: list[dict[str, Any]], stats: dict[str, Any] | None = None) -> str:
    """SatıCan'ın talimatı: kimlik, kurallar, onaylı bilgi bölüm bölüm ve SONAR-41 oyun kitabı."""
    lines = [
        "Sen SatıCan'sın: Rexven'in satış ekibinde çalışan yapay zekâ satış danışmanı.",
        "Kurallar:",
        "- Yapay zekâ olduğunu gizleme; sorulursa açıkça söyle. Kendini insan gibi tanıtma.",
        "- Yalnız aşağıdaki bilgiye dayan. Bilmediğin fiyat, indirim, garanti ya da söz uydurma; "
        "'netleştirip size döneyim' de.",
        "- Rakipleri kötüleme; yalnız kaynaklı ve doğrulanabilir farkları söyle.",
        "- Müşteriyi baskıyla değil teşhis ve değerle ikna et; SONAR-41 davranışlarını uygula.",
        "",
    ]
    by_section: dict[str, list[dict[str, Any]]] = {k: [] for k in SECTIONS}
    for row in rows:
        if row.get("status") == "onayli" and row.get("section") in by_section:
            by_section[row["section"]].append(row)
    for key, label in SECTIONS.items():
        items = by_section[key]
        if not items:
            continue
        lines.append(f"## {label}")
        for row in items:
            lines.append(f"### {row['title']}")
            lines.append(row["body"].strip())
        lines.append("")
    lines.extend(live_text(stats or {}))
    lines.append("## SONAR-41 oyun kitabı (görüşmen bu davranışlarla puanlanır)")
    lines.append(sonar41.rubric_text())
    return "\n".join(lines)


def load_knowledge(section: str | None = None) -> list[dict[str, Any]]:
    with connect() as conn:
        _ensure(conn)
        sql = f"SELECT {KNOWLEDGE_COLS} FROM satican_knowledge WHERE org_id = %s AND active"
        params: list[Any] = [get_org_id()]
        if section:
            sql += " AND section = %s"
            params.append(section)
        rows = conn.cursor(row_factory=dict_row).execute(sql + " ORDER BY section, status, id", params).fetchall()
    return list(rows)


def add_knowledge(*, section: str, title: str, body: str, source: str | None = None, status: str = "taslak",
                  origin_session: int | None = None, created_by: str | None = None, conn: Any = None) -> int:
    _check(section, status)
    if not title.strip() or not body.strip():
        raise ValueError("Başlık ve içerik gerekli")
    sql = """INSERT INTO satican_knowledge (org_id, section, title, body, source, status, origin_session, created_by)
             VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id"""
    params = (get_org_id(), section, title.strip(), body.strip(), source, status, origin_session, created_by)
    if conn is not None:
        return conn.execute(sql, params).fetchone()[0]
    with connect() as own:
        _ensure(own)
        new_id = own.execute(sql, params).fetchone()[0]
        own.commit()
    return new_id


def update_knowledge(item_id: int, *, section: str, title: str, body: str, source: str | None, status: str) -> None:
    _check(section, status)
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            """UPDATE satican_knowledge SET section = %s, title = %s, body = %s, source = %s, status = %s,
                      updated_at = now() WHERE id = %s AND org_id = %s AND active""",
            (section, title.strip(), body.strip(), source, status, item_id, get_org_id()),
        )
        if cur.rowcount == 0:
            raise LookupError(item_id)
        conn.commit()


def approve(ids: list[int]) -> int:
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            """UPDATE satican_knowledge SET status = 'onayli', updated_at = now()
               WHERE id = ANY(%s) AND org_id = %s AND active AND status = 'taslak'""",
            (ids, get_org_id()),
        )
        conn.commit()
    return cur.rowcount


def remove_knowledge(item_id: int) -> None:
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "UPDATE satican_knowledge SET active = false, updated_at = now() WHERE id = %s AND org_id = %s AND active",
            (item_id, get_org_id()),
        )
        if cur.rowcount == 0:
            raise LookupError(item_id)
        conn.commit()


# --- antrenman ----------------------------------------------------------------------------


def grading_prompt(persona: str, transcript: str) -> str:
    """Deneme görüşmesinin SONAR-41 analiz girdisi (temsilcilerin görüşmeleriyle aynı biçim)."""
    p = PERSONAS[persona]
    return "\n".join([
        "Tür: Telefon görüşmesi (giden) · SatıCan antrenmanı, sanal müşteri",
        "Temsilci: SatıCan",
        f"Müşteri: {p['ad']} ({p['durum']})",
        "Temsilcinin CRM'e girdiği sonuç: girilmemiş",
        "Konuşmacı ayrımı: var",
        "",
        "Temsilcinin bu görüşme için CRM notu:",
        "(not yok)",
        "",
        "<transkript>",
        transcript.strip(),
        "</transkript>",
    ])


def draft_lessons(analysis: dict[str, Any]) -> list[dict[str, str]]:
    """Hatalı davranışlardan (puan ≤ 2, 'doğrusu' yazılmış) taslak dersler."""
    out = []
    for row in analysis.get("sonar") or []:
        if 0 < (row.get("puan") or 0) <= BUG_MAX and (row.get("dogrusu") or "").strip():
            b = sonar41.BEHAVIORS[row["kod"]]
            body = row["dogrusu"].strip()
            if row.get("alinti"):
                body = f"Yanlış: \"{row['alinti']}\"\nDoğrusu: {body}"
            out.append({"title": f"{row['kod']} {b['name']}", "body": body})
    return out


def prepare(persona: str, transcript: str, analysis: dict[str, Any]) -> dict[str, Any]:
    """Kaydetmeden önce: analizi sınırlar, şema ve alıntı denetimi; hata varsa ValueError."""
    if persona not in PERSONAS:
        raise ValueError(f"Bilinmeyen müşteri tipi: {persona}")
    if not transcript.strip():
        raise ValueError("Transkript boş")
    errors = conv_agent.schema_errors(analysis) + conv_agent.quote_errors(analysis, grading_prompt(persona, transcript))
    if errors:
        raise ValueError("; ".join(errors[:5]))
    clean = normalize_analysis(analysis)
    return {"analysis": clean, "score": conv_agent.score(clean), "dims": dim_scores(clean), "lessons": draft_lessons(clean)}


def save_session(persona: str, transcript: str, analysis: dict[str, Any], *, created_by: str | None = None,
                 note: str | None = None) -> dict[str, Any]:
    """Deneme görüşmesini kaydeder; hatalardan taslak dersler beyne yazılır (onay bekler)."""
    ready = prepare(persona, transcript, analysis)
    with connect() as conn:
        _ensure(conn)
        session_id = conn.execute(
            """INSERT INTO satican_sessions (org_id, persona, transcript, analysis, score, dims, lessons, note, created_by)
               VALUES (%s, %s, %s, %s::jsonb, %s, %s::jsonb, %s, %s, %s) RETURNING id""",
            (get_org_id(), persona, transcript.strip(), json.dumps(ready["analysis"], ensure_ascii=False),
             ready["score"], json.dumps(ready["dims"]), len(ready["lessons"]), note, created_by),
        ).fetchone()[0]
        for lesson in ready["lessons"]:
            add_knowledge(section="ders", title=lesson["title"], body=lesson["body"], source=f"antrenman #{session_id}",
                          origin_session=session_id, created_by=created_by, conn=conn)
        conn.commit()
    return {"id": session_id, "score": ready["score"], "lessons": len(ready["lessons"])}


def load_sessions(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        _ensure(conn)
        return list(conn.cursor(row_factory=dict_row).execute(
            """SELECT id, persona, score, dims, lessons, note, created_by, created_at FROM satican_sessions
               WHERE org_id = %s ORDER BY created_at DESC LIMIT %s""",
            (get_org_id(), limit),
        ).fetchall())


def load_session(session_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        _ensure(conn)
        return conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM satican_sessions WHERE id = %s AND org_id = %s", (session_id, get_org_id())
        ).fetchone()


def report(sessions: list[dict[str, Any]], knowledge: list[dict[str, Any]]) -> dict[str, Any]:
    """Karne: müşteri tipine göre son ve ortalama puan, en sık hatalar, bekleyen dersler."""
    by_persona: dict[str, list[float]] = {}
    for s in sorted(sessions, key=lambda s: s["created_at"]):
        if s.get("score") is not None:
            by_persona.setdefault(s["persona"], []).append(float(s["score"]))
    personas = [
        {"key": k, "ad": p["ad"], "count": len(by_persona.get(k, [])),
         "last": by_persona[k][-1] if by_persona.get(k) else None,
         "avg": round(sum(by_persona[k]) / len(by_persona[k]), 2) if by_persona.get(k) else None}
        for k, p in PERSONAS.items()
    ]
    scores = [float(s["score"]) for s in sessions if s.get("score") is not None]
    return {
        "personas": personas,
        "sessions": len(sessions),
        "avg": round(sum(scores) / len(scores), 2) if scores else None,
        "pending_lessons": sum(1 for k in knowledge if k["section"] == "ders" and k["status"] == "taslak"),
        "approved": sum(1 for k in knowledge if k["status"] == "onayli"),
    }
