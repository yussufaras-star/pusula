from datetime import datetime, timedelta
from decimal import Decimal as D

from pusula import gozcu
from pusula.db.models import FinTransaction, FinWallet
from pusula.finance.fx import FxTable

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=gozcu.TZ)
TODAY = NOW.date()


def tx(id_, amount, day, category_id="uretici", company="llc"):
    return FinTransaction(
        id=id_, account_id=1, company_id=company, booked_at=day, amount=D(amount), currency="USD",
        description="Sent money to ASPOL", category_id=category_id, external_id=str(id_), source="api",
    )


def producer(balance, day, company="llc"):
    return FinWallet(company_id=company, kind="producer", name="Rexven platformu", balance=D(balance),
                     as_of=day, source="rexven")


class FakeConn:
    def rollback(self) -> None:
        self.rolled_back = True


def ctx(txs=(), wallets=()):
    c = gozcu.Ctx(FakeConn(), NOW)
    c._cache.update(txs=list(txs), wallets=list(wallets), fx=FxTable([]), accounts=[])
    return c


def day(n):
    return TODAY - timedelta(days=n)


def test_producer_payment_not_deducted_in_rexven() -> None:
    # 5 gün önce 600k ödendi; Rexven bakiyesi o günden beri düşmedi
    c = ctx([tx(1, "-600000", day(5))], [producer("700000", day(6)), producer("720000", day(1))])
    out = gozcu.check_producer_payouts(c)
    assert [f.key for f in out] == ["uretici_yansimadi:llc"]
    assert out[0].severity == "kritik" and "600.000 $" in out[0].detail


def test_producer_payment_deducted_or_too_recent_is_quiet() -> None:
    deducted = ctx([tx(1, "-600000", day(5))], [producer("1100000", day(6)), producer("520000", day(1))])
    assert gozcu.check_producer_payouts(deducted) == []
    # dün çıkan ödeme için Rexven'e süre tanınır
    recent = ctx([tx(1, "-600000", day(1))], [producer("700000", day(2)), producer("720000", day(0))])
    assert gozcu.check_producer_payouts(recent) == []


def test_uncategorized_threshold() -> None:
    small = ctx([tx(i, "-100", day(3), category_id=None) for i in range(10)])
    assert gozcu.check_categories(small) == []
    big = ctx([tx(i, "-2000", day(3), category_id=None) for i in range(6)])
    [f] = gozcu.check_categories(big)
    assert f.key == "kategorisiz" and "12.000 $" in f.detail


def test_failing_check_becomes_finding_and_others_run() -> None:
    def boom(_):
        raise RuntimeError("bağlantı koptu")

    def fine(_):
        return [gozcu.Finding("x", "finans", "uyari", "X")]

    c = ctx()
    out = gozcu.run_checks(c, (("Patlayan", boom), ("Sağlam", fine)))
    assert [f.key for f in out] == ["kontrol_hata:boom", "x"]
    assert "bağlantı koptu" in out[0].detail and c.conn.rolled_back


def test_notice_text_puts_critical_first() -> None:
    rows = [
        {"key": "a", "severity": "uyari", "title": "Kategorisiz", "detail": ""},
        {"key": "b", "severity": "kritik", "title": "Senkron hatası", "detail": "zaman aşımı"},
    ]
    text = gozcu.notice_text(rows, "https://pusula.rexven.com/#/gozcu")
    assert text.index("Senkron hatası") < text.index("Kategorisiz")
    assert "2 yeni tutarsızlık" in text and "pusula.rexven.com/#/gozcu" in text


def test_schema_sql_matches_module() -> None:
    from pathlib import Path

    schema = (Path(__file__).resolve().parents[1] / "pusula" / "db" / "schema.sql").read_text(encoding="utf-8")
    assert gozcu.SCHEMA_SQL.strip() in schema


def test_view_route_is_admin_only() -> None:
    from pusula.web.app import app

    assert any(getattr(r, "path", "") == "/api/gozcu" for r in app.routes)


def test_notify_sends_once_to_admin(monkeypatch) -> None:
    sent: list[tuple[str, str]] = []

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, *a):
            return self

        def fetchall(self):
            return [{"key": "k", "severity": "kritik", "title": "T", "detail": ""}]

    class Conn:
        updated = None

        def cursor(self, row_factory=None):
            return Cur()

        def execute(self, sql, params):
            Conn.updated = params

    monkeypatch.delenv("GOZCU_CLIQ_USERS", raising=False)
    assert gozcu.notify(Conn(), NOW, lambda text, to: sent.append((text, to))) == 1
    assert sent[0][1] == "yusuf.aras@rexven.com" and "/#/gozcu" in sent[0][0]
    assert Conn.updated == (NOW, ["k"])
