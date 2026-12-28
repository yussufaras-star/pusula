"""Mentor KPI'ları: mentorun mağazaları büyüyor mu, ücretli paket kalıyor mu.

Kaynak Zoho Stores (crm_stores, günlük crm_store_daily; 9 Aralık 2026'dan beri). Pencere son 28 gün
(kayıt daha kısaysa ilk günden). Zoho'daki sipariş sayısı mağazanın toplamıdır ve haftada bir
güncellenir; dönemdeki sipariş iki günün farkı.
- Ücretli: Premium, Elite, Plus. Paket churn'ü: dönem başında ücretliyken bugün ücretsiz (Freemium,
  Free ya da boş) olan mağaza, dönem başındaki mentoruna yazılır; oran = düşen / dönem başı ücretli.
- Eşik altı: bugün ücretli olup dönemde eşikten az sipariş alan mağaza (eşik 28 gün için yazılır,
  kısa pencerede gün payıyla küçülür). Siparişsiz: hiç sipariş almayan ücretli mağaza.
- Ürün: bu ay mentorun mağazalarından çıkan Rexven ürünü (pusula.mentor_prim, yerel işin toplamı).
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


def rollup(rows: list[tuple[Any, ...]], names: list[str], limit: float) -> dict[str, dict[str, Any]]:
    """Saf: mağaza satırları (store_id, ad, eski sahip, sahip, eski paket, paket, eski sipariş, sipariş,
    abonelik bitişi) → mentor başına KPI ve mağaza listeleri."""
    out = {
        n: {"magaza": 0, "ucretli": 0, "baslangic_ucretli": 0, "siparis": 0, "esik_alti": [], "siparissiz": 0, "dusen": [], "yukselen": 0}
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
    return out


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
    days = (end - start).days
    limit = scaled(esik, days)
    kpis = rollup(rows, names, limit)
    out = []
    for rep_id, (name, _) in mentors.items():
        k = kpis[name]
        urun = units.get(name, 0)
        out.append(
            {
                "rep_id": rep_id,
                "name": name,
                **{key: v for key, v in k.items() if key not in ("esik_alti", "dusen")},
                "esik_alti_sayi": len(k["esik_alti"]),
                "dusen_sayi": len(k["dusen"]),
                "urun": urun,
                "urun_magaza": round(urun / k["magaza"], 1) if k["magaza"] else None,
                "esik_alti": k["esik_alti"],
                "dusen": k["dusen"],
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
        },
        "mentors": out,
    }
