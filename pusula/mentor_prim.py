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
- Canlı: yerel iş mesai saatlerinde her saat bugünün o ana kadarki ürününü yazar (mentor_urun_saatlik,
  gün içi birikimli toplam); kapanmış günler yine sabahki iş ile mentor_urun_gunluk'a.
- Mesajlar pusula.mentor_cliq: mentor grubuna özet yalnız yönetici panelden gönderince; kişiye sabah özeti.
İş geliştirme primi pusula.katalog, Re-Co primi pusula.reco_prim.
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
CREATE TABLE IF NOT EXISTS mentor_urun_saatlik (
    org_id  text NOT NULL DEFAULT 'rexven',
    at      timestamptz NOT NULL,
    owner   text NOT NULL,
    urun    integer NOT NULL,
    PRIMARY KEY (org_id, at, owner)
);
ALTER TABLE mentor_urun_saatlik ENABLE ROW LEVEL SECURITY;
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
# Canlı sekmesinde günlük tablo ve mentor eğrisi.
LIVE_DAYS = 14
# Haftanın yükselen mentoru: önceki 7 günde en az bu kadar ürünü olan (küçük sayıda yüzde yanıltır).
RISER_MIN = 50
# Dünkü anlık görüntü bugünkünden en çok bu kadar sonra alınmış olabilir (saat başı iş birkaç dakika kayar).
SNAPSHOT_SLACK = timedelta(minutes=15)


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


def scenario_progress(
    *, total: float, hedef: tuple[int, int, int] | None, rates: tuple[float, ...], elapsed: int, days: int, forecast: float | None = None
) -> dict[str, Any]:
    """Saf: toplama göre senaryo, oran, ay sonu tahmini ve bir üst senaryo için kalan.
    forecast: ay sonu tahmini dışarıdan (ayın ilk günü kapanmış gün yokken)."""
    f_total = total * pace(elapsed, days) if forecast is None else forecast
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


def mentor_progress(
    *, urun: int, team: dict[str, Any], mentor_total: int, elapsed: int, days: int, forecast: float | None = None
) -> dict[str, Any]:
    """Saf: mentorun primi (kendi ürünü × senaryo oranı), tahmini ve her senaryoda ne olurdu."""
    f_urun = urun * pace(elapsed, days) if forecast is None else forecast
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
    """Mentorluk dışındaki aylık primler (maaş tablosu ve bilanço için): iş geliştirme ($),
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


def snapshot_pair(rows: list[tuple[datetime, str, int]], today: date) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Saf: bugünün son anlık görüntüsü ve dünün aynı saatteki (ya da hemen öncesindeki) görüntüsü.
    rows: (an, sahip, gün içi birikimli ürün); an İstanbul saatinde."""
    by_at: dict[datetime, dict[str, int]] = defaultdict(dict)
    for at, owner, urun in rows:
        by_at[at][str(owner)] = int(urun)

    def snap(at: datetime) -> dict[str, Any]:
        v = by_at[at]
        return {"asof": at, "rexven": v.get(TOTAL, 0), "mentorlar": {k: n for k, n in v.items() if k != TOTAL}}

    todays = [at for at in by_at if at.date() == today]
    if not todays:
        return None, None
    latest = max(todays)
    same = latest - timedelta(days=1)
    earlier = [at for at in by_at if at.date() == same.date() and at <= same + SNAPSHOT_SLACK]
    return snap(latest), (snap(max(earlier)) if earlier else None)


def pct_change(new: float, old: float) -> float | None:
    return round((new - old) / old * 100, 1) if old else None


def mentor_trend(days_desc: list[dict[str, Any]], name: str) -> dict[str, Any]:
    """Saf: kapanmış son günlerden mentorun dünü, son 7 günü, önceki 7 günü ve 14 günlük eğrisi (eskiden yeniye)."""
    vals = [int(g["mentorlar"].get(name, 0)) for g in days_desc]
    son7, onceki7 = sum(vals[:7]), sum(vals[7:14])
    return {
        "dun": vals[0] if vals else 0,
        "son7": son7,
        "onceki7": onceki7,
        "degisim7": pct_change(son7, onceki7) if len(vals) >= 14 else None,
        "egri": list(reversed(vals[:LIVE_DAYS])),
    }


def live_pace(team: dict[str, Any], *, live_total: int, elapsed: int, days: int, hiz7: float) -> dict[str, Any]:
    """Saf: bugün dahil toplamla bir üst senaryoya kalan ve kalan günlerde (bugün dahil) gereken günlük hız."""
    out: dict[str, Any] = {"toplam": live_total, "hiz7": round(hiz7), "kalan": None, "gunluk_gereken": None, "hedef_ad": None, "yetisir": None}
    nxt = team.get("sonraki")
    if not nxt:
        return out
    kalan = max(nxt["esik"] - live_total, 0)
    gun = days - elapsed  # bugün ve sonrası
    need = kalan / gun if gun > 0 else None
    out.update(
        kalan=kalan,
        hedef_ad=nxt["ad"],
        gunluk_gereken=round(need) if need is not None else None,
        yetisir=(hiz7 >= need) if need is not None and hiz7 else None,
    )
    return out


def first_day_team(
    team: dict[str, Any], mentors: list[dict[str, Any]], days_desc: list[dict[str, Any]], *, first: date, days: int, hiz7: float
) -> dict[str, Any]:
    """Saf: kapanmış günü olmayan ayın ekip senaryosu; tahmin son kapanmış günlerin hızı × ayın gün sayısı."""
    n = min(len(days_desc), 7)
    t = scenario_progress(total=0, hedef=SENARYO.get(month_key(first)), rates=ORAN, elapsed=0, days=days, forecast=hiz7 * days)
    mentor_f = sum(mentor_trend(days_desc, m["name"])["son7"] for m in mentors) / n * days if n else 0.0
    t.update(
        mentor_urun=0,
        havuz=0.0 if t["oran"] is not None else None,
        tahmin_havuz=round(mentor_f * t["tahmin_oran"], 2) if t["tahmin_oran"] is not None else None,
    )
    return {**team, **t}


def load_mentor_live(now: datetime) -> dict[str, Any]:
    """Canlı: ayın kapanmış günleri + bugünün saatlik görüntüsü, dünle ve geçen ayla kıyas, mentor eğrileri."""
    today = now.date()
    first = today.replace(day=1)
    base = load_mentor_prim(first, now)
    org = get_org_id()
    elapsed, days = base["gecen_gun"], base["ay_gunu"]
    prev_first = (first - timedelta(days=1)).replace(day=1)
    with connect() as conn:
        ensure_schema(conn)
        snaps = conn.execute(
            "SELECT at AT TIME ZONE 'Europe/Istanbul', owner, urun FROM mentor_urun_saatlik WHERE org_id = %s AND at >= %s",
            (org, datetime.combine(today - timedelta(days=1), datetime.min.time(), tzinfo=now.tzinfo)),
        ).fetchall()
        # Geçen ay aynı güne kadar (ayın gün sayısı farklıysa son güne kadar).
        prev_until = prev_first.replace(day=min(max(elapsed, 1), month_days(prev_first)))
        _, prev = month_units(conn, prev_first, prev_until) if elapsed else (None, {})
    bugun, dun_ayni = snapshot_pair([(r[0], r[1], r[2]) for r in snaps], today)
    # Bugün aya ancak dün kapanmışsa eklenir (arada eksik gün varsa toplam yanıltır).
    contiguous = bool(base["veri_sonu"]) and date.fromisoformat(base["veri_sonu"]) == today - timedelta(days=1) or (today.day == 1)
    today_total = bugun["rexven"] if bugun and contiguous else 0
    closed = base["gunler"][:7]
    hiz7 = sum(g["rexven"] for g in closed) / len(closed) if closed else 0.0
    if not elapsed and closed:
        # Ayın ilk günü kapanmış gün yok: tahmin son 7 kapanmış günün (geçen ayın sonu) hızıyla.
        base["team"] = first_day_team(base["team"], base["mentors"], base["gunler"], first=first, days=days, hiz7=hiz7)
        base["mentors"] = [
            {**m, **mentor_progress(urun=0, team=base["team"], mentor_total=0, elapsed=0, days=days,
                                    forecast=mentor_trend(base["gunler"], m["name"])["son7"] / len(closed) * days)}
            for m in base["mentors"]
        ]
    t = base["team"]
    canli = live_pace(t, live_total=t["toplam"] + today_total, elapsed=elapsed, days=days, hiz7=hiz7)
    canli["bugun_dahil"] = bool(today_total)
    mentors = []
    for m in base["mentors"]:
        name = m["name"]
        tr = mentor_trend(base["gunler"], name)
        gecen = prev.get(name, 0) if elapsed else None
        today_m = (bugun or {}).get("mentorlar", {}).get(name) if bugun else None
        mentors.append(
            {
                **m,
                **tr,
                "bugun": today_m,
                "urun_canli": m["urun"] + ((today_m or 0) if contiguous else 0),
                "dun_ayni": (dun_ayni or {}).get("mentorlar", {}).get(name) if dun_ayni else None,
                "gecen_ay": gecen,
                "gecen_ay_degisim": pct_change(m["urun"], gecen) if gecen else None,
            }
        )
    mentors.sort(key=lambda m: -m["urun_canli"])
    risers = [m for m in mentors if m["degisim7"] is not None and m["onceki7"] >= RISER_MIN]
    top = max(risers, key=lambda m: m["degisim7"], default=None)
    prev_total = prev.get(TOTAL, 0) if elapsed else 0
    return {
        **base,
        # Ayın ilk günü kapanmış gün yok; bugünün görüntüsü varsa mentorlar yine gösterilir.
        "available": base["available"] or bool(bugun and contiguous),
        "bugun": bugun,
        "dun_ayni": dun_ayni,
        "canli": canli,
        "gecen_ay": {"ay": prev_first, "rexven": prev_total, "degisim": pct_change(t["toplam"], prev_total)} if prev_total else None,
        "yukselen": top["name"] if top and top["degisim7"] > 0 else None,
        "mentors": mentors,
    }


def company_live(d: dict[str, Any]) -> dict[str, Any]:
    """Saf: canlı verinin şirket kısmı (iş geliştirme sayfası ve sabah özeti): bugün, dün bu saat,
    bugün dahil ay toplamı, bir üst senaryoya kalan, geçen ayla kıyas, son 14 kapanmış gün."""
    b, y = d["bugun"], d["dun_ayni"]
    c = d["canli"]
    return {
        "bugun": b["rexven"] if b else None,
        "asof": b["asof"] if b else None,
        "dun_ayni": y["rexven"] if y else None,
        "dun": d["gunler"][0]["rexven"] if d["gunler"] else None,
        **{k: c[k] for k in ("toplam", "kalan", "gunluk_gereken", "hiz7", "hedef_ad", "yetisir", "bugun_dahil")},
        "gecen_ay": d["gecen_ay"],
        "egri": [g["rexven"] for g in reversed(d["gunler"])],
    }

