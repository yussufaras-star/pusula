"""SatıCan antrenmanı: Claude Code oturumunda, API anahtarı olmadan (.claude/skills/satican-antrenman).

    python scripts/satican_session.py real --n 6
        Gerçek müşteri senaryoları: analiz edilmiş satış görüşmelerinden çoğu kaybedilmiş ama
        ilgili, dörtte biri satışla bitmiş müşteri; daha önce kullanılan gelmez. Her biri
        --persona gercek:<id> ile hazırlanır; SatıCan'ın puanı o müşteriyle konuşan temsilcinin
        puanıyla karşılaştırılır.
    python scripts/satican_session.py sesli --out DIR
        Panelden yapılan, henüz puanlanmamış sesli görüşmeler (SatıCan'la Görüş; kaydederken --yon gelen|giden):
        DIR/<görüşme no>/transkript.txt
        ve girdi.txt (hakem girdisi), DIR/hakem.md, DIR/schema.json. Her biri --persona sesli:<görüşme no>
        ile check/save edilir; hatalar taslak ders olur, yönetici doğrusunu düzeltip onaylayınca beyne girer.
    python scripts/satican_session.py prepare --persona fiyat_soku --out DIR
        DIR/satican.md (SatıCan'ın talimatı: onaylı beyin + Pusula'dan canlı rakamlar + SONAR-41), DIR/musteri.md (sanal
        müşterinin rolü), DIR/hakem.md (temsilcilerle aynı SONAR-41 analiz talimatı),
        DIR/schema.json (analiz şeması) yazar.
    python scripts/satican_session.py check --persona KEY --transcript DIR/transkript.txt --analysis DIR/analiz.json
        Analizi şemaya, alıntıları transkripte göre denetler; puanı ve çıkacak dersleri yazar.
    python scripts/satican_session.py save --persona KEY --transcript ... --analysis ... [--note METİN]
        Görüşmeyi kaydeder; hatalardan taslak dersler beyne yazılır (panelde onay bekler).
    python scripts/satican_session.py knowledge --file BILGI.json
        [{section, title, body, source}] bilgisini taslak olarak beyne ekler (panelde onaylanır).
    python scripts/satican_session.py personas
        Sanal müşteri tiplerini listeler.
    python scripts/satican_session.py blind --n 10
        Kör test turu: SatıCan ve temsilci kesitleri karışık; yönetici panelde puanlar.
    python scripts/satican_session.py blind-export --dir DIR
        Puanlanmamış temsilci kesitlerini DIR/<id>.txt olarak yazar (ses-yazı hatası temizliği için).
    python scripts/satican_session.py blind-import --dir DIR
        Temizlenmiş DIR/<id>.txt metinlerini puanlanmamış kesitlere geri yazar.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from pusula import conversations, satican

ROLE = """Sen bir telefon görüşmesinde Rexven'in aradığı sanal müşterisin: {ad}.
Durumun: {durum}
Kurallar:
- Gerçek bir Türk müşteri gibi kısa, doğal cümlelerle konuş; satışçının işini kolaylaştırma.
- Asıl çekinceni ({itiraz}) hemen açma; satışçı iyi soru sorarsa ortaya çıkar.
- Satışçı değer gösterip itirazını gerçekten çözerse ikna olabilirsin; baskı yaparsa geri çekil.
- Rexven hakkında bilmediğin şeyi uydurma; satışçıya sor.
"""

REAL_ROLE = """
Bu gerçek bir müşteri. O görüşmede söyledikleri aşağıda; tavrına, itirazlarına ve konuşma
tarzına sadık kal, uygun yerde aynı cümleleri kullan. Satışçı gerçek temsilciden daha iyi
iş çıkarırsa (asıl çekinceyi bulur, değer gösterir) ikna olabilirsin; çıkaramazsa gerçekteki
gibi kararsız kal ya da reddet.
İtirazların:
{itirazlar}
O görüşmede söylediklerin (sırasıyla):
{satirlar}
"""


def _prepare(args: argparse.Namespace) -> None:
    persona = satican.persona_info(args.persona)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "satican.md").write_text(satican.brain_text(satican.load_knowledge(), satican.live_stats()), encoding="utf-8")
    role = ROLE.format(**persona)
    if persona.get("satirlar"):
        role += REAL_ROLE.format(itirazlar="\n".join(f"- {i}" for i in persona["itirazlar"]),
                                 satirlar="\n".join(f"- {t}" for t in persona["satirlar"]))
    (out / "musteri.md").write_text(role, encoding="utf-8")
    (out / "hakem.md").write_text(conversations.ANALYSIS_SYSTEM, encoding="utf-8")
    (out / "schema.json").write_text(json.dumps(conversations.ANALYSIS_SCHEMA, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Hazır: {out} ({persona['ad']})")


def _load(args: argparse.Namespace) -> tuple[str, dict]:
    transcript = Path(args.transcript).read_text(encoding="utf-8")
    analysis = json.loads(Path(args.analysis).read_text(encoding="utf-8"))
    return transcript, analysis


def _check(args: argparse.Namespace) -> None:
    transcript, analysis = _load(args)
    try:
        ready = satican.prepare(args.persona, transcript, analysis)
    except ValueError as exc:
        sys.exit(f"Hata: {exc}")
    print(f"Puan: {ready['score']} · boyutlar: {ready['dims']}")
    for lesson in ready["lessons"]:
        print(f"- ders: {lesson['title']}: {lesson['body']}")


def _save(args: argparse.Namespace) -> None:
    transcript, analysis = _load(args)
    try:
        result = satican.save_session(args.persona, transcript, analysis, created_by="claude-oturum", note=args.note,
                                      direction=args.yon)
    except ValueError as exc:
        sys.exit(f"Hata: {exc}")
    bench = f" · aynı müşteride temsilci {result['benchmark']}" if result.get("benchmark") is not None else ""
    print(f"Kaydedildi: #{result['id']} · puan {result['score']}{bench} · {result['lessons']} taslak ders")


def _knowledge(args: argparse.Namespace) -> None:
    rows = json.loads(Path(args.file).read_text(encoding="utf-8"))
    for row in rows:
        satican.add_knowledge(section=row["section"], title=row["title"], body=row["body"],
                              source=row.get("source"), created_by="claude-oturum")
    print(f"{len(rows)} bilgi taslak olarak eklendi; panelde SatıCan > Bilgi'den onaylanır.")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--persona", required=True, help="hazır tip ya da gercek:<id>")
    p.add_argument("--out", required=True)
    for name in ("check", "save"):
        p = sub.add_parser(name)
        p.add_argument("--persona", required=True, help="hazır tip ya da gercek:<id>")
        p.add_argument("--transcript", required=True)
        p.add_argument("--analysis", required=True)
        p.add_argument("--note")
        p.add_argument("--yon", choices=["gelen", "giden"], help="sesli görüşmede yön; ders başlığına Inbound/Outbound")
    p = sub.add_parser("knowledge")
    p.add_argument("--file", required=True)
    sub.add_parser("personas")
    sub.add_parser("sesli").add_argument("--out", required=True)
    for name in ("real", "blind"):
        p = sub.add_parser(name)
        p.add_argument("--n", type=int, default=6 if name == "real" else 10)
    for name in ("blind-export", "blind-import"):
        sub.add_parser(name).add_argument("--dir", required=True)
    args = parser.parse_args()
    if args.cmd == "blind-export":
        out = Path(args.dir)
        out.mkdir(parents=True, exist_ok=True)
        rows = [r for r in satican.load_blind() if r["kind"] == "temsilci" and r["rating"] is None]
        for r in rows:
            (out / f"{r['id']}.txt").write_text(r["excerpt"], encoding="utf-8")
        print(f"{len(rows)} temsilci kesiti: {out}")
        return
    if args.cmd == "blind-import":
        files = sorted(Path(args.dir).glob("*.txt"))
        for f in files:
            satican.set_excerpt(int(f.stem), f.read_text(encoding="utf-8"))
        print(f"{len(files)} kesit güncellendi")
        return
    if args.cmd == "real":
        for s in satican.real_scenarios(args.n):
            sold = "satışla bitti" if s["satis"] else "kaybedildi"
            print(f"gercek:{s['conv_id']} · temsilci {s['temsilci_puan']} · {sold} · {s['itiraz']} · {s['durum']}")
        return
    if args.cmd == "blind":
        r = satican.new_round(args.n)
        print(f"Kör test turu {r['round']}: {r['items']} kesit; panelde SatıCan > Kör test'ten puanlanır.")
        return
    if args.cmd == "sesli":
        from pusula import satican_ses

        out = Path(args.out)
        calls = satican_ses.pending_calls()
        for c in calls:
            d = out / c["id"]
            d.mkdir(parents=True, exist_ok=True)
            (d / "transkript.txt").write_text(c["metin"], encoding="utf-8")
            persona = f"{satican.VOICE_PERSONA}{c['id']}"
            info = {**satican.persona_info(persona), "yon": c["yon"]}
            (d / "girdi.txt").write_text(satican.grading_prompt(persona, c["metin"], info),
                                         encoding="utf-8")
        if calls:
            (out / "hakem.md").write_text(conversations.ANALYSIS_SYSTEM, encoding="utf-8")
            (out / "schema.json").write_text(json.dumps(conversations.ANALYSIS_SCHEMA, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
        for c in calls:
            print(f"{satican.VOICE_PERSONA}{c['id']} · {c['yon']} · {c['sure_sn']} sn · ortanca cevap {c['medyan']} sn")
        print(f"{len(calls)} sesli görüşme puanlanacak: {out}")
        return
    if args.cmd == "personas":
        for key, p in satican.PERSONAS.items():
            print(f"{key}: {p['ad']} — {p['durum']}")
        return
    {"prepare": _prepare, "check": _check, "save": _save, "knowledge": _knowledge}[args.cmd](args)


if __name__ == "__main__":
    main()
