"""İş geliştirme (Talha Kuz, freelancer): unvan, aylık prim, katalog ve yeni ürünler.

Prim (yönetici, 28 Aralık 2026; tek seferlik prim yok):
- 1. parça: Rexven'in toplam ürünü × senaryo oranı, mentor oranının yaklaşık üçte
  biri: Çok kötü 0,0035 $ · Kötü 0,007 $ · Orta 0,01 $ · İyi 0,013 $. Kademe Rexven toplamından (yeni
  ürünler dahil; senaryo pusula.mentor_prim.SENARYO). Yeni ürün 1. parçada da sayılır (29 Aralık).
- 2. parça: yeni ürünlerin o ayki satışı × 0,09 $ (1. parçaya ek; Orta ayda toplam 0,10 $), kataloğa girdiği yılın sonuna kadar (yıl bitince
  eskir, 1. parçaya geçer; Q4 istisnası yok — son çeyrekte genelde ürün gelmiyor). Yeni ürün:
  1 Ocak 2027'den sonra kataloğa giren yeni ürün tipi ya da yeni ülkede yeni üreticiyle açılan
  ürün; renk, beden, desen ya da başka üretici sayılmaz.
Veri yerel günlük işten, yalnız toplam: ay × katalog ürünü adedi (katalog_urun_aylik). 2027'de
ilk kez satılan ürün aday olarak katalog_yeni'ye düşer; sayılması için yönetici onaylar. Yönetici satılan ürünler
listeninden de bir ürünü seçtiği aydan itibaren yeni ürün olarak ekleyebilir (add_new; ilk_gun = o ayın 1'i).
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
UNVAN = "İş geliştirme"
ORAN = (0.0035, 0.007, 0.01, 0.013)
YENI_USD = 0.09
YENI_BASLANGIC = date(2027, 1, 1)
TOP = 15
TREND_MONTHS = 6


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def new_until(ilk_gun: date) -> date:
    """Yeni ürünün sayıldığı son gün: kataloğa girdiği yılın 31 Aralık'ı."""
    return date(ilk_gun.year, 12, 31)


def counts_in(month: date, ilk_gun: date) -> bool:
    """Yeni ürün bu ay sayılır mı: kataloğa girdiği aydan yıl sonuna kadar."""
    first = month.replace(day=1)
    return ilk_gun.replace(day=1) <= first <= new_until(ilk_gun)


def new_part(rows: list[dict[str, Any]], month: date, units: dict[int, int]) -> tuple[int, list[dict[str, Any]]]:
    """Saf: onaylı ve süresi içindeki yeni ürünlerin bu ayki satışı; her ürünün satırı."""
    total = 0
    out = []
    for r in rows:
        u = units.get(r["product_id"], 0)
        active = r["durum"] == "onayli" and counts_in(month, r["ilk_gun"])
        if active:
            total += u
        out.append({**r, "bu_ay": u, "sayilir": active, "bitis": new_until(r["ilk_gun"])})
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
    # Yeni ürünler 1. parçada da sayılır, üstüne 2. parça.
    katalog_urun, katalog_f = team["toplam"], team["tahmin"]
    p1 = round(katalog_urun * team["oran"], 2) if team["oran"] is not None else None
    p1_f = round(katalog_f * team["tahmin_oran"], 2) if team["tahmin_oran"] is not None else None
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
        "parca1": {"prim": p1, "tahmin_prim": p1_f, "olursa": [round(katalog_f * r, 2) for r in ORAN] if team["hedef"] else None},
        "parca2": {"urun": yeni_urun, "prim": p2, "tahmin_prim": p2_f},
        "prim": prim,
        "tahmin_prim": round((p1_f or 0) + p2_f, 2) if p1_f is not None or p2_f else None,
        "urunler": {
            "cesit": sum(1 for r in products if r[2] > 0),
            "top": [{"product_id": int(r[0]), "name": r[1], "urun": int(r[2])} for r in products[:TOP]],
            # Aramada yeni ürün eklemek için ayın bütün ürünleri (yalnız ad + adet).
            "tum": [{"product_id": int(r[0]), "name": r[1], "urun": int(r[2])} for r in products],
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


def add_new(product_id: int, month: date, tur: str, by: str) -> bool:
    """Yönetici kararıyla yeni ürün: seçilen aydan yıl sonuna kadar sayılır. Ürün o ay satılmadıysa False."""
    first = month.replace(day=1)
    if tur not in ("tip", "ulke"):
        raise ValueError("Geçersiz tür")
    if first < YENI_BASLANGIC:
        raise ValueError("Yeni ürün 1 Ocak 2027'den itibaren eklenir")
    org = get_org_id()
    with connect() as conn:
        ensure_schema(conn)
        row = conn.execute(
            "SELECT name FROM katalog_urun_aylik WHERE org_id = %s AND month = %s AND product_id = %s", (org, first, product_id)
        ).fetchone()
        if not row:
            return False
        conn.execute(
            """
            INSERT INTO katalog_yeni (org_id, product_id, name, ilk_gun, durum, tur, decided_by, decided_at)
            VALUES (%s, %s, %s, %s, 'onayli', %s, %s, now())
            ON CONFLICT (org_id, product_id) DO UPDATE SET name = EXCLUDED.name, ilk_gun = EXCLUDED.ilk_gun, durum = 'onayli',
                tur = EXCLUDED.tur, decided_by = EXCLUDED.decided_by, decided_at = now()
            """,
            (org, product_id, row[0], first, tur, by),
        )
        conn.commit()
        return True
