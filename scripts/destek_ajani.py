"""Destek asistanının komutları (Claude rutini .claude/skills/destek ile kullanır).

Kullanım:
    python scripts/destek_ajani.py bekleyen                    # bekleyen talep numaraları + ayrıntı (JSON)
    python scripts/destek_ajani.py goster 13 --gorsel-dizin tmp # tek talep; ekran görüntüsünü dizine yazar
    python scripts/destek_ajani.py asama 13 inceleniyor --not "Bakıyorum."
    python scripts/destek_ajani.py yanit 13 "Düzelttik, kontrol eder misin?"
    python scripts/destek_ajani.py gordum 13                   # şimdiye kadarki notlar işlendi
    python scripts/destek_ajani.py ozet "metin"                # yöneticiye Cliq özeti (- ile stdin)

asama/yanit talep sahibine Cliq'ten bildirim gönderir.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from pusula import ticket_agent, tickets


def _dump(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _text(raw: str) -> str:
    return sys.stdin.read() if raw == "-" else raw


def main() -> int:
    parser = argparse.ArgumentParser(description="Destek asistanı komutları.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("bekleyen", help="İşlenmeyi bekleyen talepler")
    p.add_argument("--gorsel-dizin", type=Path, default=None)
    p = sub.add_parser("goster", help="Tek talep ve geçmişi")
    p.add_argument("id", type=int)
    p.add_argument("--gorsel-dizin", type=Path, default=None)
    p = sub.add_parser("asama", help="Aşama değiştir (isteğe bağlı notla)")
    p.add_argument("id", type=int)
    p.add_argument("status", choices=list(tickets.STATUSES))
    p.add_argument("--not", dest="note", default=None, help="Talep sahibine not (- ile stdin)")
    p = sub.add_parser("yanit", help="Aşamayı değiştirmeden yanıt yaz")
    p.add_argument("id", type=int)
    p.add_argument("text", help="Yanıt (- ile stdin)")
    p = sub.add_parser("gordum", help="Talebin şimdiye kadarki notlarını işlenmiş say")
    p.add_argument("id", type=int)
    p = sub.add_parser("ozet", help="Yöneticiye Cliq özeti")
    p.add_argument("text", help="Özet (- ile stdin)")
    args = parser.parse_args()
    load_dotenv()

    if args.cmd == "bekleyen":
        _dump([ticket_agent.detail(i, args.gorsel_dizin) for i in ticket_agent.pending()])
    elif args.cmd == "goster":
        found = ticket_agent.detail(args.id, args.gorsel_dizin)
        if found is None:
            print(f"#{args.id} yok", file=sys.stderr)
            return 1
        _dump(found)
    elif args.cmd == "asama":
        after = ticket_agent.act(args.id, status=args.status, note=_text(args.note) if args.note else None)
        print(f"#{args.id} → {tickets.STATUSES[after['status']]}")
    elif args.cmd == "yanit":
        ticket_agent.act(args.id, note=_text(args.text))
        print(f"#{args.id} yanıt yazıldı")
    elif args.cmd == "gordum":
        ticket_agent.mark_seen(args.id)
        print(f"#{args.id} görüldü")
    else:
        delivered = ticket_agent.send_summary(_text(args.text))
        print(f"özet gönderildi ({len(delivered)} kişi)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
