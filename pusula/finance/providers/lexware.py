"""Lexware Office (GmbH muhasebesi): gider fişleri. Kargo firmalarına ödenen faturalar
mutabakata ödeme olarak girer (GmbH'nin banka hareketleri panelde yokken de)."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import httpx

from pusula.finance.providers.base import ProviderError

BASE = "https://api.lexware.io/v1"
PAGE_SIZE = 250
PAID = frozenset({"paid", "paidoff"})


@dataclass(frozen=True)
class Voucher:
    number: str
    day: date
    contact: str
    amount: Decimal  # brüt; iade faturası eksi
    currency: str
    status: str


def configured() -> bool:
    return bool(os.environ.get("LEXWARE_API_KEY"))


def purchase_vouchers(http: httpx.Client) -> list[Voucher]:
    """Tüm gider faturaları ve iadeleri (API saniyede ~2 istek kabul eder)."""
    headers = {"Authorization": f"Bearer {os.environ['LEXWARE_API_KEY']}", "Accept": "application/json"}
    out: list[Voucher] = []
    page = tries = 0
    while True:
        r = http.get(
            f"{BASE}/voucherlist",
            params={"voucherType": "purchaseinvoice,purchasecreditnote", "voucherStatus": "any", "size": PAGE_SIZE, "page": page},
            headers=headers,
        )
        if r.status_code == 429 and tries < 5:
            tries += 1
            time.sleep(2)
            continue
        if r.status_code != 200:
            raise ProviderError(f"Lexware fiş listesi alınamadı (HTTP {r.status_code})")
        body = r.json()
        out += [parse(v) for v in body.get("content", [])]
        if body.get("last", True):
            return out
        page += 1
        time.sleep(0.6)


def parse(v: dict[str, Any]) -> Voucher:
    sign = -1 if v.get("voucherType") == "purchasecreditnote" else 1
    return Voucher(
        number=str(v.get("voucherNumber") or v.get("id")),
        day=date.fromisoformat(str(v["voucherDate"])[:10]),
        contact=str(v.get("contactName") or ""),
        amount=sign * Decimal(str(v.get("totalAmount") or 0)),
        currency=str(v.get("currency") or "EUR"),
        status=str(v.get("voucherStatus") or ""),
    )
