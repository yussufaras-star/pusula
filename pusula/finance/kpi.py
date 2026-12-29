"""2027 KPI primi: satışta 2026 prim kontrolü ve kademe önerisi, mentorlarda KPI önerisi.

Satış 2026 kuralı (pusula.commission): ay içinde kazanılan Premium / Plus adedine
göre oran (25 altı %2,5 · 25–29 %3 · 30+ %5) × o ay kazanılan tüm satışların cirosu.
Ödenen prim fin_comp_history (satis_prim, TL) ile ay ay karşılaştırılır.

Öneri (9 Aralık 2026): 2026'da kimse 25 adede ulaşmadı (aylık medyan 10, en yüksek
22), kademe hiç çalışmadı ve prim düz %2,5 komisyona döndü. Amaç ekibi yukarı çekmek:
üç kademe, ortanca ay (10) eşiği, ekibin bildiği %5 18 adette geri gelir.
Karar (29 Aralık 2026): üç kademe, 10 altı %1 · 10–17 %3 · 18+ %5 (27 Aralık'taki dört kademenin yerine).

Mentor: atama mağaza bazında (Zoho Stores, pusula.ingest.crm_stores). Mentor başına
mağaza, ücretli paket, siparişli mağaza ve sipariş artışı bugünkü değer olarak gösterilir.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Any

import psycopg

from pusula.commission import COUNTED_PACKAGES, TIERS_2027, rate_for
from pusula.config import get_org_id
from pusula.sifir_satis import WON_STAGE

# 2027 kuralı (29 Aralık 2026 kararı, pusula.commission.TIERS_2027).
PROPOSED_TIERS: tuple[tuple[int, float], ...] = TIERS_2027

# Mentor KPI önerisi: çeyreklik ödeme, hedef prim maaşın %15'i, tavan %25.
# Ölçü birimi mağaza: Zoho Stores'ta her mağazanın mentoru "Store Growth Owner".
MENTOR_KPIS: list[dict[str, Any]] = [
    {
        "key": "buyume",
        "name": "Mağazası büyüyor",
        "weight": 0.4,
        "measure": "Mentorun mağazalarından çeyrekte sipariş sayısı artanların payı",
        "target": "%80",
        "source": "Zoho Stores “Orders”, günlük kayıt (9 Aralık 2026'dan beri)",
    },
    {
        "key": "ucretli",
        "name": "Mağazası ücretli pakette kalıyor",
        "weight": 0.3,
        "measure": "Aboneliği çeyrekte dolan mağazalardan paketi Premium / Plus / Elite kalanların payı",
        "target": "ekip ortalaması + 5 puan",
        "source": "Zoho Stores “Paket” ve “Abonelik Bitiş”",
    },
    {
        "key": "gorusme",
        "name": "Görüşme düzeni",
        "weight": 0.15,
        "measure": "Ücretli mağaza başına ayda en az bir mentor görüşmesi",
        "target": "mağazaların %90'ı",
        "source": "Zoho Stores “Tamamlanan Meet” (mentor doldurur) / Bookings",
    },
    {
        "key": "memnuniyet",
        "name": "Memnuniyet",
        "weight": 0.15,
        "measure": "Görüşme sonrası 1–5 puan ortalaması; iade / şikâyet varsa o mağaza sayılmaz",
        "target": "4,5",
        "source": "görüşme sonrası anket (kurulacak)",
    },
]
ACTIVE_PACKAGES = ("premium", "plus", "elite")


def tier_rate(tiers: tuple[tuple[int, float], ...], count: float) -> float:
    n = int(count)
    return next(rate for floor, rate in tiers if n >= floor)


def sales_audit(
    sales: list[dict[str, Any]],
    paid: dict[tuple[str, date], float],
    salary: dict[str, float],
) -> dict[str, Any]:
    """Saf: temsilci-ay satışları (person, month, counted, ciro) → kural, ödenen ve öneri."""
    months = []
    for s in sorted(sales, key=lambda r: (r["person"], r["month"])):
        rule_rate = rate_for(s["counted"])
        new_rate = tier_rate(PROPOSED_TIERS, s["counted"])
        rule = rule_rate / 100 * s["ciro"]
        got = paid.get((s["person"], s["month"]))
        months.append(
            {
                **s,
                "rule_rate": rule_rate,
                "rule": round(rule, 2),
                "paid": got,
                "diff": round(got - rule, 2) if got is not None else None,
                "new_rate": new_rate,
                "new": round(new_rate / 100 * s["ciro"], 2),
            }
        )
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in months:
        by[m["person"]].append(m)
    people = []
    for person, rows in by.items():
        n = len(rows)
        paid_rows = [r for r in rows if r["paid"] is not None]
        rule_avg = sum(r["rule"] for r in rows) / n
        new_avg = sum(r["new"] for r in rows) / n
        pay = salary.get(person)
        people.append(
            {
                "person": person,
                "months": n,
                "counted_avg": round(sum(r["counted"] for r in rows) / n, 1),
                "counted_max": max(r["counted"] for r in rows),
                "ciro_avg": round(sum(r["ciro"] for r in rows) / n, 2),
                "rule_avg": round(rule_avg, 2),
                "new_avg": round(new_avg, 2),
                "paid_months": len(paid_rows),
                "paid_diff": round(sum(r["diff"] for r in paid_rows), 2),
                "salary": pay,
                "rule_share": round(rule_avg / pay, 4) if pay else None,
                "new_share": round(new_avg / pay, 4) if pay else None,
            }
        )
    people.sort(key=lambda r: -r["ciro_avg"])
    counts = [m["counted"] for m in months]
    paid_rows = [m for m in months if m["paid"] is not None]
    rule_total = sum(m["rule"] for m in months)
    return {
        "months": months,
        "people": people,
        "rule_tiers": [{"from": 30, "rate": 5.0}, {"from": 25, "rate": 3.0}, {"from": 0, "rate": 2.5}],
        "new_tiers": [{"from": f, "rate": r} for f, r in PROPOSED_TIERS],
        "totals": {
            "counted_median": median(counts) if counts else None,
            "counted_max": max(counts) if counts else None,
            "top_tier_months": sum(1 for c in counts if c >= 25),
            "rule_total": round(rule_total, 2),
            "new_total": round(sum(m["new"] for m in months), 2),
            "new_change": round(sum(m["new"] for m in months) / rule_total - 1, 4) if rule_total else None,
            "paid_total": round(sum(m["paid"] for m in paid_rows), 2),
            "paid_rule_total": round(sum(m["rule"] for m in paid_rows), 2),
            "paid_months": len(paid_rows),
            "unpaid_months": len(months) - len(paid_rows),
        },
    }


def load_sales(conn: psycopg.Connection, people: list[str], since: date, until: date) -> list[dict[str, Any]]:
    """Kişi-ay: kazanılan Premium / Plus adedi ve tüm ciro (TL)."""
    if not people:
        return []
    rows = conn.execute(
        """
        SELECT r.full_name,
               date_trunc('month', coalesce(d.closing_date, (d.created_at AT TIME ZONE 'Europe/Istanbul')::date))::date,
               count(*) FILTER (WHERE d.package = ANY(%s))::int,
               coalesce(sum(d.amount), 0)::float
        FROM deal_packages d
        JOIN reps r ON r.rep_id = d.owner_rep_id AND r.org_id = d.org_id
        WHERE d.org_id = %s AND d.stage = %s AND r.full_name = ANY(%s)
          AND coalesce(d.closing_date, (d.created_at AT TIME ZONE 'Europe/Istanbul')::date) BETWEEN %s AND %s
        GROUP BY 1, 2
        """,
        (list(COUNTED_PACKAGES), get_org_id(), WON_STAGE, people, since, until),
    ).fetchall()
    return [{"person": str(r[0]), "month": r[1], "counted": int(r[2]), "ciro": float(r[3])} for r in rows]


def mentor_baseline(conn: psycopg.Connection, mentors: list[str]) -> dict[str, Any]:
    """Zoho Stores: mentor (Store Growth Owner) başına mağaza, ücretli paket, siparişli
    mağaza, ortanca sipariş, görüşme kaydı ve (günlük kayıt yeterince eskiyse) 30 günlük
    sipariş artışı. Mentor biriminde olmayan sahipler de gösterilir."""
    exists = conn.execute("SELECT to_regclass('crm_stores')").fetchone()
    if not exists or not exists[0]:
        return {"kpis": MENTOR_KPIS, "mentors": [], "stores_total": 0, "target_share": 0.15, "cap_share": 0.25}
    org = get_org_id()
    rows = conn.execute(
        """
        WITH base AS (
            SELECT max(day) AS d FROM crm_store_daily
            WHERE org_id = %s AND day <= (now() AT TIME ZONE 'Europe/Istanbul')::date - 30
        ),
        grow AS (
            SELECT s.store_id, s.orders - d.orders AS delta
            FROM crm_stores s
            JOIN crm_store_daily d ON d.org_id = s.org_id AND d.store_id = s.store_id AND d.day = (SELECT d FROM base)
            WHERE s.org_id = %s
        )
        SELECT coalesce(s.owner_name, '—'),
               count(*)::int,
               count(*) FILTER (WHERE lower(coalesce(s.paket, '')) = ANY(%s))::int,
               count(*) FILTER (WHERE coalesce(s.orders, 0) > 0)::int,
               coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY coalesce(s.orders, 0)), 0)::float,
               coalesce(sum(s.meet), 0)::int,
               count(g.store_id)::int,
               count(*) FILTER (WHERE g.delta > 0)::int
        FROM crm_stores s LEFT JOIN grow g ON g.store_id = s.store_id
        WHERE s.org_id = %s
        GROUP BY 1
        """,
        (org, org, list(ACTIVE_PACKAGES), org),
    ).fetchall()
    team = set(mentors)
    out = []
    for owner, n, paid, ordered, med, meet, measured, grew in rows:
        out.append(
            {
                "person": owner,
                "mentor": owner in team,
                "stores": n,
                "paid": round(paid / n, 4) if n else None,
                "ordered": round(ordered / n, 4) if n else None,
                "orders_median": med,
                "meet": meet,
                "grew_30d": round(grew / measured, 4) if measured else None,
            }
        )
    for m in team - {r["person"] for r in out}:
        out.append({"person": m, "mentor": True, "stores": 0, "paid": None, "ordered": None, "orders_median": 0, "meet": 0, "grew_30d": None})
    out.sort(key=lambda r: (not r["mentor"], -r["stores"]))
    return {
        "kpis": MENTOR_KPIS,
        "mentors": out,
        "stores_total": sum(r["stores"] for r in out),
        "target_share": 0.15,
        "cap_share": 0.25,
    }


def kpi_view(conn: psycopg.Connection, lines: list[Any], history: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """Pusula için: satış ekibinin geçen yıl başından geçen ay sonuna kadarki primi + mentor KPI'ları."""
    active = [x for x in lines if x.active]
    sellers = sorted({x.person for x in active if x.unit == "Satış"})
    mentors = sorted({x.person for x in active if x.unit == "Mentor"})
    salary: dict[str, float] = defaultdict(float)
    for x in active:
        if x.unit == "Satış" and x.currency == "TRY":
            salary[x.person] += float(x.amount) + float(x.meal)  # multinet dahil
    paid = {
        (r["person"], r["month"]): r["amount"]
        for r in history
        if r["kind"] == "satis_prim" and r["currency"] == "TRY"
    }
    since = date(today.year, 1, 1)
    until = date(today.year, today.month, 1) - timedelta(days=1)
    audit = sales_audit(load_sales(conn, sellers, since, until), paid, dict(salary))
    return {"sales": {**audit, "since": since, "until": until}, "mentor": mentor_baseline(conn, mentors)}
