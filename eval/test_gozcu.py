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


def test_mentor_live_stale_and_missing_closed_day() -> None:
    now = datetime(2027, 1, 1, 15, 27, tzinfo=gozcu.TZ)
    out = gozcu.mentor_findings(now=now, last_snapshot=datetime(2026, 12, 31, 20, 30, tzinfo=gozcu.TZ),
                                last_closed=datetime(2026, 12, 31).date(), moved=[], has_scenario=True)
    assert [f.key for f in out] == ["mentor_canli"] and "31.12 20:30" in out[0].detail
    late = gozcu.mentor_findings(now=now, last_snapshot=now - timedelta(minutes=20),
                                 last_closed=datetime(2026, 12, 30).date(), moved=[], has_scenario=True)
    assert [f.key for f in late] == ["mentor_gunluk"]


def test_mentor_quiet_outside_hours_and_when_fresh() -> None:
    early = datetime(2027, 1, 4, 9, 40, tzinfo=gozcu.TZ)
    assert gozcu.mentor_findings(now=early, last_snapshot=None, last_closed=None, moved=[], has_scenario=True) == []
    noon = datetime(2027, 1, 4, 12, 0, tzinfo=gozcu.TZ)
    assert gozcu.mentor_findings(now=noon, last_snapshot=noon - timedelta(minutes=35),
                                 last_closed=datetime(2027, 1, 3).date(), moved=[], has_scenario=True) == []


def test_mentor_store_moved_to_non_mentor_and_missing_scenario() -> None:
    noon = datetime(2028, 1, 4, 12, 0, tzinfo=gozcu.TZ)
    out = gozcu.mentor_findings(now=noon, last_snapshot=noon, last_closed=datetime(2028, 1, 3).date(),
                                moved=[("Can Ak", "Eva Su", 8)], has_scenario=False)
    assert [f.key for f in out] == ["mentor_magaza:Can Ak:Eva Su", "mentor_senaryo:2028-01"]
    assert out[0].title == "Can Ak mentorunun 8 mağazası Eva Su üzerinde"


def test_satican_ladder_reminder_and_alerts():
    from pusula.gozcu import TZ, satican_findings

    morning = datetime(2027, 1, 3, 9, 45, tzinfo=TZ)
    base = dict(paused=True, first_left=1500, second_left=40, overdue=0, yesterday_calls=300, calling=True)
    found = satican_findings(now=morning, last_call=morning, **base)
    assert [f.key for f in found] == ["satican_yeni_beklemede:2027-01-03"]
    assert "1500 aday ilk" in found[0].detail
    # Hatırlatma günde bir: anahtar gün değişince yeniden açılır; 09:30'dan önce yok.
    assert satican_findings(now=morning.replace(hour=8), last_call=morning, **base) == []
    noon = morning.replace(hour=13)
    keys = {f.key for f in satican_findings(now=noon, last_call=noon.replace(hour=10), **{**base, "overdue": 3})}
    assert keys == {"satican_yeni_beklemede:2027-01-03", "satican_ikinci_gecikti", "satican_durdu"}
    assert satican_findings(now=noon, last_call=None, **{**base, "paused": False, "calling": False}) == []
