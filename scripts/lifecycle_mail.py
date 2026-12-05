"""Elde tutma yaşam döngüsü mailleri — günü gelen adımları gönderir (saatlik akış).

Kullanım:
    python scripts/lifecycle_mail.py            # gönderir
    python scripts/lifecycle_mail.py --dry-run  # yalnız listeler
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from dotenv import load_dotenv

from pusula.mail_campaigns import configured
from pusula.mail_lifecycle import run
from pusula.metrics import TZ


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv()
    if not args.dry_run and not configured():
        print("atlandı: ZOHO_MAIL_CLIENT_ID / SECRET / REDIRECT_URI yok")
        return 0
    with httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0)) as http:
        report = run(http, datetime.now(TZ), dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
