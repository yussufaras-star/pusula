"""Girişimci LLC'lerinin yıllık üyelik ve LLC hizmet ücreti → LLC hizmet satışı ('satis').

Yıllık üyelik (annual report, registered agent, üyelik yenileme) ve diğer LLC hizmetleri
(vergi beyanı, kuruluş, kapatma, telif başvurusu) Mercury ••6584'e ya da açıklamasında 'annual report' / 'membership'
geçen havaleyle LLC'nin Mercury / Wise hesabına gelir. CRM'de karşılığı yoktur; kategorisiz
kalınca gelir tablosuna hiç girmiyordu. Bu girişler satış kategorisine alınır (akış, vergi
ve bilanço da görür); gelir tablosu bunları yurt dışı hizmet satışından ayrı satırda gösterir.

Cüzdan yüklemesi (Rexven eşleşmesi), hesap arası, kuralla ya da elle kategorilenmiş
hareket değişmez: adım kategori kurallarından sonra yalnız kategorisiz girişe uygulanır.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pusula.db.models import FinAccount, FinTransaction
from pusula.finance.analytics import fold_text

COMPANY = "llc"
CATEGORY = "satis"
# Üyelik tahsilatına ayrılmış Mercury hesabı (son dört hane)
ACCOUNT_LAST4 = "6584"
TEXT = re.compile(r"annual (rep|serv|member|fee|filing)|membership|registered agent|account opening|company formation")
# Kendi hesabımızdan aktarım (hesap arası eşi bağlanmamış)
OWN_TRANSFER = re.compile(r"transfer (from another bank account|between your)")


def accounts(items: Iterable[FinAccount]) -> frozenset[int]:
    """LLC'nin üyelik tahsilat hesapları."""
    return frozenset(
        a.id for a in items
        if a.id is not None and a.company_id == COMPANY and a.name.rstrip().endswith(ACCOUNT_LAST4)
    )


def is_membership(tx: FinTransaction, member_accounts: frozenset[int]) -> bool:
    """LLC'ye gelen yıllık üyelik ödemesi (kategoriye bakmaz)."""
    if tx.company_id != COMPANY or tx.amount <= 0 or tx.currency != "USD":
        return False
    text = fold_text(f"{tx.description} {tx.counterparty or ''}")
    if OWN_TRANSFER.search(text):
        return False
    return tx.account_id in member_accounts or bool(TEXT.search(text))
