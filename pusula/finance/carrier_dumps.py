"""Kargo firmasının kendi panel dökümü → fin_carrier_bills (+ etiket başı kesinti, panel bakiyesi).

Drive'daki "Kargo" klasörüne bırakılan dosya (drive.py) ve elle betik (scripts/carrier_bill_import.py)
aynı yoldan geçer. Firma dosya adından anlaşılır; Nestshipper'da hesap da adda olmalı (Aspol / Atolye).

Parknes: "Shipping Credit Ledger" Excel'i; Credit_Ledger sayfasının son yürüyen bakiyesi (eksi: Parknes'e borç).
Nestshipper: hesap başına wallet-transactions dökümü. ShipHunt: işlem dökümü CSV (Order Ref = Rexven
etiket numarası). InkTeo: fatura dökümü. Mysys: cüzdan dökümü (bakiye). FedEx: TR hesabının fatura
dökümü (TL → USD gönderi gününün kuruyla); depolara toplu gönderim karşılaştırılmaz. ShipStation:
"Shipping Cost Report"; yalnız Rexven siparişleri sipariş numarasıyla eşleşir.
Aynı dosya yeniden yüklenebilir: kapsanan günler yeniden yazılır. Son bakiye firma paneli bakiyesi
olarak elle kayda yazılır (aynı günün Rexven admin bakiyesinin yerine geçer).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import psycopg

from pusula.finance import platforms
from pusula.finance.statement import _fold

PARKNES = "Parknes (DHL)"
PARKNES_NOTE = "Parknes Credit_Ledger (eksi: Parknes'e borç)"
SHIPSTATION = "ShipStation / Stamps.com"

# Dosya adındaki anahtar → döküm türü (ilk eşleşen)
KINDS = (
    ("parknes", "parknes"),
    ("nestshipper", "nestshipper"),
    ("shiphunt", "shiphunt"),
    ("inkteo", "inkteo"),
    ("mysys", "mysys"),
    ("shipstation", "shipstation"),
    ("fedex", "fedex"),
)


class DumpError(ValueError):
    """Dosya hangi firmanın dökümü anlaşılamadı ya da okunamadı."""


@dataclass(frozen=True)
class DumpResult:
    carrier: str
    days: int
    labels: int
    balance: Decimal | None
    balance_day: date | None

    def summary(self) -> str:
        bal = f"; bakiye {self.balance} ({self.balance_day:%d.%m})" if self.balance is not None and self.balance_day else ""
        return f"{self.carrier}: {self.days} gün, {self.labels} etiket{bal}"


def detect(filename: str) -> tuple[str, str] | None:
    """(tür, hesap) dosya adından; Nestshipper hesabı adda yoksa None."""
    name = _fold(filename)
    kind = next((k for key, k in KINDS if key in name), None)
    if kind is None:
        return None
    if kind == "nestshipper":
        account = next((a for a in platforms.BILL_ACCOUNTS["Nestshipper"] if _fold(a) in name), None)
        return (kind, account) if account else None
    return kind, ""


def _sheets(data: bytes):  # noqa: ANN202 — openpyxl çalışma kitabı
    import openpyxl

    try:
        return openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl bozuk dosyada çeşitli hatalar fırlatır
        raise DumpError("Excel dosyası okunamadı") from exc


def import_dump(conn: psycopg.Connection, filename: str, data: bytes) -> DumpResult:
    found = detect(filename)
    if found is None:
        raise DumpError("Dosya adında kargo firması yok (Parknes, Nestshipper Aspol/Atolye, ShipHunt, InkTeo, Mysys, ShipStation, FedEx)")
    kind, account = found
    source = filename[:200]

    if kind == "parknes":
        wb = _sheets(data)
        days, balance = platforms.parse_parknes((ws.title, ws.iter_rows(values_only=True)) for ws in wb.worksheets)
        platforms.save_bills(conn, PARKNES, days, source)
        if balance:
            platforms.save_panel_balance(conn, PARKNES, balance[0], balance[1], PARKNES_NOTE)
        return DumpResult(PARKNES, len(days), sum(v[0] for v in days.values()), balance[1] if balance else None, balance[0] if balance else None)

    if kind == "fedex":
        from pusula.finance.fx import load_fx

        days_tl, _bulk = platforms.parse_fedex(_sheets(data).worksheets[0].iter_rows(values_only=True))
        if not days_tl:
            raise DumpError("FedEx dökümünde gönderi yok")
        fx = load_fx(conn, min(days_tl) - timedelta(days=7))
        days = {d: (n, fx.to_usd(v, "TRY", d)) for d, (n, v) in days_tl.items()}
        platforms.save_bills(conn, "FedEx", days, source)
        return DumpResult("FedEx", len(days), sum(v[0] for v in days.values()), None, None)

    if kind == "shipstation":
        costs = platforms.parse_shipstation_report(_sheets(data).worksheets[0].iter_rows(values_only=True))
        n, _rest, _rest_usd = platforms.save_order_costs(conn, SHIPSTATION, ("shipstation",), costs)
        return DumpResult(SHIPSTATION, len({d for d, _ in costs.values()}), n, None, None)

    if kind == "shiphunt":
        led = platforms.parse_shiphunt(csv.DictReader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))
        carrier = "ShipHunt"
    elif kind == "nestshipper":
        led = platforms.parse_nestshipper(_sheets(data).worksheets[0].iter_rows(values_only=True))
        carrier, source = "Nestshipper", f"{account}: {filename}"[:200]
    else:
        rows = _sheets(data).worksheets[0].iter_rows(values_only=True)
        led = platforms.parse_inkteo(rows) if kind == "inkteo" else platforms.parse_mysys(rows)
        carrier = "InkTeo" if kind == "inkteo" else "Mysys Shipping"
    days = {d: (v[0], v[1]) for d, v in led.days.items()}
    if not days:
        raise DumpError(f"{carrier} dökümünde etiket yok")
    platforms.save_bills(conn, carrier, days, source, account)
    platforms.save_carrier_labels(conn, carrier, led.labels)
    if led.balance:
        note = f"{carrier} {account} panel dökümü" if account else f"{carrier} panel dökümü"
        platforms.save_panel_balance(conn, carrier, led.balance[0].date(), led.balance[1], note)
    return DumpResult(
        carrier, len(days), sum(v[0] for v in days.values()),
        led.balance[1] if led.balance else None, led.balance[0].date() if led.balance else None,
    )
