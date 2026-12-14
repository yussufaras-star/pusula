"""SatıCan antrenmanı: Claude Code oturumunda, API anahtarı olmadan (.claude/skills/satican-antrenman).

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


def _prepare(args: argparse.Namespace) -> None:
    persona = satican.PERSONAS[args.persona]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "satican.md").write_text(satican.brain_text(satican.load_knowledge(), satican.live_stats()), encoding="utf-8")
    (out / "musteri.md").write_text(ROLE.format(**persona), encoding="utf-8")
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
        result = satican.save_session(args.persona, transcript, analysis, created_by="claude-oturum", note=args.note)
    except ValueError as exc:
        sys.exit(f"Hata: {exc}")
    print(f"Kaydedildi: #{result['id']} · puan {result['score']} · {result['lessons']} taslak ders")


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
    p.add_argument("--persona", required=True, choices=list(satican.PERSONAS))
    p.add_argument("--out", required=True)
    for name in ("check", "save"):
        p = sub.add_parser(name)
        p.add_argument("--persona", required=True, choices=list(satican.PERSONAS))
        p.add_argument("--transcript", required=True)
        p.add_argument("--analysis", required=True)
        p.add_argument("--note")
    p = sub.add_parser("knowledge")
    p.add_argument("--file", required=True)
    sub.add_parser("personas")
    args = parser.parse_args()
    if args.cmd == "personas":
        for key, p in satican.PERSONAS.items():
            print(f"{key}: {p['ad']} — {p['durum']}")
        return
    {"prepare": _prepare, "check": _check, "save": _save, "knowledge": _knowledge}[args.cmd](args)


if __name__ == "__main__":
    main()
