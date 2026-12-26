"""Mentor prim havuzu: mentorların mağazalarından çıkan Rexven siparişi × ekip kademesi.

Kural (yönetici, 27 Aralık 2026):
- Mentorlar mentor_prim_mentors tablosunda (adlar reps'ten). Sayılan: ay içinde mentorun satıcılarından
  Rexven'e düşen siparişler (fin_platform_orders, cüzdan hareketlerinden).
- Satıcının mentoru, mağazalarının çoğunun Store Growth Owner'ı (crm_stores). Atama ay
  başındaki kayıttan (crm_store_daily): ay ortasındaki devir o ayın primini değiştirmez
  (26 Aralık'ta bir yazılım testi yüzlerce mağazayı toplu devretmişti). Ay içinde açılan
  mağaza bugünkü sahibine sayılır.
- Ekip hedefi aylık tek rakam: 2027 finansal projeksiyonu, Orta senaryo (TEAM_TARGET).
- Oran ekibin hedefe oranına göre: %80 altı 0,02 $ · %80–100 0,03 $ · %100+ 0,04 $ ·
  %123+ (İyi senaryo, 2,38/1,93) 0,05 $. Oran mentorun o ayki tüm siparişine uygulanır;
  havuz = ekip siparişi × oran, yani her mentor havuzdan sipariş payı kadar alır.
- Geçen yılla kişisel kıyas yok (yönetici: karmaşık ve yanıltıcı).
- Tahmin: verinin tam olduğu son güne kadarki günlük hız × ayın gün sayısı.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.metrics import TZ
from pusula.panel_data import connect

# Primdeki mentorlar: Zoho kullanıcı numarası (crm_stores.owner_rep_id); ad reps tablosundan.
MENTORS_SQL = """
CREATE TABLE IF NOT EXISTS mentor_prim_mentors (
    org_id  text NOT NULL DEFAULT 'rexven',
    rep_id  text NOT NULL,
    PRIMARY KEY (org_id, rep_id)
);
ALTER TABLE mentor_prim_mentors ENABLE ROW LEVEL SECURITY;
"""


def load_mentors(conn: Any) -> dict[str, tuple[str, str]]:
    """rep_id → (ad, e-posta)."""
    conn.execute(MENTORS_SQL)
    rows = conn.execute(
        """
        SELECT m.rep_id, r.full_name, coalesce(r.email, '')
        FROM mentor_prim_mentors m JOIN reps r ON r.org_id = m.org_id AND r.rep_id = m.rep_id
        WHERE m.org_id = %s ORDER BY r.full_name
        """,
        (get_org_id(),),
    ).fetchall()
    return {str(r[0]): (str(r[1]), str(r[2]).strip()) for r in rows}


# 2027 Orta senaryo aylık ürün (Shopify dahil) × mentor payı (Kasım 2026'da siparişlerin
# %50,6'sı) ÷ sipariş başı ürün (1,456); yüze yuvarlı. Kaynak: "2027 finansal projeksiyon".
TEAM_TARGET: dict[str, int] = {
    "2027-01": 31200, "2027-02": 29800, "2027-03": 32900, "2027-04": 31000,
    "2027-05": 36500, "2027-06": 51900, "2027-07": 36800, "2027-08": 42400,
    "2027-09": 45000, "2027-10": 43500, "2027-11": 72500, "2027-12": 88000,
}

# (hedefe oran alt sınırı, sipariş başı $) büyükten küçüğe.
TIERS: tuple[tuple[float, float], ...] = ((1.23, 0.05), (1.0, 0.04), (0.8, 0.03), (0.0, 0.02))
# En çok düşen satıcılar listesi (mentor başına).
FALLING = 5


def rate_for(ratio: float) -> float:
    return next(rate for floor, rate in TIERS if ratio >= floor)


def next_tier(ratio: float) -> tuple[float, float] | None:
    """Bir üst kademe (eşik, oran); en üsttaysa None."""
    above = [t for t in TIERS if t[0] > ratio]
    return above[-1] if above else None


def month_key(month: date) -> str:
    return month.strftime("%Y-%m")


def month_days(month: date) -> int:
    return calendar.monthrange(month.year, month.month)[1]


def complete_until(scanned_at: datetime | None, scanned_until: date | None) -> date | None:
    """Sipariş verisinin tam olduğu son gün: taramanın yapıldığı günden önceki gün
    (tarama günü yarımdır), taranan aralığı aşmadan."""
    if scanned_at is None or scanned_until is None:
        return None
    return min(scanned_at.astimezone(TZ).date(), scanned_until) - timedelta(days=1)


def team_progress(*, orders: int, target: int | None, elapsed: int, days: int) -> dict[str, Any]:
    """Saf: ekibin bu ayki kademesi, havuzu, ay sonu tahmini ve sonraki kademe."""
    f_orders = orders / elapsed * days if 0 < elapsed < days else float(orders)
    out: dict[str, Any] = {
        "siparis": orders,
        "hedef": target,
        "tahmin_siparis": round(f_orders),
        "oran_hedef": None,
        "oran": None,
        "havuz": None,
        "tahmin_oran_hedef": None,
        "tahmin_oran": None,
        "tahmin_havuz": None,
        "sonraki": None,
    }
    if not target:
        return out
    ratio, f_ratio = orders / target, f_orders / target
    rate, f_rate = rate_for(ratio), rate_for(f_ratio)
    out.update(
        oran_hedef=round(ratio * 100, 1),
        oran=rate,
        havuz=round(orders * rate, 2),
        tahmin_oran_hedef=round(f_ratio * 100, 1),
        tahmin_oran=f_rate,
        tahmin_havuz=round(f_orders * f_rate, 2),
    )
    # Sonraki kademe tahmine göre: tahmin zaten oradaysa bir üstü hedeflenir.
    nxt = next_tier(f_ratio)
    if nxt:
        floor, nrate = nxt
        need = max(round(floor * target) - orders, 0)
        remaining = days - elapsed
        out["sonraki"] = {
            "esik": round(floor * 100),
            "oran": nrate,
            "kalan": need,
            "gunluk_gereken": round(need / remaining) if remaining > 0 else None,
        }
    return out


def mentor_progress(*, orders: int, team: dict[str, Any], elapsed: int, days: int) -> dict[str, Any]:
    """Saf: mentorun primi (kendi siparişi × ekip oranı) ve tahmini."""
    f_orders = orders / elapsed * days if 0 < elapsed < days else float(orders)
    rate, f_rate = team["oran"], team["tahmin_oran"]
    nxt = team["sonraki"]
    return {
        "siparis": orders,
        "pay": round(orders / team["siparis"] * 100, 1) if team["siparis"] else 0.0,
        "prim": round(orders * rate, 2) if rate is not None else None,
        "tahmin_siparis": round(f_orders),
        "tahmin_prim": round(f_orders * f_rate, 2) if f_rate is not None else None,
        # Ekip bir üst kademeye çıkarsa bu tahminle prim.
        "sonraki_prim": round(f_orders * nxt["oran"], 2) if nxt else None,
    }


def lock_day(conn: Any, first: date, last: date) -> date | None:
    """Atamanın okunacağı gün: ay içindeki ilk günlük kayıt; ay kayıtlardan önceyse ilk kayıt
    (bugünkü atama ay sonrası devirleri taşır), sonraysa son kayıt."""
    row = conn.execute(
        """
        SELECT coalesce(
            (SELECT min(day) FROM crm_store_daily WHERE org_id = %s AND day BETWEEN %s AND %s),
            (SELECT CASE WHEN max(day) < %s THEN max(day) ELSE min(day) END FROM crm_store_daily WHERE org_id = %s))
        """,
        (get_org_id(), first, last, first, get_org_id()),
    ).fetchone()
    return row[0] if row else None


SELLER_SQL = """
WITH own AS (
    SELECT s.store_id, s.rexven_id, coalesce(d.owner_name, s.owner_name) AS owner
    FROM crm_stores s
    LEFT JOIN crm_store_daily d ON d.org_id = s.org_id AND d.store_id = s.store_id AND d.day = %(lock)s
    WHERE s.org_id = %(org)s
)
SELECT owner, count(*)::int AS stores, NULL::bigint AS seller_id
FROM own GROUP BY owner
UNION ALL
SELECT mode() WITHIN GROUP (ORDER BY owner), NULL, rexven_id
FROM own WHERE rexven_id IS NOT NULL GROUP BY rexven_id
"""

ORDER_SQL = """
SELECT o.seller_id, max(ps.name),
       count(DISTINCT o.order_id) FILTER (WHERE o.day BETWEEN %(first)s AND %(until)s)::int,
       count(DISTINCT o.order_id) FILTER (WHERE o.day BETWEEN %(pfirst)s AND %(puntil)s)::int
FROM fin_platform_orders o
LEFT JOIN fin_platform_sellers ps ON ps.seller_id = o.seller_id
WHERE o.seller_id = ANY(%(sellers)s)
  AND (o.day BETWEEN %(first)s AND %(until)s OR o.day BETWEEN %(pfirst)s AND %(puntil)s)
GROUP BY o.seller_id
"""


def load_mentor_prim(month: date, now: datetime) -> dict[str, Any]:
    first = month.replace(day=1)
    days = month_days(first)
    last = first.replace(day=days)
    target = TEAM_TARGET.get(month_key(first))
    with connect() as conn:
        mentor_rows = load_mentors(conn)
        names = {name for name, _ in mentor_rows.values()}
        scan = conn.execute("SELECT scanned_until, updated_at FROM fin_platform_scans WHERE id = 'wallets'").fetchone()
        until_data = complete_until(scan[1], scan[0]) if scan else None
        lock = lock_day(conn, first, last)
        store_rows = conn.execute(SELLER_SQL, {"lock": lock, "org": get_org_id()}).fetchall()
        stores = {r[0]: r[1] for r in store_rows if r[2] is None}
        seller_owner = {int(r[2]): r[0] for r in store_rows if r[2] is not None and r[0] in names}
        until = min(until_data, last) if until_data else None
        elapsed = (until - first).days + 1 if until and until >= first else 0
        rows = []
        if elapsed > 0 and seller_owner:
            # Düşen satıcılar: geçen ayın aynı günlerine göre.
            pfirst = (first - timedelta(days=1)).replace(day=1)
            puntil = pfirst.replace(day=min(elapsed, month_days(pfirst)))
            rows = conn.execute(
                ORDER_SQL,
                {"first": first, "until": until, "pfirst": pfirst, "puntil": puntil, "sellers": list(seller_owner)},
            ).fetchall()
    per_mentor: dict[str, list[tuple[int, str | None, int, int]]] = defaultdict(list)
    for seller_id, name, now_n, prev_n in rows:
        per_mentor[seller_owner[int(seller_id)]].append((int(seller_id), name, int(now_n), int(prev_n)))
    team_orders = sum(r[2] for items in per_mentor.values() for r in items)
    team = team_progress(orders=team_orders, target=target, elapsed=elapsed, days=days)
    mentors = []
    for rep_id, (name, _) in mentor_rows.items():
        items = per_mentor.get(name, [])
        falling = sorted((r for r in items if r[3] > r[2]), key=lambda r: r[2] - r[3])[:FALLING]
        mentors.append(
            {
                "rep_id": rep_id,
                "name": name,
                "magaza": stores.get(name, 0),
                "satici": sum(1 for r in items if r[2] > 0),
                **mentor_progress(orders=sum(r[2] for r in items), team=team, elapsed=elapsed, days=days),
                "dusen": [{"satici": " ".join((r[1] or "").split()) or str(r[0]), "bu_ay": r[2], "gecen_ay": r[3]} for r in falling],
            }
        )
    mentors.sort(key=lambda m: -m["siparis"])
    return {
        "month": first.isoformat(),
        "available": elapsed > 0,
        "veri_sonu": until_data.isoformat() if until_data else None,
        "kapandi": bool(until and until >= last),
        "gecen_gun": elapsed,
        "ay_gunu": days,
        "atama_gunu": lock.isoformat() if lock else None,
        "tiers": [{"esik": round(floor * 100), "oran": rate} for floor, rate in TIERS],
        "team": team,
        "mentors": mentors,
    }


# --- Cliq -----------------------------------------------------------------------------------

_AY = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")


def _n(v: float) -> str:
    return f"{round(v):,}".replace(",", ".")


def _usd(v: float) -> str:
    return f"{_n(v)} $"


def _rate(v: float) -> str:
    return f"{v:.2f} $".replace(".", ",")


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {_AY[d.month - 1]}"


def weekly_text(data: dict[str, Any], mentor: dict[str, Any]) -> str:
    """Pazartesi gidişat mesajı (ay içinde, tahminli)."""
    t = data["team"]
    month = date.fromisoformat(data["month"])
    lines = [
        f"**Mentor primi · {_AY[month.month - 1]} {month.year}** (veri {_day(data['veri_sonu'])} sonuna kadar)",
        f"Ekip: {_n(t['siparis'])} / {_n(t['hedef'])} sipariş (%{t['oran_hedef']:.0f}). "
        f"Bu hızla ay sonu ~{_n(t['tahmin_siparis'])} (%{t['tahmin_oran_hedef']:.0f}) → sipariş başı {_rate(t['tahmin_oran'])}.",
        f"Sen: {_n(mentor['siparis'])} sipariş, ay sonu tahminin ~{_n(mentor['tahmin_siparis'])}.",
        f"Tahmini primin: **{_usd(mentor['tahmin_prim'])}**.",
    ]
    nxt = t["sonraki"]
    if nxt and mentor["sonraki_prim"] is not None:
        lines.append(
            f"Ekip %{nxt['esik']} kademesine çıkarsa ({_rate(nxt['oran'])}): {_usd(mentor['sonraki_prim'])}. "
            f"Bunun için ekibe {_n(nxt['kalan'])} sipariş kaldı"
            + (f", günde ~{_n(nxt['gunluk_gereken'])}." if nxt["gunluk_gereken"] else ".")
        )
    if mentor["dusen"]:
        lines.append("Geçen ayın aynı günlerine göre en çok düşen satıcıların:")
        lines += [f"• {d['satici']}: {_n(d['gecen_ay'])} → {_n(d['bu_ay'])}" for d in mentor["dusen"]]
    return "\n".join(lines)


def final_text(data: dict[str, Any], mentor: dict[str, Any]) -> str:
    """Ay sonu kesin prim mesajı."""
    t = data["team"]
    month = date.fromisoformat(data["month"])
    return "\n".join(
        [
            f"**{_AY[month.month - 1]} {month.year} mentor primin kesinleşti**",
            f"Ekip: {_n(t['siparis'])} / {_n(t['hedef'])} sipariş (%{t['oran_hedef']:.0f}) → sipariş başı {_rate(t['oran'])}.",
            f"Sen: {_n(mentor['siparis'])} sipariş × {_rate(t['oran'])} = **{_usd(mentor['prim'])}**.",
            "Prim maaşla birlikte ödenir.",
        ]
    )


def summary_text(data: dict[str, Any]) -> str:
    """Ay sonu ödeme özeti (yönetici / finans)."""
    t = data["team"]
    month = date.fromisoformat(data["month"])
    lines = [
        f"**{_AY[month.month - 1]} {month.year} mentor primi (ödeme)**",
        f"Ekip {_n(t['siparis'])} / {_n(t['hedef'])} sipariş (%{t['oran_hedef']:.0f}) → {_rate(t['oran'])} · havuz {_usd(t['havuz'])}",
    ]
    lines += [f"• {m['name']}: {_n(m['siparis'])} sipariş → {_usd(m['prim'])}" for m in data["mentors"]]
    return "\n".join(lines)


SEND_SQL = """
CREATE TABLE IF NOT EXISTS mentor_prim_sends (
    org_id   text NOT NULL DEFAULT 'rexven',
    kind     text NOT NULL,
    period   text NOT NULL,
    rep_id   text NOT NULL,
    sent_at  timestamptz NOT NULL DEFAULT now(),
    shadow   boolean NOT NULL DEFAULT false,
    PRIMARY KEY (org_id, kind, period, rep_id)
);
ALTER TABLE mentor_prim_sends ENABLE ROW LEVEL SECURITY;
"""


def sent(kind: str, period: str) -> set[str]:
    with connect() as conn:
        conn.execute(SEND_SQL)
        rows = conn.execute(
            "SELECT rep_id FROM mentor_prim_sends WHERE org_id = %s AND kind = %s AND period = %s",
            (get_org_id(), kind, period),
        ).fetchall()
    return {r[0] for r in rows}


def mark_sent(kind: str, period: str, rep_id: str, shadow: bool) -> None:
    with connect() as conn:
        conn.execute(SEND_SQL)
        conn.execute(
            "INSERT INTO mentor_prim_sends (org_id, kind, period, rep_id, shadow) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (get_org_id(), kind, period, rep_id, shadow),
        )


def mentor_emails() -> dict[str, str]:
    with connect() as conn:
        return {rep_id: email for rep_id, (_, email) in load_mentors(conn).items() if email}
