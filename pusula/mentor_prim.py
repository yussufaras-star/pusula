"""Mentor prim havuzu: mentorların mağazalarından çıkan Rexven siparişi × şirket kademesi.

Kural (yönetici, 27 Aralık 2026):
- Mentorlar mentor_prim_mentors tablosunda (adlar reps'ten). Sayılan: ay içinde mentorun satıcılarından
  Rexven'e düşen siparişler (fin_platform_orders, cüzdan hareketlerinden).
- Satıcının mentoru, mağazalarının çoğunun Store Growth Owner'ı. Her sipariş o gün mağaza
  kimdeyse ona sayılır (crm_store_daily): ay ortasındaki devir o günden sonrasını taşır
  (yönetici, 27 Aralık).
- Kademe şirketin o ayki toplam Rexven siparişine göre (yönetici: ekip hedefi = şirket
  hedefi). Her ay üç sipariş eşiği yazılır, yüzde hesaplatılmaz: eşik altı 0,02 $ ·
  alt eşik 0,03 $ · hedef 0,04 $ · üst eşik 0,05 $ (COMPANY_TARGET: 2027 finansal
  projeksiyonu Orta senaryo; alt = hedefin %80'i, üst = İyi senaryo 2,38/1,93; 500'e yuvarlı).
- Oran mentorun o ayki tüm siparişine uygulanır; havuz = mentorların siparişi × oran.
- Alt sınır ve tavan yok: şirket ne kadar geride kalırsa kalsın her sipariş en az 0,02 $
  kazandırır, havuz siparişle sınırsız büyür.
- Geçen yılla kişisel kıyas yok (yönetici: karmaşık ve yanıltıcı).
- Tahmin: verinin tam olduğu son güne kadarki günlük hız × ayın gün sayısı.
"""

from __future__ import annotations

import calendar
from bisect import bisect_right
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


# Şirketin aylık sipariş hedefi: 2027 Orta senaryo aylık ürün (Shopify dahil) ÷ sipariş
# başı ürün (1,456, Kasım 2026); bine yuvarlı. Kaynak: "2027 finansal projeksiyon".
COMPANY_TARGET: dict[str, int] = {
    "2027-01": 62000, "2027-02": 59000, "2027-03": 65000, "2027-04": 61000,
    "2027-05": 72000, "2027-06": 102000, "2027-07": 73000, "2027-08": 84000,
    "2027-09": 89000, "2027-10": 86000, "2027-11": 143000, "2027-12": 174000,
}
# Hedefe göre alt ve üst eşik çarpanı, sipariş başı $ (alt eşik altı, alt, hedef, üst).
LOW, HIGH = 0.8, 1.23
RATES = (0.02, 0.03, 0.04, 0.05)
# En çok düşen satıcılar listesi (mentor başına).
FALLING = 5


def _r500(v: float) -> int:
    return int(round(v / 500) * 500)


def steps(target: int) -> list[tuple[int, float]]:
    """Ayın kademeleri (en az şirket siparişi, sipariş başı $), küçükten büyüğe."""
    return [(0, RATES[0]), (_r500(target * LOW), RATES[1]), (target, RATES[2]), (_r500(target * HIGH), RATES[3])]


def rate_for(orders: float, tiers: list[tuple[int, float]]) -> float:
    return [rate for floor, rate in tiers if orders >= floor][-1]


def next_tier(orders: float, tiers: list[tuple[int, float]]) -> tuple[int, float] | None:
    """Bir üst kademe (eşik, oran); en üsttaysa None."""
    return next(((floor, rate) for floor, rate in tiers if floor > orders), None)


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


def team_progress(*, orders: int, mentor_orders: int, target: int | None, elapsed: int, days: int) -> dict[str, Any]:
    """Saf: şirket siparişine göre kademe, mentorların havuzu, ay sonu tahmini ve sonraki kademe."""
    pace = days / elapsed if 0 < elapsed < days else 1.0
    f_orders, f_mentor = orders * pace, mentor_orders * pace
    out: dict[str, Any] = {
        "siparis": orders,
        "mentor_siparis": mentor_orders,
        "hedef": target,
        "esikler": [],
        "tahmin_siparis": round(f_orders),
        "oran": None,
        "havuz": None,
        "tahmin_oran": None,
        "tahmin_havuz": None,
        "sonraki": None,
    }
    if not target:
        return out
    tiers = steps(target)
    rate, f_rate = rate_for(orders, tiers), rate_for(f_orders, tiers)
    out.update(
        esikler=[{"esik": floor, "oran": r} for floor, r in tiers if floor],
        oran=rate,
        havuz=round(mentor_orders * rate, 2),
        tahmin_oran=f_rate,
        tahmin_havuz=round(f_mentor * f_rate, 2),
    )
    # Sonraki kademe tahmine göre: tahmin zaten oradaysa bir üstü hedeflenir.
    nxt = next_tier(f_orders, tiers)
    if nxt:
        floor, nrate = nxt
        need = max(floor - orders, 0)
        remaining = days - elapsed
        out["sonraki"] = {
            "esik": floor,
            "oran": nrate,
            "kalan": need,
            "gunluk_gereken": round(need / remaining) if remaining > 0 else None,
        }
    return out


def mentor_progress(*, orders: int, team: dict[str, Any], elapsed: int, days: int) -> dict[str, Any]:
    """Saf: mentorun primi (kendi siparişi × şirket kademesinin oranı) ve tahmini."""
    f_orders = orders / elapsed * days if 0 < elapsed < days else float(orders)
    rate, f_rate = team["oran"], team["tahmin_oran"]
    nxt = team["sonraki"]
    return {
        "siparis": orders,
        "pay": round(orders / team["mentor_siparis"] * 100, 1) if team["mentor_siparis"] else 0.0,
        "prim": round(orders * rate, 2) if rate is not None else None,
        "tahmin_siparis": round(f_orders),
        "tahmin_prim": round(f_orders * f_rate, 2) if f_rate is not None else None,
        # Şirket bir üst kademeye çıkarsa bu tahminle prim.
        "sonraki_prim": round(f_orders * nxt["oran"], 2) if nxt else None,
    }


OWNER_SQL = """
SELECT d.day, s.rexven_id, mode() WITHIN GROUP (ORDER BY d.owner_name)
FROM crm_store_daily d
JOIN crm_stores s ON s.org_id = d.org_id AND s.store_id = d.store_id
WHERE d.org_id = %(org)s AND s.rexven_id IS NOT NULL AND d.day BETWEEN %(lo)s AND %(hi)s
GROUP BY d.day, s.rexven_id
"""

# Her sipariş ilk düştüğü güne sayılır (iptal/iade düzeltmesi aynı siparişi ikinci güne yazabiliyor).
ORDER_SQL = """
SELECT seller_id, first_day, count(*)::int
FROM (
    SELECT order_id, seller_id, min(day) AS first_day
    FROM fin_platform_orders
    WHERE day BETWEEN %(pfirst)s AND %(until)s
    GROUP BY order_id, seller_id
) o
WHERE first_day BETWEEN %(first)s AND %(until)s OR first_day BETWEEN %(pfirst)s AND %(puntil)s
GROUP BY seller_id, first_day
"""


def owner_on(snap_days: list[date], day: date) -> date:
    """Siparişin günü için atama kaydı: o gün ya da önceki son kayıt; kayıtlardan önceki
    günler ilk kayda göre (günlük kayıt 9 Aralık 2026'da başladı)."""
    i = bisect_right(snap_days, day)
    return snap_days[i - 1] if i else snap_days[0]


def load_mentor_prim(month: date, now: datetime, asof: date | None = None) -> dict[str, Any]:
    """asof: o güne kadarki siparişler (bilançodaki birikmiş prim)."""
    first = month.replace(day=1)
    days = month_days(first)
    last = first.replace(day=days)
    target = COMPANY_TARGET.get(month_key(first))
    org = get_org_id()
    with connect() as conn:
        mentor_rows = load_mentors(conn)
        names = {name for name, _ in mentor_rows.values()}
        scan = conn.execute("SELECT scanned_until, updated_at FROM fin_platform_scans WHERE id = 'wallets'").fetchone()
        until_data = complete_until(scan[1], scan[0]) if scan else None
        until = min(until_data, last, asof or last) if until_data else None
        elapsed = (until - first).days + 1 if until and until >= first else 0
        span = conn.execute("SELECT min(day), max(day) FROM crm_store_daily WHERE org_id = %s", (org,)).fetchone()
        snap_lo, snap_hi = (span[0], span[1]) if span and span[0] else (None, None)
        # Mağaza sayısı: ayın son verili gününde (ya da bugün) kimde.
        store_day = min(max(until or now.date(), snap_lo), snap_hi) if snap_lo else None
        if store_day:
            store_rows = conn.execute(
                "SELECT owner_name, count(*)::int FROM crm_store_daily WHERE org_id = %s AND day = %s GROUP BY 1",
                (org, store_day),
            ).fetchall()
        else:
            store_rows = conn.execute("SELECT owner_name, count(*)::int FROM crm_stores WHERE org_id = %s GROUP BY 1", (org,)).fetchall()
        stores = {r[0]: r[1] for r in store_rows}
        counts: dict[tuple[str, int], list[int]] = defaultdict(lambda: [0, 0])
        company = 0
        seller_names: dict[int, str] = {}
        if elapsed > 0 and snap_lo:
            # Düşen satıcılar: geçen ayın aynı günlerine göre.
            pfirst = (first - timedelta(days=1)).replace(day=1)
            puntil = pfirst.replace(day=min(elapsed, month_days(pfirst)))
            clamp = {"lo": min(max(pfirst, snap_lo), snap_hi), "hi": min(max(until, snap_lo), snap_hi)}
            owners = {(r[0], int(r[1])): r[2] for r in conn.execute(OWNER_SQL, {"org": org, **clamp}).fetchall()}
            snap_days = sorted({d for d, _ in owners})
            rows = conn.execute(ORDER_SQL, {"first": first, "until": until, "pfirst": pfirst, "puntil": puntil}).fetchall()
            for seller_id, day, n in rows:
                if day >= first:
                    company += int(n)
                if seller_id is None:
                    continue
                # Her sipariş o gün mağaza kimdeyse ona: ay ortasındaki devir o günden sonrasını taşır.
                owner = owners.get((owner_on(snap_days, day), int(seller_id))) if snap_days else None
                if owner in names:
                    counts[(owner, int(seller_id))][0 if day >= first else 1] += int(n)
            if counts:
                seller_names = {
                    int(r[0]): " ".join((r[1] or "").split())
                    for r in conn.execute(
                        "SELECT seller_id, name FROM fin_platform_sellers WHERE seller_id = ANY(%s)",
                        (list({sid for _, sid in counts}),),
                    ).fetchall()
                }
    per_mentor: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
    for (owner, seller_id), (now_n, prev_n) in counts.items():
        per_mentor[owner].append((seller_id, now_n, prev_n))
    mentor_orders = sum(r[1] for items in per_mentor.values() for r in items)
    team = team_progress(orders=company, mentor_orders=mentor_orders, target=target, elapsed=elapsed, days=days)
    mentors = []
    for rep_id, (name, _) in mentor_rows.items():
        items = per_mentor.get(name, [])
        falling = sorted((r for r in items if r[2] > r[1]), key=lambda r: r[1] - r[2])[:FALLING]
        mentors.append(
            {
                "rep_id": rep_id,
                "name": name,
                "magaza": stores.get(name, 0),
                "satici": sum(1 for r in items if r[1] > 0),
                **mentor_progress(orders=sum(r[1] for r in items), team=team, elapsed=elapsed, days=days),
                "dusen": [{"satici": seller_names.get(r[0]) or str(r[0]), "bu_ay": r[1], "gecen_ay": r[2]} for r in falling],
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


def tiers_line(t: dict[str, Any]) -> str:
    """"49.500 → 0,03 $ · 62.000 → 0,04 $ · 76.500 → 0,05 $" (altı 0,02 $)."""
    return " · ".join(f"{_n(e['esik'])} → {_rate(e['oran'])}" for e in t["esikler"]) + f" (altı {_rate(RATES[0])})"


def weekly_text(data: dict[str, Any], mentor: dict[str, Any]) -> str:
    """Pazartesi gidişat mesajı (ay içinde, tahminli)."""
    t = data["team"]
    month = date.fromisoformat(data["month"])
    lines = [
        f"**Mentor primi · {_AY[month.month - 1]} {month.year}** (veri {_day(data['veri_sonu'])} sonuna kadar)",
        f"Bu ayın kademeleri, Rexven toplam siparişi: {tiers_line(t)}",
        f"Rexven şu an {_n(t['siparis'])} sipariş. Bu hızla ay sonu ~{_n(t['tahmin_siparis'])} → sipariş başı {_rate(t['tahmin_oran'])}.",
        f"Sen: {_n(mentor['siparis'])} sipariş, ay sonu tahminin ~{_n(mentor['tahmin_siparis'])}.",
        f"Tahmini primin: **{_usd(mentor['tahmin_prim'])}**.",
    ]
    nxt = t["sonraki"]
    if nxt and mentor["sonraki_prim"] is not None:
        lines.append(
            f"Rexven {_n(nxt['esik'])} siparişe çıkarsa ({_rate(nxt['oran'])}): {_usd(mentor['sonraki_prim'])}. "
            f"Bunun için {_n(nxt['kalan'])} sipariş kaldı"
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
            f"Rexven ay sonunda {_n(t['siparis'])} sipariş ({tiers_line(t)}) → sipariş başı {_rate(t['oran'])}.",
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
        f"Rexven {_n(t['siparis'])} sipariş → {_rate(t['oran'])} · mentorlar {_n(t['mentor_siparis'])} sipariş · toplam {_usd(t['havuz'])}",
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
