"""Destek asistanının komutları (Claude rutini .claude/skills/destek ile kullanır).

Kullanım:
    python scripts/destek_ajani.py bekleyen                    # bekleyen talep numaraları + ayrıntı (JSON)
    python scripts/destek_ajani.py goster 13 --gorsel-dizin tmp # tek talep; ekran görüntüsünü dizine yazar
    python scripts/destek_ajani.py asama 13 inceleniyor --not "Bakıyorum."
    python scripts/destek_ajani.py yanit 13 "Düzelttik, kontrol eder misin?"
    python scripts/destek_ajani.py gordum 13                   # şimdiye kadarki notlar işlendi
    python scripts/destek_ajani.py ozet "metin"                # yöneticiye Cliq özeti (- ile stdin)

asama/yanit talep sahibine Cliq'ten bildirim gönderir.

PUSULA_AGENT_TOKEN tanımlıysa veritabanı yerine Pusula'nın HTTPS uçları
(/api/destek-ajani, PUSULA_PANEL_URL) kullanılır; bulut rutini böyle çalışır.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from pusula import ticket_agent, tickets
from pusula.config import panel_url



class Remote:
    """/api/destek-ajani istemcisi; ticket_agent ile aynı işlevler."""

    def __init__(self, base: str, token: str) -> None:
        self.base = base.rstrip("/") + "/api/destek-ajani"
        self.token = token

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[bytes, str]:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read(), resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise LookupError(path) from exc
            raise RuntimeError(f"{method} {path}: {exc.code} {exc.read().decode('utf-8', 'replace')}") from exc

    def _json(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        return json.loads(self._call(method, path, body)[0] or b"null")

    def _image(self, ticket: dict[str, Any], image_dir: Path | None) -> dict[str, Any]:
        if image_dir is not None and ticket.get("has_image"):
            data, media = self._call("GET", f"/{ticket['id']}/gorsel")
            image_dir.mkdir(parents=True, exist_ok=True)
            path = image_dir / f"talep-{ticket['id']}.{ticket_agent.IMAGE_EXT.get(media.split(';')[0], 'bin')}"
            path.write_bytes(data)
            ticket["image_path"] = str(path)
        if image_dir is not None:
            ticket["image_paths"] = []
            for img in ticket.get("images") or []:
                data, media = self._call("GET", f"/{ticket['id']}/gorsel/{img['id']}")
                image_dir.mkdir(parents=True, exist_ok=True)
                ext = ticket_agent.IMAGE_EXT.get(media.split(";")[0], "bin")
                path = image_dir / f"talep-{ticket['id']}-{img['id']}.{ext}"
                path.write_bytes(data)
                ticket["image_paths"].append(str(path))
        return ticket

    def pending_details(self, image_dir: Path | None) -> list[dict[str, Any]]:
        return [self._image(t, image_dir) for t in self._json("GET", "/bekleyen")]

    def detail(self, ticket_id: int, image_dir: Path | None) -> dict[str, Any] | None:
        try:
            return self._image(self._json("GET", f"/{ticket_id}"), image_dir)
        except LookupError:
            return None

    def act(self, ticket_id: int, *, status: str | None = None, note: str | None = None) -> dict[str, Any]:
        return self._json("POST", f"/{ticket_id}/islem", {"status": status, "note": note})

    def mark_seen(self, ticket_id: int) -> None:
        self._json("POST", f"/{ticket_id}/gordum", {})

    def send_summary(self, text: str) -> int:
        return int(self._json("POST", "/ozet", {"text": text})["delivered"])


class Local:
    """Doğrudan veritabanı (yerel .env)."""

    def pending_details(self, image_dir: Path | None) -> list[dict[str, Any]]:
        return [ticket_agent.detail(i, image_dir) for i in ticket_agent.pending()]

    def detail(self, ticket_id: int, image_dir: Path | None) -> dict[str, Any] | None:
        return ticket_agent.detail(ticket_id, image_dir)

    def act(self, ticket_id: int, *, status: str | None = None, note: str | None = None) -> dict[str, Any]:
        return ticket_agent.act(ticket_id, status=status, note=note)

    def mark_seen(self, ticket_id: int) -> None:
        ticket_agent.mark_seen(ticket_id)

    def send_summary(self, text: str) -> int:
        return len(ticket_agent.send_summary(text))


def backend() -> Remote | Local:
    token = os.environ.get("PUSULA_AGENT_TOKEN", "").strip()
    if token:
        return Remote(panel_url(), token)
    return Local()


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
    api = backend()

    if args.cmd == "bekleyen":
        _dump(api.pending_details(args.gorsel_dizin))
    elif args.cmd == "goster":
        found = api.detail(args.id, args.gorsel_dizin)
        if found is None:
            print(f"#{args.id} yok", file=sys.stderr)
            return 1
        _dump(found)
    elif args.cmd == "asama":
        after = api.act(args.id, status=args.status, note=_text(args.note) if args.note else None)
        print(f"#{args.id} → {tickets.STATUSES[after['status']]}")
    elif args.cmd == "yanit":
        api.act(args.id, note=_text(args.text))
        print(f"#{args.id} yanıt yazıldı")
    elif args.cmd == "gordum":
        api.mark_seen(args.id)
        print(f"#{args.id} görüldü")
    else:
        print(f"özet gönderildi ({api.send_summary(_text(args.text))} kişi)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
