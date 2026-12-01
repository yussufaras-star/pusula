"""Kargo firmasının kendi gönderi dökümünü içe aktarır → fin_carrier_bills (+ güncel bakiye).

Kullanım:
    python scripts/carrier_bill_import.py parknes "C:/Users/yussu/Downloads/Parknes DHL _ Eylül-Kasım.xlsx"

Parknes: "Shipping Credit Ledger" Excel'i. Gönderi sayfaları gün başına adet ve tutara çevrilir;
Credit_Ledger sayfasının son yürüyen bakiyesi kargo mutabakatına elle bakiye olarak yazılır
(eksi: Parknes'e borç). Aynı dosya yeniden yüklenebilir: kapsanan günler yeniden yazılır.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

CARRIERS = {"parknes": "Parknes (DHL)"}
NOTE = "Parknes Credit_Ledger (eksi: Parknes'e borç)"


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    import openpyxl

    from pusula.finance import platforms
    from pusula.panel_data import connect

    if len(sys.argv) != 3 or sys.argv[1] not in CARRIERS:
        print(__doc__, file=sys.stderr)
        return 1
    carrier = CARRIERS[sys.argv[1]]
    wb = openpyxl.load_workbook(sys.argv[2], read_only=True, data_only=True)
    days, balance = platforms.parse_parknes((ws.title, ws.iter_rows(values_only=True)) for ws in wb.worksheets)
    with connect() as conn:
        n = platforms.save_bills(conn, carrier, days, Path(sys.argv[2]).name)
        if balance:
            for m in platforms.manual_entries(conn):
                if m["carrier"] == carrier and m["kind"] == "bakiye" and m["note"] == NOTE:
                    platforms.delete_manual(conn, m["id"])
            platforms.add_manual(conn, carrier, "bakiye", balance[0], balance[1], "USD", NOTE)
    total = sum(v[0] for v in days.values())
    print(f"{carrier}: {n} gün, {total} etiket ({min(days)} – {max(days)}); bakiye {balance[0] if balance else '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
