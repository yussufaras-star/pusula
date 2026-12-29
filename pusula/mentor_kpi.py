"""Mentor KPI'ları: mentorun mağazaları büyüyor mu, ücretli paket kalıyor mu.

Kaynak Zoho Stores (crm_stores, günlük crm_store_daily; 9 Aralık 2026'dan beri). Pencere son 28 gün
(kayıt daha kısaysa ilk günden). Zoho'daki sipariş sayısı mağazanın toplamıdır ve haftada bir
güncellenir; dönemdeki sipariş iki günün farkı.
- Ücretli: Premium, Elite, Plus. Paket churn'ü: dönem başında ücretliyken bugün ücretsiz (Freemium,
  Free ya da boş) olan mağaza, dönem başındaki mentoruna yazılır; oran = düşen / dönem başı ücretli.
- Eşik altı: bugün ücretli olup dönemde eşikten az sipariş alan mağaza (eşik 28 gün için yazılır,
  kısa pencerede gün payıyla küçülür). Siparişsiz: hiç sipariş almayan ücretli mağaza.
- Ürün: bu ay mentorun mağazalarından çıkan Rexven ürünü (pusula.mentor_prim, yerel işin toplamı).
- Aranacaklar: mentorun bugün arayacağı mağazalar, sebebiyle: aboneliği 14 gün içinde biten ücretli,
  dönemde ücretsize düşen (geri kazan), dönemde hiç sipariş almayan ücretli. Aynı mağaza bir kez.
- Gidişat: mentor başına ücretli mağaza sayısı haftalık (kaydın ilk gününden bugüne).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.mentor_prim import load_mentors, month_units
from pusula.panel_data import connect

PAID = frozenset({"Premium", "Elite", "Plus"})
WINDOW = 28
ESIK = 30  # 28 günde sipariş, günde ~1
ESIKLER = (0, 30, 100)
RENEW_DAYS = 14  # aboneliği bu kadar gün içinde biten ücretli mağaza aranır
AY = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")

ROWS_SQL = """
SELECT b.store_id, s.name, a.owner_name, b.owner_name, a.paket, b.paket, a.orders, b.orders, s.abonelik_bit
FROM crm_store_daily b
JOIN crm_stores s ON s.org_id = b.org_id AND s.store_id = b.store_id
LEFT JOIN crm_store_daily a ON a.org_id = b.org_id AND a.store_id = b.store_id AND a.day = %(start)s
WHERE b.org_id = %(org)s AND b.day = %(end)s
"""


def paid(paket: str | None) -> bool:
    return paket in PAID


def scaled(esik: int, days: int) -> float:
    """28 günlük eşiğin pencereye düşen payı."""
    return esik * min(days, WINDOW) / WINDOW


def rollup(rows: list[tuple[Any, ...]], names: list[str], limit: float, today: date | None = None) -> dict[str, dict[str, Any]]:
    """Saf: mağaza satırları (store_id, ad, eski sahip, sahip, eski paket, paket, eski sipariş, sipariş,
    abonelik bitişi) → mentor başına KPI ve mağaza listeleri. today verilirse aboneliği yakında bitenler."""
    out = {
        n: {"magaza": 0, "ucretli": 0, "baslangic_ucretli": 0, "siparis": 0, "esik_alti": [], "siparissiz": 0, "dusen": [], "yukselen": 0, "bitiyor": []}
        for n in names
    }
    for store_id, name, old_owner, owner, old_paket, paket, old_orders, orders, bitis in rows:
        grew = max((orders or 0) - (old_orders or 0), 0) if old_orders is not None else None
        store = {"store_id": store_id, "name": name, "paket": paket, "eski_paket": old_paket, "siparis": grew, "abonelik_bit": bitis}
        if owner in out:
            m = out[owner]
            m["magaza"] += 1
            m["siparis"] += grew or 0
            if paid(paket):
                m["ucretli"] += 1
                if today and bitis and today <= bitis <= today + timedelta(days=RENEW_DAYS):
                    m["bitiyor"].append(store)
                if grew is not None and grew < limit:
                    m["esik_alti"].append(store)
                    if grew == 0:
                        m["siparissiz"] += 1
            if old_paket is not None and not paid(old_paket) and paid(paket):
                m["yukselen"] += 1
        # Churn dönem başındaki mentora: mağaza düştükten sonra devredilmiş olabilir.
        if old_owner in out and paid(old_paket):
            out[old_owner]["baslangic_ucretli"] += 1
            if not paid(paket):
                out[old_owner]["dusen"].append(store)
    for m in out.values():
        m["churn"] = round(len(m["dusen"]) / m["baslangic_ucretli"] * 100, 1) if m["baslangic_ucretli"] else None
        m["esik_alti"].sort(key=lambda s: (s["siparis"], s["name"] or ""))
        m["bitiyor"].sort(key=lambda s: (s["abonelik_bit"], s["name"] or ""))
    return out


def day_name(d: date) -> str:
    return f"{d.day} {AY[d.month - 1]}"


def call_list(k: dict[str, Any]) -> list[dict[str, Any]]:
    """Saf: mentorun arayacağı mağazalar, önem sırasıyla; aynı mağaza ilk sebebiyle bir kez."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(store: dict[str, Any], tur: str, neden: str) -> None:
        if store["store_id"] not in seen:
            seen.add(store["store_id"])
            out.append({"store_id": store["store_id"], "name": store["name"], "paket": store["paket"], "tur": tur, "neden": neden})

    for s in k["bitiyor"]:
        add(s, "bitiyor", f"{s['paket']}, abonelik bitişi {day_name(s['abonelik_bit'])}")
    for s in k["dusen"]:
        add(s, "dusen", f"{s['eski_paket']} → {s['paket'] or 'paketsiz'}: ücretsize düştü")
    for s in k["esik_alti"]:
        if s["siparis"] == 0:
            add(s, "siparissiz", f"{s['paket']}, dönemde hiç sipariş yok")
    return out


def trend_days(first: date, last: date) -> list[date]:
    """Saf: son günden geriye haftalık örnek günler (eskiden yeniye), ilk kayıt günü dahil değilse en eski hafta."""
    out, d = [], last
    while d >= first:
        out.append(d)
        d -= timedelta(days=7)
    return list(reversed(out))


def paid_trend(conn: Any, org: str, days: list[date], names: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Mentor başına örnek günlerde ücretli mağaza sayısı."""
    rows = conn.execute(
        """
        SELECT day, owner_name, count(*) FILTER (WHERE paket = ANY(%s))::int
        FROM crm_store_daily WHERE org_id = %s AND day = ANY(%s) AND owner_name = ANY(%s) GROUP BY 1, 2
        """,
        (sorted(PAID), org, days, names),
    ).fetchall()
    got = {(r[0], r[1]): r[2] for r in rows}
    return {n: [{"day": d, "ucretli": got.get((d, n), 0)} for d in days] for n in names}


def load_mentor_kpi(today: date, esik: int = ESIK) -> dict[str, Any]:
    org = get_org_id()
    with connect() as conn:
        mentors = load_mentors(conn)
        span = conn.execute("SELECT min(day), max(day) FROM crm_store_daily WHERE org_id = %s", (org,)).fetchone()
        if not span or span[1] is None:
            return {"available": False, "mentors": [], "esik": esik, "esikler": list(ESIKLER)}
        end = span[1]
        start = max(end - timedelta(days=WINDOW), span[0])
        rows = conn.execute(ROWS_SQL, {"org": org, "start": start, "end": end}).fetchall()
        first = today.replace(day=1)
        _, units = month_units(conn, first, today)
        names = [n for n, _ in mentors.values()]
        trend = paid_trend(conn, org, trend_days(span[0], end), names)
    days = (end - start).days
    limit = scaled(esik, days)
    kpis = rollup(rows, names, limit, today)
    out = []
    for rep_id, (name, _) in mentors.items():
        k = kpis[name]
        urun = units.get(name, 0)
        out.append(
            {
                "rep_id": rep_id,
                "name": name,
                **{key: v for key, v in k.items() if key not in ("esik_alti", "dusen", "bitiyor")},
                "esik_alti_sayi": len(k["esik_alti"]),
                "dusen_sayi": len(k["dusen"]),
                "urun": urun,
                "urun_magaza": round(urun / k["magaza"], 1) if k["magaza"] else None,
                "esik_alti": k["esik_alti"],
                "dusen": k["dusen"],
                "bitiyor_sayi": len(k["bitiyor"]),
                "aranacak": call_list(k),
                "trend": trend[name],
            }
        )
    out.sort(key=lambda m: -m["ucretli"])
    total_start = sum(m["baslangic_ucretli"] for m in out)
    total_drop = sum(m["dusen_sayi"] for m in out)
    return {
        "available": True,
        "baslangic": start,
        "bitis": end,
        "gun": days,
        "esik": esik,
        "esik_donem": round(limit, 1),
        "esikler": list(ESIKLER),
        "urun_ayi": first,
        "ekip": {
            "magaza": sum(m["magaza"] for m in out),
            "ucretli": sum(m["ucretli"] for m in out),
            "esik_alti": sum(m["esik_alti_sayi"] for m in out),
            "siparissiz": sum(m["siparissiz"] for m in out),
            "dusen": total_drop,
            "yukselen": sum(m["yukselen"] for m in out),
            "churn": round(total_drop / total_start * 100, 1) if total_start else None,
            "urun": sum(m["urun"] for m in out),
            "bitiyor": sum(m["bitiyor_sayi"] for m in out),
            "aranacak": sum(len(m["aranacak"]) for m in out),
        },
        "yenileme_gun": RENEW_DAYS,
        "mentors": out,
    }
