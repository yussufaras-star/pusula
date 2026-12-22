"""Kargo firmasının kendi panel dökümünü elle içe aktarır (Drive'daki Kargo klasörü aynı işi kendisi yapar).

Kullanım:
    python scripts/carrier_bill_import.py "C:/Users/yussu/Downloads/Parknes DHL _ Eylül-Kasım.xlsx" ...
    python scripts/carrier_bill_import.py "Nestshipper Aspol 1-15 Eylül.xlsx" "Nestshipper Aspol 16-30 Eylül.xlsx"

Firma dosya adından anlaşılır (ayrıntı: pusula/finance/carrier_dumps.py).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    from pusula.finance import carrier_dumps
    from pusula.panel_data import connect

    files = sys.argv[1:]
    if not files:
        print(__doc__, file=sys.stderr)
        return 1
    with connect() as conn:
        for f in files:
            print(carrier_dumps.import_dump(conn, Path(f).name, Path(f).read_bytes()).summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
