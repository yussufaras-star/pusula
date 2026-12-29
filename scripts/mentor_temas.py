"""Mentor teması: mail trafiği (CRM Emails) ve Bookings randevuları; günde bir kez.

Kullanım:
    python scripts/mentor_temas.py            # son senkrondan 20 saat geçtiyse
    python scripts/mentor_temas.py --zorla    # hemen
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

from pusula.ingest.mentor_temas import sync_mentor_temas
from pusula.metrics import TZ


def main() -> int:
    parser = argparse.ArgumentParser(description="Mentor teması senkronu.")
    parser.add_argument("--zorla", action="store_true", help="20 saat beklemeden çalıştır")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv()
    print(json.dumps(sync_mentor_temas(datetime.now(TZ), force=args.zorla), ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
