"""Paraşüt (TR muhasebesi): gider faturaları.

Giriş OAuth (authorization_code + PKCE): finans yetkilisi panelden bir kez "Paraşüt'ü bağla"
der, Paraşüt'te onaylar; dönen refresh token fin_provider_tokens'a yazılır (30 gün, her
yenilemede uzar; senkron günde iki kez yeniler). Access token 5 dk yaşar.

Ortam: PARASUT_CLIENT_ID, PARASUT_CLIENT_SECRET, PARASUT_COMPANY_ID, PARASUT_REDIRECT_URI
(Paraşüt uygulama başvurusundaki dönüş adresiyle birebir aynı: <panel>/api/parasut/callback).
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import httpx

from pusula.finance.providers.base import ProviderError
from pusula.finance.tr_bills import Bill

ID_BASE = "https://id.parasut.com/realms/parasut/protocol/openid-connect"
API_BASE = "https://api.parasut.com/v4"
PAGE_SIZE = 25  # API üst sınırı
STATE_TTL = timedelta(minutes=15)
_access: dict[str, Any] = {"token": None, "until": 0.0}

STATE_SQL = """
CREATE TABLE IF NOT EXISTS fin_oauth_states (
    state       text PRIMARY KEY,
    provider    text NOT NULL,
    verifier    text NOT NULL,
    created_by  text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
"""


def _env(key: str) -> str:
    value = os.environ.get(key)
    if not value:
        raise ProviderError(f"Eksik ortam değişkeni: {key}")
    return value


def configured() -> bool:
    keys = ("PARASUT_CLIENT_ID", "PARASUT_CLIENT_SECRET", "PARASUT_COMPANY_ID", "PARASUT_REDIRECT_URI")
    return all(os.environ.get(k) for k in keys)


def connected(conn: Any) -> bool:
    return conn.execute("SELECT 1 FROM fin_provider_tokens WHERE provider = 'parasut'").fetchone() is not None


# --- bağlama (bir kez, tarayıcıdan) -----------------------------------------------------------


def start_connect(conn: Any, by: str) -> str:
    """Paraşüt onay adresi. state + PKCE doğrulayıcısı veritabanında bekler (çerez değil:
    Paraşüt'ten dönüşte strict oturum çerezi gelmez)."""
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    conn.execute(STATE_SQL)
    conn.execute("DELETE FROM fin_oauth_states WHERE created_at < now() - %s", (STATE_TTL,))
    conn.execute(
        "INSERT INTO fin_oauth_states (state, provider, verifier, created_by) VALUES (%s, 'parasut', %s, %s)",
        (state, verifier, by),
    )
    query = {
        "client_id": _env("PARASUT_CLIENT_ID"),
        "redirect_uri": _env("PARASUT_REDIRECT_URI"),
        "response_type": "code",
        "scope": "openid offline_access",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{ID_BASE}/auth?{urlencode(query)}"


def finish_connect(conn: Any, http: httpx.Client, state: str, code: str) -> None:
    """Dönüş: state tek kullanımlık ve 15 dk geçerli; kod refresh token'a çevrilip yazılır."""
    conn.execute(STATE_SQL)
    row = conn.execute(
        "DELETE FROM fin_oauth_states WHERE state = %s AND provider = 'parasut' AND created_at > now() - %s"
        " RETURNING verifier",
        (state, STATE_TTL),
    ).fetchone()
    if row is None:
        raise ProviderError("Paraşüt bağlantısı zaman aşımına uğradı; panelden yeniden başlatın")
    data = _token_request(http, {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": _env("PARASUT_REDIRECT_URI"),
        "code_verifier": row[0],
    })
    _store(conn, data)


def _token_request(http: httpx.Client, form: dict[str, str]) -> dict[str, Any]:
    r = http.post(f"{ID_BASE}/token", data=form, auth=(_env("PARASUT_CLIENT_ID"), _env("PARASUT_CLIENT_SECRET")))
    if r.status_code == 400 and "invalid_grant" in r.text:
        raise ProviderError("Paraşüt yetkisi düştü; Finans → Hesaplar'dan Paraşüt'ü yeniden bağlayın")
    if r.status_code != 200:
        raise ProviderError(f"Paraşüt token alınamadı (HTTP {r.status_code})")
    data = r.json()
    if not data.get("access_token") or not data.get("refresh_token"):
        raise ProviderError("Paraşüt token yanıtı eksik")
    return data


def _store(conn: Any, data: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO fin_provider_tokens (provider, refresh_token, expires_at)"
        " VALUES ('parasut', %s, now() + make_interval(secs => %s))"
        " ON CONFLICT (provider) DO UPDATE SET refresh_token = EXCLUDED.refresh_token,"
        " expires_at = EXCLUDED.expires_at, updated_at = now()",
        (data["refresh_token"], int(data.get("refresh_expires_in") or 2_592_000)),
    )
    _access.update(token=data["access_token"], until=time.monotonic() + max(int(data.get("expires_in") or 300) - 30, 5))


def access_token(http: httpx.Client) -> str:
    """Refresh token satır kilidiyle okunur, yenilenir ve yenisi aynı işlemde yazılır."""
    if _access["token"] and _access["until"] > time.monotonic():
        return str(_access["token"])
    from pusula.panel_data import connect

    with connect() as conn:
        row = conn.execute("SELECT refresh_token FROM fin_provider_tokens WHERE provider = 'parasut' FOR UPDATE").fetchone()
        if row is None:
            raise ProviderError("Paraşüt bağlı değil; Finans → Hesaplar'dan bağlayın")
        _store(conn, _token_request(http, {"grant_type": "refresh_token", "refresh_token": row[0]}))
    return str(_access["token"])


# --- gider faturaları -------------------------------------------------------------------------


def _get(http: httpx.Client, path: str, params: dict[str, Any]) -> dict[str, Any]:
    url = f"{API_BASE}/{_env('PARASUT_COMPANY_ID')}/{path}"
    for attempt in range(6):
        r = http.get(url, params=params, headers={"Authorization": f"Bearer {access_token(http)}", "Accept": "application/vnd.api+json"})
        if r.status_code == 401 and attempt == 0:
            _access["token"] = None
            continue
        if r.status_code == 429:
            time.sleep(min(float(r.headers.get("Retry-After") or 3), 15))
            continue
        if r.status_code != 200:
            raise ProviderError(f"Paraşüt {path} alınamadı (HTTP {r.status_code})")
        return r.json()
    raise ProviderError(f"Paraşüt {path}: istek sınırı aşıldı")


def purchase_bills(http: httpx.Client, since: date) -> list[Bill]:
    """since'ten bu yana kesilen gider faturaları ve iadeler (iptaller hariç)."""
    out: list[Bill] = []
    contacts: dict[str, dict[str, Any]] = {}
    page = 1
    while True:
        body = _get(http, "purchase_bills", {
            "filter[issue_date][gteq]": since.isoformat(),
            "sort": "issue_date",
            "include": "category",
            "page[number]": page,
            "page[size]": PAGE_SIZE,
        })
        included = {(i["type"], i["id"]): i.get("attributes", {}) for i in body.get("included", [])}
        for item in body.get("data", []):
            sup = ((item.get("relationships") or {}).get("supplier") or {}).get("data") or {}
            if sup.get("id") and sup["id"] not in contacts:
                contacts[sup["id"]] = _get(http, f"contacts/{sup['id']}", {}).get("data", {}).get("attributes", {})
            bill = parse(item, included, contacts.get(sup.get("id") or "", {}))
            # Sunucu tarih süzgecini yok sayarsa da doğru kalsın.
            if bill is not None and bill.issue_date >= since:
                out.append(bill)
        meta = body.get("meta") or {}
        if page >= int(meta.get("total_pages") or 1):
            return out
        page += 1


def _dec(value: Any) -> Decimal:
    return Decimal(str(value or 0))


def parse(item: dict[str, Any], included: dict[tuple[str, str], dict[str, Any]], contact: dict[str, Any]) -> Bill | None:
    a = item.get("attributes") or {}
    if a.get("item_type") == "cancelled" or a.get("archived"):
        return None
    sign = -1 if a.get("item_type") == "refund" else 1
    cat = ((item.get("relationships") or {}).get("category") or {}).get("data") or {}
    category = included.get(("item_categories", cat.get("id", "")), {}).get("name")
    currency = str(a.get("currency") or "TRL").replace("TRL", "TRY")
    net, vat, gross = _dec(a.get("net_total")), _dec(a.get("total_vat")), _dec(a.get("gross_total"))
    # Belge net_total'ın KDV'li mi KDV'siz mi olduğunu söylemiyor: brütten KDV düşülerek bulunur.
    if gross and vat and abs(net - gross) < Decimal("0.01"):
        net = gross - vat
    return Bill(
        source="parasut",
        external_id=str(item["id"]),
        number=str(a.get("invoice_no") or item["id"]),
        issue_date=date.fromisoformat(str(a["issue_date"])[:10]),
        due_date=date.fromisoformat(str(a["due_date"])[:10]) if a.get("due_date") else None,
        supplier=str(contact.get("name") or a.get("description") or ""),
        tax_no=contact.get("tax_number"),
        net=sign * net,
        vat=sign * vat,
        gross=sign * (gross or net + vat),
        currency=currency,
        category=category,
        remaining=_dec(a.get("remaining")),
    )
