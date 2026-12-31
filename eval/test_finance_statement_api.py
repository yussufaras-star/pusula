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
    """import_statement için sahte bağlantı: INSERT eklenen satır kimliklerini döner, UPDATE'ler kaydedilir."""

    def __init__(self, inserted: int) -> None:
        self.inserted = inserted
        self.updates: list[tuple[str, tuple]] = []

    def execute(self, sql: str, params: tuple = ()):
        if sql.lstrip().startswith("INSERT"):
            rows = [(i,) for i in range(self.inserted)]
        else:
            self.updates.append((sql, params))
            rows = []
        return type("R", (), {"fetchall": lambda self: rows, "fetchone": lambda self: None})()


def _card_parsed():
    from datetime import date

    from pusula.finance.statement import Parsed, ParsedTx

    return Parsed(
        txs=[
            ParsedTx(date(2026, 12, 1), Decimal("-500"), "MARKET", None, 0, "a"),
            ParsedTx(date(2026, 12, 2), Decimal("300"), "Kart Ödemesi", None, 1, "b"),
            ParsedTx(date(2026, 12, 3), Decimal("-50"), "KAHVE", None, 2, "c"),
        ],
        skipped=0,
    )


def test_card_balance_is_recomputed_from_transactions_not_incremented() -> None:
    """Kart borcu her yüklemede baştan toplanır; elle giriş ya da artırım yok."""
    from datetime import datetime

    from pusula.finance import store

    card = FinAccount(id=7, company_id="tr", name="Kart", institution="Kuveyt", currency="TRY", provider="csv", type="card")
    conn = _Conn(2)
    result = store.import_statement(conn, card, _card_parsed(), [], False, datetime(2026, 12, 7, 12, 0))
    assert result.inserted == 2 and result.duplicates == 1 and result.balance is None
    sqls = [sql for sql, _ in conn.updates]
    assert not [q for q in sqls if "current_balance = current_balance +" in q]
    refresh = [p for q, p in conn.updates if "coalesce(a.anchor_balance, 0)" in q]
    assert refresh and refresh[0][1] == 7
    assert not [q for q in sqls if "anchor_on = %s" in q]

    bank = card.model_copy(update={"type": "bank"})
    conn = _Conn(1)
    store.import_statement(conn, bank, _card_parsed(), [], False, datetime(2026, 12, 7, 12, 0))
    assert not [q for q, _ in conn.updates if "anchor_balance" in q]


def test_card_statement_debt_becomes_anchor_only_when_newer() -> None:
    from datetime import date, datetime

    from pusula.finance import store

    card = FinAccount(id=7, company_id="tr", name="Kart", institution="Garanti", currency="TRY", provider="csv", type="card")
    conn = _Conn(0)
    store.import_statement(
        conn, card, _card_parsed(), [], False, datetime(2026, 12, 18, 12, 0), card_debt=(date(2026, 12, 17), Decimal("-199778.41"))
    )
    anchor = [(q, p) for q, p in conn.updates if "anchor_on = %s" in q]
    assert anchor and anchor[0][1] == (date(2026, 12, 17), Decimal("-199778.41"), 7, date(2026, 12, 17))
    assert "anchor_on IS NULL OR anchor_on <= %s" in anchor[0][0]
    # Yeni satır olmasa da borç yeniden hesaplanır
    assert [p for q, p in conn.updates if "coalesce(a.anchor_balance, 0)" in q]


def test_manual_card_balance_is_refused(client, monkeypatch) -> None:
    card = {"id": 7, "company_id": "tr", "name": "Kart", "institution": "Kuveyt", "currency": "TRY", "provider": "csv", "type": "card"}
    monkeypatch.setattr(web_finance.store, "load_row", lambda conn, table, row_id: card)
    saved: list[dict] = []
    monkeypatch.setattr(web_finance.store, "update_row", lambda conn, table, row_id, values: saved.append(values) or True)
    response = client.patch("/api/finance/accounts/7", json={"current_balance": "-1000"})
    assert response.status_code == 400 and not saved
    response = client.patch("/api/finance/accounts/7", json={"name": "Kuveyt kart"})
    assert response.status_code == 200 and "current_balance" not in saved[0]


def test_card_statement_debt_reads_garanti_period_statement() -> None:
    from datetime import date

    from pusula.finance.statement import card_statement_debt

    text = (
        "Kart Limiti 500.000,00 TL\nHesap Kesim Tarihi 17/12/2026\nÖdeme Bilgileri\n"
        "Son Ödeme Tarihi 22/12/2026\nToplam Borcunuz 199.778,41 TL\nMinimum Ödeme Tutarı 19.978,00 TL"
    )
    assert card_statement_debt([text]) == (date(2026, 12, 17), Decimal("-199778.41"))
    # Dönem içi döküm ve ekran görüntüsü borç yazmaz
    assert card_statement_debt(["Açık Provizyon İşlemler 18/12/2026 SAPANCA -2.926,16"]) is None


def test_backup_statement_on_api_account_keeps_sync_state() -> None:
    """Yedek ekstre bakiyeyi yazar ama API hatasını ve son senkronu silmez."""
    from datetime import datetime

    from pusula.finance import store
    from pusula.finance.statement import Parsed, ParsedTx

    bank = FinAccount(
        id=12, company_id="tr", name="KuveytTürk Ana Hesap", institution="KuveytTürk", currency="TRY",
        provider="rexven", credential_key="TR", type="bank",
    )
    parsed = Parsed(txs=[ParsedTx(_date(2026, 12, 30), Decimal("-10"), "EFT", Decimal("950"), 0, "a")], skipped=0)
    conn = _Conn(1)
    store.import_statement(conn, bank, parsed, [], True, datetime(2026, 12, 31, 9, 0))
    sqls = [q for q, _ in conn.updates]
    assert [q for q in sqls if "current_balance = %s" in q]
    assert not [q for q in sqls if "last_synced_at" in q or "sync_error" in q]


def test_api_skips_rows_already_written_from_statement() -> None:
    from pusula.finance import store

    bank = FinAccount(
        id=12, company_id="tr", name="KuveytTürk Ana Hesap", institution="KuveytTürk", currency="TRY",
        provider="rexven", credential_key="TR", type="bank",
    )
    rows = [
        store.NewTx(booked_at=_date(2026, 12, 29), amount=Decimal("-10.00"), description="EFT", external_id="x1"),
        store.NewTx(booked_at=_date(2026, 12, 29), amount=Decimal("-10.00"), description="EFT", external_id="x2"),
        store.NewTx(booked_at=_date(2026, 12, 30), amount=Decimal("5.00"), description="Gelen", external_id="x3"),
    ]

    class _C:
        def execute(self, sql, params=()):
            assert "source = 'csv'" in sql
            return type("R", (), {"fetchall": lambda self: [(_date(2026, 12, 29), Decimal("-10"), 1)]})()

    assert store.statement_ids(_C(), bank, rows) == {"x1"}


def _date(y: int, m: int, d: int):
    from datetime import date

    return date(y, m, d)
