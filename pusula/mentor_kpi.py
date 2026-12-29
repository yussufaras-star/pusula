"""Mentor KPI'ları: mentorun mağazaları büyüyor mu, ücretli paket kalıyor mu.

Kaynak Zoho Stores (crm_stores, günlük crm_store_daily; 9 Aralık 2026'dan beri). Pencere son 28 gün
(kayıt daha kısaysa ilk günden). Zoho'daki sipariş sayısı mağazanın toplamıdır ve haftada bir
güncellenir; dönemdeki sipariş iki günün farkı.
- Churn şirketin tanımıyla (pusula.churn, yönetici 29 Aralık): müşteri bazında, vadesi dolan abonelikler;
  vadeye kadar yenilemeyen kaybedildi (ücretsize düştü / tamamen gitti). Ölçüm Ekim 2026'dan, kapanmış
  aylar. Müşteri mağazalarının sahibi olan mentora yazılır (Zoho Stores, bugünkü sahip; mağaza kaydı
  olmayan müşteri "mentorsuz").
- Ücretli: Premium, Elite, Plus. Ücretsize düşen: dönem başında ücretliyken bugün ücretsiz (Freemium,
  Free ya da boş) olan mağaza, dönem başındaki mentoruna yazılır; churn değil, erken uyarı.
- Eşik altı: bugün ücretli olup dönemde eşikten az sipariş alan mağaza (eşik 28 gün için yazılır,
  kısa pencerede gün payıyla küçülür). Siparişsiz: hiç sipariş almayan ücretli mağaza.
- Ürün: bu ay mentorun mağazalarından çıkan Rexven ürünü (pusula.mentor_prim, yerel işin toplamı).
- Gidişat: mentor başına ücretli mağaza sayısı haftalık (kaydın ilk gününden bugüne).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from pusula import churn
from pusula.config import get_org_id
from pusula.panel_ciro import month_first
from pusula.mentor_prim import load_mentors, month_units
from pusula.panel_data import connect

PAID = frozenset({"Premium", "Elite", "Plus"})
WINDOW = 28
ESIK = 30  # 28 günde sipariş, günde ~1
ESIKLER = (0, 30, 100)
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
        m["esik_alti"].sort(key=lambda s: (s["siparis"], s["name"] or ""))
    return out


def day_name(d: date) -> str:
    return f"{d.day} {AY[d.month - 1]}"


NO_MENTOR = "(mentorsuz)"


def churn_events(contacts: dict[str, dict[str, Any]], mentor_of: dict[str, str], today: date) -> dict[str, list[dict[str, Any]]]:
    """Saf: müşteri vade olayları mentor başına (pusula.churn.load_churn ile aynı kurallar: CRM öncesi
    müşterinin ilk CRM satışından kurulan vade sayılmaz, kaybedilenin bugünkü durumu)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for cid, info in contacts.items():
        bucket = out.setdefault(mentor_of.get(cid, NO_MENTOR), [])
        for i, e in enumerate(churn.contact_events(info, today)):
            if i == 0 and info.get("pre") and info["sales"]:
                continue
            if e["sonuc"] == "kaybedildi":
                e = {**e, "durum": churn.lost_state(info, e)}
            bucket.append(e)
    return out


def mentor_churn(events: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """Saf: kapanmış ölçüm aylarının churn'ü ve önümüzdeki 60 günde vadesi dolacak müşteri sayısı."""
    rows = [r for r in churn.monthly_churn(events, today, since=churn.MEASURE_START) if r["ay"] < month_first(today)]
    p = churn.period_churn(rows)
    soon = sum(1 for e in events if e["sonuc"] == "bekliyor" and (e["vade"] - today).days <= churn.UPCOMING_DAYS)
    return {
        "vadesi_dolan": p["yeniledi"] + p["kaybedildi"],
        "yeniledi": p["yeniledi"],
        "kaybedildi": p["kaybedildi"],
        "ucretsiz": p["ucretsiz"],
        "tamamen": p["tamamen"],
        "churn": p["churn"],
        "tam_churn": p["tam_churn"],
        "yaklasan": soon,
    }


def contact_mentors(conn: Any, org: str) -> dict[str, str]:
    """Müşteri → mentor: mağazalarının çoğunun sahibi (Zoho Stores)."""
    out: dict[str, str] = {}
    for cid, name, _ in conn.execute(
        """SELECT contact_id, owner_name, count(*) FROM crm_stores
           WHERE org_id = %s AND contact_id IS NOT NULL AND owner_name IS NOT NULL
           GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2""",
        (org,),
    ).fetchall():
        out.setdefault(str(cid), name)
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
        by_mentor = churn_events(churn.load_contacts(conn), contact_mentors(conn, org), today)
    days = (end - start).days
    limit = scaled(esik, days)
    kpis = rollup(rows, names, limit)
    churns = {n: mentor_churn(by_mentor.get(n, []), today) for n in names}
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
                "trend": trend[name],
                "churn": churns[name],
            }
        )
    out.sort(key=lambda m: -m["ucretli"])
    total_drop = sum(m["dusen_sayi"] for m in out)
    mentored = [e for n in names for e in by_mentor.get(n, [])]
    measured = [r["ay"] for r in churn.monthly_churn(mentored, today, since=churn.MEASURE_START) if r["ay"] < month_first(today) and r["yeniledi"] + r["kaybedildi"]]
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
            "urun": sum(m["urun"] for m in out),
            "churn": mentor_churn(mentored, today),
            "mentorsuz_churn": mentor_churn(by_mentor.get(NO_MENTOR, []), today),
        },
        "churn_donem": {"bas": measured[0] if measured else None, "bit": measured[-1] if measured else None},
        "mentors": out,
    }
