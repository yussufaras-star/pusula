"""Kargo firmasının kendi panel dökümünü içe aktarır → fin_carrier_bills (+ etiket başı kesinti, bakiye).

Kullanım:
    python scripts/carrier_bill_import.py parknes "C:/Users/yussu/Downloads/Parknes DHL _ Eylül-Kasım.xlsx"
    python scripts/carrier_bill_import.py nestshipper Aspol "Nestshipper Aspol 1-15 Eylül.xlsx" "Nestshipper Aspol 16-30 Eylül.xlsx" ...
    python scripts/carrier_bill_import.py shiphunt "Shiphunt Eylül-Kasım.csv"

Parknes: "Shipping Credit Ledger" Excel'i; Credit_Ledger sayfasının son yürüyen bakiyesi (eksi: Parknes'e borç).
Nestshipper: hesap başına (Aspol, Atolye) wallet-transactions dökümleri; dönem dönem birden çok dosya.
ShipHunt: işlem dökümü CSV; Order Ref = Rexven etiket numarası (sipariş sipariş karşılaştırma).
Gün başına net kesinti = etiket − iade + kargo firmasının ek ücreti (yükleme ve tazminat sayılmaz).
Aynı dosya yeniden yüklenebilir: kapsanan günler yeniden yazılır. Son bakiye firma paneli bakiyesi
olarak elle kayda yazılır (aynı günün Rexven admin bakiyesinin yerine geçer).
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

PARKNES = "Parknes (DHL)"
NOTE = "Parknes Credit_Ledger (eksi: Parknes'e borç)"


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    import openpyxl

    from pusula.finance import platforms
    from pusula.panel_data import connect

    args = sys.argv[1:]
    if not args or args[0] not in ("parknes", "nestshipper", "shiphunt") or len(args) < 2:
        print(__doc__, file=sys.stderr)
        return 1
    kind = args[0]
    if kind == "parknes":
        wb = openpyxl.load_workbook(args[1], read_only=True, data_only=True)
        days, balance = platforms.parse_parknes((ws.title, ws.iter_rows(values_only=True)) for ws in wb.worksheets)
        with connect() as conn:
            n = platforms.save_bills(conn, PARKNES, days, Path(args[1]).name)
            if balance:
                platforms.save_panel_balance(conn, PARKNES, balance[0], balance[1], NOTE)
        total = sum(v[0] for v in days.values())
        print(f"{PARKNES}: {n} gün, {total} etiket ({min(days)} – {max(days)}); bakiye {balance[1] if balance else '-'}")
        return 0

    if kind == "nestshipper":
        if len(args) < 3:
            print(__doc__, file=sys.stderr)
            return 1
        account, files = args[1], args[2:]
        if account not in platforms.BILL_ACCOUNTS["Nestshipper"]:
            print(f"Hesap {platforms.BILL_ACCOUNTS['Nestshipper']} olmalı", file=sys.stderr)
            return 1
        led = platforms.Ledger()
        for f in files:
            ws = openpyxl.load_workbook(f, read_only=True, data_only=True).worksheets[0]
            platforms.parse_nestshipper(ws.iter_rows(values_only=True), led)
        carrier, source = "Nestshipper", f"{account}: " + ", ".join(Path(f).name for f in files)
    else:
        account = ""
        with open(args[1], encoding="utf-8-sig", newline="") as fh:
            led = platforms.parse_shiphunt(csv.DictReader(fh))
        carrier, source = "ShipHunt", Path(args[1]).name

    days = {d: (v[0], v[1]) for d, v in led.days.items()}
    with connect() as conn:
        n = platforms.save_bills(conn, carrier, days, source[:200], account)
        refs = platforms.save_carrier_labels(conn, carrier, led.labels)
        if led.balance:
            note = f"{carrier} {account} panel dökümü" if account else f"{carrier} panel dökümü"
            platforms.save_panel_balance(conn, carrier, led.balance[0].date(), led.balance[1], note)
    total = sum(v[0] for v in days.values())
    bal = f"{led.balance[1]} ({led.balance[0]:%d.%m %H:%M})" if led.balance else "-"
    print(f"{carrier} {account}: {n} gün, {total} etiket, {refs} etiket numarası ({min(days)} – {max(days)}); son bakiye {bal}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
