"""Gelir tablosu kartı (Finans > Genel'deki net hasılat → FAVÖK → net kâr) görseli: HTML → PNG.

Sabah işi Cliq'e bunu gönderir; paneldeki kartla aynı satırlar, aynı sıra.
"""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Any

from pusula.ceo_card import BAD, GOOD, INK, MUTED, WIDTH, render_png  # noqa: F401 — render_png dışarı açılır
from pusula.ceo_summary import _MONTHS
from pusula.finance_summary import usd

HEAD = "linear-gradient(120deg, #0d3b36 0%, #12806f 100%)"


def _d(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def month_name(r: dict[str, Any]) -> str:
    y, m = (int(x) for x in r["month"].split("-"))
    return f"{_MONTHS[m - 1]} {y}"


def title(r: dict[str, Any]) -> str:
    return f"Gelir tablosu · {month_name(r)}{' (devam ediyor)' if r['devam'] else ''}"


def _row(label: str, value: float | None, note: str = "", strong: bool = False, neg: bool = False) -> str:
    v = usd(value) if value is not None else '<span class="muted">kaynak bekleniyor</span>'
    cls = "sub-row" if strong else ""
    color = f' style="color:{BAD}"' if neg else ""
    lab = f"<b>{escape(label)}</b>" if strong else escape(label)
    return f'<tr class="{cls}"><td>{lab}{f" <span class=muted>· {escape(note)}</span>" if note else ""}</td><td class="num"{color}>{"<b>" + v + "</b>" if strong else v}</td></tr>'


def render_html(r: dict[str, Any]) -> str:
    h, p = r["hizmet"], r["platform"]
    until = _d(r["until"])
    state = f"devam ediyor · {until.day} {_MONTHS[until.month - 1]} itibarıyla" if r["devam"] else "ay kapandı"
    net = r["net_hasilat"]

    def pct(v: float) -> str:
        return f"%{round(v / net * 100)}" if net else "—"

    est = " (tahmini)" if r["devam"] else ""
    kargo_note = f"{usd(p['kargo_gelir'])} kesilen − {usd(p['kargo_maliyet'])} etiket"
    if p.get("kargo_tahmin") and p.get("dokum_son"):
        d = _d(p["dokum_son"])
        kargo_note += f" ({d.day}.{d.month:02d} sonrası tahmin)"
    income = [_row("Hizmet satış gelirleri", h["toplam"], "CRM'de kazanılan satış", strong=True)]
    income += [_row(s["ad"], s["usd"], f"{s['adet']} satış") for s in h["satirlar"]]
    if h["yurtdisi"]:
        income.append(_row("Yurt dışı hizmet satışı (banka)", h["yurtdisi"]))
    income += [
        _row("Platform gelirleri", p["toplam"], "Rexven cüzdanları", strong=True),
        _row("Ürün marjı", p["urun"]),
        _row("Rexven mağazaları kârı (Trendyol, Amazon)", p["magaza"], neg=p["magaza"] < 0),
        _row("Kargo marjı", p["kargo"], kargo_note, neg=p["kargo"] < 0),
        _row("Affiliate gelirleri", r["affiliate"], "Clemta, Mercury referans, Kittl", strong=True),
    ]
    if r["diger_gelir"]:
        income.append(_row("Diğer gelir", r["diger_gelir"], "diğer giriş", strong=True))
    income.append(_row("Brüt hasılat", r["gelir"], strong=True))
    income += [_row(f"− {d['ad']}", -d["usd"]) for d in r["indirimler"]]
    income.append(_row("Net hasılat", net, strong=True))
    expense = []
    for g in r["gruplar"]:
        expense.append(_row(g["ad"], g["usd"], strong=True))
        expense += [_row(s["ad"], s["usd"], "tahmini" if s["tahmini"] else "") for s in g["satirlar"]]
    expense.append(_row("Toplam faaliyet giderleri", r["faaliyet_gider"], strong=True))
    ladder = [
        _row("Net hasılat", net, strong=True),
        _row("− Faaliyet giderleri", -r["faaliyet_gider"]),
        _row("= FAVÖK", r["favok"], f"marj {pct(r['favok'])}", strong=True, neg=r["favok"] < 0),
        _row("− Amortisman", -r["amortisman"], "demirbaş 3 yıla yayılır"),
        _row("= Faaliyet kârı", r["faaliyet_kari"], strong=True, neg=r["faaliyet_kari"] < 0),
        _row("− Finansman giderleri", -r["finansman"], "banka komisyonu"),
        _row("= Vergi öncesi kâr", r["vergi_oncesi"], strong=True, neg=r["vergi_oncesi"] < 0),
        _row("− Tahmini gelir vergisi", -r["vergi"], f"{r['vergi_yapisi']} etkin oranı %{round(r['vergi_orani'] * 100)}"),
        _row(f"= Net kâr{est}", r["kar"], f"net marj {pct(r['kar'])}", strong=True, neg=r["kar"] < 0),
    ]
    accrual = ""
    if r["devam"] and r.get("tahakkuk"):
        accrual = f"Ay sürüyor: maaş ve düzenli giderler geçen günlerin payıyla yazıldı ({usd(r['tahakkuk'])} tahmini)."
    loose = ""
    if r["kategorisiz"]:
        loose = "Kategorisiz en büyükler: " + ", ".join(f"{escape(k['ad'])} ({usd(k['usd'])})" for k in r["kategorisiz"]) + ". İhtiyatlı olarak gider sayılır."
    kar_color = GOOD if r["kar"] >= 0 else BAD
    return f"""<!doctype html><html lang="tr"><head><meta charset="utf-8"><style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: #eef1f6; font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif; color: {INK}; }}
.card {{ width: {WIDTH}px; background: #fff; border-radius: 18px; overflow: hidden; }}
.top {{ background: {HEAD}; color: #fff; padding: 22px 28px 20px; }}
.top .t {{ font-size: 13px; letter-spacing: .08em; text-transform: uppercase; opacity: .8; }}
.top .d {{ font-size: 24px; font-weight: 700; margin-top: 2px; }}
.top .s {{ font-size: 13px; opacity: .85; margin-top: 2px; }}
.kpis {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 16px; }}
.kpi {{ background: rgba(255,255,255,.14); border-radius: 12px; padding: 12px 14px; }}
.kpi .v {{ font-size: 22px; font-weight: 800; line-height: 1.15; }}
.kpi .l {{ font-size: 12px; opacity: .85; margin-top: 2px; }}
.section {{ padding: 16px 28px; border-top: 1px solid #e8ecf3; }}
.h {{ font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: {MUTED}; margin-bottom: 8px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
td {{ padding: 6px 0; border-bottom: 1px solid #f0f2f6; vertical-align: top; }}
tr:last-child td {{ border-bottom: 0; }}
tr.sub-row td {{ padding-top: 10px; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; padding-left: 12px; }}
.muted {{ color: {MUTED}; font-size: 12.5px; }}
.note {{ font-size: 12px; color: {MUTED}; margin-top: 8px; }}
.foot {{ padding: 10px 28px 14px; font-size: 11.5px; color: {MUTED}; background: #f8f9fc; }}
</style></head><body><div class="card" id="card">
  <div class="top">
    <div class="t">Gelir tablosu · tüm şirketler</div>
    <div class="d">{escape(month_name(r))}</div>
    <div class="s">{escape(state)}</div>
    <div class="kpis">
      <div class="kpi"><div class="v">{usd(net)}</div><div class="l">net hasılat</div></div>
      <div class="kpi"><div class="v">{usd(r["favok"], sign=True)}</div><div class="l">FAVÖK · marj {pct(r["favok"])}</div></div>
      <div class="kpi"><div class="v">{usd(r["kar"], sign=True)}</div><div class="l">net kâr{est} · marj {pct(r["kar"])}</div></div>
    </div>
  </div>
  <div class="note" style="padding:12px 28px 0;margin:0">Hız göstergesi: bu ay işimiz kâr etti mi? Satıcı cüzdan parası gelir sayılmaz, platformdan yalnız bize kalan marj.</div>
  <div class="section"><div class="h">Gelirler</div><table>{"".join(income)}</table></div>
  <div class="section"><div class="h">Faaliyet giderleri</div><table>{"".join(expense)}</table>{f'<div class="note">{loose}</div>' if loose else ""}</div>
  <div class="section"><div class="h">Kârın basamakları</div><table>{"".join(ladder)}</table>{f'<div class="note">{accrual}</div>' if accrual else ""}</div>
  <div class="foot" style="border-top:3px solid {kar_color}">Tutarlar USD, işlem gününün kuruyla. Üretici, tedarikçi ve kargo ödemeleri platform marjının içinde; aktarımlar hariç. Vergi tahmini tüm şirketlere LLC oranıyla · Pusula</div>
</div></body></html>"""
