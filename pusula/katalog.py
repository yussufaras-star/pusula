"""Katalog ve tedarik geliştirme (Talha Kuz, freelancer): unvan, aylık prim, katalog ve yeni ürünler.

Prim (yönetici, 28 Aralık 2026; tek seferlik prim yok):
- 1. parça: Rexven'in o ayki toplam ürünü × senaryo oranı, mentor oranının üçte biri:
  Kötü 0,007 $ · Orta 0,01 $ · İyi 0,013 $ (senaryo pusula.mentor_prim.SENARYO).
- 2. parça: yeni ürünlerin o ayki satışı × 0,10 $, kataloğa girdiği günden 12 ay. Yeni ürün:
  1 Ocak 2027'den sonra kataloğa giren yeni ürün tipi ya da yeni ülkede yeni üreticiyle açılan
  ürün; renk, beden, desen ya da başka üretici sayılmaz.
Veri yerel günlük işten, yalnız toplam: ay × katalog ürünü adedi (katalog_urun_aylik). 2027'de
ilk kez satılan ürün aday olarak katalog_yeni'ye düşer; sayılması için yönetici onaylar.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pusula.config import get_org_id
from pusula.mentor_prim import SENARYO, TOTAL, dotted, month_days, month_key, month_units, pace, scenario_progress
from pusula.panel_data import connect

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS katalog_urun_aylik (
    org_id      text NOT NULL DEFAULT 'rexven',
    month       date NOT NULL,
    product_id  integer NOT NULL,
    name        text,
    urun        integer NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, month, product_id)
);
ALTER TABLE katalog_urun_aylik ENABLE ROW LEVEL SECURITY;
CREATE TABLE IF NOT EXISTS katalog_yeni (
    org_id       text NOT NULL DEFAULT 'rexven',
    product_id   integer NOT NULL,
    name         text,
    ilk_gun      date NOT NULL,
    durum        text NOT NULL DEFAULT 'aday' CHECK (durum IN ('aday', 'onayli', 'red')),
    tur          text CHECK (tur IN ('tip', 'ulke')),
    notes        text,
    decided_by   text,
    decided_at   timestamptz,
    PRIMARY KEY (org_id, product_id)
);
ALTER TABLE katalog_yeni ENABLE ROW LEVEL SECURITY;
"""

KISI = "6847331000013430001"  # Talha Kuz, Zoho kullanıcı numarası (reps)
UNVAN = "Katalog ve tedarik geliştirme"
ORAN = (0.007, 0.01, 0.013)
YENI_USD = 0.10
YENI_AY = 12
YENI_BASLANGIC = date(2027, 1, 1)
TOP = 15
TREND_MONTHS = 6


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def counts_in(month: date, ilk_gun: date) -> bool:
    """Yeni ürün bu ay sayılır mı: kataloğa girdiği aydan başlayıp 12 ay."""
    first = month.replace(day=1)
    return ilk_gun.replace(day=1) <= first < add_months(ilk_gun.replace(day=1), YENI_AY)


def new_part(rows: list[dict[str, Any]], month: date, units: dict[int, int]) -> tuple[int, list[dict[str, Any]]]:
    """Saf: onaylı ve süresi içindeki yeni ürünlerin bu ayki satışı; her ürünün satırı."""
    total = 0
    out = []
    for r in rows:
        u = units.get(r["product_id"], 0)
        active = r["durum"] == "onayli" and counts_in(month, r["ilk_gun"])
        if active:
            total += u
        out.append({**r, "bu_ay": u, "sayilir": active, "bitis": add_months(r["ilk_gun"].replace(day=1), YENI_AY)})
    return total, out


def load_katalog(month: date, now: datetime, asof: date | None = None) -> dict[str, Any]:
    first = month.replace(day=1)
    days = month_days(first)
    last_day = first.replace(day=days)
    org = get_org_id()
    with connect() as conn:
        ensure_schema(conn)
        veri_sonu, totals = month_units(conn, first, min(last_day, asof or last_day))
        name = conn.execute("SELECT full_name FROM reps WHERE org_id = %s AND rep_id = %s", (org, KISI)).fetchone()
        products = conn.execute(
            "SELECT product_id, name, urun FROM katalog_urun_aylik WHERE org_id = %s AND month = %s ORDER BY urun DESC",
            (org, first),
        ).fetchall()
        news = [
            {"product_id": int(r[0]), "name": r[1], "ilk_gun": r[2], "durum": r[3], "tur": r[4], "notes": r[5]}
            for r in conn.execute(
                "SELECT product_id, name, ilk_gun, durum, tur, notes FROM katalog_yeni WHERE org_id = %s ORDER BY ilk_gun DESC, name",
                (org,),
            ).fetchall()
        ]
        trend_from = add_months(first, -(TREND_MONTHS - 1))
        trend = conn.execute(
            """
            SELECT m, sum(u)::int, max(c)::int FROM (
                SELECT date_trunc('month', day)::date AS m, urun AS u, 0 AS c FROM mentor_urun_gunluk
                WHERE org_id = %(org)s AND owner = %(total)s AND day >= %(lo)s AND day <= %(hi)s
                UNION ALL
                SELECT month, 0, count(*) FROM katalog_urun_aylik
                WHERE org_id = %(org)s AND month >= %(lo)s AND month <= %(hi)s AND urun > 0 GROUP BY month
            ) x GROUP BY m ORDER BY m
            """,
            {"org": org, "total": TOTAL, "lo": trend_from, "hi": last_day},
        ).fetchall()
    elapsed = (veri_sonu - first).days + 1 if veri_sonu else 0
    p = pace(elapsed, days)
    team = scenario_progress(total=totals.get(TOTAL, 0), hedef=SENARYO.get(month_key(first)), rates=ORAN, elapsed=elapsed, days=days)
    units = {int(r[0]): int(r[2]) for r in products}
    yeni_urun, yeni = new_part(news, first, units)
    p1 = round(team["toplam"] * team["oran"], 2) if team["oran"] is not None else None
    p1_f = round(team["tahmin"] * team["tahmin_oran"], 2) if team["tahmin_oran"] is not None else None
    p2, p2_f = round(yeni_urun * YENI_USD, 2), round(yeni_urun * p * YENI_USD, 2)
    prim = round((p1 or 0) + p2, 2) if p1 is not None or p2 else None
    return {
        "month": first.isoformat(),
        "kisi": name[0] if name else None,
        "unvan": UNVAN,
        "currency": "USD",
        "dayanak": f"Rexven {dotted(team['toplam'])} ürün" + (f" + {yeni_urun} yeni ürün satışı" if yeni_urun else ""),
        "available": elapsed > 0,
        "veri_sonu": veri_sonu.isoformat() if veri_sonu else None,
        "kapandi": bool(veri_sonu and veri_sonu >= last_day),
        "gecen_gun": elapsed,
        "ay_gunu": days,
        "oranlar": list(ORAN),
        "yeni_oran": YENI_USD,
        "team": team,
        "parca1": {"prim": p1, "tahmin_prim": p1_f, "olursa": [round(team["tahmin"] * r, 2) for r in ORAN] if team["hedef"] else None},
        "parca2": {"urun": yeni_urun, "prim": p2, "tahmin_prim": p2_f},
        "prim": prim,
        "tahmin_prim": round((p1_f or 0) + p2_f, 2) if p1_f is not None or p2_f else None,
        "urunler": {
            "cesit": sum(1 for r in products if r[2] > 0),
            "top": [{"product_id": int(r[0]), "name": r[1], "urun": int(r[2])} for r in products[:TOP]],
        },
        "yeni": yeni,
        "trend": [{"month": r[0].isoformat(), "urun": r[1], "cesit": r[2]} for r in trend],
    }


def decide(product_id: int, durum: str, tur: str | None, notes: str | None, by: str) -> bool:
    """Yeni ürün adayına karar: onayli / red / aday (geri al). Kayıt yoksa False."""
    if durum not in ("aday", "onayli", "red") or tur not in (None, "tip", "ulke"):
        raise ValueError("Geçersiz karar")
    with connect() as conn:
        ensure_schema(conn)
        cur = conn.execute(
            """
            UPDATE katalog_yeni SET durum = %s, tur = %s, notes = %s,
                decided_by = CASE WHEN %s = 'aday' THEN NULL ELSE %s END,
                decided_at = CASE WHEN %s = 'aday' THEN NULL ELSE now() END
            WHERE org_id = %s AND product_id = %s
            """,
            (durum, tur, notes, durum, by, durum, get_org_id(), product_id),
        )
        conn.commit()
        return cur.rowcount > 0
