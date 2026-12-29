"""Mentorluk Cliq mesajları: mentor grubuna canlı panelin görüntüsü (yönetici panelden gönderir) ve her mentora
kişisel sabah özeti (dünün ürünü, prim tahmini, müşterilerinin churn'ü); iş geliştirmeye de sabah özeti
(Rexven'in ürünü, iki parçalı prim tahmini, onay bekleyen yeni ürün). Mentor arama yapmaz
(yenileme Re-Co'nun işi); hedefi satışı artırmak ve müşteriyi memnun tutmak.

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
from pusula.card_share import post_channel_image
from pusula.config import get_org_id
from pusula.mentor_kpi import AY, ESIK, day_name, load_mentor_kpi
from pusula import katalog
from pusula.mentor_prim import company_live, dotted, load_mentor_live, load_mentors
from pusula.panel_data import connect

TZ = ZoneInfo("Europe/Istanbul")
DEFAULT_CHANNEL = "mentors"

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


def period_name(donem: dict[str, Any] | None) -> str:
    """Saf: ölçülen aylar ("Ekim–Kasım 2026")."""
    if not donem or not donem.get("bas"):
        return ""
    a, b = donem["bas"], donem["bit"]
    if a == b:
        return f"{AY[a.month - 1]} {a.year}"
    return f"{AY[a.month - 1]}{'' if a.year == b.year else f' {a.year}'}–{AY[b.month - 1]} {b.year}"


def churn_lines(ch: dict[str, Any] | None, donem: dict[str, Any] | None) -> list[str]:
    """Saf: mentorun müşterilerinin churn'ü (adet önce, yüzde yanında) ve yaklaşan yenilemeler."""
    if not ch:
        return []
    out = []
    if ch["vadesi_dolan"]:
        pct = f"{ch['churn']:g}".replace(".", ",")
        out.append(
            f"Müşterilerin ({period_name(donem)}): aboneliği dolan {ch['vadesi_dolan']} müşterinin "
            f"{ch['yeniledi']} tanesi yeniledi, {ch['kaybedildi']} tanesi bıraktı (churn %{pct})."
        )
    if ch["yaklasan"]:
        out.append(f"Önümüzdeki 60 günde {ch['yaklasan']} müşterinin aboneliği yenilenecek; memnun müşteri yeniler.")
    return out


def morning_text(m: dict[str, Any], d: dict[str, Any], ch: dict[str, Any] | None, yesterday: date, donem: dict[str, Any] | None = None) -> str:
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
    churn = churn_lines(ch, donem)
    if churn:
        lines += ["", *churn]
    return "\n".join(lines)


def talha_text(k: dict[str, Any], live: dict[str, Any], yesterday: date) -> str:
    """Saf: iş geliştirmeye sabah özeti: Rexven'in dünü ve ayı, prim tahmini (iki parça), onay bekleyen yeni ürün."""
    t = k["team"]
    first = (k.get("kisi") or "").split(" ")[0]
    lines = [f"**Günaydın{' ' + first if first else ''} · {day_name(yesterday)} özeti**"]
    if live.get("dun") is not None:
        lines.append(f"Dün Rexven'den **{dotted(live['dun'])} ürün** çıktı (son 7 günün ortalaması {dotted(live['hiz7'])}).")
    month = f"Bu ay {dotted(t['toplam'])} ürün"
    if live.get("gecen_ay") and live["gecen_ay"]["degisim"] is not None:
        month += f", geçen ayın aynı gününe göre {signed(live['gecen_ay']['degisim'])}"
    lines.append(f"{month}. Ay sonu tahmini ~{dotted(t['tahmin'])}.")
    if t["hedef"] is not None and k.get("tahmin_prim") is not None:
        p2 = k["parca2"]
        prim = (
            f"Tahmini primin **{usd(k['tahmin_prim'])}**: katalog {usd(k['parca1']['tahmin_prim'] or 0)}"
            + (f" + yeni ürünler {usd(p2['tahmin_prim'])} ({dotted(p2['urun'])} satış)" if p2["urun"] else "")
            + f". Rexven {t['adlar'][t['tahmin_kademe']]} senaryoya gidiyor, ürün başı {rate(t['tahmin_oran'])}."
        )
        nxt, olursa = t.get("sonraki"), k["parca1"].get("olursa")
        if nxt and olursa:
            prim += f" {nxt['ad']} senaryoya çıkarsa katalog kısmı {usd(olursa[t['tahmin_kademe'] + 1])} olur."
        lines.append(prim)
    if live.get("kalan") is not None and live.get("gunluk_gereken"):
        lines.append(f"{live['hedef_ad']} senaryo için {dotted(live['kalan'])} ürün kaldı, günde ~{dotted(live['gunluk_gereken'])} gerekiyor.")
    pending = sum(1 for r in k.get("yeni") or [] if r["durum"] == "aday")
    if pending:
        lines += ["", f"Onay bekleyen yeni ürün: {pending}."]
    return "\n".join(lines)


def send_image(png: bytes, now: datetime) -> dict[str, Any]:
    """Canlı panelin görüntüsü mentor grubuna (yönetici panelden gönderir)."""
    ids = post_channel_image(png, "mentor-canli.png", f"Mentor canlı · {day_name(now.date())} {now:%H:%M}", channel())
    return {"kanal": channel(), "message_ids": ids}


def send_morning(now: datetime, dry: bool = False) -> list[str]:
    """Her mentora sabah özeti; dünün verisi yoksa ya da bugün gönderildiyse atlar. Gidenlerin adı."""
    today = now.date()
    yesterday = today - timedelta(days=1)
    d = load_mentor_live(now)
    if d["veri_sonu"] != yesterday.isoformat():
        print(f"atlandı: dünün ürün verisi yok (son veri {d['veri_sonu']})")
        return []
    kpi = load_mentor_kpi(today, ESIK)
    churns = {m["name"]: m["churn"] for m in kpi["mentors"]} if kpi["available"] else {}
    donem = kpi.get("churn_donem")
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
        text = morning_text(m, d, churns.get(m["name"]), yesterday, donem)
        if dry:
            print(f"--- {m['name']} <{email}>\n{text}\n")
            continue
        body, userids, shadow = apply_shadow(text, email)
        post_cliq(body, userids if shadow else email)
        with connect() as conn:
            conn.execute("INSERT INTO mentor_sabah (org_id, day, rep_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (org, today, m["rep_id"]))
        out.append(m["name"])
    # İş geliştirme: aynı sabah, şirketin ürünü ve kendi primi.
    talha = send_talha(now, d, yesterday, org, dry)
    return out + ([talha] if talha else [])


def send_talha(now: datetime, d: dict[str, Any], yesterday: date, org: str, dry: bool) -> str | None:
    today = now.date()
    with connect() as conn:
        row = conn.execute("SELECT full_name, coalesce(email, '') FROM reps WHERE org_id = %s AND rep_id = %s", (org, katalog.KISI)).fetchone()
        done = conn.execute("SELECT 1 FROM mentor_sabah WHERE org_id = %s AND day = %s AND rep_id = %s", (org, today, katalog.KISI)).fetchone()
    if not row or not row[1].strip() or done:
        return None
    text = talha_text(katalog.load_katalog(today.replace(day=1), now), company_live(d), yesterday)
    if dry:
        print(f"--- {row[0]} <{row[1]}>\n{text}\n")
        return None
    body, userids, shadow = apply_shadow(text, row[1].strip())
    post_cliq(body, userids if shadow else row[1].strip())
    with connect() as conn:
        conn.execute("INSERT INTO mentor_sabah (org_id, day, rep_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (org, today, katalog.KISI))
    return str(row[0])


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
