"""Haftanın tebrikleri: Pusula'yı her iş günü açan temsilcilere somut tebrik kartı.

Kural (yönetici, 1 Aralık 2026): temsilci her iş günü (Pzt–Cmt, izinli günler
hariç) en az bir kez panele girer. O haftanın bütün iş günlerinde giren tebrik
alır. Tebrik maddeleri sayıdır: panel kullanımı ve haftanın SONAR-41
istatistiklerinin önceki 4 haftanın ortalamasına göre belirgin gelişimi.

Kart Görüşme Analizleri'nde (yönetici) durur; gün içi kart işi, biten haftanın
bütün görüşmeleri analiz edilince kartı bir kez ekip kanalına gönderir.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.conversations import EDINME, SCORE_LABELS, team_only, week_start_of
from pusula.metrics import TZ
from pusula.panel_data import connect

# Önceki kaç haftanın ortalamasıyla kıyaslanır (puan tablosuyla aynı).
BASE_WEEKS = 4
# En fazla kaç gelişim maddesi yazılır.
MAX_ITEMS = 3
# Panelde Görüşme Analizleri sayfasının adı (/api/activity, dakikada bir sinyal).
CONV_PAGE = "gorusmeler"

# (anahtar, cümle, tür, belirgin fark eşiği). Oranlar yüzde puanı, puanlar 1-5 ölçeği.
METRICS: list[tuple[str, str, str, float]] = [
    ("puan_ort", "SONAR-41 ortalaman", "puan", 0.10),
    ("sonraki_adim_orani", "Görüşmeyi net bir sonraki adımla bitirme oranın", "oran", 10.0),
    ("tarihli_adim_orani", "Tarihli sonraki adım koyduğun görüşme oranın", "oran", 10.0),
    ("crm_orani", "CRM notu girme oranın", "oran", 10.0),
    *[(k, f"{k} {label} puanın", "puan", 0.15) for k, label in SCORE_LABELS.items()],
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS card_shares (
    org_id   text NOT NULL,
    kart     text NOT NULL,
    period   date NOT NULL,
    sent_at  timestamptz NOT NULL DEFAULT now(),
    sent_by  text,
    PRIMARY KEY (org_id, kart, period)
);
ALTER TABLE card_shares ENABLE ROW LEVEL SECURITY;
"""

_ready = False


def _ensure(conn: Any) -> None:
    global _ready
    if not _ready:
        conn.execute(SCHEMA)
        conn.commit()
        _ready = True


def _values(stats: dict[str, Any]) -> dict[str, float]:
    """Haftalık istatistikten kıyaslanan değerler (conversations.aggregate çıktısı)."""
    out: dict[str, float] = {}
    for key in ("puan_ort", "sonraki_adim_orani", "tarihli_adim_orani"):
        if isinstance(stats.get(key), (int, float)):
            out[key] = float(stats[key])
    crm = stats.get("crm") or {}
    if isinstance(crm.get("oran"), (int, float)):
        out["crm_orani"] = float(crm["oran"])
    for key, value in (stats.get("puanlar") or {}).items():
        if key in SCORE_LABELS and isinstance(value, (int, float)):
            out[key] = float(value)
    return out


def _fmt(value: float, kind: str) -> str:
    if kind == "oran":
        return f"%{round(value)}"
    return f"{value:.2f}".replace(".", ",")


def improvements(current: dict[str, Any], previous: list[dict[str, Any]]) -> list[str]:
    """Önceki haftaların ortalamasına göre belirgin gelişimler, en büyüğü önce (en fazla MAX_ITEMS).
    SONAR ortalaması kişisel rekorsa ayrıca yazılır."""
    now = _values(current)
    before = [_values(p) for p in previous]
    found: list[tuple[float, str]] = []
    for key, text, kind, step in METRICS:
        past = [b[key] for b in before if key in b]
        if key not in now or not past:
            continue
        base = sum(past) / len(past)
        if now[key] - base >= step:
            line = f"{text} {_fmt(base, kind)} → {_fmt(now[key], kind)}"
            if key == "puan_ort" and len(past) >= 2 and now[key] > max(past):
                line += " (şimdiye kadarki en yüksek)"
            found.append(((now[key] - base) / step, line))
    found.sort(key=lambda x: -x[0])
    return [line for _, line in found[:MAX_ITEMS]]


def workdays(week: date, today: date, leaves: set[date]) -> list[date]:
    """Haftanın bugüne kadarki iş günleri (Pzt–Cmt), izinli günler hariç."""
    days = [week + timedelta(days=i) for i in range(6)]
    return [d for d in days if d <= today and d not in leaves]


def build(
    week: date,
    today: date,
    reps: list[dict[str, Any]],
    usage: dict[str, dict[date, int]],
    leaves: dict[str, set[date]],
    stats: dict[str, dict[date, dict[str, Any]]],
) -> dict[str, Any]:
    """reps: [{rep_id, name, email}]; usage: e-posta → gün → Görüşme Analizleri dakikası
    (girilen her gün anahtardır, 0 olabilir); stats: rep_id → hafta → conv_weekly.stats."""
    rows: list[dict[str, Any]] = []
    for rep in reps:
        days = workdays(week, today, leaves.get(rep["rep_id"], set()))
        used = usage.get((rep.get("email") or "").lower(), {})
        entered = [d for d in days if d in used]
        conv_min = sum(used.get(d, 0) for d in days)
        weeks = stats.get(rep["rep_id"], {})
        current = weeks.get(week)
        previous = [weeks[w] for w in sorted(weeks) if w < week][-BASE_WEEKS:]
        tebrik = bool(days) and len(entered) == len(days)
        rows.append(
            {
                "rep_id": rep["rep_id"],
                "name": rep["name"],
                "is_gunu": len(days),
                "girdigi_gun": len(entered),
                "analiz_dk": conv_min,
                "tebrik": tebrik,
                "maddeler": improvements(current, previous) if tebrik and current else [],
                "puan_ort": (current or {}).get("puan_ort"),
            }
        )
    rows.sort(key=lambda r: (not r["tebrik"], -r["girdigi_gun"], r["name"]))
    return {
        "week_start": week.isoformat(),
        "kiyas_hafta": BASE_WEEKS,
        "temsilciler": rows,
        "tebrik_sayisi": sum(1 for r in rows if r["tebrik"]),
    }


def load_praise(week: date, today: date | None = None) -> dict[str, Any]:
    week = week_start_of(week)
    today = today or datetime.now(TZ).date()
    org = get_org_id()
    start = datetime.combine(week, datetime.min.time(), TZ)
    end = start + timedelta(days=7)
    with connect() as conn:
        reps = [
            {"rep_id": str(r[0]), "name": r[1], "email": r[2]}
            for r in conn.execute(
                "SELECT rep_id, full_name, email FROM reps WHERE org_id = %s AND category = 'sales' AND active "
                "ORDER BY full_name",
                (org,),
            ).fetchall()
        ]
        usage: dict[str, dict[date, int]] = defaultdict(dict)
        for email, day, conv_min in conn.execute(
            """
            SELECT lower(email), (last_seen AT TIME ZONE 'Europe/Istanbul')::date,
                   sum(coalesce((pages->>%s)::int, 0))
            FROM panel_sessions WHERE org_id = %s AND last_seen >= %s AND last_seen < %s
            GROUP BY 1, 2
            """,
            (CONV_PAGE, org, start, end),
        ).fetchall():
            usage[email][day] = int(conv_min or 0)
        leaves: dict[str, set[date]] = defaultdict(set)
        for rep_id, day in conn.execute(
            "SELECT rep_id, day FROM rep_leaves WHERE org_id = %s AND day >= %s AND day < %s",
            (org, week, week + timedelta(days=7)),
        ).fetchall():
            leaves[str(rep_id)].add(day)
        stats: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)
        for scope, ws, st in conn.execute(
            "SELECT scope, week_start, stats FROM conv_weekly WHERE org_id = %s AND scope <> 'team' "
            "AND week_start BETWEEN %s AND %s",
            (org, week - timedelta(weeks=BASE_WEEKS), week),
        ).fetchall():
            stats[str(scope)][ws] = st or {}
    return build(week, today, reps, usage, leaves, stats)


KART = "tebrik"


def due_week(today: date | None = None) -> date | None:
    """Kanala gönderilecek hafta: biten hafta, bütün görüşmeleri analiz edildiyse, tebrik alan
    varsa ve daha önce gönderilmediyse; yoksa None."""
    today = today or datetime.now(TZ).date()
    week = week_start_of(today) - timedelta(weeks=1)
    start = datetime.combine(week, datetime.min.time(), TZ)
    with connect() as conn:
        _ensure(conn)
        sent = conn.execute(
            "SELECT 1 FROM card_shares WHERE org_id = %s AND kart = %s AND period = %s", (get_org_id(), KART, week)
        ).fetchone()
        if sent:
            return None
        waiting, done = conn.execute(
            f"""
            SELECT count(*) FILTER (WHERE status IN ('bekliyor', 'yazildi')),
                   count(*) FILTER (WHERE status = 'analiz_edildi')
            FROM conv_items WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s
              AND {team_only(EDINME, "rep_id")}
            """,
            (get_org_id(), start, start + timedelta(days=7)),
        ).fetchone()
    if waiting or not done:
        return None
    return week if load_praise(week, today)["tebrik_sayisi"] else None


def mark_shared(week: date, by: str | None = None) -> None:
    with connect() as conn:
        _ensure(conn)
        conn.execute(
            "INSERT INTO card_shares (org_id, kart, period, sent_by) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (org_id, kart, period) DO NOTHING",
            (get_org_id(), KART, week, by),
        )
        conn.commit()
