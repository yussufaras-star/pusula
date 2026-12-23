"""Mercury: bakiye + hareketler (read-only API token).

Token ortam değişkeninden: MERCURY_API_TOKEN (şirkete özel ayrı token
gerekirse MERCURY_TOKEN_<KEY> önceliklidir).

provider_account_id = Mercury hesap id'si (GET /api/v1/accounts).
Kredi kartı (IO): provider_account_id 'credit' (tek kredi hesabı) ya da
GET /api/v1/credit'teki id. Kredi hesabının GET /account/{id} ucu yoktur
(404); bakiye kredi listesinden gelir (borç eksi). Hareketler banka
hesaplarıyla aynı uçtan, harcama eksi işaretli.
Yalnız kesinleşmiş (postedAt dolu) hareketler alınır; bekleyen hareket
iptal olabileceği için yazılmaz. Bakiye currentBalance (kesinleşmiş); kredi
kartında bekleyen (pending) harcamalar da borca eklenir, çünkü Mercury
ekranındaki borç onları içerir ve harcama yapılmıştır. Kesinleşince aynı
id ile hareket olarak gelir; iptal olursa bir sonraki senkronda borçtan düşer.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

import httpx

from pusula.db.models import FinAccount
from pusula.finance.providers.base import (
    AdapterResult,
    NormTx,
    ProviderError,
    local_day,
    num,
    provider_id,
    provider_secret,
    request_json,
)

BASE = "https://api.mercury.com/api/v1"
PAGE = 500
MAX_PAGES = 100
SKIP_STATUSES = {"failed", "cancelled", "pending"}
# Kartta bekleyen harcama için geriye bakılan en az gün (son senkron daha yeniyse)
PENDING_DAYS = 30


CREDIT = "credit"


def _credit(client: httpx.Client, headers: dict[str, str], wanted: str) -> tuple[str, Decimal]:
    """Kredi hesabı: (id, bakiye). wanted 'credit' ise tek aktif kredi hesabı."""
    data = request_json(client, "Mercury", "GET", f"{BASE}/credit", headers=headers)
    accounts = [a for a in data.get("accounts") or [] if str(a.get("status", "active")).lower() == "active"]
    if wanted != CREDIT:
        accounts = [a for a in accounts if a.get("id") == wanted]
    if len(accounts) != 1:
        raise ProviderError(
            "Mercury kredi hesabı bulunamadı" if not accounts else "Birden çok kredi hesabı: provider_account_id'ye id yazın"
        )
    credit = accounts[0]
    return quote(str(credit["id"]), safe=""), num(credit.get("currentBalance", credit.get("availableBalance")))


def fetch(account: FinAccount, since: datetime, client: httpx.Client) -> AdapterResult:
    token = provider_secret(account, "MERCURY_TOKEN", "MERCURY_API_TOKEN")
    account_id = quote(provider_id(account), safe="")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    card = account.type == "card" or provider_id(account) == CREDIT
    if card:
        account_id, balance = _credit(client, headers, provider_id(account))
        since = min(since, datetime.now(since.tzinfo) - timedelta(days=PENDING_DAYS))
    else:
        info = request_json(client, "Mercury", "GET", f"{BASE}/account/{account_id}", headers=headers)
        balance = num(info.get("currentBalance", info.get("availableBalance")))

    txs: list[NormTx] = []
    pending = Decimal("0")
    for page in range(MAX_PAGES):
        data = request_json(
            client,
            "Mercury",
            "GET",
            f"{BASE}/account/{account_id}/transactions",
            headers=headers,
            params={"start": since.date().isoformat(), "limit": PAGE, "offset": page * PAGE},
        )
        rows = data.get("transactions") or []
        for row in rows:
            status = str(row.get("status") or "").lower()
            if card and status == "pending":
                pending += num(row.get("amount"))
            if status in SKIP_STATUSES or not row.get("postedAt"):
                continue
            counterparty = row.get("counterpartyName")
            txs.append(
                NormTx(
                    external_id=str(row["id"]),
                    booked_at=local_day(row["postedAt"]),
                    amount=num(row.get("amount")),  # zaten işaretli
                    description=row.get("bankDescription") or row.get("note") or counterparty or "",
                    counterparty=counterparty,
                )
            )
        if len(rows) < PAGE:
            break
    return AdapterResult(balance=balance + pending, transactions=txs)
