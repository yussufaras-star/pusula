"""Google Drive klasöründen banka ekstresi: Garanti, VakıfBank, KuveytTürk kart.

API'si olmayan hesapların ekstresini muhasebe her gün Drive'daki ortak klasöre
yükler; finans senkronu yeni dosyaları indirip panelden yüklenmiş gibi işler.
Klasör düzeni: ana klasörün altında hesap başına bir alt klasör, adında
hesabın son 4 hanesi ("Garanti Kart 5012"). Hesap adı "(…5012)" ile biter.

Çakışan günler sorun değil: hareket kimliği içerikten türer (statement.external_id),
dün yüklenen satır bugünkü dosyada da varsa ikinci kez yazılmaz. İşlenen dosya
(id + değişiklik zamanı) fin_drive_files'a yazılır; aynı dosya tekrar indirilmez,
üzerine yeni sürüm yüklenirse yeniden okunur.

Erişim: Google servis hesabı (GOOGLE_SERVICE_ACCOUNT_JSON), klasör o hesapla
"Görüntüleyen" olarak paylaşılır. Klasör FIN_DRIVE_FOLDER_ID ile değişir.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

import httpx
import psycopg

from pusula.config import get_org_id
from pusula.db.models import FinAccount, FinCompany
from pusula.finance import store
from pusula.finance.statement import (
    StatementError,
    apply_mapping,
    card_signs,
    find_header,
    guess_mapping,
    read_rows,
)
from pusula.panel_data import connect

logger = logging.getLogger(__name__)

DEFAULT_FOLDER_ID = "1nPa35JQ8E3dQDCYfgmmvaUv5sCje8uL7"  # "Pusula Okuma Klasörü"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
API = "https://www.googleapis.com/drive/v3"
FOLDER_MIME = "application/vnd.google-apps.folder"
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Yalnız son günlerde yüklenen dosyalara bakılır; eski dosyalar zaten işlendi
LOOKBACK = timedelta(days=14)
# Bu kadar süredir yeni dosya gelmeyen hesap için uyarı
STALE_AFTER = timedelta(days=2)
STATEMENT_PROVIDERS = ("csv", "manual")
NOTICE_SOURCE = "fin_drive_notice"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_drive_files (
    file_id       text NOT NULL,
    modified_time text NOT NULL,
    name          text NOT NULL,
    account_id    integer REFERENCES fin_accounts (id),
    inserted      integer NOT NULL DEFAULT 0,
    duplicates    integer NOT NULL DEFAULT 0,
    error         text,
    processed_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (file_id, modified_time)
)
"""

_LAST4 = re.compile(r"(?<!\d)(\d{4})(?!\d)")


def configured() -> bool:
    return bool(os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip())


def folder_id() -> str:
    return os.environ.get("FIN_DRIVE_FOLDER_ID", "").strip() or DEFAULT_FOLDER_ID


# --- erişim -----------------------------------------------------------------------


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _assertion(info: dict[str, Any], now: float) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    key = serialization.load_pem_private_key(info["private_key"].encode("utf-8"), password=None)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("Servis hesabı anahtarı RSA değil")
    issued = int(now)
    header = {"alg": "RS256", "typ": "JWT"}
    payload = {
        "iss": info["client_email"],
        "scope": SCOPE,
        "aud": info.get("token_uri") or "https://oauth2.googleapis.com/token",
        "iat": issued,
        "exp": issued + 3600,
    }
    signing_input = ".".join(
        _b64url(json.dumps(part, separators=(",", ":")).encode("utf-8")) for part in (header, payload)
    )
    signature = key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64url(signature)}"


def access_token(http: httpx.Client) -> str:
    info = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    resp = http.post(
        info.get("token_uri") or "https://oauth2.googleapis.com/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": _assertion(info, time.time()),
        },
    )
    resp.raise_for_status()
    return str(resp.json()["access_token"])


def list_children(http: httpx.Client, token: str, parent: str, query: str = "") -> list[dict[str, Any]]:
    """Klasörün çöpte olmayan çocukları (ortak Drive dahil)."""
    q = f"'{parent}' in parents and trashed = false" + (f" and {query}" if query else "")
    out: list[dict[str, Any]] = []
    page: str | None = None
    while True:
        params: dict[str, Any] = {
            "q": q,
            "fields": "nextPageToken, files(id, name, mimeType, modifiedTime)",
            "pageSize": 200,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if page:
            params["pageToken"] = page
        resp = http.get(f"{API}/files", params=params, headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        body = resp.json()
        out.extend(body.get("files", []))
        page = body.get("nextPageToken")
        if not page:
            return out


def download(http: httpx.Client, token: str, file: dict[str, Any]) -> tuple[str, bytes]:
    """Dosya adı ve içerik. Drive'ın Google E-Tablolar'a çevirdiği dosya xlsx olarak alınır."""
    headers = {"Authorization": f"Bearer {token}"}
    if file.get("mimeType") == SHEET_MIME:
        resp = http.get(f"{API}/files/{file['id']}/export", params={"mimeType": XLSX_MIME}, headers=headers)
        name = f"{file['name']}.xlsx"
    else:
        resp = http.get(
            f"{API}/files/{file['id']}", params={"alt": "media", "supportsAllDrives": "true"}, headers=headers
        )
        name = str(file["name"])
    resp.raise_for_status()
    return name, resp.content


# --- eşleme ve içe aktarma ----------------------------------------------------------


def match_account(folder_name: str, accounts: Sequence[FinAccount]) -> FinAccount | None:
    """Klasör adındaki 4 haneli sayı, aktif ekstre hesabının adındaki "…NNNN" ile eşleşir."""
    wanted = set(_LAST4.findall(folder_name))
    hits = [
        a for a in accounts
        if a.active and a.provider in STATEMENT_PROVIDERS and wanted & set(_LAST4.findall(a.name))
    ]
    return hits[0] if len(hits) == 1 else None


def import_file(
    conn: psycopg.Connection,
    account: FinAccount,
    filename: str,
    data: bytes,
    companies: Sequence[FinCompany],
    now: datetime,
) -> store.ImportResult:
    """Panelden yüklemeyle aynı yol: başlık bul, eşlemeyi tahmin et, kart işaretini düzelt.
    Kart ekstresinde bakiye yoktur; banka ekstresinde son satırın bakiyesi yazılır."""
    sheet = find_header(read_rows(filename, data))
    mapping = guess_mapping(sheet.header)
    if mapping is None:
        raise StatementError("Sütunlar tanınmadı; dosyayı panelden bir kez elle yükleyin")
    parsed = apply_mapping(sheet, mapping)
    if account.type == "card":
        parsed = card_signs(parsed)
    if not parsed.txs:
        raise StatementError("Dosyada okunabilen hareket yok")
    return store.import_statement(conn, account, parsed, companies, account.type != "card", now)


def _done(conn: psycopg.Connection, files: Sequence[dict[str, Any]]) -> set[tuple[str, str]]:
    if not files:
        return set()
    rows = conn.execute(
        "SELECT file_id, modified_time FROM fin_drive_files WHERE file_id = ANY(%s)",
        ([f["id"] for f in files],),
    ).fetchall()
    return {(r[0], r[1]) for r in rows}


def _record(
    conn: psycopg.Connection,
    file: dict[str, Any],
    account_id: int | None,
    result: store.ImportResult | None,
    error: str | None,
    now: datetime,
) -> None:
    conn.execute(
        "INSERT INTO fin_drive_files (file_id, modified_time, name, account_id, inserted, duplicates, error, processed_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (file_id, modified_time) DO NOTHING",
        (
            file["id"], file["modifiedTime"], file["name"], account_id,
            result.inserted if result else 0, result.duplicates if result else 0, error, now,
        ),
    )


def last_files(conn: psycopg.Connection) -> dict[int, datetime]:
    """Hesap başına son başarılı dosyanın işlenme zamanı."""
    rows = conn.execute(
        "SELECT account_id, max(processed_at) FROM fin_drive_files"
        " WHERE error IS NULL AND account_id IS NOT NULL GROUP BY account_id"
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def stale_accounts(mapped: Sequence[FinAccount], last: dict[int, datetime], now: datetime) -> list[FinAccount]:
    return [a for a in mapped if a.id is not None and (a.id not in last or now - last[a.id] > STALE_AFTER)]


def _notified_today(now: datetime) -> bool:
    with connect() as conn:
        row = conn.execute(
            "SELECT last_synced_at FROM sync_state WHERE org_id = %s AND source_name = %s",
            (get_org_id(), NOTICE_SOURCE),
        ).fetchone()
    return row is not None and row[0].astimezone(now.tzinfo).date() == now.date()


def store_notice(conn: psycopg.Connection, now: datetime) -> None:
    conn.execute(
        "INSERT INTO sync_state (org_id, source_name, last_synced_at, updated_at) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (org_id, source_name) DO UPDATE SET last_synced_at = EXCLUDED.last_synced_at,"
        " updated_at = EXCLUDED.updated_at",
        (get_org_id(), NOTICE_SOURCE, now, now),
    )


def stale_message(accounts: Sequence[FinAccount], folder_url: str) -> str:
    names = "\n".join(f"• {a.name}" for a in accounts)
    return f"Drive'a 2 gündür ekstre yüklenmedi:\n{names}\nKlasör: {folder_url}"


def sync_drive(
    http: httpx.Client,
    now: datetime,
    send: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Yeni dosyaları içe aktarır. Sabah çalışmasında (12'den önce) eksik ekstre
    varsa FIN_DRIVE_CLIQ_USERS'a (yoksa finans uyarı alıcılarına) Cliq mesajı gider."""
    token = access_token(http)
    root = folder_id()
    with connect() as conn:
        conn.execute(SCHEMA_SQL)
        accounts = store.load_accounts(conn)
        companies = store.load_companies(conn)
    folders = list_children(http, token, root, f"mimeType = '{FOLDER_MIME}'")
    since = (now - LOOKBACK).isoformat()
    report: dict[str, Any] = {"ok": True, "files": [], "unmatched": []}
    mapped: list[FinAccount] = []
    for folder in folders:
        account = match_account(folder["name"], accounts)
        if account is None:
            report["unmatched"].append(folder["name"])
            continue
        mapped.append(account)
        files = list_children(http, token, folder["id"], f"mimeType != '{FOLDER_MIME}' and modifiedTime > '{since}'")
        # Eskiden yeniye: son satırın bakiyesi en yeni dosyadan kalsın
        files.sort(key=lambda f: f["modifiedTime"])
        with connect() as conn:
            done = _done(conn, files)
        for file in files:
            if (file["id"], file["modifiedTime"]) in done:
                continue
            entry: dict[str, Any] = {"account": account.id, "name": file["name"]}
            try:
                name, data = download(http, token, file)
                with connect() as conn:
                    result = import_file(conn, account, name, data, companies, now)
                    _record(conn, file, account.id, result, None, now)
                entry.update(inserted=result.inserted, duplicates=result.duplicates)
            except StatementError as exc:
                # Dosya bozuk/tanınmıyor: tekrar denenmez, yeni sürüm yüklenince okunur
                with connect() as conn:
                    _record(conn, file, account.id, None, str(exc), now)
                entry["error"] = str(exc)
                report["ok"] = False
            report["files"].append(entry)
    with connect() as conn:
        stale = stale_accounts(mapped, last_files(conn), now)
    report["stale"] = [a.id for a in stale]
    users = os.environ.get("FIN_DRIVE_CLIQ_USERS", "").strip() or os.environ.get("FIN_ALERT_CLIQ_USERS", "").strip()
    if stale and users and now.hour < 12 and not _notified_today(now):
        if send is None:
            from pusula.block_share import post_cliq

            send = post_cliq
        try:
            send(stale_message(stale, f"https://drive.google.com/drive/folders/{root}"), users)
            report["notified"] = len(stale)
            with connect() as conn:
                store_notice(conn, now)
        except Exception as exc:
            logger.warning("drive ekstre hatirlatmasi gonderilemedi (%s)", type(exc).__name__)
    return report

