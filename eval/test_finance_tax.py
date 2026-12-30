"""LLC cüzdan ve vergi: REX referansı, yükleme sınıflaması, matrah, senaryo, bilanço satırları."""

from contextlib import nullcontext
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from pusula.db.models import FinAccount, FinCompany, FinFxRate, FinTaxSettings, FinTransaction, FinWallet, TaxPartner
from pusula.finance import tax
from pusula.finance.analytics import own_transfers
from pusula.finance.fx import FxTable
from pusula.finance.snapshot import build_week_lines
from pusula.panel_auth import AuthUser
from pusula.web import finance as web_finance
from pusula.web.app import app
from pusula.web.auth import encode_session

D = Decimal
FX = FxTable([])
TODAY = date(2026, 10, 18)


def tx(id_, amount, description="", account_id=1, category_id=None, rule=None, edited=None, company="llc", day=TODAY,
       counterparty=None, cp_company=None):
    return FinTransaction(
        id=id_, account_id=account_id, company_id=company, booked_at=day, amount=D(amount), currency="USD",
        description=description, counterparty=counterparty, category_id=category_id, category_rule_id=rule,
        user_edited_at=edited, counterparty_company_id=cp_company, external_id=str(id_), source="api",
    )


def account(id_, name, balance, institution="Mercury", type_="fintech", company="llc"):
    return FinAccount(
        id=id_, company_id=company, name=name, institution=institution, type=type_, currency="USD",
        provider="manual", current_balance=D(balance),
    )


def wallet(kind, name, balance, company="llc", active=True, as_of=TODAY):
    return FinWallet(company_id=company, kind=kind, name=name, balance=D(balance), as_of=as_of, active=active)


@pytest.mark.parametrize(
    "text,ref",
    [
        ("Received money from Betul Coban with reference REX-48040", "REX-48040"),
        ("SUPHIYE EREN GUNES; REX-158115; REXVEN LLC", "REX-158115"),
        ("Rex-155265", "REX-155265"),
        ("BRIDGE ARX; REX 198445; Rexven LLC", "REX-198445"),
        ("Received money from Nalan Gezen with reference REX64976", "REX-64976"),
        ("REX-0923", "REX-923"),
        ("From MIRNOVA LLC via mercury.comREX-159943", "REX-159943"),
        ("From MSZE LLCREX-177509", "REX-177509"),
        ("REX-Müşteri No136984", "REX-136984"),
        ("ALVEAY GLOBAL LL; MERCURYACH; Rexven LLC", None),
        ("CAREX-12 payment", None),
        ("", None),
    ],
)
def test_wallet_ref(text, ref) -> None:
    assert tax.wallet_ref(text) == ref


def test_wallet_deposit_candidates() -> None:
    assert tax.is_wallet_deposit(tx(1, "100", "REX-1"))
    assert tax.is_wallet_deposit(tx(2, "100", "REX-1", category_id="satis", rule=5))  # kuralla verilmiş
    assert not tax.is_wallet_deposit(tx(3, "-100", "REX-1"))  # çıkış
    assert not tax.is_wallet_deposit(tx(4, "100", "REX-1", category_id="satis"))  # elle verilmiş
    assert not tax.is_wallet_deposit(tx(5, "100", "REX-1", edited=datetime(2026, 10, 1)))
    assert tax.is_wallet_deposit(tx(6, "100", "REX-1", company="tr"))  # TL cüzdanı
    assert not tax.is_wallet_deposit(tx(9, "100", "REX-1", company="gmbh"))
    assert not tax.is_wallet_deposit(tx(7, "100", "Rexven LLC"))
    assert tax.is_wallet_deposit(tx(10, "100", "Rex - cüzdan yükleme"))  # 'Rex-' ile başlar, numarasız
    assert not tax.is_wallet_deposit(tx(8, "100", "REX-1", category_id="cuzdan", rule=None))


def test_rex_deposit_is_never_own_transfer() -> None:
    """Mercury → Wise aktarımı ile aynı tutarlı müşteri yüklemesi eşleşmemeli."""
    accounts = [account(2, "Mercury ••4259", 0), account(9, "Wise USD", 0, institution="Wise")]
    companies = [FinCompany(id="llc", name="Rexven LLC", country="US", base_currency="USD", match_patterns=["%rexven llc%"])]
    out = tx(1, "-1000", "Send to Rexven LLC", account_id=2)
    deposit = tx(2, "1000", "Received money from SOVEREIGN SPARKLE with reference REX-139777", account_id=9)
    real = tx(3, "1000", "Received money from Rexven LLC", account_id=9, day=date(2026, 10, 19))
    assert own_transfers([out, deposit, real], accounts, companies) == {1, 3}


def test_deposits_by_channel_and_customer() -> None:
    accounts = [account(2, "Mercury ••4259", 0), account(11, "Stripe", 0, institution="Stripe", type_="payment")]
    rows = [
        tx(1, "100", "REX-5", account_id=2, category_id="cuzdan", counterparty="Ali", day=date(2026, 10, 1)),
        tx(2, "250", "From X via mercury.com REX-5", account_id=2, category_id="cuzdan", counterparty="Ali Veli"),
        tx(3, "300", "charge", account_id=11, category_id="cuzdan", counterparty="Stripe"),
        tx(4, "-20", "REFUND FOR CHARGE", account_id=11, category_id="cuzdan"),
        tx(5, "999", "REX-9", account_id=2, category_id="satis"),
        tx(6, "-30", "wallet refund", account_id=2, category_id="cuzdan_iade"),
    ]
    dep = tax.deposits(rows, accounts, FX)
    assert (dep.usd, dep.count, dep.refunds_usd, dep.without_ref) == (D("650"), 3, D("50"), 1)
    assert [(c.name, c.usd) for c in dep.channels] == [("Mercury ••4259", D("350")), ("Stripe", D("300"))]
    [ali] = dep.customers
    assert (ali.ref, ali.name, ali.usd, ali.count, ali.last) == ("REX-5", "Ali Veli", D("350"), 2, TODAY)


def settings(**kw):
    base = dict(
        company_id="llc",
        year_start_net_assets=D("100000"),
        partners=[TaxPartner(name="Ana", share=D("0.805")), TaxPartner(name="Ali", share=D("0.06")),
                  TaxPartner(name="Veli", share=D("0.06")), TaxPartner(name="Can", share=D("0.03")),
                  TaxPartner(name="Cem", share=D("0.03")), TaxPartner(name="Efe", share=D("0.015"))],
    )
    return FinTaxSettings(**{**base, **kw})


def test_net_assets_and_payments() -> None:
    accounts = [account(2, "Mercury", "700000"), account(3, "Card", "-10000", type_="card"), account(4, "Off", "5", company="tr")]
    wallets = [
        wallet("seller", "Toplam", "300000"),
        wallet("producer", "ASPOL", "120000"),
        wallet("producer", "Atolye", "-20000"),  # avans: borcu azaltır
        wallet("producer", "Eski", "50000", active=False),
    ]
    assets = tax.net_assets("llc", accounts, wallets, FX)
    # nakit esası: üretici borcu ödenene kadar matrahı düşürmez
    assert (assets.cash_usd, assets.seller_usd, assets.producer_usd, assets.net) == (
        D("690000"), D("300000"), D("100000"), D("390000"))
    rows = [
        tx(1, "-5000", category_id="ortak", day=date(2026, 3, 31)),
        tx(2, "1000", category_id="ortak", day=date(2026, 4, 2)),  # hatalı gönderim iadesi netleşir
        tx(3, "-9000", category_id="ortak", day=date(2025, 12, 30)),  # geçen yıl
    ]
    assert tax.outflow_total(rows, "llc", "ortak", date(2026, 1, 1), FX) == D("4000")


def test_net_assets_cash_basis_ignores_accruals() -> None:
    n = tax.NetAssets(cash_usd=D("1000"), seller_usd=D("300"), producer_usd=D("500"), prior_tax_usd=D("50"),
                      loans_usd=D("40"), affiliate_usd=D("70"))
    # hesaplar + girişimci alacağı − satıcı avansı − geçen yıl vergisi; üretici borcu ve Clemta tahakkuku yok
    assert n.net == D("690")


def test_profit_needs_year_start_and_annualizes() -> None:
    assert tax.profit(D("500000"), None, FinTaxSettings(company_id="llc"), TODAY) is None
    prof = tax.profit(D("500000"), D("100000"), settings(distributions=D("20000")), date(2026, 7, 2))  # 183. gün
    assert prof.ytd == D("420000")
    assert prof.elapsed_days == 183
    assert prof.projected.quantize(D("1")) == D("837705")


def test_balance_on_rolls_back_later_transactions() -> None:
    acc = account(2, "Mercury", "1000")
    rows = [tx(1, "300", account_id=2, day=date(2026, 1, 5)), tx(2, "-100", account_id=2, day=date(2026, 3, 1)),
            tx(3, "50", account_id=9, day=date(2026, 3, 1))]
    assert tax.balance_on(acc, rows, date(2025, 12, 31)) == D("800")
    assert tax.balance_on(acc, rows, date(2026, 2, 1)) == D("1100")
    assert tax.balance_on(acc, rows, date(2026, 3, 1)) == D("1000")


def test_wallets_on_takes_latest_entry_per_wallet() -> None:
    rows = [
        wallet("seller", "Toplam", "200", as_of=date(2026, 1, 1)),
        wallet("seller", "toplam ", "500", as_of=date(2026, 10, 1)),
        wallet("producer", "ASPOL", "90", as_of=date(2026, 5, 1)),
        wallet("seller", "Eski", "1", active=False, as_of=date(2026, 1, 1)),
    ]
    assert sorted(w.balance for w in tax.wallets_on(rows, "llc")) == [D("90"), D("500")]
    assert [w.balance for w in tax.wallets_on(rows, "llc", date(2026, 1, 1))] == [D("200")]
    assert tax.wallets_on(rows, "tr") == []


def test_prior_year_tax_is_a_liability_until_paid() -> None:
    rows = [tx(1, "-19550", category_id="kurumlar", day=date(2026, 8, 28)),
            tx(2, "-500", category_id="kurumlar", day=date(2025, 4, 1))]
    assert tax.prior_tax_unpaid(rows, "llc", FX, date(2025, 12, 31)) == D("19550")
    assert tax.prior_tax_unpaid(rows, "llc", FX, date(2026, 8, 27)) == D("19550")
    assert tax.prior_tax_unpaid(rows, "llc", FX, date(2026, 8, 28)) == 0


def test_year_start_from_accounts_minus_prior_tax_and_wallets() -> None:
    accounts = [account(2, "Mercury", "700000"), account(3, "Kart", "-10000", type_="card")]
    rows = [
        tx(1, "50", account_id=2, day=date(2026, 1, 2)),
        tx(2, "650000", account_id=2, category_id="cuzdan", day=date(2026, 5, 1)),
        tx(3, "-19550", account_id=2, category_id="kurumlar", day=date(2026, 8, 28)),
        tx(4, "-10000", account_id=3, day=date(2026, 9, 1)),
    ]
    wallets = [wallet("seller", "Toplam", "30000", as_of=date(2026, 1, 1)), wallet("seller", "Toplam", "400000")]
    begin = tax.year_start("llc", 2026, FinTaxSettings(company_id="llc"), accounts, wallets, rows, FX)
    assert begin.source == "auto" and begin.history_from == date(2026, 1, 2)
    # 1 Ocak nakit = Mercury 700.000 − (50 + 650.000 − 19.550) + kart (−10.000 + 10.000) = 69.500
    assert (begin.assets.cash_usd, begin.assets.prior_tax_usd, begin.assets.seller_usd) == (D("69500"), D("19550"), D("30000"))
    assert begin.net == D("19950")
    now = tax.net_assets("llc", accounts, wallets, FX)
    assert now.net == D("290000")
    # kâr = 290.000 − 19.950; geçen yılın vergisi kârı düşürmez, cüzdan artışı kâr değil
    assert tax.profit(now.net, begin.net, FinTaxSettings(company_id="llc"), TODAY).ytd == D("270050")


def test_year_start_manual_wins_and_missing_history_gives_none() -> None:
    accounts = [account(2, "Mercury", "1000")]
    late = [tx(1, "10", account_id=2, day=date(2026, 7, 16))]
    assert tax.year_start("llc", 2026, FinTaxSettings(company_id="llc"), accounts, [], late, FX) is None
    manual = tax.year_start("llc", 2026, settings(), accounts, [], late, FX)
    assert (manual.source, manual.net, manual.assets) == ("manual", D("100000"), None)


def test_net_assets_on_past_day() -> None:
    accounts = [account(2, "Mercury", "1000")]
    rows = [tx(1, "400", account_id=2, day=date(2026, 6, 1)), tx(2, "-100", account_id=2, category_id="kurumlar", day=date(2026, 8, 28))]
    wallets = [wallet("seller", "Toplam", "50", as_of=date(2026, 5, 1)), wallet("seller", "Toplam", "70", as_of=date(2026, 9, 1))]
    past = tax.net_assets("llc", accounts, wallets, FX, txs=rows, day=date(2026, 5, 31))
    assert (past.cash_usd, past.seller_usd, past.prior_tax_usd, past.net) == (D("700"), D("50"), D("100"), D("550"))


def test_individual_tax_2026_brackets() -> None:
    assert tax.individual_tax(D("0")) == 0
    assert tax.individual_tax(D("12400")) == D("1240")
    assert tax.individual_tax(D("36000")) == D("4072")
    assert tax.individual_tax(D("483000")) == D("137819.25")
    assert tax.individual_tax(D("700000")) == tax.individual_tax(D("640600")) + D("59400") * D("0.37")


def test_two_scenarios_llc_side() -> None:
    by = {s.key: s for s in tax.scenarios(D("600000"), settings(dividend_ratio=D("0.5")), D("0.6"))}
    assert list(by) == ["partnership", "ccorp"]
    # ortaklık: kâr ABD'de beyan edilir, her ortak payı kadar 1040-NR
    part = by["partnership"]
    assert [p.name for p in part.partners] == ["Ana", "Ali", "Veli", "Can", "Cem", "Efe"]
    assert part.partners[0].income == D("483000.00") and part.partners[0].tax == D("137819.25")
    assert part.tax == sum(p.tax for p in part.partners) > 0
    corp = by["ccorp"]
    # %60 yurtdışı: 360k × %14 + 240k × %21
    assert corp.corporate == D("100800.00")
    # vergi sonrası 499.200'ün yarısı dağıtılır, %20 kesinti, ortak paylarına bölünür
    assert sum(p.tax for p in corp.partners) == D("49920.00")
    assert corp.tax == D("150720.00")
    assert all(s.tax == 0 for s in tax.scenarios(D("-5000"), settings(), D("0")))
    assert tax.scenarios(D("600000"), settings(), D("0"))[1].partners == ()  # dağıtım yoksa stopaj yok


def test_unassigned_share_is_shown() -> None:
    rows = tax.partner_rows(settings(partners=[TaxPartner(name="Ana", share=D("0.8"))]))
    assert rows == [("Ana", D("0.8")), ("Atanmamış pay", D("0.2"))]
    with pytest.raises(ValueError):
        settings(partners=[TaxPartner(name="A", share=D("0.7")), TaxPartner(name="B", share=D("0.4"))])


def test_structure_tax_follows_current_structure() -> None:
    st = settings()
    assert tax.structure_tax(D("600000"), st, D("0")) == next(
        s.tax for s in tax.scenarios(D("600000"), st, D("0")) if s.key == "partnership")
    assert tax.structure_tax(D("600000"), settings(structure="ccorp"), D("0")) == D("126000.00")
    assert settings(structure="none").structure == "partnership"  # eski "faaliyet yok" ayarı


def test_foreign_share_estimate_excludes_us_entities() -> None:
    dep = tax.Deposits(customers=[
        tax.Customer("REX-1", "Betul Coban", D("300")),
        tax.Customer("REX-2", "WEVRA LLC", D("100")),
        tax.Customer("REX-3", "Lumesh Inc.", D("100")),
        tax.Customer("REX-4", "Real Famous Ltd", D("500")),
    ])
    assert tax.foreign_share_estimate(dep) == D("0.8")
    assert tax.foreign_share_estimate(tax.Deposits()) is None


def test_week_lines_use_given_balances() -> None:
    lines = build_week_lines("llc", [account(2, "Mercury", "1000"), account(3, "Kart", "0", type_="card")], [],
                             week=date(2026, 3, 2), balances={2: D("400"), 3: D("-25")})
    got = [(l.section, l.label, l.amount) for l in lines]
    assert got == [("current_assets", "Mercury", D("400")), ("current_liabilities", "Kart", D("25"))]


def test_week_lines_include_wallets_and_tax() -> None:
    lines = build_week_lines(
        "llc",
        [account(2, "Mercury", "1000")],
        [],
        week=date(2026, 10, 12),
        wallets=[wallet("seller", "Toplam", "300"), wallet("producer", "ASPOL", "200"), wallet("producer", "Atolye", "-50"),
                 wallet("producer", "Sıfır", "0"), wallet("seller", "TR", "9", company="tr")],
        tax_due=[("Tahmini ABD vergisi (Federal %21)", D("80")), ("Sıfır vergi", D("0"))],
    )
    got = [(l.section, l.group_name, l.label, l.amount, l.origin) for l in lines]
    assert got == [
        ("current_assets", "Hazır değerler", "Mercury", D("1000"), "account"),
        ("current_liabilities", "Alınan avanslar", "Satıcı cüzdanı · Toplam", D("300"), "wallet"),
        ("current_liabilities", "Ticari borçlar", "Üretici · ASPOL", D("200"), "wallet"),
        ("current_assets", "Verilen avanslar ve peşin giderler", "Üretici · Atolye", D("50"), "wallet"),
        ("current_liabilities", "Ödenecek vergi, SGK ve maaş", "Tahmini ABD vergisi (Federal %21)", D("80"), "tax"),
    ]


# --- API -------------------------------------------------------------------------

SECRET = "test-session-secret-that-is-longer-than-32-characters"
ADMIN = AuthUser(email="yusuf.aras@rexven.com", role="admin", rep_id=None, full_name=None)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PUSULA_SESSION_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL_POOLED", "postgres://test")
    monkeypatch.delenv("PUSULA_FINANCE_EMAILS", raising=False)
    monkeypatch.setattr(web_finance, "connect", lambda: nullcontext(object()))
    inserts: list = []
    updates: list = []
    monkeypatch.setattr(web_finance.store, "insert_row", lambda conn, table, values: inserts.append((table, values)) or 5)
    monkeypatch.setattr(web_finance.store, "update_row", lambda conn, table, i, values: updates.append((table, values)) or True)
    existing = wallet("producer", "ASPOL", "10").model_dump()
    monkeypatch.setattr(web_finance.store, "load_row", lambda conn, table, i: existing if table == "fin_wallets" else None)
    c = TestClient(app)
    c.cookies.set("pusula_session", encode_session(ADMIN))
    c.inserts, c.updates = inserts, updates  # type: ignore[attr-defined]
    return c


def test_wallet_create_defaults_date_and_validates(client) -> None:
    r = client.post("/api/finance/wallets", json={"company_id": "llc", "kind": "producer", "name": "ASPOL", "balance": "1200.5"})
    assert r.status_code == 200
    table, values = client.inserts[-1]
    assert table == "fin_wallets"
    assert values["as_of"] == web_finance._now().date()
    assert values["balance"] == D("1200.5")
    assert client.post("/api/finance/wallets", json={"company_id": "llc", "kind": "buyer", "name": "x"}).status_code == 400
    assert client.post("/api/finance/wallets", json={"company_id": "llc", "kind": "seller", "name": "x", "id": 3}).status_code == 400


def test_wallet_balance_patch_restamps_date(client) -> None:
    assert client.patch("/api/finance/wallets/1", json={"balance": "50"}).status_code == 200
    _, values = client.updates[-1]
    assert set(values) == {"balance", "as_of"}
    assert client.patch("/api/finance/wallets/1", json={"name": "Aspol Print"}).status_code == 200
    assert set(client.updates[-1][1]) == {"name"}


def test_tax_settings_put_validates(client, monkeypatch) -> None:
    saved: list = []
    monkeypatch.setattr(web_finance.store, "save_tax_settings", lambda conn, st: saved.append(st))
    ok = client.put("/api/finance/tax-settings/llc", json={
        "year_start_net_assets": "250000", "structure": "partnership",
        "partners": [{"name": "Ana", "share": "0.805"}, {"name": "Ali", "share": "0.06"}],
    })
    assert ok.status_code == 200
    assert saved[-1].company_id == "llc" and saved[-1].partners[0].share == D("0.805")
    over = client.put("/api/finance/tax-settings/llc", json={"partners": [{"name": "A", "share": "0.9"}, {"name": "B", "share": "0.2"}]})
    assert over.status_code == 400
    assert client.put("/api/finance/tax-settings/llc", json={"structure": "scorp"}).status_code == 400
    assert client.put("/api/finance/tax-settings/xx", json={}).status_code == 422
    assert client.put("/api/finance/tax-settings/llc", json={"company_id": "tr"}).status_code == 400


def test_structure_advice_stay_llc_when_distributing_and_late() -> None:
    settings = FinTaxSettings(company_id="llc", structure="partnership", partners=[TaxPartner(name="ortak a", share=D("0.8")), TaxPartner(name="ortak b", share=D("0.2"))])
    out = tax.structure_advice(D("300000"), settings, D("0.4"), D("100000"), D("19550"), date(2026, 12, 2))
    assert out[0].title == "2026: LLC'de kalın"
    assert "ikinci kez vergilenir" in out[0].text and "geç seçim" in out[0].text
    assert out[1].title == "2027 için" and "16.03.2027" in out[1].text
    assert any(a.tone == "dikkat" and "1446" in a.title and "111.000 $" in a.text for a in out)
    assert any("Ortak A" in a.text for a in out)  # %25 üstü ortak → 5472


def test_structure_advice_suggests_ccorp_for_large_retained_profit_early() -> None:
    settings = FinTaxSettings(company_id="llc", structure="partnership", partners=[TaxPartner(name="ortak", share=D("1"))])
    out = tax.structure_advice(D("1000000"), settings, D("0.4"), D("0"), D("0"), date(2026, 2, 1))
    assert out[0].tone == "oneri" and "C-Corp" in out[0].title
    assert tax.switch_profit(settings, D("0.4")) is not None


def test_structure_advice_no_profit() -> None:
    settings = FinTaxSettings(company_id="llc", structure="partnership", partners=[TaxPartner(name="ortak", share=D("1"))])
    out = tax.structure_advice(D("-1000"), settings, D("0.4"), D("0"), D("0"), date(2026, 12, 2))
    assert out[0].title == "2026: LLC'de kalın" and "vergi doğmuyor" in out[0].text
    assert not any("1446" in a.title for a in out)
