"""SatıCan sesli görüşmelerini puanlama rutini (.claude/skills/satican-puanlama).

    python scripts/satican_ajani.py export --out DIR
        Puanlanmamış sesli görüşmeler: DIR/hakem.md (analiz talimatı), DIR/schema.json,
        DIR/<görüşme no>.txt (hakem girdisi) ve DIR/liste.json ([{id, yon, sure_sn}]).
    python scripts/satican_ajani.py check --dir DIR
        DIR/<görüşme no>.json analizlerini şemaya ve alıntıları girdiye göre denetler.
    python scripts/satican_ajani.py import --dir DIR [--sessiz]
        Analizleri kaydeder (hatalardan taslak dersler; yönetici panelde onaylar) ve
        yöneticiye Cliq'ten tur özeti gönderir (--sessiz göndermez, yalnız yerelde).

PUSULA_AGENT_TOKEN tanımlıysa Pusula'nın HTTPS uçları (/api/satican-ajani, PUSULA_PANEL_URL)
kullanılır; bulut rutini böyle çalışır. Yoksa .env'deki veritabanı ve ElevenLabs anahtarı.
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

from pusula import conv_agent
from pusula.config import panel_url

# Bir istekte kaydedilen analiz (Vercel 60 sn).
SAVE_CHUNK = 4


class Remote:
    def __init__(self, base: str, token: str) -> None:
        self.base = base.rstrip("/") + "/api/satican-ajani"
        self.token = token

    def _json(self, method: str, path: str, body: Any = None) -> Any:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{method} {path}: {exc.code} {exc.read().decode('utf-8', 'replace')}") from exc

    def instructions(self) -> dict[str, Any]:
        return self._json("GET", "/talimat")

    def pending(self) -> list[dict[str, Any]]:
        return self._json("GET", "/bekleyen")

    def save(self, results: dict[str, Any]) -> dict[str, Any]:
        return self._json("POST", "/kaydet", {"results": results})

    def finish(self, ids: list[str], send: bool) -> dict[str, Any]:
        if not send:
            raise SystemExit("--sessiz yalnız yerelde (bulutta tur sonu Cliq'e gider)")
        return self._json("POST", "/bitti", {"ids": ids})


class Local:
    def instructions(self) -> dict[str, Any]:
        from pusula import satican_agent

        return satican_agent.instructions()

    def pending(self) -> list[dict[str, Any]]:
        from pusula import satican_agent

        return satican_agent.pending()

    def save(self, results: dict[str, Any]) -> dict[str, Any]:
        from pusula import satican_agent

        return satican_agent.save(results)

    def finish(self, ids: list[str], send: bool) -> dict[str, Any]:
        from pusula import satican_agent

        return satican_agent.finish(ids, send=send)


def backend() -> Remote | Local:
    token = os.environ.get("PUSULA_AGENT_TOKEN", "").strip()
    return Remote(panel_url(), token) if token else Local()


def export(api: Remote | Local, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    guide = api.instructions()
    (out / "hakem.md").write_text(guide["system"], encoding="utf-8")
    (out / "schema.json").write_text(json.dumps(guide["schema"], ensure_ascii=False, indent=1), encoding="utf-8")
    items = api.pending()
    for item in items:
        (out / f"{item['id']}.txt").write_text(item["prompt"], encoding="utf-8")
    listing = [{k: item[k] for k in ("id", "yon", "sure_sn")} for item in items]
    (out / "liste.json").write_text(json.dumps(listing, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(items)


def check(folder: Path) -> list[str]:
    problems = []
    for item in json.loads((folder / "liste.json").read_text(encoding="utf-8")):
        file = folder / f"{item['id']}.json"
        if not file.exists():
            problems.append(f"{item['id']}: analiz yok")
            continue
        analysis = json.loads(file.read_text(encoding="utf-8"))
        prompt = (folder / f"{item['id']}.txt").read_text(encoding="utf-8")
        problems.extend(f"{item['id']}{e}" for e in conv_agent.schema_errors(analysis) + conv_agent.quote_errors(analysis, prompt))
    return problems


def import_dir(api: Remote | Local, folder: Path, send: bool) -> dict[str, Any]:
    results = {}
    for item in json.loads((folder / "liste.json").read_text(encoding="utf-8")):
        file = folder / f"{item['id']}.json"
        if file.exists():
            results[item["id"]] = json.loads(file.read_text(encoding="utf-8"))
    report: dict[str, Any] = {"yazildi": {}, "atlandi": [], "hatali": {}}
    keys = list(results)
    for start in range(0, len(keys), SAVE_CHUNK):
        part = api.save({k: results[k] for k in keys[start : start + SAVE_CHUNK]})
        report["yazildi"].update(part["yazildi"])
        report["atlandi"] += part["atlandi"]
        report["hatali"].update(part["hatali"])
    report["ozet"] = api.finish(list(report["yazildi"]), send) if report["yazildi"] else None
    return report


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export").add_argument("--out", required=True)
    sub.add_parser("check").add_argument("--dir", required=True)
    p = sub.add_parser("import")
    p.add_argument("--dir", required=True)
    p.add_argument("--sessiz", action="store_true")
    args = parser.parse_args()
    if args.cmd == "export":
        print(json.dumps({"gorusme": export(backend(), Path(args.out))}))
    elif args.cmd == "check":
        problems = check(Path(args.dir))
        print("\n".join(problems) if problems else "OK")
        sys.exit(1 if problems else 0)
    else:
        print(json.dumps(import_dir(backend(), Path(args.dir), not args.sessiz), ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
