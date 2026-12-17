from datetime import date, datetime
from decimal import Decimal

from pusula.db.models import FinAccount, FinTransaction
from pusula.finance import deposits
from pusula.finance.deposits import Deposit

D = Decimal
DAY = date(2026, 12, 4)


def tx(id_, amount, day=DAY, account_id=1, category_id=None, rule=None, edited=None, cp_company=None, currency="USD"):
    return FinTransaction(
        id=id_, account_id=account_id, company_id="llc", booked_at=day, amount=D(amount), currency=currency,
        description="X LLC", category_id=category_id, category_rule_id=rule, user_edited_at=edited,
        counterparty_company_id=cp_company, external_id=str(id_), source="api",
    )


def dep(log_id, amount, day=DAY, provider="mercury"):
    return Deposit(log_id, provider, D(amount), day)


PROVIDERS = {1: "mercury", 2: "wise"}


def test_from_logs_keeps_mercury_and_wise_dollar_credits() -> None:
    logs = [
        {"id": 1, "transactionType": "sellerCredit", "description": "mercury_deposit", "currency": "USD", "amount": "1500.00", "createdAt": "2026-12-04T00:42:07.584Z", "userId": 7},
        {"id": 2, "transactionType": "sellerCredit", "description": "wise_deposit", "currency": "USD", "amount": "156.23", "createdAt": "2026-12-03T23:59:00Z", "userId": 8},
        {"id": 3, "transactionType": "sellerCredit", "description": "stripe_deposit", "currency": "USD", "amount": "100", "createdAt": "2026-12-04T01:00:00Z"},
        {"id": 4, "transactionType": "adminCredit", "description": "mercury_deposit", "currency": "USD", "amount": "5", "createdAt": "2026-12-04T01:00:00Z"},
        {"id": 5, "transactionType": "sellerCredit", "description": "kuveyt_turk_deposit", "currency": "TRY", "amount": "500", "createdAt": "2026-12-04T01:00:00Z"},
    ]
    rows = deposits.from_logs(logs)
    assert [(r["log_id"], r["provider"], r["amount"], r["day"]) for r in rows] == [
        (1, "mercury", D("1500.00"), DAY),
        (2, "wise", D("156.23"), date(2026, 12, 3)),
    ]


def test_match_same_amount_same_provider_closest_day() -> None:
    txs = [
        tx(10, "100", day=date(2026, 12, 6)),  # 2 gün sonra
        tx(11, "100", day=date(2026, 12, 5)),  # 1 gün sonra: önce bu
        tx(12, "100", account_id=2),  # Wise: Mercury kaydına uymaz
        tx(13, "250"),
        tx(14, "100", day=date(2026, 12, 9)),  # pencere dışı
    ]
    assert deposits.match([dep(1, "100"), dep(2, "100"), dep(3, "100")], txs, PROVIDERS) == {1: 11, 2: 10}


def test_match_prefers_existing_wallet_and_skips_protected_rows() -> None:
    txs = [
        tx(20, "300"),
        tx(21, "300", category_id="cuzdan"),  # REX referansıyla zaten cüzdan: önce bu tüketilir
        tx(22, "500", category_id="hesap_arasi"),  # hesap arası (kuralsız): dokunulmaz
        tx(23, "500", category_id="satis"),  # elle kategori: dokunulmaz
        tx(24, "500", edited=datetime(2026, 12, 5)),  # elle düzeltilmiş
        tx(25, "500", cp_company="gmbh"),
        tx(26, "700", category_id="satis", rule=4),  # kuralla verilmiş: değişebilir
        tx(27, "-700"),
    ]
    assert deposits.match([dep(1, "300"), dep(2, "500"), dep(3, "700")], txs, PROVIDERS) == {1: 21, 3: 26}


def test_bank_accounts_llc_mercury_wise_without_cards() -> None:
    def acc(id_, provider, type_="fintech", company="llc"):
        return FinAccount(id=id_, company_id=company, name=str(id_), institution=provider, type=type_, currency="USD",
                          provider=provider, credential_key="LLC")

    accounts = [acc(1, "mercury"), acc(2, "wise"), acc(3, "mercury", "card"), acc(4, "stripe", "payment"), acc(5, "wise", company="gmbh")]
    assert deposits.bank_accounts(accounts) == {1: "mercury", 2: "wise"}


def test_unseen_deposit_skips_returns_own_and_consulting() -> None:
    def t(desc, amount="100", account_id=1, currency="USD"):
        return FinTransaction(id=1, account_id=account_id, company_id="llc", booked_at=DAY, amount=D(amount),
                              currency=currency, description=desc, external_id="1", source="api")

    assert deposits.is_unseen(t("ESOPIA LLC; PAYMENT; Rexven LLC"), PROVIDERS)
    assert deposits.is_unseen(t("Received money from Duygu Böke with reference", "113.64", account_id=2), PROVIDERS)
    assert not deposits.is_unseen(t("Sent money to ASPOL PRINT INC", "1277"), PROVIDERS)
    assert not deposits.is_unseen(t("Topped up account", "5000", account_id=2), PROVIDERS)
    assert not deposits.is_unseen(t("Received money from USD bank account with reference MercuryACH", "45000", account_id=2), PROVIDERS)
    assert not deposits.is_unseen(t("JPMorgan Chase; ACCTVERIFY; Auth", "0.19"), PROVIDERS)
    assert deposits.is_unseen(t("Received money from ANVENTURE LLC with reference Consulting", account_id=2), PROVIDERS)
    # Ay adlı referans aylık borç ödemesi, cüzdan değil
    for ref in ("Ekim Neshely", "Eylül Neshely", "Temmuz-Agustos", "Mayis"):
        assert not deposits.is_unseen(t(f"Received money from Neshelly Limited with reference {ref}", account_id=2), PROVIDERS)
        assert deposits.is_monthly_debt(t(f"Received money from Neshelly Limited with reference {ref}", account_id=2), PROVIDERS)
    assert not deposits.is_monthly_debt(t("Received money from Smart Shop LLC with reference Rex-176316", account_id=2), PROVIDERS)
    # Kart / başka hesap ve dolar dışı değil
    assert not deposits.is_unseen(t("ESOPIA LLC", account_id=3), PROVIDERS)
    assert not deposits.is_unseen(t("ESOPIA LLC", currency="EUR"), PROVIDERS)
