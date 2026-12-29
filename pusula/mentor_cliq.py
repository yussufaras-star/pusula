"""Mentorluk Cliq mesajları: mentor grubuna canlı özet (yönetici panelden gönderir) ve her mentora
kişisel sabah özeti (dünün ürünü, prim tahmini, bugün aranacak mağazalar).

Kaynak yalnız Pusula'daki toplamlar (pusula.mentor_prim) ve Zoho Stores (pusula.mentor_kpi); Rexven
verisi buradan okunmaz. Sabah özeti dünün verisi gelmeden gitmez, bir günde bir kez gider
(mentor_sabah kaydı); PUSULA_SHADOW_EMAIL doluysa hepsi o adrese.

    python -m pusula.mentor_cliq --sabah [--dene]
"""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pusula.block_share import apply_shadow, post_cliq
from pusula.card_share import post_channel_text
from pusula.config import get_org_id
from pusula.mentor_kpi import ESIK, day_name, load_mentor_kpi
from pusula.mentor_prim import dotted, load_mentor_live, load_mentors
from pusula.panel_data import connect

TZ = ZoneInfo("Europe/Istanbul")
DEFAULT_CHANNEL = "mentors"
CALL_LIMIT = 8  # mesajda en çok bu kadar mağaza; kalanı sayıyla

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mentor_sabah (
    org_id   text NOT NULL DEFAULT 'rexven',
    day      date NOT NULL,
    rep_id   text NOT NULL,
    sent_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, day, rep_id)
);
ALTER TABLE mentor_sabah ENABLE ROW LEVEL SECURITY;
"""


def channel() -> str:
    """Mentor grubunun Cliq kanalı (benzersiz ad)."""
    return (os.environ.get("MENTOR_CLIQ_KANAL") or "").strip() or DEFAULT_CHANNEL


def rate(v: float) -> str:
    return f"{v:g} $".replace(".", ",")


def usd(v: float) -> str:
    return f"{dotted(v)} $"


def signed(v: float | None) -> str:
    return "" if v is None else f"%{'+' if v > 0 else ''}{v:g}".replace(".", ",")


def scenario_lines(d: dict[str, Any]) -> list[str]:
    """Saf: Rexven nerede, ay sonu hangi senaryo, bir üst senaryo için ne gerekiyor."""
    t, c = d["team"], d["canli"]
    if t["hedef"] is None:
        return ["Senaryo ve prim Ocak 2027'de başlıyor; şimdilik yalnız ürün sayılıyor."]
    out = [f"Ay sonu tahmini ~{dotted(t['tahmin'])} → **{t['adlar'][t['tahmin_kademe']]}** senaryo, ürün başı {rate(t['tahmin_oran'])}."]
    if c["kalan"] is not None:
        need = f", günde ~{dotted(c['gunluk_gereken'])} gerekiyor (son 7 gün ortalaması {dotted(c['hiz7'])})" if c["gunluk_gereken"] else ""
        out.append(f"{c['hedef_ad']} senaryo için {dotted(c['kalan'])} ürün kaldı{need}.")
    return out


def group_text(d: dict[str, Any], now: datetime) -> str:
    """Saf: mentor grubuna canlı özet."""
    t, b, y = d["team"], d["bugun"], d["dun_ayni"]
    head = f"**Mentor canlı · {day_name(now.date())} {now:%H:%M}**"
    total = f"Rexven bu ay {dotted(d['canli']['toplam'])} ürün"
    if b and d["canli"]["bugun_dahil"]:
        total += f" (bugün {b['asof']:%H:%M}'e kadar {dotted(b['rexven'])}" + (f", dün bu saatte {dotted(y['rexven'])})" if y else ")")
    if d.get("gecen_ay") and d["gecen_ay"]["degisim"] is not None:
        total += f"; geçen ayın aynı gününe göre {signed(d['gecen_ay']['degisim'])}"
    lines = [head, total + ".", *scenario_lines(d), ""]
    for m in d["mentors"]:
        prim = f" · tahmini prim **{usd(m['tahmin_prim'])}**" if m["tahmin_prim"] is not None else ""
        week = f" · son 7 gün {signed(m['degisim7'])}" if m["degisim7"] is not None else ""
        lines.append(f"• {m['name']}: bu ay {dotted(m['urun'])} ürün{prim}{week}")
    if d.get("yukselen"):
        top = next(m for m in d["mentors"] if m["name"] == d["yukselen"])
        lines += ["", f"Haftanın yükseleni: **{top['name']}** ({signed(top['degisim7'])})."]
    return "\n".join(lines)


def morning_text(m: dict[str, Any], d: dict[str, Any], calls: list[dict[str, Any]], yesterday: date) -> str:
    """Saf: mentora kişisel sabah özeti."""
    t = d["team"]
    first = m["name"].split(" ")[0]
    avg = round(m["son7"] / 7) if m["son7"] else 0
    lines = [
        f"**Günaydın {first} · {day_name(yesterday)} özeti**",
        f"Dün mağazalarından **{dotted(m['dun'])} ürün** çıktı (son 7 günün ortalaması {dotted(avg)}).",
    ]
    month = f"Bu ay {dotted(m['urun'])} ürün"
    if m.get("gecen_ay_degisim") is not None:
        month += f", geçen ayın aynı gününe göre {signed(m['gecen_ay_degisim'])}"
    lines.append(f"{month}. Ay sonu tahminin ~{dotted(m['tahmin_urun'])}.")
    if t["hedef"] is not None and m["tahmin_prim"] is not None:
        prim = f"Tahmini primin **{usd(m['tahmin_prim'])}**: Rexven {t['adlar'][t['tahmin_kademe']]} senaryoya gidiyor, ürün başı {rate(t['tahmin_oran'])}."
        nxt = t["sonraki"]
        if nxt and m.get("olursa"):
            prim += f" {nxt['ad']} senaryoya çıkarsa {usd(m['olursa'][t['tahmin_kademe'] + 1])} olur."
        lines.append(prim)
    lines.append("")
    if calls:
        lines.append(f"**Bugün aranacaklar ({len(calls)})**")
        lines += [f"• {c['name'] or c['store_id']}: {c['neden']}" for c in calls[:CALL_LIMIT]]
        if len(calls) > CALL_LIMIT:
            lines.append(f"• … ve {len(calls) - CALL_LIMIT} mağaza daha")
    else:
        lines.append("Bugün aranacak acil mağaza yok.")
    return "\n".join(lines)


def send_group(now: datetime) -> dict[str, Any]:
    text = group_text(load_mentor_live(now), now)
    post_channel_text(text, channel())
    return {"kanal": channel(), "metin": text}


def send_morning(now: datetime, dry: bool = False) -> list[str]:
    """Her mentora sabah özeti; dünün verisi yoksa ya da bugün gönderildiyse atlar. Gidenlerin adı."""
    today = now.date()
    yesterday = today - timedelta(days=1)
    d = load_mentor_live(now)
    if d["veri_sonu"] != yesterday.isoformat():
        print(f"atlandı: dünün ürün verisi yok (son veri {d['veri_sonu']})")
        return []
    kpi = load_mentor_kpi(today, ESIK)
    calls = {m["name"]: m["aranacak"] for m in kpi["mentors"]} if kpi["available"] else {}
    org = get_org_id()
    with connect() as conn:
        conn.execute(SCHEMA_SQL)
        emails = {rep: email for rep, (_, email) in load_mentors(conn).items()}
        sent = {r[0] for r in conn.execute("SELECT rep_id FROM mentor_sabah WHERE org_id = %s AND day = %s", (org, today)).fetchall()}
    out = []
    for m in d["mentors"]:
        email = emails.get(m["rep_id"], "")
        if m["rep_id"] in sent or not email:
            continue
        text = morning_text(m, d, calls.get(m["name"], []), yesterday)
        if dry:
            print(f"--- {m['name']} <{email}>\n{text}\n")
            continue
        body, userids, shadow = apply_shadow(text, email)
        post_cliq(body, userids if shadow else email)
        with connect() as conn:
            conn.execute("INSERT INTO mentor_sabah (org_id, day, rep_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (org, today, m["rep_id"]))
        out.append(m["name"])
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--sabah", action="store_true", help="her mentora sabah özeti")
    p.add_argument("--dene", action="store_true", help="göndermeden metinleri yaz")
    a = p.parse_args()
    now = datetime.now(TZ)
    if a.sabah:
        print(f"gönderildi: {send_morning(now, dry=a.dene)}")
    else:
        print(group_text(load_mentor_live(now), now))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
