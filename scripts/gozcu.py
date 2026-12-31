"""Gözcü — Pusula'nın tutarlılık denetimi; yeni sorun yöneticiye Cliq'ten.

Kullanım:
    python scripts/gozcu.py            # denetle, yaz, bildir
    python scripts/gozcu.py --kuru     # yalnız denetle ve yazdır (DB'ye yazmaz, mesaj yok)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--kuru", action="store_true", help="DB'ye yazmadan bulguları yazdır")
    args = parser.parse_args()

    from pusula import gozcu
    from pusula.panel_data import connect

    with connect() as conn:
        if args.kuru:
            findings = gozcu.run_checks(gozcu.Ctx(conn, datetime.now(gozcu.TZ)))
            for f in findings:
                print(f"[{f.severity}] {f.title}\n    {f.detail}")
            print(f"{len(findings)} bulgu")
            return 0
        report = gozcu.run(conn)
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
