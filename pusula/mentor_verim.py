"""Mentor verimliliği: mentorun müşterileri aktif mi, mentor onlara ne kadar zaman ayırıyor.

Prime bağlı değil, yalnız verimlilik içindir (yönetici, 29 Aralık 2026). Birim müşteri (Zoho Contact,
mağaza sahibi; bir müşterinin birden çok mağazası olabilir). Pencere son 28 gün.

- Aktif oran: ücretli müşterilerden son 28 günde eşik kadar Rexven ürünü çıkanların payı. Ürün Rexven'den,
  yerel iş yalnız sayıları yazar (mentor_magaza_dagilim: mentor × ücretli × ürün kovası → müşteri sayısı ve
  ürün toplamı); eşik kova sınırlarından seçilir. Rexven numarası hiçbir mağazasında olmayan müşteri
  ölçülemez (kova -1), orana girmez.
- Müşteri başı ürün: ölçülen ücretli müşterilerin 28 günlük Rexven ürünü ÷ müşteri.
- Görüşme: mentorun Zoho Meeting oturumları; müşteri odada en az 1 dk kaldıysa yapılmış sayılır, süre doluluk
  kuralıyla (birlikte geçen süre + en fazla 10 dk bekleme).
- Mail: CRM'e eşlenen Zoho Mail / Gmail trafiği (pusula.ingest.mentor_temas). Süre ölçülemez; giden mail 3 dk,
  gelen mail 1 dk sayılır (varsayım, panelde yazılı).
- Kapsama: ücretli müşterilerden son 28 günde mail ya da Bookings randevusu (iptal / gelmedi hariç) olanların
  payı. Görüşülen müşteri Bookings'ten okunur: Zoho Meeting'de müşterinin e-postası yok.
- Devir (son 90 günün satışları, pusula.ingest.mentor_devir): onboarding süresi = satış (görevin açılışı) →
  görevin "Mentor Eşleme"ye geçişi (Nihat Kemer'in metriği); ilk mentor görüşmesi = devir → mentorun o müşteriyle
  ilk Bookings randevusu (iptal / gelmedi hariç).
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.ingest.mentor_temas import ensure_schema as ensure_temas_schema
from pusula.ingest.zoho_meeting import CUSTOMER_MIN_SEC, WAIT_MIN, busy_interval
from pusula.mentor_kpi import PAID
from pusula.mentor_prim import load_mentors
from pusula.panel_data import connect

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mentor_magaza_dagilim (
    org_id      text NOT NULL DEFAULT 'rexven',
    day         date NOT NULL,
    owner       text NOT NULL,
    ucretli     boolean NOT NULL,
    kova        integer NOT NULL,
    magaza      integer NOT NULL,
    urun        integer NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, day, owner, ucretli, kova)
);
ALTER TABLE mentor_magaza_dagilim ENABLE ROW LEVEL SECURITY;
"""
# mentor_magaza_dagilim.owner: mentorun adı (reps.full_name); kova: 28 günde ürünün alt sınırı, -1 ölçülemeyen.

WINDOW = 28
ESIK = 30  # 28 günde Rexven ürünü, günde ~1
ESIKLER = (1, 10, 30, 100)  # yerel işin kova sınırlarından
MAIL_GIDEN_DK = 3
MAIL_GELEN_DK = 1
VISITED = ("katildi", "sonuc_girilmedi")  # randevu kapsamaya sayılır (iptal / gelmedi değil)
DEVIR_DAYS = 90
LATE_DAYS = 7  # devirden bu kadar gün sonra hâlâ görüşme yoksa geciken


def active_rollup(rows: list[tuple[str, bool, int, int, int]], esik: int) -> dict[str, dict[str, Any]]:
    """Saf: dağılım satırları (mentor, ücretli, kova, müşteri, ürün) → mentor başına ücretli müşterilerin
    aktifliği."""
    out: dict[str, dict[str, Any]] = defaultdict(lambda: {"olculen": 0, "olculemeyen": 0, "aktif": 0, "urun": 0})
    for owner, ucretli, kova, n, urun in rows:
        if not ucretli:
            continue
        m = out[owner]
        if kova < 0:
            m["olculemeyen"] += n
            continue
        m["olculen"] += n
        m["urun"] += urun
        if kova >= esik:
            m["aktif"] += n
    for m in out.values():
        m["aktif_oran"] = round(m["aktif"] / m["olculen"] * 100, 1) if m["olculen"] else None
        m["urun_musteri"] = round(m["urun"] / m["olculen"], 1) if m["olculen"] else None
    return dict(out)


def meeting_minutes(s: dict[str, Any], now: datetime) -> float:
    """Saf: yapılan görüşmenin süresi (dk), doluluk kuralıyla. Çıkışı kaydedilmemiş oturum (odada açık
    kalan) şimdiye kadar uzamasın diye müşterinin odadaki süresi + 10 dk bekleme ile sınırlı."""
    span = busy_interval(s["presenter_join"], s["presenter_leave"], s["customer_join"], s["customer_leave"], float(s["customer_sec"]), now)
    if not span:
        return 0.0
    return min((span[1] - span[0]).total_seconds() / 60, float(s["customer_sec"]) / 60 + WAIT_MIN)


def meeting_rollup(sessions: list[dict[str, Any]], now: datetime) -> dict[str, dict[str, Any]]:
    """Saf: mentor oturumları → mentor başına yapılan / gelinmeyen görüşme ve süre (dk)."""
    out: dict[str, dict[str, Any]] = defaultdict(lambda: {"gorusme": 0, "gelmedi": 0, "dk": 0.0})
    for s in sessions:
        m = out[s["rep_id"]]
        if float(s.get("customer_sec") or 0) < CUSTOMER_MIN_SEC:
            m["gelmedi"] += 1
        else:
            m["gorusme"] += 1
            m["dk"] += meeting_minutes(s, now)
    return dict(out)


def mentor_row(
    *,
    paid: set[str],
    act: dict[str, Any] | None,
    meet: dict[str, Any] | None,
    mail: dict[str, int] | None,
    touched: set[str],
) -> dict[str, Any]:
    """Saf: tek mentorun verimlilik satırı. touched: 28 günde mail ya da randevu olan müşteriler."""
    act = act or {"olculen": 0, "olculemeyen": 0, "aktif": 0, "urun": 0, "aktif_oran": None, "urun_musteri": None}
    meet = meet or {"gorusme": 0, "gelmedi": 0, "dk": 0.0}
    mail = mail or {"giden": 0, "gelen": 0}
    n = len(paid)
    mail_dk = mail["giden"] * MAIL_GIDEN_DK + mail["gelen"] * MAIL_GELEN_DK
    toplam_dk = meet["dk"] + mail_dk
    covered = len(touched & paid)

    def per(v: float) -> float | None:
        return round(v / n, 2) if n else None

    return {
        "ucretli": n,
        **{k: act[k] for k in ("olculen", "olculemeyen", "aktif", "aktif_oran", "urun", "urun_musteri")},
        "gorusme": meet["gorusme"],
        "gelmedi": meet["gelmedi"],
        "gorusme_saat": round(meet["dk"] / 60, 1),
        "gorusme_musteri": per(meet["gorusme"]),
        "mail_giden": mail["giden"],
        "mail_gelen": mail["gelen"],
        "mail_saat": round(mail_dk / 60, 1),
        "mail_musteri": per(mail["giden"] + mail["gelen"]),
        "toplam_saat": round(toplam_dk / 60, 1),
        "dk_musteri": round(toplam_dk / n, 1) if n else None,
        "kapsanan": covered,
        "kapsama": round(covered / n * 100, 1) if n else None,
    }


def days_between(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 86400


def duration_stats(values: list[float]) -> dict[str, Any]:
    """Saf: gün cinsinden sürelerin ortancası, ortalaması ve dağılımı."""
    if not values:
        return {"adet": 0, "ortanca": None, "ortalama": None, "bir_gun": 0, "uc_gun": 0, "yedi_gun": 0}
    return {
        "adet": len(values),
        "ortanca": round(statistics.median(values), 1),
        "ortalama": round(statistics.fmean(values), 1),
        "bir_gun": sum(v <= 1 for v in values),
        "uc_gun": sum(v <= 3 for v in values),
        "yedi_gun": sum(v <= 7 for v in values),
    }


def first_meetings(
    handovers: list[tuple[str, str | None, str | None, datetime]], visits: list[tuple[str, str, datetime]], now: datetime
) -> dict[str, dict[str, Any]]:
    """Saf: devirler (görev, müşteri, mentor, devir anı) ve mentor randevuları (mentor, müşteri, an) → mentor başına
    devirden ilk görüşmeye geçen gün, görüşmesi henüz olmayanlar ve 7 günü geçenler."""
    by_pair: dict[tuple[str, str], list[datetime]] = defaultdict(list)
    for rep, cid, at in visits:
        by_pair[(rep, cid)].append(at)
    out: dict[str, dict[str, Any]] = defaultdict(lambda: {"gunler": [], "bekleyen": 0, "geciken": 0, "devir": 0})
    for _, cid, rep, devir in handovers:
        if not rep:
            continue
        m = out[rep]
        m["devir"] += 1
        # Devirden hemen önce alınmış randevu da ilk görüşmedir (aynı gün eşleme).
        after = [at for at in by_pair.get((rep, cid or ""), []) if at >= devir - timedelta(days=1) and at <= now]
        if after:
            m["gunler"].append(max(days_between(devir, min(after)), 0.0))
        else:
            m["bekleyen"] += 1
            m["geciken"] += days_between(devir, now) > LATE_DAYS
    return dict(out)


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)
    ensure_temas_schema(conn)


def load_mentor_verim(now: datetime, esik: int = ESIK) -> dict[str, Any]:
    org = get_org_id()
    since = now - timedelta(days=WINDOW)
    with connect() as conn:
        ensure_schema(conn)
        mentors = load_mentors(conn)
        reps = list(mentors)
        emails = {e.lower(): rep for rep, (_, e) in mentors.items() if e}
        day = conn.execute("SELECT max(day) FROM mentor_magaza_dagilim WHERE org_id = %s", (org,)).fetchone()[0]
        dist = conn.execute(
            "SELECT owner, ucretli, kova, magaza, urun FROM mentor_magaza_dagilim WHERE org_id = %s AND day = %s", (org, day)
        ).fetchall()
        stores = conn.execute(
            "SELECT owner_rep_id, contact_id FROM crm_stores WHERE org_id = %s AND contact_id IS NOT NULL AND owner_rep_id = ANY(%s) AND paket = ANY(%s)",
            (org, reps, list(PAID)),
        ).fetchall()
        sessions = [
            dict(zip(("rep_email", "presenter_join", "presenter_leave", "customer_join", "customer_leave", "customer_sec"), r))
            for r in conn.execute(
                """SELECT lower(presenter_email), presenter_join, presenter_leave, customer_join, customer_leave, customer_sec
                   FROM meeting_sessions
                   WHERE org_id = %s AND lower(presenter_email) = ANY(%s) AND planned_start >= %s AND planned_start < %s""",
                (org, list(emails), since, now),
            ).fetchall()
        ]
        mails = conn.execute(
            """SELECT rep_id, contact_id, giden, count(*) FROM mentor_mailler
               WHERE org_id = %s AND at >= %s AND at < %s GROUP BY 1, 2, 3""",
            (org, since, now),
        ).fetchall()
        visits = conn.execute(
            """SELECT rep_id, contact_id FROM mentor_randevular
               WHERE org_id = %s AND at >= %s AND at < %s AND durum = ANY(%s) AND contact_id IS NOT NULL""",
            (org, since, now, list(VISITED)),
        ).fetchall()
        sync = conn.execute("SELECT synced_at FROM mentor_temas_sync WHERE org_id = %s", (org,)).fetchone()
        devir_since = now - timedelta(days=DEVIR_DAYS)
        sales = conn.execute(
            "SELECT satis_at, devir_at, durum FROM mentor_devir WHERE org_id = %s AND satis_at >= %s", (org, devir_since)
        ).fetchall()
        handovers = conn.execute(
            "SELECT task_id, contact_id, mentor_rep_id, devir_at FROM mentor_devir WHERE org_id = %s AND devir_at >= %s",
            (org, devir_since),
        ).fetchall()
        mentor_visits = conn.execute(
            """SELECT rep_id, contact_id, at FROM mentor_randevular
               WHERE org_id = %s AND at >= %s AND durum = ANY(%s) AND contact_id IS NOT NULL""",
            (org, devir_since - timedelta(days=1), list(VISITED)),
        ).fetchall()
    paid: dict[str, set[str]] = defaultdict(set)
    for rep, cid in stores:
        paid[rep].add(cid)
    for s in sessions:
        s["rep_id"] = emails[s["rep_email"]]
    meets = meeting_rollup(sessions, now)
    mail_by: dict[str, dict[str, int]] = defaultdict(lambda: {"giden": 0, "gelen": 0})
    touched: dict[str, set[str]] = defaultdict(set)
    for rep, cid, giden, n in mails:
        mail_by[rep]["giden" if giden else "gelen"] += n
        touched[rep].add(cid)
    for rep, cid in visits:
        touched[rep].add(cid)
    acts = active_rollup(dist, esik)
    firsts = first_meetings([(str(t), c, r, d) for t, c, r, d in handovers], mentor_visits, now)
    out = [
        {
            "rep_id": rep,
            "name": name,
            **mentor_row(paid=paid[rep], act=acts.get(name), meet=meets.get(rep), mail=mail_by.get(rep), touched=touched[rep]),
            "ilk_gorusme": first_row(firsts.get(rep)),
        }
        for rep, (name, _) in mentors.items()
    ]
    out.sort(key=lambda m: -m["ucretli"])
    team = mentor_row(
        paid={f"{rep}:{c}" for rep in reps for c in paid[rep]},
        act=active_rollup([("*", u, k, n, a) for _, u, k, n, a in dist], esik).get("*"),
        meet={k: sum(meets.get(rep, {}).get(k, 0) for rep in reps) for k in ("gorusme", "gelmedi", "dk")},
        mail={k: sum(mail_by[rep][k] for rep in reps) for k in ("giden", "gelen")},
        touched={f"{rep}:{c}" for rep in reps for c in touched[rep]},
    )
    return {
        "available": day is not None,
        "esik": esik,
        "esikler": list(ESIKLER),
        "gun": WINDOW,
        "baslangic": since.date(),
        "bitis": now.date(),
        "urun_gunu": day,
        "temas_senkron": sync[0] if sync else None,
        "mail_dk": {"giden": MAIL_GIDEN_DK, "gelen": MAIL_GELEN_DK},
        "ekip": {**team, "ilk_gorusme": first_row(_merge_firsts(firsts.values()))},
        "mentors": out,
        "devir_gun": DEVIR_DAYS,
        "onboarding": onboarding(sales, now),
    }


def first_row(m: dict[str, Any] | None) -> dict[str, Any]:
    """Saf: mentorun devir → ilk görüşme özeti."""
    m = m or {"gunler": [], "bekleyen": 0, "geciken": 0, "devir": 0}
    return {"devir": m["devir"], "bekleyen": m["bekleyen"], "geciken": m["geciken"], **duration_stats(m["gunler"])}


def _merge_firsts(items: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"gunler": [], "bekleyen": 0, "geciken": 0, "devir": 0}
    for m in items:
        out["gunler"] += m["gunler"]
        for k in ("bekleyen", "geciken", "devir"):
            out[k] += m[k]
    return out


def onboarding(sales: list[tuple[datetime, datetime | None, str | None]], now: datetime) -> dict[str, Any]:
    """Saf: satış → mentora devir (Nihat'ın onboarding'i) süresi, ay ay ortanca ve devredilmeyi bekleyenler."""
    done = [days_between(s, d) for s, d, _ in sales if d]
    months: dict[str, list[float]] = defaultdict(list)
    for s, d, _ in sales:
        if d:
            months[s.strftime("%Y-%m")].append(days_between(s, d))
    waiting: dict[str, list[float]] = defaultdict(list)
    for s, d, durum in sales:
        if not d:
            waiting[durum or "—"].append(days_between(s, now))
    return {
        "satis": len(sales),
        **duration_stats(done),
        "aylik": [{"ay": k, "adet": len(v), "ortanca": round(statistics.median(v), 1)} for k, v in sorted(months.items())],
        "bekleyen": sum(len(v) for v in waiting.values()),
        "bekleyen_durum": sorted(
            ({"durum": k, "adet": len(v), "en_eski_gun": round(max(v))} for k, v in waiting.items()), key=lambda r: -r["adet"]
        ),
    }
