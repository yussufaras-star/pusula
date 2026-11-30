"""Rexven kargo etiket dökümünü (CSV) içe aktarır → fin_shipping_labels.

Kullanım:
    python scripts/shipping_import.py C:/Users/yussu/Downloads/rexven-shipping.csv

Sütunlar: id, platform_order_id, sold_platform, purchased_shipping_cost, order_date.
Aynı siparişin yeniden yüklenmesi üzerine yazar; dökümler üst üste yüklenebilir.
Dosya Vercel'in istek sınırını aştığından (17 MB) panelden değil buradan yüklenir.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    from pusula.finance import platforms
    from pusula.panel_data import connect

    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 1
    with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
        labels = platforms.parse_labels(csv.DictReader(f))
    with connect() as conn:
        n = platforms.save_labels(conn, labels)
    first = min(r[3] for r in labels).date() if labels else None
    last = max(r[3] for r in labels).date() if labels else None
    print(f"{len(labels)} etiket okundu, {n} satır yazıldı ({first} – {last})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
