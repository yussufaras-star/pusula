"""Ekstre önizleme / içe aktarma uçları (DB katmanı sahte)."""

import base64
from contextlib import nullcontext
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from pusula.db.models import FinAccount
from pusula.finance.store import ImportResult
from pusula.panel_auth import AuthUser
from pusula.web import finance as web_finance
from pusula.web.app import app
from pusula.web.auth import encode_session

SECRET = "test-session-secret-that-is-longer-than-32-characters"
ADMIN = AuthUser(email="yusuf.aras@rexven.com", role="admin", rep_id=None, full_name=None)
CSV = "Tarih;Açıklama;Tutar;Bakiye\n01.10.2026;EFT GELEN;1.000,00;5.000,00\n02.10.2026;Kargo;-250,00;4.750,00\n"


def _b64(text: str | bytes) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return base64.b64encode(data).decode("ascii")


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("PUSULA_SESSION_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL_POOLED", "postgres://test")
    monkeypatch.delenv("PUSULA_FINANCE_EMAILS", raising=False)
    monkeypatch.setattr(web_finance, "connect", lambda: nullcontext(object()))
    accounts = {
        1: FinAccount(id=1, company_id="tr", name="Garanti", institution="Garanti", currency="TRY", provider="csv"),
        2: FinAccount(
            id=2, company_id="llc", name="Mercury", institution="Mercury", currency="USD",
            provider="mercury", credential_key="LLC",
        ),
    }
    monkeypatch.setattr(web_finance.store, "load_account", lambda conn, i: accounts.get(i))
    monkeypatch.setattr(web_finance.store, "load_companies", lambda conn: [])
    monkeypatch.setattr(web_finance.store, "apply_own_transfers", lambda conn, since: 0)
    monkeypatch.setattr(web_finance.store, "apply_wallet_deposits", lambda conn, since=None: 0)
    monkeypatch.setattr(web_finance.store, "apply_category_rules", lambda conn, since=None: 0)
    client = TestClient(app)
    client.cookies.set("pusula_session", encode_session(ADMIN))
    return client


def test_preview_guesses_mapping_and_counts_duplicates(client, monkeypatch) -> None:
    seen: list = []

    def existing(conn, account_id, ids):
        seen.append(ids)
        return {ids[0]}

    monkeypatch.setattr(web_finance.store, "existing_external_ids", existing)
    body = {"filename": "e.csv", "content_b64": _b64(CSV)}
    data = client.post("/api/finance/accounts/1/statement/preview", json=body).json()
    assert data["header"] == ["Tarih", "Açıklama", "Tutar", "Bakiye"]
    assert data["mapping"] == {"date": 0, "description": 1, "amount": 2, "debit": None, "credit": None, "balance": 3}
    assert data["count"] == 2 and data["duplicates"] == 1
    assert data["last_balance"] == 4750.0
    assert data["sample"][1] == {"booked_at": "2026-10-02", "description": "Kargo", "amount": -250.0, "balance": 4750.0}
    assert len(seen[0]) == 2


def test_import_uses_user_mapping_and_returns_counts(client, monkeypatch) -> None:
    calls: list = []

    def fake_import(conn, account, parsed, companies, update_balance, now):
        calls.append((account.id, [t.amount for t in parsed.txs], update_balance))
        return ImportResult(inserted=1, duplicates=1, balance=None)

    monkeypatch.setattr(web_finance.store, "import_statement", fake_import)
    body = {
        "filename": "e.csv",
        "content_b64": _b64(CSV),
        "mapping": {"date": 0, "description": 1, "amount": 2},
        "invert": True,
        "update_balance": False,
    }
    data = client.post("/api/finance/accounts/1/statement/import", json=body).json()
    assert data == {"inserted": 1, "duplicates": 1, "skipped": 0, "balance": None}
    assert calls == [(1, [Decimal("-1000.00"), Decimal("250.00")], False)]


def test_api_account_rejects_statement(client) -> None:
    body = {"filename": "e.csv", "content_b64": _b64(CSV)}
    response = client.post("/api/finance/accounts/2/statement/preview", json=body)
    assert response.status_code == 400
    assert client.post("/api/finance/accounts/9/statement/preview", json=body).status_code == 404


@pytest.mark.parametrize(
    ("content", "mapping", "message"),
    [
        ("%%%", None, "okunamadı"),
        (_b64(b"\xd0\xcf\x11\xe0" + b"\x00" * 64), None, ".xls) dosyası okunamadı"),
        (_b64(CSV), {"date": 0, "amount": 9}, "uyuşmuyor"),
    ],
)
def test_bad_files_get_short_message(client, content, mapping, message) -> None:
    body = {"filename": "e.xls", "content_b64": content, "mapping": mapping}
    response = client.post("/api/finance/accounts/1/statement/preview", json=body)
    assert response.status_code == 400
    assert message in response.json()["detail"]


def test_import_without_mapping_is_refused(client) -> None:
    body = {"filename": "e.csv", "content_b64": _b64("Açıklama;Tutar\nx;1\n")}
    response = client.post("/api/finance/accounts/1/statement/import", json=body)
    assert response.status_code == 400


class _Conn:
    """import_statement için sahte bağlantı: INSERT eklenen (tarih, tutar) döner, UPDATE'ler kaydedilir."""

    def __init__(self, inserted: list[tuple]) -> None:
        self.inserted = inserted
        self.updates: list[tuple[str, tuple]] = []

    def execute(self, sql: str, params: tuple = ()):
        if sql.lstrip().startswith("INSERT"):
            rows = list(self.inserted)
        else:
            self.updates.append((sql, params))
            rows = []
        return type("R", (), {"fetchall": lambda self: rows, "fetchone": lambda self: None})()


def test_card_import_moves_card_balance_by_inserted_rows() -> None:
    from datetime import date, datetime

    from pusula.finance import store
    from pusula.finance.statement import Parsed, ParsedTx

    card = FinAccount(id=7, company_id="tr", name="Kart", institution="Garanti", currency="TRY", provider="csv", type="card")
    parsed = Parsed(
        txs=[
            ParsedTx(date(2026, 12, 1), Decimal("-500"), "MARKET", None, 0, "a"),
            ParsedTx(date(2026, 12, 2), Decimal("300"), "Kart Ödemesi", None, 1, "b"),
            ParsedTx(date(2026, 12, 3), Decimal("-50"), "KAHVE", None, 2, "c"),
        ],
        skipped=0,
    )
    # "c" zaten vardı: yalnız eklenen iki satır borca işlenir (−500 + 300)
    conn = _Conn([(date(2026, 12, 1), Decimal("-500")), (date(2026, 12, 2), Decimal("300"))])
    result = store.import_statement(conn, card, parsed, [], False, datetime(2026, 12, 7, 12, 0))
    assert result.inserted == 2 and result.duplicates == 1 and result.balance is None
    moved = [p for sql, p in conn.updates if "current_balance = current_balance +" in sql]
    assert moved and moved[0][0] == Decimal("-200") and moved[0][2] == 7

    bank = card.model_copy(update={"type": "bank"})
    conn = _Conn([(date(2026, 12, 1), Decimal("-500"))])
    store.import_statement(conn, bank, parsed, [], False, datetime(2026, 12, 7, 12, 0))
    assert not [sql for sql, _ in conn.updates if "current_balance = current_balance +" in sql]


def test_card_history_before_entered_debt_is_not_added_again() -> None:
    """Borç 2 Aralık'ta elle girildiyse o güne kadarki harcamalar içindedir; sonradan
    yüklenen eski ekstre borcu ikinci kez büyütmez (Kuveyt kartı 1,3 M görünüyordu)."""
    from datetime import date, datetime

    from pusula.finance import store
    from pusula.finance.statement import Parsed, ParsedTx

    card = FinAccount(
        id=7, company_id="tr", name="Kart", institution="Kuveyt", currency="TRY", provider="csv", type="card",
        current_balance=Decimal("-1000"), balance_entered_on=date(2026, 12, 2),
    )
    parsed = Parsed(
        txs=[
            ParsedTx(date(2026, 12, 1), Decimal("-500"), "MARKET", None, 0, "a"),
            ParsedTx(date(2026, 12, 2), Decimal("-200"), "YAKIT", None, 1, "b"),
            ParsedTx(date(2026, 12, 3), Decimal("-50"), "KAHVE", None, 2, "c"),
        ],
        skipped=0,
    )
    conn = _Conn([(t.booked_at, t.amount) for t in parsed.txs])
    result = store.import_statement(conn, card, parsed, [], False, datetime(2026, 12, 7, 12, 0))
    assert result.inserted == 3
    moved = [p for sql, p in conn.updates if "current_balance = current_balance +" in sql]
    assert moved[0][0] == Decimal("-50")
