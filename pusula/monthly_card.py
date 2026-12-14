"""Gelir tablosu kartı (Finans > Genel'deki net hasılat → FAVÖK → net kâr) görseli: HTML → PNG.

Sabah işi Cliq'e bunu gönderir: paneldeki tablonun kapalı hali (bölüm toplamları ve ara toplamlar);
ayrıntı için mesajda panel bağlantısı var.
"""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Any

from pusula.ceo_card import BAD, GOOD, INK, MUTED, WIDTH, render_png  # noqa: F401 — render_png dışarı açılır
from pusula.ceo_summary import _MONTHS
from pusula.config import panel_url
from pusula.finance_summary import usd

HEAD = "linear-gradient(120deg, #0d3b36 0%, #12806f 100%)"


def _d(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def month_name(r: dict[str, Any]) -> str:
    y, m = (int(x) for x in r["month"].split("-"))
    return f"{_MONTHS[m - 1]} {y}"


def title(r: dict[str, Any]) -> str:
    return f"Gelir tablosu · {month_name(r)}{' (devam ediyor)' if r['devam'] else ''}"


def link(r: dict[str, Any]) -> str:
    """Panelde o ayın gelir tablosu."""
    return f"{panel_url()}/#/finans/gelir?ay={r['month']}"


def comment(r: dict[str, Any]) -> str:
    """Cliq mesajı: başlık ve ayrıntı bağlantısı (bölümler panelde tıklanınca açılır)."""
    return f"{title(r)}\nAyrıntı (başlıklara tıklayınca açılır): {link(r)}"


def _cell(v: float | None, strong: bool) -> str:
    text = usd(v) if v else "—"
    color = f' style="color:{BAD}"' if strong and v and v < 0 else ""
    return f'<td class="num"{color}>{"<b>" + text + "</b>" if strong else text}</td>'


def statement_rows(r: dict[str, Any]) -> tuple[list[str], str]:
    """Tablonun kapalı hali ve sütun başlıkları: bölüm başlığı toplamıyla, ara toplamlar ve bölüm dışı satırlar."""
    cos = r["sirketler"]
    head = "<tr class=hd><td></td>" + "".join(f'<td class="num">{escape(c["ad"])}</td>' for c in cos) + '<td class="num">Konsolide</td></tr>'
    rows = []
    for line in r["tablo"]:
        if line.get("bolum") is not None or line.get("ust") is not None or line["seviye"]:
            continue
        if line["tur"] == "baslik":
            if line.get("ozet"):
                o = line["ozet"]
                cells = "".join(_cell(o["sirket"].get(c["id"]), False) for c in cos) + _cell(o["toplam"], False)
                rows.append(f'<tr class="sec"><td>{escape(line["ad"])}</td>{cells}</tr>')
            else:
                rows.append(f'<tr class="sec"><td colspan="{len(cos) + 2}">{escape(line["ad"])}</td></tr>')
            continue
        strong = line["tur"] in ("ara", "son")
        lab = f"<b>{escape(line['ad'])}</b>" if strong else escape(line["ad"])
        note = f'<div class="muted">{escape(line["not"])}</div>' if line["not"] else ""
        cls = {"ara": "sub-row", "son": "sub-row total", "bilgi": "memo"}.get(line["tur"], "")
        cells = "".join(_cell(line["sirket"].get(c["id"]), strong) for c in cos) + _cell(line["toplam"], strong)
        rows.append(f'<tr class="{cls}"><td>{lab}{note}</td>{cells}</tr>')
    return rows, head


def render_html(r: dict[str, Any]) -> str:
    until = _d(r["until"])
    state = f"devam ediyor · {until.day} {_MONTHS[until.month - 1]} itibarıyla" if r["devam"] else "ay kapandı"
    net = r["net_hasilat"]

    def pct(v: float) -> str:
        return f"%{round(v / net * 100)}" if net else "—"

    est = " (tahmini)" if r["devam"] else ""
    rows, head = statement_rows(r)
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
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
td {{ padding: 5px 0; border-bottom: 1px solid #f0f2f6; vertical-align: top; }}
tr:last-child td {{ border-bottom: 0; }}
tr.hd td {{ font-size: 11.5px; font-weight: 700; color: {MUTED}; }}
tr.sec td {{ padding-top: 14px; font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: {MUTED}; }}
tr.sec td.num {{ font-size: 13px; letter-spacing: 0; text-transform: none; color: {INK}; }}
tr.sub-row td {{ background: #f6f8fb; }}
tr.total td {{ border-top: 2px solid {INK}; }}
tr.memo td {{ color: {MUTED}; font-style: italic; }}
.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; padding-left: 10px; }}
td.num:last-child {{ background: #f1f4f9; padding-right: 6px; }}
.muted {{ color: {MUTED}; font-size: 12.5px; }}
.note {{ font-size: 12px; color: {MUTED}; margin-top: 8px; }}
.foot {{ padding: 10px 28px 14px; font-size: 11.5px; color: {MUTED}; background: #f8f9fc; }}
</style></head><body><div class="card" id="card">
  <div class="top">
    <div class="t">Gelir tablosu · şirket bazında ve konsolide</div>
    <div class="d">{escape(month_name(r))}</div>
    <div class="s">{escape(state)}</div>
    <div class="kpis">
      <div class="kpi"><div class="v">{usd(net)}</div><div class="l">net hasılat</div></div>
      <div class="kpi"><div class="v">{usd(r["brut_kar"], sign=True)}</div><div class="l">brüt kâr · marj {pct(r["brut_kar"])}</div></div>
      <div class="kpi"><div class="v">{usd(r["kar"], sign=True)}</div><div class="l">net kâr{est} · marj {pct(r["kar"])}</div></div>
    </div>
  </div>
  <div class="note" style="padding:12px 28px 0;margin:0">Bu ay işimiz kâr etti mi? Satıcı cüzdan parası gelir sayılmaz; ürün, mağaza ve kargoda satışın tamamı gelir, maliyeti satışların maliyetinde.</div>
  <div class="section"><table>{head}{"".join(rows)}</table></div>
  <div class="foot" style="border-top:3px solid {kar_color}">Tutarlar USD · ayrıntı Pusula'da, başlıklara tıklayınca açılır</div>
</div></body></html>"""
