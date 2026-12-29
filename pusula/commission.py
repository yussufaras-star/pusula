"""Aylık prim hedefi: Premium/Plus satış adedine göre kademe, ciro üzerinden prim.

Kural (yönetici, 13 Ekim):
- Sayılan satış: ay içinde kazanılan (Kapandı Kazanıldı) Rexven-Premium,
  Rexven-Plus, Rexven-Premium-Kamp paketleri; lead'den veya contact'tan
  açılmış tüm deal'ler.
- Oran: 25 satışın altı %2,5 · 25-29 %3 · 30 ve üzeri %5 (yönetici, 14 Ekim).
- Prim = oran × o ay kazanılan TÜM satışların cirosu (Kamp dahil).
- Sonraki adım her zaman en üst kademe (%5, 30 satış): kalan satış, günlük
  gereken ve prim farkı ona göre (yönetici, 13 Ekim).
- Ay sonu tahmini: iş günü başına hız × ayın iş günü (pazar hariç); bugün
  mesainin geçen kısmı kadar sayılır.

2027 kuralı (yönetici, 27 Aralık 2026; Ocak 2027'den; kademeler 29 Aralık'ta güncellendi):
- Oran: 10 satışın altı %1 · 10-17 %3 · 18 ve üzeri %5 (Kötü / Orta / İyi). İstisna yok
  (yeni başlayan ya da takımın kötü ayı için ayrı kural uygulanmaz, yönetici 29 Aralık).
- Sonraki adım bir üst kademe.
- İade düşümü: ay kapandıktan sonra iade edilen (aşaması İptaller-İadeler
  olan) satışın cirosu × kapandığı ayın oranı, iadenin görüldüğü ayın priminden
  düşülür; ay içindeki iade zaten satıştan çıkar. Prim eksiye düşmez.
- SatıCan'ın kapattığı satış sayılmaz: prim yalnız satış temsilcilerine
  (reps.category = 'sales'); SatıCan müşteriyi ekibe aktarır, satışı temsilci kapatır.
Kaynak tablo pusula.ingest.deal_packages (saatlik).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.metrics import TZ, shift_bounds
from pusula.panel_ciro import is_workday, month_first, month_last, workdays_inclusive
from pusula.panel_data import connect, load_reps
from pusula.sifir_satis import WON_STAGE

COUNTED_PACKAGES = ("Rexven-Premium", "Rexven-Plus", "Rexven-Premium-Kamp")
REFUND_STAGE = "İptaller-İadeler"
Tiers = tuple[tuple[int, float], ...]
# (en az adet, oran %) büyükten küçüğe.
TIERS: Tiers = ((30, 5.0), (25, 3.0), (0, 2.5))
TIERS_2027: Tiers = ((18, 5.0), (10, 3.0), (0, 1.0))
RULE_2027 = date(2027, 1, 1)


def tiers_for(month: date) -> Tiers:
    return TIERS_2027 if month_first(month) >= RULE_2027 else TIERS


def rate_for(count: float, tiers: Tiers = TIERS) -> float:
    n = int(count)
    return next(rate for floor, rate in tiers if n >= floor)


def next_tier(count: int, tiers: Tiers = TIERS) -> tuple[int, float] | None:
    """Hedef kademe (eşik, oran); en üstteyse None. 2026: hep en üst kademe;
    2027: bir üst kademe."""
    if tiers is TIERS:
        top = tiers[0]
        return top if count < top[0] else None
    above = [t for t in tiers if t[0] > count]
    return above[-1] if above else None


def elapsed_workdays(month: date, now: datetime) -> tuple[float, int]:
    """(geçen iş günü, ayın iş günü). Bugün mesainin geçen oranı kadar."""
    first, last = month_first(month), month_last(month)
    total = workdays_inclusive(first, last)
    today = now.astimezone(TZ).date()
    if today > last:
        return float(total), total
    if today < first:
        return 0.0, total
    done = float(workdays_inclusive(first, today - timedelta(days=1)))
    if is_workday(today):
        bounds = shift_bounds(today)
        if bounds:
            start, end = bounds
            local = now.astimezone(TZ)
            span = (end - start).total_seconds()
            done += min(max((local - start).total_seconds() / span, 0.0), 1.0)
    return done, total


def rep_progress(
    *, counted: int, all_sales: int, ciro: float, elapsed: float, month_wd: int, tiers: Tiers = TIERS
) -> dict[str, Any]:
    """Saf: tek temsilcinin ilerlemesi, tahmini ve sonraki kademe."""
    rate = rate_for(counted, tiers)
    remaining_wd = max(month_wd - elapsed, 0.0)
    if elapsed > 0 and remaining_wd > 0:
        f_counted = counted / elapsed * month_wd
        f_ciro = ciro / elapsed * month_wd
    else:
        f_counted, f_ciro = float(counted), ciro
    f_rate = rate_for(f_counted, tiers)
    nxt = next_tier(counted, tiers)
    step = None
    if nxt:
        floor, nrate = nxt
        missing = floor - counted
        step = {
            "esik": floor,
            "oran": nrate,
            "kalan": missing,
            "gunluk_gereken": round(missing / remaining_wd, 2) if remaining_wd > 0 else None,
            # Bugünkü ciroyla kademe atlanırsa prim farkı (alt sınır).
            "ek_prim": round((nrate - rate) / 100 * ciro, 2),
        }
    return {
        "sayilan": counted,
        "toplam_satis": all_sales,
        "ciro": round(ciro, 2),
        "oran": rate,
        "prim": round(rate / 100 * ciro, 2),
        "tahmin_sayilan": round(f_counted, 1),
        "tahmin_ciro": round(f_ciro, 2),
        "tahmin_oran": f_rate,
        "tahmin_prim": round(f_rate / 100 * f_ciro, 2),
        "sonraki": step,
    }


def as_of_moment(day: date) -> datetime:
    """Geçmiş gün görünümü: o günün sonu (tahmin o güne kadarki hızla)."""
    return datetime(day.year, day.month, day.day, 23, 59, tzinfo=TZ)


def refund_deductions(
    refunds: list[tuple[str, date, float]], won: dict[tuple[str, date], int]
) -> dict[str, list[dict[str, Any]]]:
    """Saf: ay kapandıktan sonra iade edilen satışlar → temsilci başına düşüm satırları.
    refunds: (rep_id, kapanış ayı, tutar); won: (rep_id, ay) → o ayın bugünkü sayılan adedi.
    Oran kapandığı ayınki, iade edilenler de sayılarak (prim onunla ödendi)."""
    back = Counter((rid, m) for rid, m, _ in refunds)
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rid, m, amount in refunds:
        rate = rate_for(won.get((rid, m), 0) + back[(rid, m)], tiers_for(m))
        out[rid].append({"ay": m, "tutar": round(amount, 2), "oran": rate, "dusum": round(rate / 100 * amount, 2)})
    return out


REFUND_SQL = """
SELECT owner_rep_id, date_trunc('month', coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date))::date,
       coalesce(amount, 0)::float
FROM deal_packages
WHERE org_id = %s AND stage = %s AND package = ANY(%s)
  AND coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date) BETWEEN %s AND %s
  AND (updated_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %s AND %s
"""

WON_BY_MONTH_SQL = """
SELECT owner_rep_id, date_trunc('month', coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date))::date,
       count(*)::int
FROM deal_packages
WHERE org_id = %s AND stage = %s AND package = ANY(%s)
  AND coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date) BETWEEN %s AND %s
GROUP BY 1, 2
"""


def load_commission(month: date, now: datetime, asof: date | None = None) -> dict[str, Any]:
    """asof: paneldeki geçmiş gün; ay başından o güne kadarki satışlar, tahmin o güne göre."""
    first, last = month_first(month), month_last(month)
    tiers = tiers_for(first)
    upper = min(asof, last) if asof else last
    if asof:
        now = as_of_moment(asof)
    reps = load_reps()
    with connect() as conn:
        exists = conn.execute("SELECT to_regclass('deal_packages')").fetchone()
        rows = (
            conn.execute(
                """
                SELECT owner_rep_id,
                       count(*) FILTER (WHERE package = ANY(%s))::int,
                       count(*)::int,
                       coalesce(sum(amount), 0)::float,
                       coalesce(sum(amount) FILTER (WHERE package = ANY(%s)), 0)::float
                FROM deal_packages
                WHERE org_id = %s AND stage = %s
                  AND coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date)
                      BETWEEN %s AND %s
                GROUP BY 1
                """,
                (list(COUNTED_PACKAGES), list(COUNTED_PACKAGES), get_org_id(), WON_STAGE, first, upper),
            ).fetchall()
            if exists and exists[0]
            else []
        )
        refund_rows: list[Any] = []
        won: dict[tuple[str, date], int] = {}
        if exists and exists[0] and first >= RULE_2027:
            # Bu ay iade aşamasına geçen, önceki bir ayda kapanmış satış (updated_at = iadenin görüldüğü an).
            refund_rows = conn.execute(
                REFUND_SQL,
                (get_org_id(), REFUND_STAGE, list(COUNTED_PACKAGES), RULE_2027, first - timedelta(days=1), first, upper),
            ).fetchall()
            if refund_rows:
                lo = min(r[1] for r in refund_rows)
                won = {
                    (str(r[0]), r[1]): int(r[2])
                    for r in conn.execute(
                        WON_BY_MONTH_SQL, (get_org_id(), WON_STAGE, list(COUNTED_PACKAGES), lo, first - timedelta(days=1))
                    ).fetchall()
                }
    deductions = refund_deductions([(str(r[0]), r[1], float(r[2])) for r in refund_rows], won)
    by_rep = {str(r[0]): r for r in rows}
    elapsed, month_wd = elapsed_workdays(month, now)
    out = []
    for rep in reps:
        _, counted, all_sales, ciro, counted_ciro = by_rep.get(rep.rep_id, (rep.rep_id, 0, 0, 0.0, 0.0))
        item = rep_progress(
            counted=int(counted), all_sales=int(all_sales), ciro=float(ciro),
            elapsed=elapsed, month_wd=month_wd, tiers=tiers,
        )
        iade = deductions.get(rep.rep_id, [])
        dusum = round(sum(x["dusum"] for x in iade), 2)
        item["prim_brut"] = item["prim"]
        item["iade_dusum"] = dusum
        item["iadeler"] = iade
        item["prim"] = round(max(item["prim"] - dusum, 0.0), 2)
        out.append(
            {
                "rep_id": rep.rep_id,
                "name": rep.full_name,
                **item,
                # Prim tabanı tüm ciro; kırılım yalnız görünürlük için.
                "ciro_sayilan": round(float(counted_ciro), 2),
                "ciro_diger": round(float(ciro) - float(counted_ciro), 2),
                "diger_satis": int(all_sales) - int(counted),
            }
        )
    return {
        "month": first,
        "asof": asof,
        "available": bool(exists and exists[0]),
        "elapsed_workdays": round(elapsed, 2),
        "month_workdays": month_wd,
        "packages": COUNTED_PACKAGES,
        "tiers": [{"esik": floor, "oran": rate} for floor, rate in sorted(tiers)],
        "reps": out,
    }


# --- teşhis: "satış yansımıyor" sorusuna ekrandan cevap ---------------------------


def classify_deal(stage: str | None, package: str | None, closing: date | None, month: date) -> dict[str, Any]:
    """Saf: bir deal bu ayın prim kartına nasıl girer. ciro: ciroya girer mi;
    sayilan: Premium/Plus adedine girer mi; neden: girmiyorsa sebebi."""
    first, last = month_first(month), month_last(month)
    if stage != WON_STAGE:
        return {"ciro": False, "sayilan": False, "neden": f"Aşama: {stage or 'boş'} (kazanılmadı)"}
    if closing is not None and not first <= closing <= last:
        return {"ciro": False, "sayilan": False, "neden": f"Kapanış tarihi {closing:%d.%m.%Y} (bu ay değil)"}
    if package not in COUNTED_PACKAGES:
        why = "Paket alanı boş" if not package else f"{package} adede girmez"
        return {"ciro": True, "sayilan": False, "neden": f"{why}; ciroya girer"}
    return {"ciro": True, "sayilan": True, "neden": None}


def _deal_rows(conn: Any, where: str, params: list[Any]) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"""
        SELECT d.deal_id, d.package, d.stage, d.amount::float, d.closing_date,
               (d.created_at AT TIME ZONE 'Europe/Istanbul')::date, d.owner_rep_id,
               coalesce(cp.full_name, ct.full_name), d.updated_at
        FROM deal_packages d
        LEFT JOIN contact_profiles cp ON cp.org_id = d.org_id AND cp.contact_id = d.contact_id
        LEFT JOIN contacts ct ON ct.org_id = d.org_id AND ct.contact_id = d.contact_id
        WHERE d.org_id = %s {where}
        ORDER BY coalesce(d.closing_date, (d.created_at AT TIME ZONE 'Europe/Istanbul')::date) DESC
        LIMIT 200
        """,
        [get_org_id(), *params],
    ).fetchall()
    keys = ("deal_id", "paket", "asama", "tutar", "kapanis", "olusturma", "owner_rep_id", "musteri", "guncellendi")
    return [dict(zip(keys, r)) for r in rows]


def load_rep_deals(month: date, rep_id: str | None, asof: date | None = None) -> dict[str, Any]:
    """Temsilcinin bu ay kapanan veya bu ay açılan deal'leri, sayılma durumuyla.
    rep_id None: bu ay kazanılan ama sahibi satış ekibinde olmayan deal'ler.
    asof: geçmiş gün görünümü; o günden sonra kapanan/açılanlar listelenmez."""
    first, last = month_first(month), month_last(month)
    upper = min(asof, last) if asof else last
    # Bu ay (seçilen güne kadar) kapanan; ya da bu ay açılıp kapanışı başka ayda/boş
    # olan (neden "bu ay değil" diye görünsün). Seçilen günden sonra kapananlar yok.
    period = (
        " AND (d.closing_date BETWEEN %s AND %s"
        " OR ((d.created_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN %s AND %s"
        "     AND (d.closing_date IS NULL OR d.closing_date NOT BETWEEN %s AND %s)))"
    )
    with connect() as conn:
        if rep_id:
            items = _deal_rows(
                conn,
                " AND d.owner_rep_id = %s" + period,
                [rep_id, first, upper, first, upper, first, last],
            )
        else:
            sales = [r.rep_id for r in load_reps()]
            items = _deal_rows(
                conn,
                " AND d.stage = %s AND d.closing_date BETWEEN %s AND %s"
                " AND (d.owner_rep_id IS NULL OR NOT d.owner_rep_id = ANY(%s))",
                [WON_STAGE, first, upper, sales],
            )
    for item in items:
        item.update(classify_deal(item["asama"], item["paket"], item["kapanis"], month))
    return {"month": first, "rep_id": rep_id, "asof": asof, "deals": items}


def deals_sync_state() -> tuple[datetime | None, datetime | None]:
    """(son değişen deal'in zamanı, son kontrol). Önbellek anahtarı ve kart notu.
    Panelin havuzlu bağlantısıyla okunur: db.client havuzu oturum modunda (5432) ve
    Vercel örnekleri onu doldurunca prim/yarışma kartı bağlantı bekler."""
    from pusula.ingest.deal_packages import SOURCE

    with connect() as conn:
        row = conn.execute(
            "SELECT last_synced_at, updated_at FROM sync_state WHERE org_id = %s AND source_name = %s",
            (get_org_id(), SOURCE),
        ).fetchone()
    return (row[0], row[1]) if row else (None, None)
