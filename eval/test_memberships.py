from datetime import date
from decimal import Decimal

from pusula.db.models import FinAccount, FinTransaction
from pusula.finance import memberships


def _tx(amount: str, desc: str, account_id: int = 1, company: str = "llc", currency: str = "USD") -> FinTransaction:
    return FinTransaction(id=1, account_id=account_id, company_id=company, booked_at=date(2026, 11, 3),
                          amount=Decimal(amount), currency=currency, description=desc, external_id="x", source="api")


def test_membership_by_account_or_text() -> None:
    accts = memberships.accounts([
        FinAccount(id=7, company_id="llc", name="Mercury ••6584", institution="Mercury", currency="USD"),
        FinAccount(id=1, company_id="llc", name="Mercury ••4259", institution="Mercury", currency="USD"),
        FinAccount(id=9, company_id="tr", name="Garanti 6584", institution="Garanti", currency="TRY"),
    ])
    assert accts == frozenset({7})
    assert memberships.is_membership(_tx("310", "TEKALP LLC; PAYMENT; REXVEN LLC", account_id=7), accts)
    assert memberships.is_membership(_tx("836", "Received money from Zeyra, LLC with reference Annual Membership Fee-10"), accts)
    assert memberships.is_membership(_tx("300", "SOVELLE LLC; annual rep; REXVEN LLC"), accts)
    assert memberships.is_membership(_tx("300", "Annual Registered Agent & State Filing Service Fee"), accts)
    # Diğer hesaba sıradan giriş, çıkış, TR ve başka para birimi değil
    assert memberships.is_membership(_tx("906.37", "Received money from Ebru Elif Yavuz with reference Account opening"), accts)
    assert not memberships.is_membership(_tx("100", "ESOPIA LLC; PAYMENT; Rexven LLC"), accts)
    assert not memberships.is_membership(_tx("-310", "Annual Report", account_id=7), accts)
    assert not memberships.is_membership(_tx("50", "Transfer from another bank account to Mercury", account_id=7), accts)
    assert not memberships.is_membership(_tx("310", "Annual Report", company="tr"), accts)
    assert not memberships.is_membership(_tx("310", "Annual Report", currency="EUR"), accts)
