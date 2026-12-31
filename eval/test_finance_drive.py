"""Drive ekstre klasörü: klasör → hesap eşlemesi, yeni dosya seçimi, eksik ekstre hatırlatması."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from pusula.db.models import FinAccount
from pusula.finance import drive, ocr, store
from pusula.finance.statement import StatementError

TZ = ZoneInfo("Europe/Istanbul")
NOW = datetime(2026, 12, 8, 8, 0, tzinfo=TZ)


def _account(id: int, name: str, **kw: Any) -> FinAccount:
    base: dict[str, Any] = dict(
        id=id, company_id="tr", name=name, institution="Banka", currency="TRY", provider="csv", type="card"
    )
    base.update(kw)
    return FinAccount(**base)


ACCOUNTS = [
    _account(16, "Garanti Ana Hesap (…6744)", institution="Garanti BBVA", provider="manual", type="bank"),
    _account(21, "KuveytTürk Kredi Kartı (…7269)", institution="KuveytTürk"),
    _account(22, "KuveytTürk Kredi Kartı (…2292)", institution="KuveytTürk", active=False),
    _account(27, "Garanti Kredi Kartı (…5012)", institution="Garanti BBVA"),
    _account(28, "VakıfBank Vadesiz TL (…1034)", type="bank"),
    _account(30, "Mercury (…6744)", provider="mercury", credential_key="LLC", company_id="llc", currency="USD"),
]


def test_folder_matches_account_by_last_four_digits() -> None:
    assert drive.match_account("Garanti Kart 5012", ACCOUNTS).id == 27
    assert drive.match_account("VakıfBank 1034", ACCOUNTS).id == 28
    # API hesabı ekstre hesabı değil; aynı son 4 hane yalnız Garanti'yi bulur
    assert drive.match_account("Garanti Hesap 6744", ACCOUNTS).id == 16
    # …2292 pasif: toplu ekstre iki kartı birlikte verir, aktif KuveytTürk kartına gider
    assert drive.match_account("Kuveyt Kart 2292", ACCOUNTS).id == 21
    assert drive.match_account("Kuveyt 2292 7269", ACCOUNTS).id == 21
    assert drive.match_account("Garanti Kart", ACCOUNTS) is None
    assert drive.match_account("Kart 50123", ACCOUNTS) is None


KUVEYT_API = [
    _account(12, "KuveytTürk Ana Hesap", institution="KuveytTürk", provider="rexven", credential_key="TR", type="bank", provider_account_id="1"),
    _account(13, "KuveytTürk Cüzdan Hesabı", institution="KuveytTürk", provider="rexven", credential_key="TR", type="bank", provider_account_id="2"),
    _account(14, "KuveytTürk Döviz Hesabı", institution="KuveytTürk", provider="rexven", credential_key="TR", type="bank", currency="USD"),
]


def test_backup_folder_matches_api_account_by_name() -> None:
    accounts = ACCOUNTS + KUVEYT_API
    assert drive.match_account("Kuveyt Ana Hesap", accounts).id == 12
    assert drive.match_account("KuveytTürk Cüzdan", accounts).id == 13
    assert drive.match_account("Kuveyt Döviz Hesabı", accounts).id == 14
    # Kart klasörü son 4 haneyle ekstre hesabında kalır
    assert drive.match_account("Kuveyt Kart 7269", accounts).id == 21
    assert drive.match_account("Kuveyt Hesap", accounts) is None
    assert drive.match_account("Garanti Ana Hesap", accounts) is None


def test_backup_folder_reminds_only_while_api_fails() -> None:
    healthy, broken = KUVEYT_API[0], KUVEYT_API[1].model_copy(update={"sync_error": "zaman aşımı"})
    assert [a.id for a in drive.stale_accounts([healthy, broken], {}, NOW)] == [13]


def test_stale_accounts_after_two_days_without_file() -> None:
    mapped = [ACCOUNTS[1], ACCOUNTS[3], ACCOUNTS[4]]
    last = {21: NOW - timedelta(days=1), 27: NOW - timedelta(days=3)}
    assert [a.id for a in drive.stale_accounts(mapped, last, NOW)] == [27, 28]
    text = drive.notice_message([ACCOUNTS[3]], [("ekran.png", "Metinde tarih ve tutar bulunamadı")], "https://drive/x")
    assert "Garanti Kredi Kartı (…5012)" in text and "https://drive/x" in text
    assert "ekran.png: Metinde tarih" in text


class _Result:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.rows[0] if self.rows else None


class _Conn:
    """fin_drive_files ve sync_state'i bellekte tutan sahte bağlantı."""

    def __init__(self, db: dict[str, Any]) -> None:
        self.db = db

    def __enter__(self) -> "_Conn":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _Result:
        if sql.startswith("INSERT INTO fin_drive_files"):
            self.db["files"].append(params)
        elif sql.startswith("SELECT file_id"):
            ids = params[0]
            return _Result([(f[0], f[1]) for f in self.db["files"] if f[0] in ids])
        elif sql.startswith("SELECT account_id"):
            last: dict[int, datetime] = {}
            for f in self.db["files"]:
                if f[6] is None and f[3] is not None:
                    last[f[3]] = max(last.get(f[3], f[7]), f[7])
            return _Result(list(last.items()))
        elif sql.startswith("SELECT last_synced_at FROM sync_state"):
            return _Result([(self.db["notice"],)] if self.db.get("notice") else [])
        elif sql.startswith("INSERT INTO sync_state"):
            self.db["notice"] = params[2]
        elif sql.startswith("INSERT INTO fin_drive_folders"):
            self.db.setdefault("folders", {})[params[0]] = params[1]
        return _Result([])


def _drive_transport(listing: dict[str, list[dict[str, Any]]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/drive/v3/files":
            parent = request.url.params["q"].split("'")[1]
            return httpx.Response(200, json={"files": listing.get(parent, [])})
        file_id = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, content=f"icerik-{file_id}".encode())

    return httpx.MockTransport(handler)


def test_sync_drive_imports_new_files_once_and_reminds(monkeypatch) -> None:
    db: dict[str, Any] = {"files": []}
    imported: list[tuple[int, str, bytes]] = []

    def fake_import(conn, account, filename, data, companies, now):
        if filename == "bozuk.csv":
            raise StatementError("Başlık satırı bulunamadı")
        if filename == "ekran.png":
            raise ocr.OcrUnavailable("tesseract yok")  # Vercel'deki düğme
        imported.append((account.id, filename, data))
        return store.ImportResult(inserted=3, duplicates=2, balance=Decimal("1"))

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(drive, "access_token", lambda http: "t")
    monkeypatch.setattr(drive, "connect", lambda: _Conn(db))
    monkeypatch.setattr(drive, "import_file", fake_import)
    monkeypatch.setattr(store, "load_accounts", lambda conn: ACCOUNTS)
    monkeypatch.setattr(store, "load_companies", lambda conn: [])
    monkeypatch.setattr(drive, "get_org_id", lambda: "org")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("FIN_DRIVE_CLIQ_USERS", "burcu")
    monkeypatch.setenv("FIN_DRIVE_FOLDER_ID", "root")
    listing = {
        "root": [
            {"id": "fk", "name": "Garanti Kart 5012", "mimeType": drive.FOLDER_MIME},
            {"id": "fv", "name": "VakıfBank 1034", "mimeType": drive.FOLDER_MIME},
            {"id": "fx", "name": "Diğer", "mimeType": drive.FOLDER_MIME},
        ],
        "fk": [
            {"id": "b", "name": "kart-7-ara.xlsx", "mimeType": "x", "modifiedTime": "2026-12-08T05:00:00Z"},
            {"id": "a", "name": "kart-6-ara.xlsx", "mimeType": "x", "modifiedTime": "2026-12-07T05:00:00Z"},
            {"id": "c", "name": "bozuk.csv", "mimeType": "text/csv", "modifiedTime": "2026-12-08T06:00:00Z"},
            {"id": "d", "name": "ekran.png", "mimeType": "image/png", "modifiedTime": "2026-12-08T06:30:00Z"},
        ],
    }
    with httpx.Client(transport=_drive_transport(listing)) as http:
        report = drive.sync_drive(http, NOW, send=lambda text, users: sent.append((text, users)))
        # eskiden yeniye işlenir: son bakiye en yeni dosyadan
        assert [(i[0], i[1]) for i in imported] == [(27, "kart-6-ara.xlsx"), (27, "kart-7-ara.xlsx")]
        assert imported[0][2] == b"icerik-a"
        assert report["unmatched"] == ["Diğer"]
        assert report["ok"] is False and report["files"][2]["error"].startswith("Başlık")
        assert report["files"][3] == {"account": 27, "name": "ekran.png", "waiting": "ocr"}
        assert db["folders"] == {27: "Garanti Kart 5012", 28: "VakıfBank 1034"}
        # VakıfBank'a dosya gelmedi → sabah hatırlatması, günde bir kez
        assert report["stale"] == [28]
        assert sent and sent[0][1] == "burcu" and "VakıfBank" in sent[0][0] and "bozuk.csv" in sent[0][0]
        assert "ekran.png" not in sent[0][0]

        again = drive.sync_drive(http, NOW + timedelta(hours=1), send=lambda text, users: sent.append((text, users)))
    # bozuk dosya tekrar denenmez; OCR bekleyen görsel kaydedilmedi, yine denenir
    assert [f["name"] for f in again["files"]] == ["ekran.png"] and len(imported) == 2
    assert len(sent) == 1  # hatırlatma günde bir, okunamayan dosya bir kez


def test_google_sheet_is_exported_as_xlsx() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"PK")

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        name, data = drive.download(http, "t", {"id": "s", "name": "Ekstre", "mimeType": drive.SHEET_MIME})
    assert name == "Ekstre.xlsx" and data == b"PK"
    assert "/files/s/export" in seen[0]


def test_service_account_assertion_is_signed_jwt() -> None:
    import base64
    import json

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    token = drive._assertion({"private_key": pem, "client_email": "pusula@x.iam.gserviceaccount.com"}, 1000)
    head, body, sig = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=="))
    assert claims["iss"] == "pusula@x.iam.gserviceaccount.com"
    assert claims["scope"] == drive.SCOPE and claims["exp"] == 4600
    key.public_key().verify(
        base64.urlsafe_b64decode(sig + "=="), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256()
    )


XLS_MAGIC = bytes.fromhex("d0cf11e0")


def _entry(id: str, href: str, title: str) -> str:
    return (
        f'<div class="flip-entry" id="entry-{id}" tabindex="0" role="link"><div class="flip-entry-info">'
        f'<a href="{href}" target="_blank"><div class="flip-entry-visual"></div>'
        f'<div class="flip-entry-title">{title}</div></a></div>'
        '<div class="flip-entry-last-modified"><div>11:17 pm</div></div></div>'
    )


def test_public_folder_is_read_without_key() -> None:
    """Klasör bağlantıyla paylaşılmışsa anahtarsız: gömülü liste + doğrudan indirme."""
    pages = {
        "root": _entry("f1", "https://drive.google.com/drive/folders/f1", "Garanti Kart 5012"),
        "f1": _entry("x1", "https://drive.google.com/file/d/x1/view", "Garanti KK 7 Aral&#305;k.xls")
        + _entry("p1", "https://drive.google.com/file/d/p1/view", "Kuveyttürk KK.png")
        + _entry("s1", "https://docs.google.com/spreadsheets/d/s1/edit", "Tablo"),
    }
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/embeddedfolderview":
            return httpx.Response(200, text=f"<html><div class=\"flip-entries\">{pages[request.url.params['id']]}</div></html>")
        return httpx.Response(200, content=XLS_MAGIC, headers={"content-type": "application/octet-stream"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        folders = drive.public_children(http, "root")
        assert [(f["id"], f["name"], f["mimeType"]) for f in folders] == [("f1", "Garanti Kart 5012", drive.FOLDER_MIME)]
        files = drive.public_children(http, "f1")
        assert [(f["name"], f["mimeType"]) for f in files] == [
            ("Garanti KK 7 Aralık.xls", "application/octet-stream"),
            ("Kuveyttürk KK.png", "application/octet-stream"),
            ("Tablo", drive.SHEET_MIME),
        ]
        name, data = drive.public_download(http, files[0])
        assert name == "Garanti KK 7 Aralık.xls" and data.startswith(b"\xd0\xcf")
        drive.public_download(http, files[2])
    assert "id=x1" in seen[-2] and "/spreadsheets/d/s1/export" in seen[-1]


def test_public_download_rejects_login_page() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>https://accounts.google.com/ServiceLogin</html>", headers={"content-type": "text/html"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        try:
            drive.public_download(http, {"id": "x", "name": "a.xls", "mimeType": "x"})
        except httpx.HTTPError as exc:
            assert "herkese açık değil" in str(exc)
        else:
            raise AssertionError("giriş sayfası dosya sanıldı")


def test_unexpected_error_does_not_stop_other_files(monkeypatch) -> None:
    """Destek #31: bir görseldeki beklenmeyen hata sonraki dosyaları durdurmaz, dosya yeniden denenir."""
    db: dict[str, Any] = {"files": []}
    imported: list[str] = []

    def fake_import(conn, account, filename, data, companies, now):
        if filename == "kk-11.png":
            raise KeyError("x")
        imported.append(filename)
        return store.ImportResult(inserted=1, duplicates=0, balance=None)

    monkeypatch.setattr(drive, "access_token", lambda http: "t")
    monkeypatch.setattr(drive, "connect", lambda: _Conn(db))
    monkeypatch.setattr(drive, "import_file", fake_import)
    monkeypatch.setattr(store, "load_accounts", lambda conn: ACCOUNTS)
    monkeypatch.setattr(store, "load_companies", lambda conn: [])
    monkeypatch.setattr(drive, "get_org_id", lambda: "org")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.delenv("FIN_DRIVE_CLIQ_USERS", raising=False)
    monkeypatch.delenv("FIN_ALERT_CLIQ_USERS", raising=False)
    monkeypatch.setenv("FIN_DRIVE_FOLDER_ID", "root")
    listing = {
        "root": [{"id": "fk", "name": "Garanti Kart 5012", "mimeType": drive.FOLDER_MIME}],
        "fk": [
            {"id": "a", "name": "kk-11.png", "mimeType": "image/png", "modifiedTime": "2026-12-07T05:00:00Z"},
            {"id": "b", "name": "kk-14.png", "mimeType": "image/png", "modifiedTime": "2026-12-08T05:00:00Z"},
        ],
    }
    with httpx.Client(transport=_drive_transport(listing)) as http:
        report = drive.sync_drive(http, NOW, send=lambda text, users: None)
    assert imported == ["kk-14.png"] and report["ok"] is False
    assert report["files"][0]["error"] == "Beklenmeyen hata (KeyError)"
    assert [f[0] for f in db["files"]] == ["b"]  # hatalı dosya kaydedilmedi, yeniden denenir


def test_import_file_drops_future_dates(monkeypatch) -> None:
    from pusula.finance.statement import Parsed, ParsedTx, Sheet, external_id

    def tx(day, amount: str) -> ParsedTx:
        return ParsedTx(day, Decimal(amount), "GOOGLE ADS", None, 0, external_id(day, Decimal(amount), "GOOGLE ADS", 1))

    parsed = Parsed(txs=[tx(datetime(2026, 12, 7).date(), "-10000"), tx(datetime(2028, 12, 6).date(), "-869"),
                         tx(datetime(2026, 12, 19).date(), "-770")], skipped=0)
    monkeypatch.setattr(drive, "read_any", lambda name, data, bank: (Sheet(header=[], rows=[], header_index=0), None))
    monkeypatch.setattr(drive, "apply_mapping", lambda sheet, mapping: parsed)
    monkeypatch.setattr(drive, "known_ids", lambda conn, account, p: set())
    got: list[Parsed] = []
    monkeypatch.setattr(store, "import_statement", lambda conn, account, p, *a: got.append(p) or "ok")
    account = next(a for a in ACCOUNTS if a.id == 27)
    assert drive.import_file(None, account, "x.png", b"", [], NOW) == "ok"
    assert [t.booked_at.isoformat() for t in got[0].txs] == ["2026-12-07"]


def test_kargo_folder_files_go_to_carrier_dump_import(monkeypatch) -> None:
    from pusula.finance import carrier_dumps

    db: dict[str, Any] = {"files": []}
    dumps: list[tuple[str, bytes]] = []

    def fake_dump(conn, filename, data):
        dumps.append((filename, data))
        return carrier_dumps.DumpResult("ShipHunt", 3, 120, Decimal("10"), NOW.date())

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(drive, "access_token", lambda http: "t")
    monkeypatch.setattr(drive, "connect", lambda: _Conn(db))
    monkeypatch.setattr(drive, "import_file", lambda *a: pytest.fail("kargo dökümü ekstre gibi okunmamalı"))
    monkeypatch.setattr(carrier_dumps, "import_dump", fake_dump)
    monkeypatch.setattr(store, "load_accounts", lambda conn: ACCOUNTS)
    monkeypatch.setattr(store, "load_companies", lambda conn: [])
    monkeypatch.setattr(drive, "get_org_id", lambda: "org")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", "{}")
    monkeypatch.setenv("FIN_DRIVE_CLIQ_USERS", "burcu")
    monkeypatch.setenv("FIN_DRIVE_FOLDER_ID", "root")
    listing = {
        "root": [{"id": "fk", "name": "Kargo", "mimeType": drive.FOLDER_MIME}],
        "fk": [
            {"id": "s", "name": "Shiphunt Aralık.csv", "mimeType": "text/csv", "modifiedTime": "2026-12-08T05:00:00Z"},
            {"id": "n", "name": "notlar.xlsx", "mimeType": "x", "modifiedTime": "2026-12-08T06:00:00Z"},
        ],
    }
    with httpx.Client(transport=_drive_transport(listing)) as http:
        report = drive.sync_drive(http, NOW, send=lambda text, users: sent.append((text, users)))
        again = drive.sync_drive(http, NOW + timedelta(hours=1), send=lambda text, users: sent.append((text, users)))
    assert dumps == [("Shiphunt Aralık.csv", b"icerik-s")]
    assert report["unmatched"] == [] and report["files"][0]["ok"].startswith("ShipHunt")
    assert report["files"][1]["error"].startswith("Kargo firması anlaşılamadı")
    assert sent and "notlar.xlsx" in sent[0][0]
    # Kayıt adı kargo dökümü olduğunu taşır; ikinci senkron dosyaları yeniden okumaz
    assert {f[2] for f in db["files"]} == {"kargo:Shiphunt Aralık.csv", "kargo:notlar.xlsx"}
    assert again["files"] == []


def test_kargo_subfolder_names_the_carrier_and_screenshot_gives_balance(monkeypatch) -> None:
    """Kargo/<firma> klasörü: firma klasör adından; görselde yalnız bakiye okunur (gün: okunduğu gün)."""
    from pusula.finance import carrier_dumps, platforms

    saved: list[tuple] = []
    monkeypatch.setattr(platforms, "save_panel_balance", lambda conn, carrier, day, value, note, currency="USD": saved.append((carrier, day, value, note, currency)))
    monkeypatch.setattr(carrier_dumps, "_texts", lambda filename, data: ["Billing", "Account balance", "12.345,00 TL"])
    png = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10]) + b"..."
    got = carrier_dumps.import_file(None, "IMG_0412.png", png, date(2026, 12, 23), folder="FedEx")
    assert got.carrier == "FedEx"
    assert saved == [("FedEx", date(2026, 12, 23), Decimal("-12345.00"), "FedEx panel ekranı", "TRY")]

    saved.clear()
    monkeypatch.setattr(carrier_dumps, "_texts", lambda filename, data: [
        "Kargo/Depo/Sirket $1.111,00 $999,00", "Shipentegra $1.234,56 $1.234,56", "NestShipper $2.100 50 $2.100 50",
        "Mysys $45,10 $-45,10", "ShipStation DE $300,00 $300,00", "NestShipper Atolye LLC $800,25 $800,25",
    ])
    carrier_dumps.import_file(None, "ekran.png", png, date(2026, 12, 23), folder="Rexven admin")
    assert {(c, n[len(carrier_dumps.ADMIN_NOTE):], v) for c, _, v, n, _ in saved} == {
        ("Shipentegra", "", Decimal("1234.56")), ("Nestshipper", " (Aspol)", Decimal("2100.50")),
        ("Mysys Shipping", "", Decimal("-45.10")), ("ShipStation / Stamps.com", " (DE)", Decimal("300.00")),
        ("Nestshipper", " (Atolye)", Decimal("800.25")),
    }

    with pytest.raises(carrier_dumps.DumpError, match="anlaşılamadı"):
        carrier_dumps.import_file(None, "ekran.png", png, date(2026, 12, 23), folder="Diğer")


def test_kargo_screen_balance_layouts() -> None:
    """Tutar etiketin altında birden çok satır (toplam), üstünde, ya da Excel defter satırında."""
    from pusula.finance import carrier_dumps as cd

    assert cd.panel_balance(["MEVCUT DEPOZITO", "1-Post USD -100.50", "2-Post USD -20.25", "son"], False) == (Decimal("-120.75"), "USD")
    assert cd.panel_balance(["Tutarlar şu para biriminde: TRY", "#1,234.50 A 0", "HESAP BAKIYESI VADESI GECMIS"], True) == (Decimal("-1234.50"), "TRY")
    assert cd.panel_balance(["$-99.10 €-5.00", "Ödeme Yap Gümrük"], False) == (Decimal("-99.10"), "USD")
    assert cd.panel_balance(["#1,2/4.50", "HESAP BAKIYESI"], True) is None  # kesik OCR'dan sayı uydurulmaz
    assert cd.ledger_balance(["133 22.12.2026 SHIPMENT x 10,00 500,00 7", "134 23.12.2026 SHIPMENT x 12,00 488,00 8"]) == (
        date(2026, 12, 23), Decimal("488.00"),
    )
    assert cd.detect("Shipstation DE 23.12.png") == ("shipstation", "DE")
    assert cd.detect("Shipstation 23.12.png") == ("shipstation", "")


def test_kargo_money_formats() -> None:
    from pusula.finance import carrier_dumps

    assert carrier_dumps.money("$1,234.56 · $-1.045,10 · 12.345,00 TL · $2.100 50") == [
        Decimal("1234.56"), Decimal("-1045.10"), Decimal("12345.00"), Decimal("2100.50"),
    ]
    assert carrier_dumps.money("23.12.2026") == []
    assert carrier_dumps.panel_balance(["Amount due", "$1,200.00"], False) == (Decimal("-1200.00"), "USD")


def test_kargo_dump_detects_carrier_from_file_name() -> None:
    from pusula.finance import carrier_dumps

    assert carrier_dumps.detect("Nestshipper Aspol 1-15 Aralık.xlsx") == ("nestshipper", "Aspol")
    assert carrier_dumps.detect("nestshipper ATÖLYE aralık.xlsx") == ("nestshipper", "Atolye")
    assert carrier_dumps.detect("Nestshipper Aralık.xlsx") is None  # hangi hesap belli değil
    assert carrier_dumps.detect("Parknes DHL _ Aralık.xlsx") == ("parknes", "")
    assert carrier_dumps.detect("Shipstation USA Aralık.xlsx") == ("shipstation", "")
    assert carrier_dumps.detect("ekstre.xlsx") is None
    assert drive.is_kargo_folder("Kargo dökümleri") and not drive.is_kargo_folder("Kuveyt Kart 7269")


def test_older_panel_dump_does_not_override_newer_balance() -> None:
    from pusula.finance import platforms

    calls: list[str] = []

    class Conn:
        def execute(self, sql, params=()):
            calls.append(sql)
            return _Result([(1,)] if "day > %s" in sql else [])

    platforms.save_panel_balance(Conn(), "Nestshipper", date(2026, 11, 16), Decimal("5"), "Nestshipper Aspol panel dökümü")
    assert not [s for s in calls if s.startswith("DELETE") or s.startswith("INSERT")]
