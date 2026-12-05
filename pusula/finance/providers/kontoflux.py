"""Kontoflux.io: finAPI üzerinden bağlı banka hesapları (GmbH Commerzbank).

Ortam değişkenleri (<KEY> = credential_key): KONTOFLUX_API_KEY_<KEY>
(Konten + Transaktionen yetkili, aktif anahtar), KONTOFLUX_WORKSPACE_<KEY>.
provider_account_id = Kontoflux hesap id'si veya IBAN.

API, Kontoflux'un bankadan son çektiği durumu döner; isteğin kendisi bankaya
gitmez. Bankanın saat vermediği bookingDate'in yalnız gün kısmı alınır.
"""

from __future__ import annotations

from datetime import date, datetime
from urllib.parse import quote

import httpx

from pusula.db.models import FinAccount
from pusula.finance.providers.base import (
    AdapterResult,
    NormTx,
    ProviderError,
    cred_key,
    num,
    provider_id,
    request_json,
    require_env,
)

BASE = "https://api.kontoflux.io/v1"
PAGE = 250
MAX_PAGES = 200


def _day(value: object) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ProviderError(f"Kontoflux: geçersiz tarih {str(value)[:40]}") from exc


def fetch(account: FinAccount, since: datetime, client: httpx.Client) -> AdapterResult:
    key = cred_key(account)
    token = require_env(f"KONTOFLUX_API_KEY_{key}")
    workspace = quote(require_env(f"KONTOFLUX_WORKSPACE_{key}"), safe="")
    account_ref = quote(provider_id(account).replace(" ", ""), safe="")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    base = f"{BASE}/{workspace}/accounts/{account_ref}"

    info = request_json(client, "Kontoflux", "GET", base, headers=headers)
    if isinstance(info, list):  # tek hesap da liste içinde döner
        ref = provider_id(account).replace(" ", "")
        info = next((a for a in info if ref in (str(a.get("id")), a.get("iban"))), None)
        if info is None:
            raise ProviderError("Kontoflux: hesap bulunamadı")
    balance = num(info.get("balance"))

    txs: list[NormTx] = []
    for page in range(MAX_PAGES):
        rows = request_json(
            client,
            "Kontoflux",
            "GET",
            f"{base}/transactions",
            headers=headers,
            params={
                "bookedAfter": since.date().isoformat(),
                "limit": PAGE,
                "offset": page * PAGE,
                "sortBy": "bookingDate",
                "order": "asc",
            },
        )
        if isinstance(rows, dict):  # zarf dönerse
            rows = rows.get("data") or rows.get("transactions") or []
        for row in rows:
            if row.get("amount") is None:  # Rechnungsabschluss gibi tutarsız bilgi satırı
                continue
            counterparty = (row.get("counterpart") or {}).get("name") or None
            txs.append(
                NormTx(
                    external_id=str(row["id"]),
                    booked_at=_day(row.get("bookingDate") or row.get("valueDate")),
                    amount=num(row.get("amount")),  # eksi borç, artı alacak
                    description=row.get("purpose") or counterparty or row.get("type") or "",
                    counterparty=counterparty,
                    currency=row.get("currency"),
                )
            )
        if len(rows) < PAGE:
            break
    return AdapterResult(balance=balance, transactions=txs)
