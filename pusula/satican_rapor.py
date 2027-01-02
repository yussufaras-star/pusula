"""SatıCan'ın günü: Canlı panelde temsilciler gibi bir satır ve her akşam yöneticiye gün sonu raporu (Yusuf, 2 Oca 2027).

Sayım satican_arama'dan: her arama bir satır; biten aramanın süresi, nasıl bittiği (satican_sonrasi.call_kind) ve
sonucu refresh'te yazılır. Ulaşma kişi başınadır: aranan kişilerden müşterinin konuştuğu. Sesli mesaj ve açıp tek
kelime etmeden kapatan ulaşılamadı sayılır.

Ekip kıyası son iş günlerinin giden aramalarından (Zoho): "hat açıldı" süresi olan görüşme, "30 sn+" gerçek görüşme.
SatıCan'da hat açıldı = sessiz + konuştu (sesli mesaj hariç). Eski aday: kaydı 30 günden eski (SatıCan'ın havuzu).
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import Any

from psycopg.rows import dict_row

from pusula import satican_arama
from pusula.config import get_org_id, panel_url
from pusula.metrics import TZ
from pusula.panel_data import _sales_rep_sql, connect, fmt_day
from pusula.satican_sonrasi import HOT, OUTCOME_LABEL
from pusula.temas import duration_sec, is_giden_arama_sql, is_giden_gorusme_sql, is_temas_sql

log = logging.getLogger(__name__)

PANEL_PATH = "/#/satis/satican"
KINDS = ("baglanmadi", "sesli_mesaj", "sessiz", "konustu")
TALK_MIN = 30  # sn; bundan kısası selamlaşıp kapatma
LIVE_CALL = timedelta(minutes=5)  # son arama bu kadar yeniyse hâlâ hatta sayılır
ACTIVE = timedelta(minutes=20)  # arama penceresinde bundan uzun arama yoksa "boşta"
TEAM_DAYS = 20

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS satican_gun_sonu (
    org_id   text NOT NULL,
    gun      date NOT NULL,
    gonderildi timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, gun)
);
ALTER TABLE satican_gun_sonu ENABLE ROW LEVEL SECURITY;
"""


def _span(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), TZ)
    return start, start + timedelta(days=1)


def day_rows(conn: Any, day: date) -> list[dict[str, Any]]:
    """O gün yapılan aramalar (ekip tanışması hariç)."""
    start, end = _span(day)
    return conn.cursor(row_factory=dict_row).execute(
        """SELECT telefon, etiket, kaynak, durum, planlanan, sure, cevap, sonuc, acilis FROM satican_arama
           WHERE org_id = %s AND planlanan >= %s AND planlanan < %s
             AND durum IN ('gonderildi', 'arandi', 'ulasilamadi') AND coalesce(created_by, '') NOT LIKE 'ekip:%%'
           ORDER BY planlanan""", (get_org_id(), start, end)).fetchall()


def _pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def day_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Saf: günün aramalarından sayılar. Süren ya da sonucu henüz yazılmamış arama 'suruyor' sayılır."""
    kinds: Counter[str] = Counter()
    people: set[str] = set()
    opened: set[str] = set()
    reached: set[str] = set()
    talked: set[str] = set()
    talks: list[int] = []
    results: Counter[str] = Counter()
    hours: Counter[int] = Counter()
    for r in rows:
        kind = r.get("cevap") or "suruyor"
        kinds[kind] += 1
        people.add(r["telefon"])
        hours[r["planlanan"].astimezone(TZ).hour] += 1
        if kind in ("sessiz", "konustu"):
            opened.add(r["telefon"])
        if kind == "konustu":
            reached.add(r["telefon"])
            talks.append(int(r.get("sure") or 0))
            if (r.get("sure") or 0) >= TALK_MIN:
                talked.add(r["telefon"])
            if r.get("sonuc") and r["sonuc"] != "ulasilamadi":
                results[r["sonuc"]] += 1
    at = [r["planlanan"] for r in rows]
    return {
        "arama": len(rows), "kisi": len(people), "cevap": {k: kinds.get(k, 0) for k in (*KINDS, "suruyor")},
        "acilan": len(opened), "acilan_orani": _pct(len(opened), len(people)),
        "ulasilan": len(reached), "ulasma_orani": _pct(len(reached), len(people)),
        "gorusme_30": len(talked), "gorusme_30_orani": _pct(len(talked), len(people)),
        "sure_ort": round(sum(talks) / len(talks)) if talks else None, "konusma_sn": sum(talks),
        "sonuc": dict(results.most_common()), "sicak": sum(results.get(k, 0) for k in HOT),
        "saat": [{"hour": h, "arama": hours.get(h, 0)} for h in range(9, 21)],
        "ilk": min(at) if at else None, "son": max(at) if at else None,
    }


def ab_stats(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Saf: açılış gruplarına göre: arama, hattı açan, açıp konuşan (ilk saniyelerde kapatmayan), 30 sn+, sıcak."""
    out: dict[str, dict[str, Any]] = {}
    for group in ("A", "B"):
        mine = [r for r in rows if r.get("acilis") == group and r.get("cevap")]
        opened = [r for r in mine if r["cevap"] in ("sessiz", "konustu")]
        spoke = [r for r in opened if r["cevap"] == "konustu"]
        out[group] = {"arama": len(mine), "acilan": len(opened), "konustu": len(spoke),
                      "konusma_orani": _pct(len(spoke), len(opened)),
                      "gorusme_30": sum(1 for r in spoke if (r.get("sure") or 0) >= TALK_MIN),
                      "sicak": sum(1 for r in spoke if r.get("sonuc") in HOT)}
    return out


def status(rows: list[dict[str, Any]], now: datetime, acik: bool) -> str:
    """Saf: temsilci durumlarıyla aynı dil: aramada, aktif, bosta, mesai_disi (hat kapalıysa da mesai dışı)."""
    if not acik or not satican_arama.in_window(now):
        return "mesai_disi"
    live = [r["planlanan"] for r in rows if r.get("durum") == "gonderildi" and not r.get("cevap")]
    if live and now - max(live) <= LIVE_CALL:
        return "aramada"
    last = max((r["planlanan"] for r in rows), default=None)
    return "aktif" if last and now - last <= ACTIVE else "bosta"


def queue_counts(conn: Any) -> dict[str, int]:
    """Sırada bekleyenler: ilk arama (1.Arama havuzu), 48 saat içinde ikinci arama, bekletilen yeni kayıt."""
    rows = conn.execute(
        """SELECT coalesce(etiket, ''), kaynak, count(*) FROM satican_arama
           WHERE org_id = %s AND durum = 'bekliyor' GROUP BY 1, 2""", (get_org_id(),)).fetchall()
    out = {"ilk": 0, "ikinci": 0, "yeni_bekleyen": 0, "diger": 0}
    for etiket, kaynak, n in rows:
        key = ("ikinci" if etiket == satican_arama.SECOND_TAG else "ilk" if etiket == satican_arama.FIRST_TAG
               else "yeni_bekleyen" if kaynak == "kural" and satican_arama.NEW_LEADS_PAUSED else "diger")
        out[key] += n
    return out


def live(now: datetime | None = None) -> dict[str, Any]:
    """Canlı paneldeki SatıCan satırı."""
    now = now or datetime.now(TZ)
    with connect() as conn:
        rows = day_rows(conn, now.astimezone(TZ).date())
        queue = queue_counts(conn)
    acik = satican_arama.enabled()
    return {**day_stats(rows), "durum": status(rows, now, acik), "acik": acik, "sira": queue,
            "yeni_beklemede": satican_arama.NEW_LEADS_PAUSED}


def team_baseline(conn: Any, day: date, days: int = TEAM_DAYS) -> dict[str, Any] | None:
    """Ekibin son iş günlerindeki giden aramaları, SatıCan'la aynı ölçüyle (kişi başına)."""
    g, opened, dur, temas = is_giden_arama_sql("e"), is_giden_gorusme_sql("e"), duration_sec("e"), is_temas_sql("e")
    local = "(e.occurred_at AT TIME ZONE 'Europe/Istanbul')::date"
    old = "l.created_at < e.occurred_at - interval '30 days'"
    row = conn.execute(
        f"""WITH gunler AS (
              SELECT {local} AS gun FROM events e JOIN reps r ON r.org_id = e.org_id AND r.rep_id = e.rep_id
              WHERE e.org_id = %s AND {_sales_rep_sql()} AND e.channel = 'call' AND e.direction = 'outbound'
                AND e.occurred_at < %s AND e.occurred_at > %s - interval '60 days'
              GROUP BY 1 HAVING count(*) >= 50 ORDER BY 1 DESC LIMIT %s),
            gunluk AS (
              SELECT {local} AS gun, e.rep_id, e.thread_id, {dur} AS sure, ({g}) AS giden, ({opened}) AS acilan,
                     ({temas}) AS temas, coalesce({old}, false) AS eski
              FROM events e JOIN reps r ON r.org_id = e.org_id AND r.rep_id = e.rep_id
              LEFT JOIN leads l ON l.org_id = e.org_id AND l.thread_id = e.thread_id
              WHERE e.org_id = %s AND {_sales_rep_sql()} AND e.channel = 'call'
                AND {local} IN (SELECT gun FROM gunler))
            SELECT count(DISTINCT (gun, rep_id)) FILTER (WHERE giden),
                   count(*) FILTER (WHERE giden),
                   count(DISTINCT (gun, rep_id, thread_id)) FILTER (WHERE giden),
                   count(DISTINCT (gun, rep_id, thread_id)) FILTER (WHERE giden AND acilan),
                   count(DISTINCT (gun, rep_id, thread_id)) FILTER (WHERE giden AND acilan AND sure >= %s),
                   count(DISTINCT (gun, rep_id, thread_id)) FILTER (WHERE giden AND eski),
                   count(DISTINCT (gun, rep_id, thread_id)) FILTER (WHERE giden AND eski AND acilan),
                   count(DISTINCT (gun, rep_id, thread_id)) FILTER (WHERE giden AND eski AND acilan AND sure >= %s),
                   avg(sure) FILTER (WHERE giden AND temas),
                   sum(sure) FILTER (WHERE giden AND acilan),
                   (SELECT count(*) FROM gunler)
            FROM gunluk""",
        (get_org_id(), _span(day)[0], _span(day)[0], days, get_org_id(), TALK_MIN, TALK_MIN)).fetchone()
    rep_days, calls, people, opened_n, talked, old_n, old_opened, old_talked, avg_dur, talk_sec, n_days = row
    if not rep_days:
        return None
    return {
        "gun": n_days, "temsilci_gun": rep_days, "arama_gunluk": round(calls / rep_days), "kisi_gunluk": round(people / rep_days),
        "acilan_orani": _pct(opened_n, people), "gorusme_30_orani": _pct(talked, people),
        "eski_acilan_orani": _pct(old_opened, old_n), "eski_gorusme_30_orani": _pct(old_talked, old_n),
        "sure_ort": round(float(avg_dur)) if avg_dur is not None else None,
        "konusma_dk_gunluk": round(float(talk_sec or 0) / 60 / rep_days),
    }


def _dur(sec: int | None) -> str:
    if not sec:
        return "—"
    m, s = divmod(int(sec), 60)
    return f"{m} dk {s} sn" if m else f"{s} sn"


def _rate(v: float | None) -> str:
    return "—" if v is None else f"%{v:.0f}"


def ab_line(ab: dict[str, dict[str, Any]]) -> str | None:
    """Saf: açılış denemesinin tek satırı; denemede arama yoksa None."""
    if not any(g["arama"] for g in ab.values()):
        return None
    parts = [f"{k} ({'yapay zekâ açılışta' if k == 'A' else 'yapay zekâ ilk cevaptan sonra'}): açan {g['acilan']}, "
             f"konuşan {g['konustu']} ({_rate(g['konusma_orani'])}), 30 sn+ {g['gorusme_30']}, sıcak {g['sicak']}"
             for k, g in ab.items()]
    return "Açılış denemesi · " + " | ".join(parts)


def report_text(day: date, s: dict[str, Any], team: dict[str, Any] | None, queue: dict[str, int], base: str,
                ab: dict[str, dict[str, Any]] | None = None) -> str:
    """Saf: yöneticiye gün sonu mesajı."""
    c = s["cevap"]
    lines = [f"**SatıCan gün sonu · {fmt_day(day)}**"]
    if not s["arama"]:
        lines.append("Bugün arama yapılmadı.")
    else:
        span = f"{s['ilk'].astimezone(TZ):%H:%M}–{s['son'].astimezone(TZ):%H:%M}"
        lines += [
            f"Arama: {s['arama']} ({s['kisi']} kişi) · {span}",
            f"Ulaşılan: {s['ulasilan']} kişi ({_rate(s['ulasma_orani'])}) · 30 sn'yi geçen görüşme "
            f"{s['gorusme_30']} ({_rate(s['gorusme_30_orani'])})",
            f"Ulaşılamayan: bağlanmadı {c['baglanmadi']} · sesli mesaj {c['sesli_mesaj']} · açıp konuşmadan kapattı "
            f"{c['sessiz']}" + (f" · sonucu bekleyen {c['suruyor']}" if c["suruyor"] else ""),
            f"Konuşma: toplam {round(s['konusma_sn'] / 60)} dk · ulaşılan görüşme ortalaması {_dur(s['sure_ort'])}",
        ]
        if s["sonuc"]:
            lines.append("Sonuç: " + " · ".join(f"{OUTCOME_LABEL.get(k, k).replace('İ', 'i').lower()} {n}" for k, n in s["sonuc"].items()))
        if team:
            lines.append(
                f"Ekip kıyası (son {team['gun']} iş günü): hat açılan ekipte {_rate(team['acilan_orani'])}, eski "
                f"adayda {_rate(team['eski_acilan_orani'])}; SatıCan'da {_rate(s['acilan_orani'])}. 30 sn+ görüşme "
                f"ekipte {_rate(team['gorusme_30_orani'])}, eski adayda {_rate(team['eski_gorusme_30_orani'])}; "
                f"SatıCan'da {_rate(s['gorusme_30_orani'])}.")
        if ab and (line := ab_line(ab)):
            lines.append(line)
    wait = f"Sıra: ilk aramayı bekleyen {queue['ilk']} aday, ikinci aramayı bekleyen {queue['ikinci']}"
    if queue["yeni_bekleyen"] or satican_arama.NEW_LEADS_PAUSED:
        wait += f"; yeni kayıtlar beklemede ({queue['yeni_bekleyen']})"
    lines += [wait, f"[SatıCan]({base}{PANEL_PATH})"]
    return "\n".join(lines)


def send_day(day: date | None = None, *, send: bool = True, force: bool = False) -> dict[str, Any]:
    """Gün sonu raporu yöneticiye bir kez (akşam işi pencere kapanınca çağırır)."""
    from pusula.block_share import send_with_copy
    from pusula.panel_auth import ADMIN_EMAIL

    day = day or datetime.now(TZ).date()
    with connect() as conn:
        conn.execute(SCHEMA_SQL)
        if send and not force and conn.execute("SELECT 1 FROM satican_gun_sonu WHERE org_id = %s AND gun = %s",
                                               (get_org_id(), day)).fetchone():
            conn.commit()
            return {"gonderildi": False, "neden": "bugün gönderildi"}
        rows = day_rows(conn, day)
        stats = day_stats(rows)
        queue = queue_counts(conn)
        try:
            team = team_baseline(conn, day)
        except Exception:  # noqa: BLE001 — kıyas olmadan da rapor gitsin
            log.exception("SatıCan ekip kıyası hesaplanamadı")
            conn.rollback()
            team = None
        text = report_text(day, stats, team, queue, panel_url(), ab_stats(rows))
        if send:
            send_with_copy(text, ADMIN_EMAIL)
            conn.execute("INSERT INTO satican_gun_sonu (org_id, gun) VALUES (%s, %s) ON CONFLICT (org_id, gun) "
                         "DO UPDATE SET gonderildi = now()", (get_org_id(), day))
        conn.commit()
    return {"gonderildi": send, "metin": text}


def send_missed(now: datetime | None = None) -> dict[str, Any] | None:
    """Akşam işi düştüyse dünkü rapor sabahın ilk saatlik işinde gider (bir kez)."""
    now = now or datetime.now(TZ)
    if now.astimezone(TZ).hour >= 12:
        return None
    return send_day(now.astimezone(TZ).date() - timedelta(days=1))
