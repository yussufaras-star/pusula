"""Yılın kesin maaş listesi ve o ayın ödeme tablosu (maaş + satış primi + mentor primi).

Maaşlar fin_salary_year tablosunda, karar tablosundaki (2027 Maaş Karar Tablosu,
"Döviz" sekmesi) haliyle durur: kişi, şirket, birim, kendi para biriminde aylık
tutar ve tablodaki $ karşılığı. Hesaplanmaz, elle yazılan tutardır.

Ay tablosu: maaş + o ayın primi. Satış primi TL (pusula.commission, iade düşümü
sonrası), takım yarışı bonusu TL (pusula.contest, ay bitince kazanan takıma), mentor
primi $ (pusula.mentor_prim, ürün × senaryo oranı), katalog ve tedarik geliştirme primi $
(pusula.katalog) ve Re-Co primi TL (pusula.reco_prim); kişinin maaş para birimine güncel
kurla çevrilir.
Prim maaşla aynı ödemede verilir. Ad eşleşmesi büyük/küçük harf ve boşluk
duyarsız; maaş listesinde bulunamayan prim ayrıca gösterilir.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from pusula.finance.fx import FxTable

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_salary_year (
    year        integer NOT NULL,
    person      text NOT NULL CHECK (length(person) BETWEEN 1 AND 120),
    company_id  text NOT NULL REFERENCES fin_companies (id),
    unit        text NOT NULL DEFAULT '',
    currency    text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    amount      numeric(18, 2) NOT NULL CHECK (amount >= 0),
    amount_usd  numeric(18, 2) NOT NULL CHECK (amount_usd >= 0),
    notes       text,
    sort        integer NOT NULL DEFAULT 0,
    PRIMARY KEY (year, person)
);
ALTER TABLE fin_salary_year ENABLE ROW LEVEL SECURITY;
"""


def ensure_schema(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT to_regclass('fin_salary_year')").fetchone()
    if row is None or row[0] is None:
        conn.execute(SCHEMA_SQL)


def load_year(conn: psycopg.Connection, year: int) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT person, company_id, unit, currency, amount::float, amount_usd::float, notes"
            " FROM fin_salary_year WHERE year = %s ORDER BY sort, person",
            (year,),
        )
        return cur.fetchall()


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _rate(fx: FxTable, currency: str) -> float:
    """1 birim = kaç $ (güncel)."""
    if currency == "USD":
        return 1.0
    rate = fx.rate(currency)
    if rate is None:
        fx.missing.add(currency)
        return 0.0
    return float(rate)


def _r(v: float) -> float:
    return round(v, 2)


def month_table(
    salaries: list[dict[str, Any]],
    sales: dict[str, Any] | None,
    mentors: dict[str, Any] | None,
    fx: FxTable,
    contest: dict[str, Any] | None = None,
    extras: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Saf: maaş listesi + o ayın primleri → ödeme tablosu ve prim tabloları."""
    by_key = {_key(s["person"]): s for s in salaries}
    sales_rows: list[dict[str, Any]] = []
    mentor_rows: list[dict[str, Any]] = []
    prim_try: dict[str, float] = {}
    prim_usd: dict[str, float] = {}
    try_usd = _rate(fx, "TRY")  # 1 TL = kaç $
    for rep in (sales or {}).get("reps", []):
        if not rep.get("sayilan") and not rep.get("ciro"):
            continue
        k = _key(str(rep["name"]))
        prim_try[k] = prim_try.get(k, 0.0) + float(rep["prim"] or 0)
        sales_rows.append(
            {
                "name": rep["name"],
                "sayilan": rep["sayilan"],
                "ciro": rep["ciro"],
                "oran": rep["oran"],
                "iade_dusum": rep.get("iade_dusum", 0.0),
                "prim": rep["prim"],
                "listed": k in by_key,
            }
        )
    hedef = (contest or {}).get("hedef") or {}
    bonus_rows = []
    bonus_try: dict[str, float] = {}
    # Yarışmada kısa ad tutulur; tam ad satış temsilcisi kaydından (rep_id).
    full = {str(r["rep_id"]): str(r["name"]) for r in (sales or {}).get("reps", []) if r.get("rep_id")}
    for b in hedef.get("odenecek", []):
        name = full.get(str(b["rep_id"]), str(b["ad"]))
        k = _key(name)
        bonus_try[k] = bonus_try.get(k, 0.0) + float(b["bonus"])
        bonus_rows.append({"name": name, "bonus": b["bonus"], "listed": k in by_key})
    for m in (mentors or {}).get("mentors", []):
        k = _key(str(m["name"]))
        prim = float(m["prim"] or 0)
        prim_usd[k] = prim_usd.get(k, 0.0) + prim
        mentor_rows.append(
            {
                "name": m["name"],
                "urun": m["urun"],
                "oran": (mentors or {}).get("team", {}).get("oran"),
                "prim": m["prim"],
                "prim_try": _r(prim / try_usd) if try_usd else None,
                "listed": k in by_key,
            }
        )
    # Katalog ve tedarik ($), Re-Co (TL): kendi para biriminde, kişinin satırında "diğer prim" ($ karşılığı).
    extra_rows = []
    extra_usd: dict[str, float] = {}
    for e in extras or []:
        k = _key(str(e["name"]))
        prim = float(e["prim"] or 0)
        usd = prim if e["currency"] == "USD" else prim * try_usd
        extra_usd[k] = extra_usd.get(k, 0.0) + usd
        extra_rows.append({**e, "prim_usd": _r(usd), "listed": k in by_key})

    people = []
    for s in salaries:
        k = _key(s["person"])
        cur_rate = _rate(fx, s["currency"])
        p_try, p_usd = prim_try.get(k, 0.0) + bonus_try.get(k, 0.0), prim_usd.get(k, 0.0)
        # Prim $ karşılığı güncel kurla; kişinin para birimine oradan.
        prim_in_usd = p_try * try_usd + p_usd + extra_usd.get(k, 0.0)
        prim_local = prim_in_usd / cur_rate if cur_rate else 0.0
        people.append(
            {
                **s,
                "satis_prim": _r(prim_try.get(k, 0.0)),
                "yarisma": _r(bonus_try.get(k, 0.0)),
                "mentor_prim": _r(p_usd),
                "diger_prim_usd": _r(extra_usd.get(k, 0.0)),
                "prim": _r(prim_local),
                "prim_usd": _r(prim_in_usd),
                "odenecek": _r(s["amount"] + prim_local),
                "odenecek_usd": _r(s["amount_usd"] + prim_in_usd),
            }
        )
    totals = {
        "maas_usd": _r(sum(p["amount_usd"] for p in people)),
        "prim_usd": _r(sum(p["prim_usd"] for p in people)),
        "odenecek_usd": _r(sum(p["odenecek_usd"] for p in people)),
        "satis_prim": _r(sum(float(r["prim"] or 0) for r in sales_rows)),
        "yarisma": _r(sum(float(r["bonus"]) for r in bonus_rows)),
        "mentor_prim": _r(sum(float(r["prim"] or 0) for r in mentor_rows)),
        "diger_prim_usd": _r(sum(r["prim_usd"] for r in extra_rows)),
    }
    return {
        "people": people,
        "sales": sales_rows,
        "mentors": mentor_rows,
        "extras": extra_rows,
        "contest": {"ad": (contest or {}).get("contest", {}).get("ad"), "kazanan": (contest or {}).get("kazanan"),
                    "bitti": (contest or {}).get("bitti"), "hedef": hedef or None, "bonus": bonus_rows}
        if (contest or {}).get("contest") else None,
        "totals": totals,
        "headcount": len(people),
        "usd_try": _r(1 / try_usd) if try_usd else None,
        "sales_tiers": (sales or {}).get("tiers", []),
        "mentor_team": (mentors or {}).get("team"),
        "mentor_closed": (mentors or {}).get("kapandi"),
        "mentor_data_end": (mentors or {}).get("veri_sonu"),
    }


def load_month(conn: psycopg.Connection, month: date, now: datetime, fx: FxTable) -> dict[str, Any]:
    """Ayın ödeme tablosu: maaşlar o yılın listesinden, primler canlı hesaptan."""
    from pusula.commission import load_commission
    from pusula.contest import load_contest
    from pusula.mentor_prim import extra_prims, load_mentor_prim

    ensure_schema(conn)
    salaries = load_year(conn, month.year)
    errors = []
    try:
        sales = load_commission(month, now)
    except Exception:  # satış tablosu yoksa maaş tablosu yine gelir
        sales, errors = None, [*errors, "satış primi okunamadı"]
    try:
        mentors = load_mentor_prim(month, now)
    except Exception:
        mentors, errors = None, [*errors, "mentor primi okunamadı"]
    try:
        contest = load_contest(month, now)
    except Exception:
        contest, errors = None, [*errors, "takım yarışı okunamadı"]
    return {
        "month": month.replace(day=1), "year": month.year, "errors": errors,
        **month_table(salaries, sales, mentors, fx, contest, extra_prims(month, now)),
    }

