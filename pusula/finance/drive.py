"""Google Drive klasöründen banka ekstresi: Garanti, VakıfBank, KuveytTürk kart.

API'si olmayan hesapların ekstresini muhasebe her gün Drive'daki ortak klasöre
yükler; finans senkronu yeni dosyaları indirip panelden yüklenmiş gibi işler.
Klasör düzeni: ana klasörün altında hesap başına bir alt klasör, adında
hesabın son 4 hanesi ("Garanti Kart 5012"). Hesap adı "(…5012)" ile biter.

Yedek plan: API'si bozulan hesabın (ör. Rexven üzerinden KuveytTürk) ekstresi de
buraya yüklenebilir; klasör adı hesap adının ayırt edici kelimesini taşır
("Kuveyt Ana Hesap", "Kuveyt Cüzdan", "Kuveyt Döviz"). API düzelince aynı gün ve
tutardaki hareketi atlar (store.statement_ids); eksik hatırlatması yalnız API
hata verirken gider.

Her biçim okunur: Excel (xls/xlsx), CSV, HTML, Google E-Tablolar / Dokümanlar,
Word, PDF ve ekran görüntüsü (ocr.py). Çakışan günler sorun değil: hesapta aynı
gün ve tutarda zaten kaç hareket varsa dosyadaki o kadarı atlanır (known_ids);
böylece görselden okunmuş gün sonra Excel'le gelse de iki kez sayılmaz. İşlenen dosya
(id + değişiklik zamanı) fin_drive_files'a yazılır; aynı dosya tekrar indirilmez,
üzerine yeni sürüm yüklenirse yeniden okunur.

Erişim: klasör "bağlantıya sahip herkes" paylaşımlı; anahtarsız okunur
(embeddedfolderview listesi + doğrudan indirme). Bu yolda değişiklik zamanı
yoktur; dosya kimliğiyle bir kez okunur. GOOGLE_SERVICE_ACCOUNT_JSON verilirse
Drive API kullanılır (klasör kısıtlanırsa). Klasör FIN_DRIVE_FOLDER_ID ile
değişir, "off" kapatır.

Görsel Tesseract ister (GitHub senkronu kurar); Vercel'deki düğmede görsel
atlanır, kaydedilmez, sonraki GitHub çalışması okur.
"""

from __future__ import annotations

import base64
import json
import logging
import html
import io
import os
import re
import time
from collections.abc import Callable, Sequence
from decimal import Decimal
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import psycopg

from pusula.config import get_org_id
from pusula.db.models import FinAccount, FinCompany
from pusula.finance import carrier_dumps, ocr, store
from pusula.metrics import TZ
from pusula.finance.statement import (
    Parsed,
    Sheet,
    StatementError,
    StatementMapping,
    apply_mapping,
    card_signs,
    card_statement_debt,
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
DOC_MIME = "application/vnd.google-apps.document"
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
);
CREATE TABLE IF NOT EXISTS fin_drive_folders (
    account_id   integer PRIMARY KEY REFERENCES fin_accounts (id),
    folder_name  text NOT NULL,
    seen_at      timestamptz NOT NULL DEFAULT now()
)
"""


_LAST4 = re.compile(r"(?<!\d)(\d{4})(?!\d)")


def configured() -> bool:
    return os.environ.get("FIN_DRIVE_FOLDER_ID", "").strip().lower() != "off"


def service_account() -> bool:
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
    elif file.get("mimeType") == DOC_MIME:
        resp = http.get(f"{API}/files/{file['id']}/export", params={"mimeType": "text/plain"}, headers=headers)
        name = f"{file['name']}.txt"
    else:
        resp = http.get(
            f"{API}/files/{file['id']}", params={"alt": "media", "supportsAllDrives": "true"}, headers=headers
        )
        name = str(file["name"])
    resp.raise_for_status()
    return name, resp.content


# --- herkese açık klasör (anahtarsız) ---------------------------------------------

PUBLIC_LIST = "https://drive.google.com/embeddedfolderview"
PUBLIC_DOWNLOAD = "https://drive.usercontent.google.com/download"
PUBLIC_MODIFIED = "public"  # bu yolda değişiklik zamanı yok; kimlik yeterli
_ENTRY = re.compile(
    r'<div class="flip-entry" id="entry-(?P<id>[\w-]+)".*?<a href="(?P<href>[^"]+)".*?'
    r'<div class="flip-entry-title">(?P<title>[^<]*)</div>',
    re.S,
)


def public_children(http: httpx.Client, parent: str) -> list[dict[str, Any]]:
    """Klasör listesi Drive'ın gömülü görünümünden; mimeType bağlantıdan ve uzantıdan çıkar."""
    resp = http.get(PUBLIC_LIST, params={"id": parent}, follow_redirects=True)
    resp.raise_for_status()
    out: list[dict[str, Any]] = []
    for m in _ENTRY.finditer(resp.text):
        name = html.unescape(m["title"]).strip()
        href = m["href"]
        if "/drive/folders/" in href:
            mime = FOLDER_MIME
        elif "/spreadsheets/" in href:
            mime = SHEET_MIME
        elif "/document/" in href:
            mime = DOC_MIME
        else:
            mime = "application/octet-stream"
        out.append({"id": m["id"], "name": name, "mimeType": mime, "modifiedTime": PUBLIC_MODIFIED})
    return out


def public_download(http: httpx.Client, file: dict[str, Any]) -> tuple[str, bytes]:
    if file.get("mimeType") == SHEET_MIME:
        resp = http.get(
            f"https://docs.google.com/spreadsheets/d/{file['id']}/export",
            params={"format": "xlsx"}, follow_redirects=True,
        )
        name = f"{file['name']}.xlsx"
    elif file.get("mimeType") == DOC_MIME:
        resp = http.get(
            f"https://docs.google.com/document/d/{file['id']}/export",
            params={"format": "txt"}, follow_redirects=True,
        )
        name = f"{file['name']}.txt"
    else:
        resp = http.get(PUBLIC_DOWNLOAD, params={"id": file["id"], "export": "download"}, follow_redirects=True)
        name = str(file["name"])
    resp.raise_for_status()
    if resp.headers.get("content-type", "").startswith("text/html") and b"accounts.google.com" in resp.content[:20000]:
        # Paylaşım kapatıldıysa Google giriş sayfası döner
        raise httpx.HTTPError("Drive dosyası herkese açık değil")
    return name, resp.content


# --- eşleme ve içe aktarma ----------------------------------------------------------


def match_account(folder_name: str, accounts: Sequence[FinAccount]) -> FinAccount | None:
    """Klasör adındaki 4 haneli sayı, ekstre hesabının adındaki "…NNNN" ile eşleşir.

    Pasif hesap, aynı kurumdaki tek aktif kardeşine yönlenir: KuveytTürk "Toplu
    Ekstre" iki kartı (…7269, …2292) tek dosyada verir, hepsi aktif karta yazılır;
    klasöre hangi kartın numarası yazılırsa yazılsın aynı yere gider."""
    wanted = set(_LAST4.findall(folder_name))
    statement = [a for a in accounts if a.provider in STATEMENT_PROVIDERS]
    hits: dict[int | None, FinAccount] = {}
    for a in statement:
        if not wanted & set(_LAST4.findall(a.name)):
            continue
        if not a.active:
            siblings = [
                b for b in statement
                if b.active and (b.company_id, b.institution, b.type) == (a.company_id, a.institution, a.type)
            ]
            if len(siblings) != 1:
                continue
            a = siblings[0]
        hits[a.id] = a
    if hits:
        return next(iter(hits.values())) if len(hits) == 1 else None
    api = [a for a in accounts if a.active and a.provider not in STATEMENT_PROVIDERS and _names_account(folder_name, a)]
    return api[0] if len(api) == 1 else None


# Hesap adında ayırt etmeyen kelimeler
_GENERIC_WORDS = {"hesap", "hesabi"}


def _names_account(folder_name: str, account: FinAccount) -> bool:
    """API hesabı yedek klasörü: kurumun ilk 6 harfi + hesap adının diğer kelimeleri.
    "Kuveyt Ana Hesap" → "KuveytTürk Ana Hesap"; "Kuveyt Kart 7269" eşleşmez."""
    if account.type not in ("bank", "card"):
        return False
    words = set(re.findall(r"\w+", _fold_name(folder_name)))
    name = [w for w in re.findall(r"\w+", _fold_name(account.name)) if w not in _GENERIC_WORDS]
    if len(name) < 2:
        return False
    return any(w.startswith(name[0][:6]) for w in words) and set(name[1:]) <= words


def import_file(
    conn: psycopg.Connection,
    account: FinAccount,
    filename: str,
    data: bytes,
    companies: Sequence[FinCompany],
    now: datetime,
) -> store.ImportResult:
    """Dosya → hareketler → panel yüklemesiyle aynı içe aktarma. Banka ekstresinde
    son satırın bakiyesi yazılır; kartta borç ekstreden hesaplanır (card_debt)."""
    sheet, mapping = read_any(filename, data, bank=account.type != "card")
    parsed = apply_mapping(sheet, mapping)
    # İleri tarihli satır OCR'ın yanlış okuduğu tarihtir (2026 → 2028, 11.12 → 19.12; destek #31)
    parsed = Parsed(txs=[t for t in parsed.txs if t.booked_at <= now.date()], skipped=parsed.skipped)
    if account.type == "card":
        parsed = card_signs(parsed)
    if not parsed.txs:
        raise StatementError("Dosyada okunabilen hareket yok")
    skip = known_ids(conn, account, parsed)
    debt = card_debt(data) if account.type == "card" else None
    return store.import_statement(conn, account, parsed, companies, account.type != "card", now, skip, debt)


def card_debt(data: bytes) -> tuple[date, Decimal] | None:
    """Kart dönem ekstresinin (PDF) yazdığı borç; görsel ve tablo dökümünde yok.
    Düz metin okunur (Garanti ekstresi düzen kipinde boş çıkar); olmazsa OCR."""
    if not data.startswith(b"%PDF"):
        return None
    from pypdf import PdfReader

    try:
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    except Exception:  # pypdf bozuk dosyada çeşitli hatalar fırlatır
        return None
    found = card_statement_debt([text])
    if found is not None or text.strip():
        return found
    try:
        return card_statement_debt(ocr.pdf_texts(data))
    except (StatementError, ocr.OcrUnavailable):
        return None


def read_any(filename: str, data: bytes, bank: bool) -> tuple[Sheet, StatementMapping]:
    """Biçim içerikten anlaşılır: görsel, PDF, Word, tablo; tablo olmayan metin satırlardan."""
    head = data[:8]
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM")) or (head[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return ocr.to_sheet(ocr.image_texts(data), bank, screen=True), ocr.MAPPING
    if head.startswith(b"%PDF"):
        return ocr.to_sheet(ocr.pdf_texts(data), bank), ocr.MAPPING
    if ocr.is_docx(data):
        return ocr.to_sheet([ocr.docx_text(data)], bank), ocr.MAPPING
    try:
        sheet = find_header(read_rows(filename, data))
        mapping = guess_mapping(sheet.header)
        if mapping is not None:
            return sheet, mapping
    except StatementError:
        if head.startswith((b"PK", b"\xd0\xcf\x11\xe0")):
            raise
    # Başlıksız metin (e-posta, kopyala-yapıştır): satırlardan
    text = data.decode("utf-8", errors="replace")
    return ocr.to_sheet([text], bank), ocr.MAPPING


def known_ids(conn: psycopg.Connection, account: FinAccount, parsed: Parsed) -> set[str]:
    """Hesapta aynı gün ve tutarda zaten n hareket varsa dosyadaki ilk n'i atlanır.
    Açıklamadan bağımsız: görselden okunan satır Excel'deki yazımdan farklı olabilir."""
    span = parsed.date_range
    if span is None or account.id is None:
        return set()
    rows = conn.execute(
        "SELECT booked_at, amount, count(*) FROM fin_transactions"
        " WHERE account_id = %s AND booked_at BETWEEN %s AND %s GROUP BY booked_at, amount",
        (account.id, span[0], span[1]),
    ).fetchall()
    have = {(r[0], Decimal(r[1]).quantize(Decimal("0.01"))): r[2] for r in rows}
    seen: dict[tuple[Any, Decimal], int] = {}
    skip: set[str] = set()
    for t in parsed.txs:
        key = (t.booked_at, t.amount)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= have.get(key, 0):
            skip.add(t.external_id)
    return skip


def save_folders(conn: psycopg.Connection, mapped: dict[int, str], now: datetime) -> None:
    """Panel "Drive'dan otomatik" yazar; klasörü kaldırılan hesap listeden düşer."""
    conn.execute("DELETE FROM fin_drive_folders WHERE NOT (account_id = ANY(%s))", (list(mapped),))
    for account_id, name in mapped.items():
        conn.execute(
            "INSERT INTO fin_drive_folders (account_id, folder_name, seen_at) VALUES (%s, %s, %s)"
            " ON CONFLICT (account_id) DO UPDATE SET folder_name = EXCLUDED.folder_name, seen_at = EXCLUDED.seen_at",
            (account_id, name, now),
        )


def folder_status(conn: psycopg.Connection) -> dict[int, dict[str, Any]]:
    """Hesap → Drive klasörü ve son okunan dosya (panel). Tablo yoksa boş."""
    if conn.execute("SELECT to_regclass('fin_drive_folders')").fetchone()[0] is None:
        return {}
    rows = conn.execute(
        "SELECT f.account_id, f.folder_name, d.processed_at, d.name FROM fin_drive_folders f"
        " LEFT JOIN LATERAL (SELECT processed_at, name FROM fin_drive_files"
        "   WHERE account_id = f.account_id AND error IS NULL ORDER BY processed_at DESC LIMIT 1) d ON true"
    ).fetchall()
    return {r[0]: {"folder": r[1], "last_file_at": r[2], "last_file": r[3]} for r in rows}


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
    """API'si çalışan hesabın yedek klasörü boş kalabilir; yalnız API hatadayken sayılır."""
    return [
        a for a in mapped
        if a.id is not None
        and (a.provider in STATEMENT_PROVIDERS or a.sync_error)
        and (a.id not in last or now - last[a.id] > STALE_AFTER)
    ]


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


def notice_message(
    stale: Sequence[FinAccount], errors: Sequence[tuple[str, str]], folder_url: str, kargo_days: int | None = None
) -> str:
    parts: list[str] = []
    if errors:
        lines = "\n".join(f"• {name}: {error}" for name, error in errors)
        parts.append(f"Drive'daki ekstre okunamadı:\n{lines}")
    if stale:
        names = "\n".join(f"• {a.name}" for a in stale)
        parts.append(f"Drive'a 2 gündür ekstre yüklenmedi:\n{names}")
    if kargo_days is not None:
        parts.append(f"Kargo klasörüne {kargo_days} gündür firma dökümü yüklenmedi; kargo bakiyeleri eskiyor.")
    parts.append(f"Klasör: {folder_url}")
    return "\n\n".join(parts)


KARGO_STALE_DAYS = 7


def is_kargo_folder(name: str) -> bool:
    """Firma panel dökümlerinin klasörü ("Kargo", "Kargo dökümleri")."""
    return _fold_name(name).startswith("kargo")


def _fold_name(name: str) -> str:
    from pusula.finance.statement import _fold

    return _fold(name)


def kargo_stale_days(conn: psycopg.Connection, now: datetime) -> int | None:
    """Son okunan kargo dökümünden bu yana gün; KARGO_STALE_DAYS'i geçmediyse None."""
    row = conn.execute(
        "SELECT max(processed_at) FROM fin_drive_files WHERE account_id IS NULL AND error IS NULL AND name LIKE 'kargo:%%'"
    ).fetchone()
    if row is None or row[0] is None:
        return None
    days = (now - row[0]).days
    return days if days >= KARGO_STALE_DAYS else None


def _sync_kargo(
    folder: dict[str, Any],
    children: Callable[[str, bool], list[dict[str, Any]]],
    fetch: Callable[[dict[str, Any]], tuple[str, bytes]],
    now: datetime,
    report: dict[str, Any],
    errors: list[tuple[str, str]],
) -> None:
    """Kargo klasöründeki yeni firma dökümleri ve ekran görüntüleri (eskiden yeniye). Firma alt
    klasörün adından ("Kargo/Shipentegra") ya da dosya adından anlaşılır."""
    files = [{**f, "folder": ""} for f in children(folder["id"], True)]
    for sub in children(folder["id"], False):
        files += [{**f, "folder": sub["name"]} for f in children(sub["id"], True)]
    files.sort(key=lambda f: f["modifiedTime"])
    with connect() as conn:
        done = _done(conn, files)
    for file in files:
        if (file["id"], file["modifiedTime"]) in done:
            continue
        # Kayıtta hesap yok; adın başı kargo dökümü olduğunu söyler (son okuma zamanı için)
        shown = f"{file['folder']}/{file['name']}" if file["folder"] else file["name"]
        record = {**file, "name": f"kargo:{shown}"[:300]}
        entry: dict[str, Any] = {"kargo": shown}
        try:
            name, data = fetch(file)
            with connect() as conn:
                result = carrier_dumps.import_file(conn, name, data, now.astimezone(TZ).date(), file["folder"])
                _record(conn, record, None, None, None, now)
            entry["ok"] = result.summary()
        except ocr.OcrUnavailable:
            # Vercel'de Tesseract yok: kaydetme, GitHub senkronu okusun
            entry["waiting"] = "ocr"
        except carrier_dumps.DumpError as exc:
            with connect() as conn:
                _record(conn, record, None, None, str(exc), now)
            entry["error"] = str(exc)
            errors.append((file["name"], str(exc)))
            report["ok"] = False
        except Exception as exc:  # noqa: BLE001 — bir dosyadaki hata diğerlerini durdurmasın
            logger.warning("kargo dokumu okunamadi: %s (%s)", file["name"], type(exc).__name__)
            entry["error"] = f"Beklenmeyen hata ({type(exc).__name__})"
            report["ok"] = False
        report["files"].append(entry)


def sync_drive(
    http: httpx.Client,
    now: datetime,
    send: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Yeni dosyaları içe aktarır. Cliq (FIN_DRIVE_CLIQ_USERS, yoksa finans uyarı
    alıcıları): okunamayan dosya hemen; eksik ekstre sabah (12'den önce) günde bir."""
    root = folder_id()
    if service_account():
        token = access_token(http)

        def children(parent: str, files: bool) -> list[dict[str, Any]]:
            if not files:
                return list_children(http, token, parent, f"mimeType = '{FOLDER_MIME}'")
            since = (now - LOOKBACK).isoformat()
            return list_children(http, token, parent, f"mimeType != '{FOLDER_MIME}' and modifiedTime > '{since}'")

        def fetch(file: dict[str, Any]) -> tuple[str, bytes]:
            return download(http, token, file)
    else:

        def children(parent: str, files: bool) -> list[dict[str, Any]]:
            return [f for f in public_children(http, parent) if (f["mimeType"] == FOLDER_MIME) != files]

        def fetch(file: dict[str, Any]) -> tuple[str, bytes]:
            return public_download(http, file)

    with connect() as conn:
        conn.execute(SCHEMA_SQL)
        accounts = store.load_accounts(conn)
        companies = store.load_companies(conn)
    folders = children(root, False)
    report: dict[str, Any] = {"ok": True, "files": [], "unmatched": []}
    mapped: dict[int, FinAccount] = {}
    folder_names: dict[int, str] = {}
    errors: list[tuple[str, str]] = []
    kargo_folders = [f for f in folders if is_kargo_folder(f["name"])]
    for folder in kargo_folders:
        _sync_kargo(folder, children, fetch, now, report, errors)
    for folder in folders:
        if folder in kargo_folders:
            continue
        account = match_account(folder["name"], accounts)
        if account is None or account.id is None:
            report["unmatched"].append(folder["name"])
            continue
        mapped[account.id] = account
        folder_names[account.id] = folder["name"]
        files = children(folder["id"], True)
        # Eskiden yeniye: son satırın bakiyesi en yeni dosyadan kalsın
        files.sort(key=lambda f: f["modifiedTime"])
        with connect() as conn:
            done = _done(conn, files)
        for file in files:
            if (file["id"], file["modifiedTime"]) in done:
                continue
            entry: dict[str, Any] = {"account": account.id, "name": file["name"]}
            try:
                name, data = fetch(file)
                with connect() as conn:
                    result = import_file(conn, account, name, data, companies, now)
                    _record(conn, file, account.id, result, None, now)
                entry.update(inserted=result.inserted, duplicates=result.duplicates)
            except ocr.OcrUnavailable:
                # Vercel'de Tesseract yok: kaydetme, GitHub senkronu okusun
                entry["waiting"] = "ocr"
            except StatementError as exc:
                # Dosya bozuk/tanınmıyor: tekrar denenmez, yeni sürüm yüklenince okunur
                with connect() as conn:
                    _record(conn, file, account.id, None, str(exc), now)
                entry["error"] = str(exc)
                errors.append((file["name"], str(exc)))
                report["ok"] = False
            except Exception as exc:  # noqa: BLE001 — bir dosyadaki hata diğer dosyaları durdurmasın (destek #31)
                # Kaydedilmez: kod düzelince bir sonraki senkron yeniden dener
                logger.warning("drive dosyasi okunamadi: %s (%s)", file["name"], type(exc).__name__)
                entry["error"] = f"Beklenmeyen hata ({type(exc).__name__})"
                report["ok"] = False
            report["files"].append(entry)
    with connect() as conn:
        save_folders(conn, folder_names, now)
        stale = stale_accounts(list(mapped.values()), last_files(conn), now)
        kargo_days = kargo_stale_days(conn, now) if kargo_folders else None
    report["stale"] = [a.id for a in stale]
    remind = (bool(stale) or kargo_days is not None) and now.hour < 12 and not _notified_today(now)
    users = os.environ.get("FIN_DRIVE_CLIQ_USERS", "").strip() or os.environ.get("FIN_ALERT_CLIQ_USERS", "").strip()
    if users and (errors or remind):
        if send is None:
            from pusula.block_share import post_cliq

            send = post_cliq
        try:
            folder_url = f"https://drive.google.com/drive/folders/{root}"
            send(notice_message(stale if remind else [], errors, folder_url, kargo_days if remind else None), users)
            report["notified"] = True
            if remind:
                with connect() as conn:
                    store_notice(conn, now)
        except Exception as exc:
            logger.warning("drive ekstre hatirlatmasi gonderilemedi (%s)", type(exc).__name__)
    return report

