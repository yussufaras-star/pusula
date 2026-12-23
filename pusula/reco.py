"""Re-Co (yeniden kontratlama) analizi: mevcut müşteriler satıyor mu, yeniledi mi.

Tanımlar (yönetici, 13 Ekim):
- Müşteri: en az bir "Kapandı Kazanıldı" deal'i olan contact.
- Satıyor: Zoho Contacts "Son 1 Yıllık Satış" > 0 (müşterinin kendi mağazası).
- Yenilemiş: contact'ın en az bir kazanılmış Re-Co-Premium deal'i var.
Gruplar: satıyor · yenilememiş (Re-Co fırsatı), satıyor · yenilemiş, satmıyor.
Liste varsayılan olarak Re-Co fırsatlarıdır; başka grup ve abonelik bitiş
tarihi aralığı seçilebilir (abonelik süresi takibi).
Kaynak: contact_profiles + deal_packages (saatlik).

Yenileme pusulası (yönetici, 22 Ara): her müşterinin son 1 yıllık satışına göre
yenileme teklif kademesi ve Premium'un üretimdeki avantajı. Üye ürünü üretici
maliyetinin üstüne pakete göre bir payla alır (Freemium > Plus > Premium); avantaj
= yıllık üretici maliyeti × pay farkı. Kademeler ve paylar kodda değil,
reco_pricing tablosunda: yönetici panelden girer (fiyat değişince kod değişmez).
Üretici maliyeti Rexven siparişlerinden (fin_platform_order_products, USD, 1
Temmuz 2026'dan beri); 12 aydan kısa veri yıllığa çevrilir. Zoho müşterisi ↔
Rexven satıcısı mağaza kaydındaki Rexven ID ile (crm_stores); mentor de mağaza
kaydının sahibidir (Store Growth Owner). Kargo farkı ölçülmez (Rexven'de kargo
ucu yok).
"""

from __future__ import annotations

from datetime import date, timedelta
from statistics import median
from typing import Any

from psycopg.types.json import Jsonb

from pusula.config import get_org_id
from pusula.panel_data import connect
from pusula.sifir_satis import WON_STAGE

RECO_PACKAGE = "Re-Co-Premium"
SEGMENTS: dict[str, str] = {
    "satiyor_yenilememis": "Satıyor · yenilememiş",
    "satiyor_yenilemis": "Satıyor · yenilemiş",
    "satmiyor": "Satmıyor",
}
LIST_MAX = 300

YEAR_DAYS = 365
PACKAGES = ("freemium", "plus", "premium")
MAX_TIERS = 10

PRICING_SQL = """
CREATE TABLE IF NOT EXISTS reco_pricing (
    org_id      text PRIMARY KEY,
    tiers       jsonb NOT NULL,
    markup      jsonb NOT NULL,
    updated_by  text,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE reco_pricing ENABLE ROW LEVEL SECURITY;
"""

# tiers: [{"ust": son 1 yıl satış üst sınırı, "indirim": %, "tutar": TL}], üst sınıra göre artan.
# markup: {"freemium": .., "plus": .., "premium": ..} üretici maliyeti üstüne pay (0,10 = %10).
Pricing = dict[str, Any]


def validate_pricing(body: dict[str, Any]) -> Pricing:
    """Saf: panelden gelen fiyatları denetler; hata ValueError (Türkçe)."""
    raw = body.get("tiers") or []
    if not isinstance(raw, list) or not raw or len(raw) > MAX_TIERS:
        raise ValueError(f"1 ile {MAX_TIERS} arasında kademe girin")
    tiers = []
    for t in raw:
        try:
            ust, indirim, tutar = int(t["ust"]), int(t["indirim"]), int(t["tutar"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Her kademede üst sınır, indirim ve tutar sayı olmalı") from exc
        if ust <= 0 or tutar <= 0 or not 0 <= indirim < 100:
            raise ValueError("Üst sınır ve tutar sıfırdan büyük, indirim 0–99 olmalı")
        tiers.append({"ust": ust, "indirim": indirim, "tutar": tutar})
    tiers.sort(key=lambda t: t["ust"])
    if len({t["ust"] for t in tiers}) != len(tiers):
        raise ValueError("İki kademenin üst sınırı aynı olamaz")
    markup: dict[str, float] = {}
    for key in PACKAGES:
        try:
            value = float((body.get("markup") or {})[key])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Freemium, Plus ve Premium payı sayı olmalı") from exc
        if not 0 <= value < 1:
            raise ValueError("Pay 0 ile 1 arasında olmalı (%10 = 0,10)")
        markup[key] = value
    if not markup["freemium"] >= markup["plus"] >= markup["premium"]:
        raise ValueError("Pay sırası Freemium ≥ Plus ≥ Premium olmalı")
    return {"tiers": tiers, "markup": markup}


def load_pricing(conn: Any) -> Pricing | None:
    conn.execute(PRICING_SQL)
    row = conn.execute(
        "SELECT tiers, markup, updated_by, updated_at FROM reco_pricing WHERE org_id = %s", (get_org_id(),)
    ).fetchone()
    if not row:
        return None
    return {"tiers": row[0], "markup": row[1], "updated_by": row[2], "updated_at": row[3]}


def save_pricing(pricing: Pricing, email: str) -> None:
    with connect() as conn:
        conn.execute(PRICING_SQL)
        conn.execute(
            """INSERT INTO reco_pricing (org_id, tiers, markup, updated_by) VALUES (%s, %s, %s, %s)
               ON CONFLICT (org_id) DO UPDATE SET tiers = EXCLUDED.tiers, markup = EXCLUDED.markup,
                   updated_by = EXCLUDED.updated_by, updated_at = now()""",
            (get_org_id(), Jsonb(pricing["tiers"]), Jsonb(pricing["markup"]), email),
        )


def get_pricing() -> Pricing | None:
    with connect() as conn:
        return load_pricing(conn)


def renewal_offer(son1: int | None, tiers: list[dict[str, int]]) -> dict[str, int] | None:
    """Saf: son 1 yıllık satışa göre yenileme kademesi; son kademenin üstü None."""
    n = son1 or 0
    for t in tiers:
        if n <= t["ust"]:
            return {"indirim": t["indirim"], "tutar": t["tutar"]}
    return None


def premium_advantage(
    maliyet_usd: float, days: int, try_per_usd: float, markup: dict[str, float]
) -> dict[str, int] | None:
    """Saf: dönemdeki üretici maliyeti → yıllık maliyet ve Premium avantajı (TL).
    days: maliyetin kapsadığı gün; 365'ten kısaysa yıllığa çevrilir."""
    if days <= 0 or maliyet_usd <= 0:
        return None
    yillik = maliyet_usd * YEAR_DAYS / min(days, YEAR_DAYS) * try_per_usd
    return {
        "uretim": round(yillik),
        "freemium_fark": round(yillik * (markup["freemium"] - markup["premium"])),
        "plus_fark": round(yillik * (markup["plus"] - markup["premium"])),
    }


def segment(son1: int | None, renewed: bool) -> str:
    if (son1 or 0) > 0:
        return "satiyor_yenilemis" if renewed else "satiyor_yenilememis"
    return "satmiyor"


def priority(abonelik_bit: date | None, today: date) -> tuple[int, int, int]:
    """İş listesi sırası: 30 gün önce bitmiş ile 60 gün sonra bitecek arası en
    üstte (en yakın tarih önce), sonra diğer tarihliler, tarihsiz en sonda."""
    if abonelik_bit is None:
        return (2, 0, 0)
    days = (abonelik_bit - today).days
    return (0 if -30 <= days <= 60 else 1, abs(days), days)


def summarize(
    rows: list[dict[str, Any]],
    today: date,
    seg: str = "satiyor_yenilememis",
    bit_from: date | None = None,
    bit_to: date | None = None,
    tiers: list[dict[str, int]] | None = None,
) -> dict[str, Any]:
    """Saf: müşteri satırları → grup özetleri ve seçilen grubun listesi.

    Tarih aralığı verilirse liste aboneliği o aralıkta biten müşterilerdir,
    bitiş tarihine göre sıralanır; verilmezse Re-Co önceliğine göre."""
    groups: dict[str, list[dict[str, Any]]] = {key: [] for key in SEGMENTS}
    for row in rows:
        groups[segment(row["son1_satis"], (row["reco_n"] or 0) > 0)].append(row)
    soon = today + timedelta(days=30)
    later = today + timedelta(days=90)
    summary = []
    for key, items in groups.items():
        ends = [r["abonelik_bit"] for r in items if r["abonelik_bit"]]
        sales = [r["son1_satis"] for r in items if (r["son1_satis"] or 0) > 0]
        summary.append(
            {
                "key": key,
                "label": SEGMENTS[key],
                "musteri": len(items),
                "abonelik_bitmis": sum(1 for d in ends if d < today),
                "bitis_30": sum(1 for d in ends if today <= d <= soon),
                "bitis_90": sum(1 for d in ends if soon < d <= later),
                "abonelik_yok": len(items) - len(ends),
                "reco_satis": sum(r["reco_n"] or 0 for r in items),
                "reco_ciro": round(sum(r["reco_ciro"] or 0 for r in items), 2),
                "medyan_son1": median(sales) if sales else None,
            }
        )
    if bit_from or bit_to:
        todo = sorted(
            (
                r
                for r in groups[seg]
                if r["abonelik_bit"]
                and (bit_from is None or r["abonelik_bit"] >= bit_from)
                and (bit_to is None or r["abonelik_bit"] <= bit_to)
            ),
            key=lambda r: r["abonelik_bit"],
        )
    else:
        todo = sorted(groups[seg], key=lambda r: priority(r["abonelik_bit"], today))
    return {
        "segments": summary,
        "toplam": len(rows),
        "liste": [
            {
                "contact_id": r["contact_id"],
                "name": r["full_name"],
                "owner": r["owner_name"],
                "paket": r["paket"],
                "abonelik_bit": r["abonelik_bit"],
                "gun": (r["abonelik_bit"] - today).days if r["abonelik_bit"] else None,
                "son1_satis": r["son1_satis"],
                "toplam_satis": r["toplam_satis"],
                "mentor": r.get("mentor"),
                "teklif": renewal_offer(r["son1_satis"], tiers) if tiers else None,
                "avantaj": r.get("avantaj"),
            }
            for r in todo[:LIST_MAX]
        ],
        "liste_toplam": len(todo),
        "liste_grup": seg,
    }


def load_production(
    conn: Any, markup: dict[str, float] | None
) -> tuple[dict[str, str], dict[str, dict[str, int]], int | None]:
    """Mağaza kayıtlarından müşteri → mentor ve müşteri → Premium avantajı.
    Üçüncü değer maliyetin kapsadığı gün (veri yoksa None)."""
    from pusula.finance.fx import load_fx

    ok = conn.execute(
        "SELECT to_regclass('crm_stores') IS NOT NULL, to_regclass('fin_platform_order_products') IS NOT NULL"
    ).fetchone()
    if not ok or not ok[0]:
        return {}, {}, None
    mentors: dict[str, str] = {}
    for cid, name, _ in conn.execute(
        """SELECT contact_id, owner_name, count(*) FROM crm_stores
           WHERE org_id = %s AND contact_id IS NOT NULL AND owner_name IS NOT NULL
           GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2""",
        (get_org_id(),),
    ).fetchall():
        mentors.setdefault(cid, name)
    if not ok[1] or not markup:
        return mentors, {}, None
    span = conn.execute("SELECT min(day), max(day) FROM fin_platform_order_products").fetchone()
    if not span or not span[1]:
        return mentors, {}, None
    start = max(span[0], span[1] - timedelta(days=YEAR_DAYS - 1))
    days = (span[1] - start).days + 1
    rate = load_fx(conn, span[1] - timedelta(days=30)).rate("TRY")
    if not rate:
        return mentors, {}, None
    advantage: dict[str, dict[str, int]] = {}
    for cid, maliyet in conn.execute(
        """
        SELECT s.contact_id, sum(o.maliyet)::float
        FROM (SELECT DISTINCT contact_id, rexven_id FROM crm_stores
              WHERE org_id = %s AND contact_id IS NOT NULL AND rexven_id IS NOT NULL) s
        JOIN fin_platform_order_products o ON o.seller_id = s.rexven_id
        WHERE o.currency = 'USD' AND o.day >= %s
        GROUP BY 1
        """,
        (get_org_id(), start),
    ).fetchall():
        adv = premium_advantage(maliyet or 0, days, 1 / float(rate), markup)
        if adv:
            advantage[cid] = adv
    return mentors, advantage, days


def load_reco(
    today: date,
    owner: str | None = None,
    seg: str = "satiyor_yenilememis",
    bit_from: date | None = None,
    bit_to: date | None = None,
    mentor: str | None = None,
) -> dict[str, Any]:
    org_id = get_org_id()
    with connect() as conn:
        exists = conn.execute(
            "SELECT to_regclass('contact_profiles'), to_regclass('deal_packages')"
        ).fetchone()
        if not exists or not exists[0] or not exists[1]:
            return {"available": False}
        col = conn.execute(
            """SELECT 1 FROM information_schema.columns
               WHERE table_name = 'deal_packages' AND column_name = 'contact_id'"""
        ).fetchone()
        if not col:
            return {"available": False}
        rows = conn.execute(
            """
            WITH won AS (
                SELECT contact_id,
                       count(*) FILTER (WHERE package = %s) AS reco_n,
                       sum(amount) FILTER (WHERE package = %s) AS reco_ciro
                FROM deal_packages
                WHERE org_id = %s AND stage = %s AND contact_id IS NOT NULL
                GROUP BY 1
            )
            SELECT c.contact_id, c.full_name, c.owner_name, c.paket, c.abonelik_bit,
                   c.son1_satis, c.toplam_satis, w.reco_n, w.reco_ciro
            FROM contact_profiles c
            JOIN won w ON w.contact_id = c.contact_id
            WHERE c.org_id = %s
            """,
            (RECO_PACKAGE, RECO_PACKAGE, org_id, WON_STAGE, org_id),
        ).fetchall()
        month_first = today.replace(day=1)
        month = conn.execute(
            """
            SELECT coalesce(r.full_name, '—'), count(*)::int, coalesce(sum(d.amount), 0)::float
            FROM deal_packages d
            LEFT JOIN reps r ON r.org_id = d.org_id AND r.rep_id = d.owner_rep_id
            WHERE d.org_id = %s AND d.stage = %s AND d.package = %s
              AND coalesce(d.closing_date, (d.created_at AT TIME ZONE 'Europe/Istanbul')::date) >= %s
            GROUP BY 1 ORDER BY 3 DESC
            """,
            (org_id, WON_STAGE, RECO_PACKAGE, month_first),
        ).fetchall()
        pricing = load_pricing(conn)
        mentors, advantage, days = load_production(conn, pricing["markup"] if pricing else None)
    keys = ("contact_id", "full_name", "owner_name", "paket", "abonelik_bit",
            "son1_satis", "toplam_satis", "reco_n", "reco_ciro")
    all_rows = [dict(zip(keys, r)) for r in rows]
    for r in all_rows:
        r["reco_ciro"] = float(r["reco_ciro"] or 0)
        r["mentor"] = mentors.get(r["contact_id"])
        r["avantaj"] = advantage.get(r["contact_id"])
    owners: dict[str, int] = {}
    for r in all_rows:
        name = r["owner_name"] or "—"
        owners[name] = owners.get(name, 0) + 1
    by_mentor: dict[str, int] = {}
    for r in all_rows:
        if r["mentor"]:
            by_mentor[r["mentor"]] = by_mentor.get(r["mentor"], 0) + 1
    chosen = [
        r for r in all_rows
        if (owner is None or (r["owner_name"] or "—") == owner) and (mentor is None or r["mentor"] == mentor)
    ]
    return {
        "available": True,
        "owner": owner,
        "owners": sorted(owners.items(), key=lambda kv: -kv[1]),
        "mentor": mentor,
        "mentors": sorted(by_mentor.items(), key=lambda kv: -kv[1]),
        "uretim_gun": days,
        "fiyat_var": pricing is not None,
        "bu_ay": [{"owner": o, "satis": n, "ciro": c} for o, n, c in month],
        **summarize(chosen, today, seg, bit_from, bit_to, pricing["tiers"] if pricing else None),
    }
