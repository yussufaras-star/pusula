"""Görüşme analizini API anahtarı olmadan, Claude ile yapmak için dışa/içe aktarma.

Gece işi (gorusme-analizi.yml) ANTHROPIC_API_KEY yokken analizi atlar; yazıya
dökülmüş ('yazildi') kayıtları Claude Code oturumu ya da günde iki kez çalışan
bulut rutini (.claude/skills/gorusme-analizi) analiz eder:

    python scripts/conv_session.py export --out DIR [--batch 6] [--limit N]
        DIR/system.md (analiz talimatı), DIR/system_elde.md (elde tutma ekibi),
        DIR/schema.json (çıktı şeması), DIR/batch_001.json ... ([{id, system, prompt}])
        yazar; her kayıt kendi ekibinin talimatıyla analiz edilir. Sıra: talep, haftalık
        akış, tutarlılık havuzu (en eski önce). CRM notu henüz toplanmamış görüşme
        sonraki tura kalır.
    python scripts/conv_session.py check --file DIR/out_001.json [--batch DIR/batch_001.json]
        Çıktıyı ({id: analiz}) şemaya göre, batch verilirse alıntıları transkripte göre
        denetler; hata varsa listeler.
    python scripts/conv_session.py import --dir DIR [--model AD] [--sessiz]
        DIR/out_*.json analizlerini kaydeder. Yalnız hâlâ 'yazildi' olan kayıtlar
        yazılır; tekrar çalıştırmak güvenli. Son 60 saatteki görüşmenin analizi
        temsilciye Cliq'ten gider (--sessiz göndermez); sonra haftalık sayılar yenilenir
        ve yöneticiye tur özeti gider (--sessiz göndermez).

PUSULA_AGENT_TOKEN tanımlıysa veritabanı yerine Pusula'nın HTTPS uçları
(/api/gorusme-ajani, PUSULA_PANEL_URL) kullanılır; bulut rutini böyle çalışır.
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

# Bir istekte kaydedilen analiz (Vercel 60 sn; her kayıt Cliq'e de gidebilir).
SAVE_CHUNK = 6


class Remote:
    """/api/gorusme-ajani istemcisi; conv_agent ile aynı işlevler."""

    def __init__(self, base: str, token: str) -> None:
        self.base = base.rstrip("/") + "/api/gorusme-ajani"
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

    def pending(self, limit: int | None) -> list[dict[str, Any]]:
        return self._json("GET", f"/bekleyen?limit={limit or 100}")

    def save(self, results: dict[str, Any], model: str, notify: bool) -> dict[str, Any]:
        if not notify:
            raise SystemExit("--sessiz yalnız yerelde (bulutta analiz temsilciye gider)")
        return self._json("POST", "/kaydet", {"results": results, "model": model})

    def finish(self, ids: list[int], send: bool) -> dict[str, Any]:
        return self._json("POST", "/bitti", {"ids": ids})


class Local:
    def instructions(self) -> dict[str, Any]:
        return conv_agent.instructions()

    def pending(self, limit: int | None) -> list[dict[str, Any]]:
        return conv_agent.pending(limit)

    def save(self, results: dict[str, Any], model: str, notify: bool) -> dict[str, Any]:
        return conv_agent.save(results, model, notify=notify)

    def finish(self, ids: list[int], send: bool) -> dict[str, Any]:
        return conv_agent.finish(ids, send=send)


def backend() -> Remote | Local:
    token = os.environ.get("PUSULA_AGENT_TOKEN", "").strip()
    if token:
        return Remote(panel_url(), token)
    return Local()


def export(api: Remote | Local, out: Path, batch: int, limit: int | None) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    guide = api.instructions()
    (out / "system.md").write_text(guide["system"], encoding="utf-8")
    (out / "system_elde.md").write_text(guide["system_elde"], encoding="utf-8")
    (out / "schema.json").write_text(json.dumps(guide["schema"], ensure_ascii=False, indent=1), encoding="utf-8")
    prompts = [{**p, "system": f"{p['system']}.md"} for p in api.pending(limit)]
    files = 0
    for start in range(0, len(prompts), batch):
        files += 1
        chunk = prompts[start : start + batch]
        (out / f"batch_{files:03d}.json").write_text(json.dumps(chunk, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"kayit": len(prompts), "dosya": files, "ortalama_karakter": round(sum(len(p["prompt"]) for p in prompts) / max(len(prompts), 1))}


def check(file: Path, batch: Path | None = None) -> list[str]:
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return ["dosya {id: analiz} nesnesi olmalı"]
    prompts = {str(p["id"]): p["prompt"] for p in json.loads(batch.read_text(encoding="utf-8"))} if batch else {}
    problems = []
    for item_id, analysis in data.items():
        problems.extend(f"{item_id}{e}" for e in conv_agent.schema_errors(analysis))
        if item_id in prompts:
            problems.extend(f"{item_id}{e}" for e in conv_agent.quote_errors(analysis, prompts[item_id]))
    if prompts and (missing := sorted(set(prompts) - set(data))):
        problems.append(f"analizi eksik kayıtlar: {', '.join(missing)}")
    return problems


def import_dir(api: Remote | Local, folder: Path, model: str, notify: bool) -> dict[str, Any]:
    report: dict[str, Any] = {"yazildi": [], "atlandi": [], "hatali": {}, "gonderildi": []}
    for file in sorted(folder.glob("out_*.json")):
        results = json.loads(file.read_text(encoding="utf-8"))
        keys = list(results)
        for start in range(0, len(keys), SAVE_CHUNK):
            part = api.save({k: results[k] for k in keys[start : start + SAVE_CHUNK]}, model, notify)
            for key in ("yazildi", "atlandi", "gonderildi"):
                report[key] += part[key]
            report["hatali"].update(part["hatali"])
    report["tur"] = api.finish(report["yazildi"], notify) if report["yazildi"] else None
    return {**report, **{k: len(report[k]) for k in ("yazildi", "atlandi", "gonderildi")}}


def main() -> int:
    parser = argparse.ArgumentParser(description="Görüşme analizini Claude ile yap.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("export")
    p.add_argument("--out", required=True)
    p.add_argument("--batch", type=int, default=6)
    p.add_argument("--limit", type=int, default=None)
    p = sub.add_parser("check")
    p.add_argument("--file", required=True)
    p.add_argument("--batch", default=None, help="Alıntıları bu batch dosyasının transkriptlerine göre denetle")
    p = sub.add_parser("import")
    p.add_argument("--dir", required=True)
    p.add_argument("--model", default=conv_agent.MODEL)
    p.add_argument("--sessiz", action="store_true", help="Temsilciye ve yöneticiye Cliq gönderme (yerel)")
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    if args.cmd == "export":
        print(json.dumps(export(backend(), Path(args.out), args.batch, args.limit), ensure_ascii=False))
    elif args.cmd == "check":
        problems = check(Path(args.file), Path(args.batch) if args.batch else None)
        print("\n".join(problems[:40]) if problems else "OK")
        return 1 if problems else 0
    else:
        report = import_dir(backend(), Path(args.dir), args.model, not args.sessiz)
        print(json.dumps(report, ensure_ascii=False, default=str))
        return 1 if report["hatali"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
