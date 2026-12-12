"""Dağıtılabilir nakit: kasadaki para − kısa vadeli borçlar − 6 aylık sabit gider yedeği.

Kısa vadeli borçlar bilançodan gelir; satıcı cüzdanları (alınan avans),
üretici bakiyeleri (ticari borç),
tahmini vergi, birikmiş maaş ve kart borçları zaten bu bölümdedir. Sabit
gider, gelir dursa bile ödenmeye devam eden kategorilerin son AVG_MONTHS tam
aylık ortalamasıdır (USD, işlem günü kuru, iadeler netleşir). Kargo, üretici,
vergi ve reklam sabit sayılmaz: ilk ikisi satışla birlikte durur, vergi
bilançoda borç olarak durur, reklam kriz anında kesilir.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from pusula.db.models import FinTransaction
from pusula.finance.fx import FxTable
from pusula.finance.snapshot import CASH, BalanceSheet

ZERO = Decimal("0")
RESERVE_MONTHS = 6
AVG_MONTHS = 3
FIXED_CATEGORIES = (
    "maas",
    "ortak",
    "yuklenici",
    "personel_yan",
    "kira",
    "ofis_fatura",
    "telekom",
    "yazilim",
    "danismanlik",
    "banka",
    "arac",
    "depo",
    "mutfak",
)


@dataclass(frozen=True)
class FixedCosts:
    start: date
    end: date
    rows: tuple[tuple[str, Decimal], ...]  # (kategori, aylık ortalama USD), büyükten küçüğe
    monthly: Decimal


@dataclass(frozen=True)
class Reserve:
    cash: Decimal
    current_debt: Decimal
    free: Decimal  # nakit − KV borç
    reserve: Decimal  # RESERVE_MONTHS × aylık sabit gider
    distributable: Decimal  # serbest − yedek (eksiyse yedek eksik)
    months_covered: Decimal | None  # serbest nakit kaç aylık sabit gideri karşılar


def window(on: date, months: int = AVG_MONTHS) -> tuple[date, date]:
    """`on` tarihinin ayından önceki `months` tam ay: (ilk gün, son gün)."""
    end = on.replace(day=1) - timedelta(days=1)
    start = end.replace(day=1)
    for _ in range(months - 1):
        start = (start - timedelta(days=1)).replace(day=1)
    return start, end


def fixed_costs(
    txs: Iterable[FinTransaction],
    fx: FxTable,
    scope: Sequence[str],
    on: date,
    months: int = AVG_MONTHS,
) -> FixedCosts:
    """Sabit gider kategorilerinin aylık ortalaması (kapsamdaki şirketler, şirketler arası hariç)."""
    start, end = window(on, months)
    total: dict[str, Decimal] = {}
    for t in txs:
        if (
            t.category_id in FIXED_CATEGORIES
            and t.company_id in scope
            and t.counterparty_company_id is None
            and start <= t.booked_at <= end
        ):
            total[t.category_id] = total.get(t.category_id, ZERO) - fx.to_usd(t.amount, t.currency, t.booked_at)
    rows = tuple(sorted(((k, v / months) for k, v in total.items() if v > 0), key=lambda r: -r[1]))
    return FixedCosts(start, end, rows, sum((v for _, v in rows), ZERO))


def reserve(sheet: BalanceSheet, monthly_fixed: Decimal, months: int = RESERVE_MONTHS) -> Reserve:
    cash = next((g.usd for g in sheet.sections["current_assets"].groups if g.name == CASH), ZERO)
    debt = sheet.sections["current_liabilities"].usd
    free = cash - debt
    need = monthly_fixed * months
    covered = None if monthly_fixed <= 0 else max(free, ZERO) / monthly_fixed
    return Reserve(cash, debt, free, need, free - need, covered)

