"""Mentorluk primi: mentorların mağazalarından çıkan Rexven ürünü × şirket senaryosunun oranı.

Kural (yönetici, 27–28 Aralık 2026):
- Ürün adedi Rexven veritabanından okunur; ham veri yöneticinin bilgisayarından çıkmaz. Yerel
  günlük iş (RexvenYerel/mentor_gunluk.py, 09:00) Pusula'ya yalnız toplamları yazar (yönetici,
  28 Aralık): gün × mentor ürün adedi ve Rexven toplamı (mentor_urun_gunluk), ay × katalog ürünü
  adedi (katalog_urun_aylik). Mağaza, satıcı ve sipariş ayrıntısı yazılmaz.
- Her ürün o gün mağaza kimdeyse ona sayılır (Zoho Stores, crm_store_daily; yerel iş eşler).
- Kademe Rexven'in o ayki toplam ürününe göre, Mehmet Tek'in 2027 senaryoları (Kötü, Orta, İyi).
  Dört kademe (yönetici, 28 Aralık): Kötü'ye ulaşamayan ay Çok kötü 0,01 $ · Kötü 0,02 $ · Orta 0,03 $ ·
  İyi 0,04 $.
- Prim = mentorun o ayki ürünü × oran. Alt sınır ve tavan yok.
- Tahmin: verinin olduğu son güne kadarki günlük hız × ayın gün sayısı.
- Mesaj Pusula'dan gitmez: mentor grubuna özet yerel işten, yalnız yönetici isteyince.
Katalog ve tedarik geliştirme primi pusula.katalog, Re-Co primi pusula.reco_prim.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.panel_data import connect

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mentor_prim_mentors (
    org_id  text NOT NULL DEFAULT 'rexven',
    rep_id  text NOT NULL,
    PRIMARY KEY (org_id, rep_id)
);
ALTER TABLE mentor_prim_mentors ENABLE ROW LEVEL SECURITY;
CREATE TABLE IF NOT EXISTS mentor_urun_gunluk (
    org_id      text NOT NULL DEFAULT 'rexven',
    day         date NOT NULL,
    owner       text NOT NULL,
    urun        integer NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, day, owner)
);
ALTER TABLE mentor_urun_gunluk ENABLE ROW LEVEL SECURITY;
"""
# mentor_urun_gunluk.owner: mentorun adı (reps.full_name) ya da Rexven toplamı.
TOTAL = "*"

# Mehmet Tek'in 2027 projeksiyonu, aylık ürün (Shopify dahil), bine yuvarlı: (Kötü, Orta, İyi).
SENARYO: dict[str, tuple[int, int, int]] = {
    "2027-01": (69000, 90000, 105000), "2027-02": (66000, 86000, 100000), "2027-03": (73000, 95000, 112000),
    "2027-04": (68000, 89000, 106000), "2027-05": (81000, 105000, 127000), "2027-06": (115000, 149000, 180000),
    "2027-07": (82000, 106000, 130000), "2027-08": (95000, 122000, 151000), "2027-09": (101000, 129000, 162000),
    "2027-10": (98000, 125000, 159000), "2027-11": (163000, 209000, 267000), "2027-12": (200000, 253000, 327000),
}
ORAN = (0.01, 0.02, 0.03, 0.04)
# Kademe adları alttan üste; üç oranlı senaryoda (Re-Co) Çok kötü yok.
AD = ("Çok kötü", "Kötü", "Orta", "İyi")
# Canlı sekmesinde günlük tablo.
LIVE_DAYS = 14


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


def load_mentors(conn: Any) -> dict[str, tuple[str, str]]:
    """rep_id → (ad, e-posta)."""
    ensure_schema(conn)
    rows = conn.execute(
        """
        SELECT m.rep_id, r.full_name, coalesce(r.email, '')
        FROM mentor_prim_mentors m JOIN reps r ON r.org_id = m.org_id AND r.rep_id = m.rep_id
        WHERE m.org_id = %s ORDER BY r.full_name
        """,
        (get_org_id(),),
    ).fetchall()
    return {str(r[0]): (str(r[1]), str(r[2]).strip()) for r in rows}


def dotted(v: float) -> str:
    """12345 → "12.345"."""
    return f"{round(v):,}".replace(",", ".")


def month_key(month: date) -> str:
    return month.strftime("%Y-%m")


def month_days(month: date) -> int:
    return calendar.monthrange(month.year, month.month)[1]


def levels(hedef: tuple[int, int, int], rates: tuple[float, ...]) -> tuple[tuple[int, ...], tuple[str, ...]]:
    """Saf: oran sayısına göre eşikler ve kademe adları. Dört oran: Kötü, Orta, İyi eşikleri;
    üç oran: Orta, İyi (Kötü eşiğin altı da Kötü)."""
    n = len(rates) - 1
    return tuple(hedef[-n:]), AD[-len(rates):]


def kademe(adet: float, hedef: tuple[int, int, int], rates: tuple[float, ...] = ORAN) -> int:
    """Kademe sırası (0 en alt). En alt eşiğe ulaşamayan ay en alt kademe (alt sınır yok)."""
    return sum(1 for e in levels(hedef, rates)[0] if adet >= e)


def pace(elapsed: int, days: int) -> float:
    """Ay sonu tahmini çarpanı: geçen günün hızıyla ayın tamamı."""
    return days / elapsed if 0 < elapsed < days else 1.0


def scenario_progress(*, total: float, hedef: tuple[int, int, int] | None, rates: tuple[float, ...], elapsed: int, days: int) -> dict[str, Any]:
    """Saf: toplama göre senaryo, oran, ay sonu tahmini ve bir üst senaryo için kalan."""
    f_total = total * pace(elapsed, days)
    out: dict[str, Any] = {
        "toplam": round(total),
        "tahmin": round(f_total),
        "hedef": None,
        "kademe": None,
        "oran": None,
        "tahmin_kademe": None,
        "tahmin_oran": None,
        "sonraki": None,
        "adlar": list(AD[-len(rates):]),
        "esikler": None,
    }
    if not hedef:
        return out
    esikler, adlar = levels(hedef, rates)
    k, fk = kademe(total, hedef, rates), kademe(f_total, hedef, rates)
    out.update(
        hedef={"kotu": hedef[0], "orta": hedef[1], "iyi": hedef[2]},
        esikler=list(esikler),
        kademe=k,
        oran=rates[k],
        tahmin_kademe=fk,
        tahmin_oran=rates[fk],
    )
    # Bir üst senaryo tahmine göre: tahmin zaten oradaysa bir üstü.
    if fk < len(esikler):
        esik = esikler[fk]
        need = max(esik - total, 0)
        remaining = days - elapsed
        out["sonraki"] = {
            "ad": adlar[fk + 1],
            "esik": esik,
            "oran": rates[fk + 1],
            "kalan": round(need),
            "gunluk_gereken": round(need / remaining) if remaining > 0 else None,
        }
    return out


def mentor_progress(*, urun: int, team: dict[str, Any], mentor_total: int, elapsed: int, days: int) -> dict[str, Any]:
    """Saf: mentorun primi (kendi ürünü × senaryo oranı), tahmini ve her senaryoda ne olurdu."""
    f_urun = urun * pace(elapsed, days)
    rate, f_rate = team["oran"], team["tahmin_oran"]
    return {
        "urun": urun,
        "pay": round(urun / mentor_total * 100, 1) if mentor_total else 0.0,
        "prim": round(urun * rate, 2) if rate is not None else None,
        "tahmin_urun": round(f_urun),
        "tahmin_prim": round(f_urun * f_rate, 2) if f_rate is not None else None,
        "olursa": [round(f_urun * r, 2) for r in ORAN] if team["hedef"] else None,
    }


def month_units(conn: Any, first: date, until: date) -> tuple[date | None, dict[str, int]]:
    """Ayın ilk gününden `until`e kadar sahip başına ürün; verinin olduğu son gün (Rexven toplamına göre)."""
    ensure_schema(conn)
    rows = conn.execute(
        "SELECT day, owner, urun FROM mentor_urun_gunluk WHERE org_id = %s AND day BETWEEN %s AND %s",
        (get_org_id(), first, until),
    ).fetchall()
    totals: dict[str, int] = defaultdict(int)
    last = None
    for day, owner, urun in rows:
        totals[str(owner)] += int(urun)
        if owner == TOTAL and (last is None or day > last):
            last = day
    return last, dict(totals)


def daily_series(rows: list[tuple[date, str, int]], names: list[str]) -> list[dict[str, Any]]:
    """Saf: gün gün Rexven toplamı ve mentor başına ürün, en yeni gün önce."""
    by_day: dict[date, dict[str, int]] = defaultdict(dict)
    for day, owner, urun in rows:
        by_day[day][str(owner)] = int(urun)
    return [
        {"day": d, "rexven": v.get(TOTAL, 0), "mentorlar": {n: v.get(n, 0) for n in names}}
        for d, v in sorted(by_day.items(), reverse=True)
    ]


def load_mentor_prim(month: date, now: datetime, asof: date | None = None) -> dict[str, Any]:
    """Ayın senaryosu, mentor başına ürün ve prim, son günlerin günlük tablosu.
    asof: o güne kadarki ürün (bilançodaki birikmiş prim)."""
    first = month.replace(day=1)
    days = month_days(first)
    last_day = first.replace(day=days)
    org = get_org_id()
    with connect() as conn:
        mentor_rows = load_mentors(conn)
        veri_sonu, totals = month_units(conn, first, min(last_day, asof or last_day))
        stores = dict(
            conn.execute("SELECT owner_name, count(*)::int FROM crm_stores WHERE org_id = %s GROUP BY 1", (org,)).fetchall()
        )
        live_end = veri_sonu or conn.execute(
            "SELECT max(day) FROM mentor_urun_gunluk WHERE org_id = %s AND owner = %s", (org, TOTAL)
        ).fetchone()[0]
        recent = (
            conn.execute(
                "SELECT day, owner, urun FROM mentor_urun_gunluk WHERE org_id = %s AND day > %s AND day <= %s",
                (org, live_end - timedelta(days=LIVE_DAYS), live_end),
            ).fetchall()
            if live_end
            else []
        )
    elapsed = (veri_sonu - first).days + 1 if veri_sonu else 0
    names = [name for name, _ in mentor_rows.values()]
    mentor_total = sum(totals.get(n, 0) for n in names)
    team = scenario_progress(total=totals.get(TOTAL, 0), hedef=SENARYO.get(month_key(first)), rates=ORAN, elapsed=elapsed, days=days)
    team.update(
        mentor_urun=mentor_total,
        havuz=round(mentor_total * team["oran"], 2) if team["oran"] is not None else None,
        tahmin_havuz=round(mentor_total * pace(elapsed, days) * team["tahmin_oran"], 2) if team["tahmin_oran"] is not None else None,
    )
    mentors = [
        {
            "rep_id": rep_id,
            "name": name,
            "magaza": stores.get(name, 0),
            **mentor_progress(urun=totals.get(name, 0), team=team, mentor_total=mentor_total, elapsed=elapsed, days=days),
        }
        for rep_id, (name, _) in mentor_rows.items()
    ]
    mentors.sort(key=lambda m: -m["urun"])
    return {
        "month": first.isoformat(),
        "available": elapsed > 0,
        "veri_sonu": veri_sonu.isoformat() if veri_sonu else None,
        "kapandi": bool(veri_sonu and veri_sonu >= last_day),
        "gecen_gun": elapsed,
        "ay_gunu": days,
        "oranlar": list(ORAN),
        "team": team,
        "mentors": mentors,
        "gunler": daily_series([(r[0], r[1], r[2]) for r in recent], [m["name"] for m in mentors]),
    }


def extra_prims(month: date, now: datetime, asof: date | None = None) -> list[dict[str, Any]]:
    """Mentorluk dışındaki aylık primler (maaş tablosu ve bilanço için): katalog ve tedarik geliştirme ($),
    Re-Co (TL). Okunamayan atlanır."""
    from pusula import katalog, reco_prim

    out = []
    for load in (katalog.load_katalog, reco_prim.load_reco_prim):
        try:
            row = load(month, now, asof=asof)
        except Exception:  # veri yoksa maaş tablosu yine kurulur
            continue
        if row.get("kisi") and row.get("prim") is not None:
            out.append({"name": row["kisi"], "rol": row["unvan"], "dayanak": row["dayanak"], "prim": row["prim"], "currency": row["currency"]})
    return out
