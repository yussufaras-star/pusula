"""Satış genel bakışı: edinme ve elde tutma tek panoda (finans Genel'in satıştaki karşılığı).

Kaynaklar (diğer kartlarla aynı tanımlar):
- Ciro: deal_packages, "Kapandı Kazanıldı", TL, kapanış günü (ciro trendi ve
  prim kartıyla aynı). Re-Co paketleri elde tutma cirosu (mevcut müşteriye
  yenileme), geri kalanı edinme cirosu.
- Gelen lead: Zoho'da oluşturulduğu gün (lead_attribution.zoho_created_at,
  lead ↔ ciro kartıyla aynı); toplu aktarım günleri sayılmaz.
- Churn ve vadesi yaklaşanlar: pusula.churn (Elde tutma raporlarıyla aynı).

Seri haftalık (pazartesi başlar); süren hafta işaretli. Nisan 2026 öncesi CRM
taşıma dönemi, satış verisi güvenilmez: seri oradan önce başlamaz. "Aynı güne
kadar": bu ay 1→bugün ile geçen ay 1→aynı gün (süren ayı tam ayla kıyaslamak
yanıltır).

Geçen yılla kıyas (year_over_year): aylık, yalnız paket satışı. Edinme = Rexven
Premium, Plus ve Premium-Kamp; elde tutma = Re-Co. Zoho CRM Ekim 2025'te canlıya
geçti; öncesinin edinmesi sales_history tablosunda (rakamlar repoda değil): Ocak–Haziran
2025 satış ekibinin aylık takip tablosundan, Temmuz–21 Ağustos 2025 eski CRM Verimor'dan.
Kayıt ay ortasında bitiyorsa (bit) o ay iki yılda da aynı güne kadar kıyaslanır. Kaydı
olmayan günler ve o dönemin Re-Co'su "ölçülemedi" döner (sıfır değil).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from pusula.ciro_trend import change, same_day_last_month, week_start
from pusula.config import get_org_id
from pusula.lead_ciro import SERIES_START, split_imports
from pusula.panel_ciro import REAL_SALES_START, add_months, fmt_tl, month_first, month_last
from pusula.panel_data import connect
from pusula.sales_bridge import MONTHS, tl_short
from pusula.sifir_satis import WON_STAGE

SPANS = ("3", "6", "12", "yil")
LEAD_DROP = -15.0  # geçen hafta gelen lead, önceki haftaya göre %
CIRO_DROP = -15.0  # bu ay aynı güne kadar ciro, geçen aya göre %
YOY_START = date(2025, 10, 1)  # Zoho CRM canlı; öncesinin satış kaydı yok
YOY_MONTHS = 12
EDINME_PACKAGES = ("Rexven-Premium", "Rexven-Plus", "Rexven-Premium-Kamp")
# Zoho öncesi aylık satış: "AYLIK SATIŞ TAKİBİ" › AYLIK PAKET DAĞILIMI (Tedarik Premium + Premium+Kamp
# + Plus). Tabloda Re-Co yok; elde tutma o aylarda ölçülemez. Satırlar elle yüklenir.
HISTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS sales_history (
    org_id text NOT NULL,
    ay     date NOT NULL,
    kisim  text NOT NULL,
    adet   integer NOT NULL,
    ciro   numeric NOT NULL,
    kaynak text NOT NULL,
    PRIMARY KEY (org_id, ay, kisim)
);
ALTER TABLE sales_history ADD COLUMN IF NOT EXISTS bit date;
ALTER TABLE sales_history ENABLE ROW LEVEL SECURITY;
"""
HISTORY_SOURCES = {"tablo": "satış takip tablosundan", "verimor": "Verimor CRM'den"}
# ay → (adet, ciro, kaydın son günü ya da None = tam ay, kaynak)
History = dict[date, tuple[float, float, "date | None", str]]
UPCOMING_ALERT_DAYS = 14
LOST_ALERT_DAYS = 30

_WON_DAY = "coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date)"

# gün → [edinme satış, edinme ciro, yenileme adedi, elde ciro]
Deals = dict[date, list[float]]


def span_start(span: str, today: date) -> date:
    """Seçili dönemin ilk günü (haftaya hizalanmadan önce)."""
    if span == "yil":
        return date(today.year, 1, 1)
    m = add_months(month_first(today), -int(span))
    last = (add_months(m, 1) - timedelta(days=1)).day
    return m.replace(day=min(today.day, last)) + timedelta(days=1)


def series(leads: dict[date, float], deals: Deals, first: date, today: date) -> list[dict[str, Any]]:
    """Saf: haftalık gelen lead, edinme ve elde tutma cirosu."""
    agg: dict[date, list[float]] = defaultdict(lambda: [0.0] * 5)
    for day, n in leads.items():
        agg[week_start(day)][0] += n
    for day, (s, e, r, k) in deals.items():
        row = agg[week_start(day)]
        row[1] += s
        row[2] += e
        row[3] += r
        row[4] += k
    rows = []
    wk = week_start(first)
    current = week_start(today)
    while wk <= current:
        lead, satis, edinme, yenileme, elde = agg.get(wk, [0.0] * 5)
        rows.append({
            "bas": wk, "bit": wk + timedelta(days=6),
            "lead": int(lead), "satis": int(satis), "yenileme": int(yenileme),
            "edinme": round(edinme, 2), "elde": round(elde, 2), "ciro": round(edinme + elde, 2),
            "suruyor": wk == current,
        })
        wk += timedelta(weeks=1)
    return rows


def _sum(deals: Deals, a: date, b: date) -> list[float]:
    out = [0.0] * 4
    for day, vals in deals.items():
        if a <= day <= b:
            for i, v in enumerate(vals):
                out[i] += v
    return out


def _leads(leads: dict[date, float], a: date, b: date) -> int:
    return int(sum(v for d, v in leads.items() if a <= d <= b))


def month_to_date(leads: dict[date, float], deals: Deals, today: date) -> dict[str, Any]:
    """Saf: bu ay 1→bugün ile geçen ay 1→aynı gün."""
    m, pm = month_first(today), add_months(month_first(today), -1)
    pd = same_day_last_month(today)
    s, e, r, k = _sum(deals, m, today)
    ps, pe, pr, pk = _sum(deals, pm, pd)
    lead, plead = _leads(leads, m, today), _leads(leads, pm, pd)
    return {
        "bas": m, "bit": today, "onceki_bas": pm, "onceki_bit": pd,
        "ciro": round(e + k, 2), "onceki_ciro": round(pe + pk, 2), "degisim": change(e + k, pe + pk),
        "edinme": {"ciro": round(e, 2), "onceki_ciro": round(pe, 2), "degisim": change(e, pe),
                   "satis": int(s), "onceki_satis": int(ps),
                   "lead": lead, "onceki_lead": plead, "degisim_lead": change(lead, plead)},
        "elde": {"ciro": round(k, 2), "onceki_ciro": round(pk, 2), "degisim": change(k, pk),
                 "yenileme": int(r), "onceki_yenileme": int(pr)},
    }


def span_totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    lead = sum(r["lead"] for r in rows)
    edinme = sum(r["edinme"] for r in rows)
    return {
        "ciro": round(sum(r["ciro"] for r in rows), 2),
        "edinme": round(edinme, 2),
        "elde": round(sum(r["elde"] for r in rows), 2),
        "lead": lead,
        "satis": sum(r["satis"] for r in rows),
        "yenileme": sum(r["yenileme"] for r in rows),
        # Süren hafta lead'i satışa dönmemiş olabilir; lead başı ciro tamamlanmış haftalardan.
        "lead_basi_ciro": _per_lead([r for r in rows if not r["suruyor"]]),
    }


def _per_lead(rows: list[dict[str, Any]]) -> float | None:
    lead = sum(r["lead"] for r in rows)
    return round(sum(r["edinme"] for r in rows) / lead, 2) if lead else None


def _num(v: float) -> str:
    return f"{v:.1f}".replace(".", ",")


def _pct(v: float) -> str:
    return f"%{abs(round(v))}"


def alerts(
    rows: list[dict[str, Any]],
    mtd: dict[str, Any],
    churn: dict[str, Any] | None,
    sonar: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Saf: panoda öne çıkan maddeler (en önemli önce). ton: critical | warning."""
    out: list[dict[str, Any]] = []
    done = [r for r in rows if not r["suruyor"]]
    if len(done) >= 2:
        last, prev = done[-1], done[-2]
        ch = change(last["lead"], prev["lead"])
        if ch is not None and ch <= LEAD_DROP:
            out.append({
                "ton": "warning", "baslik": f"Gelen lead {_pct(ch)} azaldı",
                "metin": f"Geçen hafta {last['lead']} lead geldi, önceki hafta {prev['lead']}. Kanal kırılımına bak.",
                "href": "#/raporlar", "kisim": "edinme",
            })
    for part, name, href in (("edinme", "Edinme", "#/raporlar"), ("elde", "Elde tutma", "#/elde-tutma")):
        p = mtd[part]
        if p["degisim"] is not None and p["degisim"] <= CIRO_DROP:
            out.append({
                "ton": "critical" if p["degisim"] <= 2 * CIRO_DROP else "warning",
                "baslik": f"{name} cirosu {_pct(p['degisim'])} geride",
                "metin": "Bu ay aynı güne kadar, geçen aya göre.",
                "href": href, "kisim": part, "tutar": p["ciro"], "onceki": p["onceki_ciro"],
            })
    if churn and churn.get("available"):
        soon = [r for r in churn.get("yaklasan") or [] if r["kalan_gun"] <= UPCOMING_ALERT_DAYS]
        if soon:
            out.append({
                "ton": "warning", "baslik": f"{len(soon)} aboneliğin vadesi {UPCOMING_ALERT_DAYS} gün içinde",
                "metin": "Henüz yenilemediler; Re-Co listesinden ara.",
                "href": "#/elde-tutma", "kisim": "elde", "tutar": round(sum(r.get("tutar") or 0 for r in soon), 2),
            })
        after = churn.get("kayip_sonrasi") or {}
        if after.get("premium_fiyat"):
            out.append({
                "ton": "warning", "baslik": f"{after['premium_fiyat']} eski abone hâlâ premium fiyatında",
                "metin": "Ücretli paketi bıraktı ama ürünü hâlâ %15'in altında marjla alıyor; Rexven'de paketini düşür.",
                "href": "#/elde-tutma", "kisim": "elde",
            })
        lost = [r for r in churn.get("kaybedilen") or [] if 0 <= r["gecen_gun"] <= LOST_ALERT_DAYS]
        if lost:
            out.append({
                "ton": "warning", "baslik": f"Son {LOST_ALERT_DAYS} günde {len(lost)} müşteri yenilemedi",
                "metin": "Geri kazanma listesinde.",
                "href": "#/elde-tutma", "kisim": "elde", "tutar": round(sum(r.get("tutar") or 0 for r in lost), 2),
            })
    if sonar:
        for g in sonar.get("gerileyen") or []:
            out.append({
                "ton": "warning", "baslik": f"SONAR-41 geriledi: {g['ad']}",
                "metin": f"Son 4 haftada {_num(g['b'])}, önceki 4 haftada {_num(g['a'])} ({g['kod']}).",
                "href": "#/gorusmeler", "kisim": "edinme",
            })
    order = {"critical": 0, "warning": 1}
    return sorted(out, key=lambda a: order[a["ton"]])


def build(
    leads: dict[date, float], deals: Deals, span: str, today: date,
    churn: dict[str, Any] | None = None, sonar: dict[str, Any] | None = None,
) -> dict[str, Any]:
    first = max(span_start(span, today), REAL_SALES_START)
    rows = series(leads, deals, first, today)
    mtd = month_to_date(leads, deals, today)
    elde: dict[str, Any] = {}
    if churn and churn.get("available"):
        year = churn.get("son_12_ay") or {}
        elde = {
            "churn": year.get("churn"), "tam_churn": year.get("tam_churn"),
            "vadesi_dolan": year.get("yeniledi", 0) + year.get("kaybedildi", 0), "kaybedildi": year.get("kaybedildi", 0),
            "ucretsiz": year.get("ucretsiz", 0), "tamamen": year.get("tamamen", 0),
            "yaklasan": len(churn.get("yaklasan") or []), "yaklasan_gun": churn.get("yaklasan_gun"),
            "olcum": churn.get("olcum"),
        }
    return {
        "available": True,
        "span": span,
        "bas": rows[0]["bas"] if rows else first,
        "seri": rows,
        "toplam": span_totals(rows),
        "bu_ay": mtd,
        "elde": elde,
        "uyarilar": alerts(rows, mtd, churn, sonar),
    }


Prev = tuple[float, float, str] | None  # (adet, ciro, kaynak)


def _part(n: float, c: float, prev: Prev) -> dict[str, Any]:
    out: dict[str, Any] = {"ciro": round(c, 2), "adet": int(n)}
    if prev is None:
        return {**out, "onceki_ciro": None, "onceki_adet": None, "degisim": None, "kaynak": None}
    pn, pc, src = prev
    return {**out, "onceki_ciro": round(pc, 2), "onceki_adet": int(pn), "degisim": change(c, pc), "kaynak": src}


def year_over_year(
    deals: Deals,
    today: date,
    sheet: History | None = None,
    leads: dict[date, float] | None = None,
) -> dict[str, Any]:
    """Saf: son 12 ay, her ay geçen yılın aynı ayıyla. Süren ay iki yılda da aynı güne kadar.
    sheet: Zoho öncesi aylık edinme (History), Pusula kaydı olmayan aylar için.
    leads: günlük gelen lead (toplu aktarımsız); kaydı SERIES_START'ta başlar.
    Geçen yılın ayı ölçülemiyorsa önceki değerler None; toplam her kısım için yalnız kıyaslanabilir aylar."""
    sheet = sheet or {}
    lead_rows: list[tuple[dict[str, Any], tuple[float, float, int, int]]] = []
    rows = []
    sums: dict[str, list[float]] = {k: [0.0] * 4 for k in ("edinme", "elde", "ciro")}
    months: dict[str, list[dict[str, Any]]] = {k: [] for k in sums}
    first = add_months(month_first(today), -(YOY_MONTHS - 1))
    for i in range(YOY_MONTHS):
        m = add_months(first, i)
        running = m == month_first(today)
        end = today if running else month_last(m)
        pm = add_months(m, -12)
        pend = pm.replace(day=min(end.day, month_last(pm).day))
        hist = sheet.get(pm) if not running else None  # geçmiş kayıt; süren ayla kıyaslanmaz
        cut = hist[2] if hist and hist[2] and hist[2] < month_last(pm) else None
        if cut:  # kayıt ay ortasında bitiyor: bu yıl da aynı güne kadar
            end, pend = m.replace(day=cut.day), cut
        s, e, rn, k = _sum(deals, m, end)
        p = _sum(deals, pm, pend) if pm >= YOY_START else None
        cur = {"edinme": (s, e), "elde": (rn, k), "ciro": (s + rn, e + k)}
        prev: dict[str, Prev] = {
            "edinme": (p[0], p[1], "pusula") if p else (hist[0], hist[1], hist[3]) if hist else None,
            "elde": (p[2], p[3], "pusula") if p else None,
            "ciro": (p[0] + p[2], p[1] + p[3], "pusula") if p else None,
        }
        row: dict[str, Any] = {
            "ay": m, "bit": end, "onceki_ay": pm, "onceki_bit": pend, "suruyor": running, "kesik": cut is not None,
        }
        ln = _leads(leads, m, end) if leads is not None else 0
        pl = _leads(leads, pm, pend) if leads is not None and pm >= SERIES_START and p else None
        row["lead"] = {"sayi": ln, "onceki": pl, "degisim": change(ln, pl) if pl is not None else None}
        if pl is not None and p:
            lead_rows.append((row, (e, p[1], int(s), int(p[0]))))
        for key, (n, c) in cur.items():
            row[key] = _part(n, c, prev[key])
            pv = prev[key]
            if pv is not None:
                acc = sums[key]
                acc[0] += n
                acc[1] += c
                acc[2] += pv[0]
                acc[3] += pv[1]
                months[key].append(row)
        rows.append(row)
    toplam = {}
    for key, (n, c, pn, pc) in sums.items():
        got = months[key]
        srcs = {r[key]["kaynak"] for r in got}
        toplam[key] = {
            **_part(n, c, (pn, pc, "pusula" if srcs == {"pusula"} else "gecmis") if got else None),
            "ay_sayisi": len(got),
            "bas": got[0]["ay"] if got else None,
            "bit": got[-1]["bit"] if got else None,
        }
    toplam["lead"] = _lead_total(lead_rows)
    note = history_note(sheet)
    return {
        "available": True, "ilk": YOY_START, "aylar": rows, "toplam": toplam, "gecmis_notu": note,
        "tespitler": yoy_findings(toplam, note),
    }


def _day(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]}"


def history_note(sheet: History) -> str | None:
    """Saf: Zoho öncesi kaydın kaynakları ve boşluğu, okunur. Ör. "Ocak–Haziran 2025 satış takip
    tablosundan, Temmuz–21 Ağustos 2025 Verimor CRM'den; 22 Ağustos–30 Eylül 2025 ölçülemedi." """
    if not sheet:
        return None
    groups: list[list[Any]] = []  # [kaynak, ilk ay, son ay, son gün]
    for ay, (_, _, bit, src) in sorted(sheet.items()):
        if groups and groups[-1][0] == src and add_months(groups[-1][2], 1) == ay and not groups[-1][3]:
            groups[-1][2], groups[-1][3] = ay, bit
        else:
            groups.append([src, ay, ay, bit])
    parts = []
    for src, a, b, bit in groups:
        partial = bit is not None and bit < month_last(b)
        end = _day(bit) if partial else MONTHS[b.month - 1]
        span = (f"1–{end}" if partial else end) if a == b else f"{MONTHS[a.month - 1]}–{end}"
        parts.append(f"{span} {b.year} {HISTORY_SOURCES.get(src, src)}")
    _, _, b, bit = groups[-1]
    gap = (bit if bit is not None and bit < month_last(b) else month_last(b)) + timedelta(days=1)
    text = ", ".join(parts)
    if gap < YOY_START:
        last = YOY_START - timedelta(days=1)
        text += f"; {_day(gap)}–{_day(last)} {last.year} ölçülemedi"
    return text + "."


def _lead_total(got: list[tuple[dict[str, Any], tuple[float, float, int, int]]]) -> dict[str, Any]:
    """Lead kaydı iki yılda da olan aylar: gelen lead, edinme satışı, dönüşüm ve lead başı ciro."""
    if not got:
        return {"ay_sayisi": 0}
    n = sum(r["lead"]["sayi"] for r, _ in got)
    pn = sum(r["lead"]["onceki"] for r, _ in got)
    c, pc, sat, psat = (sum(x[i] for _, x in got) for i in range(4))

    def rate(a: float, b: float) -> float | None:
        return round(100 * a / b, 2) if b else None

    return {
        "ay_sayisi": len(got), "bas": got[0][0]["ay"], "bit": got[-1][0]["bit"],
        "sayi": n, "onceki": pn, "degisim": change(n, pn),
        "satis": int(sat), "onceki_satis": int(psat),
        "donusum": rate(sat, n), "onceki_donusum": rate(psat, pn),
        "lead_basi": round(c / n, 2) if n else None, "onceki_lead_basi": round(pc / pn, 2) if pn else None,
    }


def _span_label(a: date, b: date) -> str:
    if (a.year, a.month) == (b.year, b.month):
        return f"{MONTHS[a.month - 1]} {a.year}"
    return f"{MONTHS[a.month - 1]}–{MONTHS[b.month - 1]} {b.year}"


def _n(v: int) -> str:
    return f"{v:,}".replace(",", ".")


def _pct1(v: float) -> str:
    return "%" + f"{v:.1f}".replace(".", ",")


def _direction(ch: float, up: str, down: str) -> str:
    return f"{_pct(ch)} {up if ch >= 0 else down}"


def yoy_findings(toplam: dict[str, Any], note: str | None = None) -> list[dict[str, Any]]:
    """Saf: geçen yılla kıyasın tespitleri (en önemli önce). ton: good | bad; kisim panodaki kapsam."""
    out: list[dict[str, Any]] = []
    e, k, t, ld = toplam["edinme"], toplam["elde"], toplam["ciro"], toplam["lead"]
    if e["degisim"] is not None:
        src = f" Geçen yıl: {note} Bu kayıtlarda yenileme yok." if e["kaynak"] == "gecmis" and note else ""
        out.append({
            "ton": "good" if e["degisim"] >= 0 else "bad", "kisim": "edinme",
            "baslik": f"Edinme cirosu geçen yılın {_direction(e['degisim'], 'önünde', 'gerisinde')}",
            "metin": f"{_span_label(e['bas'], e['bit'])}, {e['ay_sayisi']} ay: {tl_short(e['ciro'])}, geçen yıl "
                     f"{tl_short(e['onceki_ciro'])}. TL, enflasyondan arındırılmamış.{src}",
        })
        ach = change(e["adet"], e["onceki_adet"])
        if ach is not None and e["adet"]:
            per, pper = e["ciro"] / e["adet"], e["onceki_ciro"] / e["onceki_adet"]
            out.append({
                "ton": "good" if ach >= 0 else "bad", "kisim": "edinme",
                "baslik": f"Satış adedi {_direction(ach, 'fazla', 'az')}",
                "metin": f"{_n(e['adet'])} satış, geçen yıl {_n(e['onceki_adet'])}. Satış başına ciro {fmt_tl(pper)} → "
                         f"{fmt_tl(per)} ({_direction(change(per, pper) or 0, 'yüksek', 'düşük')}).",
            })
    if ld["ay_sayisi"] and ld["degisim"] is not None:
        span = _span_label(ld["bas"], ld["bit"])
        out.append({
            "ton": "good" if ld["degisim"] >= 0 else "bad", "kisim": "edinme",
            "baslik": f"Gelen lead {_direction(ld['degisim'], 'arttı', 'azaldı')}",
            "metin": f"{span}: {_n(ld['sayi'])} lead, geçen yıl {_n(ld['onceki'])}. Lead kaydı Ekim 2025'te başladı; "
                     "toplu aktarım günleri sayılmaz.",
        })
        a, b = ld["onceki_donusum"], ld["donusum"]
        if a is not None and b is not None:
            expected = round(ld["sayi"] * a / 100)
            better = b > a
            text = (
                f"{span}: {_n(ld['satis'])} satış / {_n(ld['sayi'])} lead; geçen yıl {_n(ld['onceki_satis'])} / {_n(ld['onceki'])}. "
                f"Lead başı edinme cirosu {fmt_tl(ld['onceki_lead_basi'])} → {fmt_tl(ld['lead_basi'])}. "
                f"Geçen yılın oranıyla bu yılın lead'inden ~{expected} satış çıkardı, gerçekleşen {ld['satis']}."
            )
            if better and ld["degisim"] < 0:
                text += (
                    " Ekip lead'i daha iyi satışa çeviriyor; ancak lead azalınca oran kısmen kendiliğinden yükselir "
                    "(lead başına daha çok zaman, zayıf lead'ler önce düşer). Gelişimi kesinleştirmek için oranı "
                    "lead hacmi toparlandığında da izle."
                )
            out.append({
                "ton": "good" if better else "bad", "kisim": "edinme",
                "baslik": f"Lead'den satışa dönüşüm {_pct1(a)} → {_pct1(b)}", "metin": text,
            })
    if k["degisim"] is not None:
        ratio = k["ciro"] / k["onceki_ciro"] if k["onceki_ciro"] else None
        size = (
            f"{ratio:.1f}".replace(".", ",") + " katına çıktı"
            if ratio and ratio >= 2 else _direction(k["degisim"], "arttı", "azaldı")
        )
        out.append({
            "ton": "good" if k["degisim"] >= 0 else "bad", "kisim": "elde",
            "baslik": f"Re-Co yenileme cirosu {size}",
            "metin": f"{_span_label(k['bas'], k['bit'])}: {tl_short(k['ciro'])} ({k['adet']} yenileme), geçen yıl "
                     f"{tl_short(k['onceki_ciro'])} ({k['onceki_adet']}). Ocak–Eylül 2025 Re-Co kaydı yok.",
        })
    if t["degisim"] is not None:
        lead_by_reco = k["degisim"] is not None and e["degisim"] is not None and k["degisim"] > e["degisim"]
        out.append({
            "ton": "good" if t["degisim"] >= 0 else "bad", "kisim": "ciro",
            "baslik": f"Toplam (edinme + Re-Co) {_direction(t['degisim'], 'önde', 'geride')}",
            "metin": f"{_span_label(t['bas'], t['bit'])}: {tl_short(t['ciro'])}, geçen yıl {tl_short(t['onceki_ciro'])}."
                     + (" Artışın kaynağı Re-Co; edinme daha zayıf." if lead_by_reco else ""),
        })
    return out


def load_package_deals(first: date, last: date) -> Deals:
    """Geçen yılla kıyas için: edinme yalnız Premium/Plus/Premium-Kamp, elde Re-Co. Diğer paketler yok."""
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {_WON_DAY}, package ILIKE 'Re-Co%%', count(*)::int, coalesce(sum(amount), 0)::float
            FROM deal_packages
            WHERE org_id = %s AND stage = %s AND {_WON_DAY} BETWEEN %s AND %s
              AND (package = ANY(%s) OR package ILIKE 'Re-Co%%')
            GROUP BY 1, 2
            """,
            (get_org_id(), WON_STAGE, first, last, list(EDINME_PACKAGES)),
        ).fetchall()
    out: Deals = defaultdict(lambda: [0.0] * 4)
    for day, reco, n, c in rows:
        i = 2 if reco else 0
        out[day][i] += n
        out[day][i + 1] += c
    return dict(out)


def load_history() -> History:
    with connect() as conn:
        conn.execute(HISTORY_SCHEMA)
        rows = conn.execute(
            "SELECT ay, adet, ciro::float, bit, kaynak FROM sales_history WHERE org_id = %s AND kisim = 'edinme'",
            (get_org_id(),),
        ).fetchall()
    return {ay: (float(n), c, bit, src) for ay, n, c, bit, src in rows}


def load_year_over_year(today: date) -> dict[str, Any]:
    first = add_months(month_first(today), -(YOY_MONTHS - 1 + 12))
    return year_over_year(
        load_package_deals(max(first, YOY_START), today), today, load_history(), load_leads(today) or {}
    )


def load_deals(first: date, last: date) -> Deals:
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {_WON_DAY}, package ILIKE 'Re-Co%%', count(*)::int, coalesce(sum(amount), 0)::float
            FROM deal_packages
            WHERE org_id = %s AND stage = %s AND {_WON_DAY} BETWEEN %s AND %s
            GROUP BY 1, 2
            """,
            (get_org_id(), WON_STAGE, first, last),
        ).fetchall()
    out: Deals = defaultdict(lambda: [0.0] * 4)
    for day, reco, n, c in rows:
        if reco:
            out[day][2] += n
            out[day][3] += c
        else:
            out[day][0] += n
            out[day][1] += c
    return dict(out)


def load_leads(last: date) -> dict[date, float] | None:
    """Gelen lead (günlük); toplu aktarım günleri çıkarılmış. Sütun yoksa None."""
    with connect() as conn:
        has = conn.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'lead_attribution' AND column_name = 'zoho_created_at'
            """
        ).fetchone()
        if not has:
            return None
        rows = conn.execute(
            """
            SELECT (zoho_created_at AT TIME ZONE 'Europe/Istanbul')::date, count(*)
            FROM lead_attribution
            WHERE org_id = %s AND zoho_created_at >= %s AND zoho_created_at < %s
            GROUP BY 1
            """,
            (get_org_id(), SERIES_START, last + timedelta(days=1)),
        ).fetchall()
    kept, _ = split_imports({d: float(n) for d, n in rows if d})
    return kept


def load_sonar(today: date) -> dict[str, Any] | None:
    """Edinme ekibinin SONAR-41'i: son 4 tamamlanmış hafta, önceki 4 haftayla."""
    from pusula.panel_data import load_reps
    from pusula.sales_bridge import sonar_changes, sonar_stats

    end = week_start(today) - timedelta(days=1)
    mid = end - timedelta(weeks=4)
    reps = [r.rep_id for r in load_reps()]
    if not reps:
        return None
    prev = sonar_stats(mid - timedelta(weeks=4) + timedelta(days=1), mid, reps)
    cur = sonar_stats(mid + timedelta(days=1), end, reps)
    return sonar_changes(prev, cur)


def _load(span: str, today: date) -> tuple[dict[date, float], Deals] | None:
    first = min(max(span_start(span, today), REAL_SALES_START), add_months(month_first(today), -1))
    leads = load_leads(today)
    if leads is None:
        return None
    # Hafta / ay toplamı ileri tarihli kapanışları da sayar; aynı güne kadar kıyas bugünle sınırlı.
    return leads, load_deals(week_start(first), week_start(today) + timedelta(days=6))


def acquisition_only(payload: dict[str, Any]) -> dict[str, Any]:
    """Saf: Raporlar (edinme) için yalnız gelen lead ve edinme cirosu; Re-Co alanları çıkar."""
    keep = ("bas", "bit", "lead", "satis", "edinme", "suruyor")
    return {
        "available": True,
        "span": payload["span"],
        "seri": [{k: r[k] for k in keep} for r in payload["seri"]],
        "lead_basi_ciro": payload["toplam"]["lead_basi_ciro"],
    }


def load_ciro_lead(span: str, today: date) -> dict[str, Any]:
    """Raporlar'daki birleşik kart: haftalık edinme cirosu ve gelen lead."""
    loaded = _load(span, today)
    if loaded is None:
        return {"available": False, "span": span}
    return acquisition_only(build(*loaded, span, today))


def load_sales_overview(span: str, today: date) -> dict[str, Any]:
    from pusula.churn import load_churn

    loaded = _load(span, today)
    if loaded is None:
        return {"available": False, "span": span}
    leads, deals = loaded
    churn = sonar = None
    try:
        churn = load_churn(today)
    except Exception:  # noqa: BLE001 — churn kartı ayrı; pano yine açılsın
        churn = None
    try:
        sonar = load_sonar(today)
    except Exception:  # noqa: BLE001
        sonar = None
    return build(leads, deals, span, today, churn, sonar)
