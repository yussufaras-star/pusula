"""Dağıtılabilir nakit: kasadaki para − kısa vadeli borçlar − 6 aylık sabit gider yedeği.

Kısa vadeli borçlar bilançodan gelir; satıcı cüzdanları (alınan avans),
üretici bakiyeleri (ticari borç),
tahmini vergi, birikmiş maaş ve kart borçları zaten bu bölümdedir. Sabit
gider, gelir dursa bile ödenmeye devam eden kategorilerin son AVG_MONTHS tam
aylık ortalamasıdır (USD, işlem günü kuru, iadeler netleşir). Reklam satışı
sürdürmenin tabanı sayılır ve yılın tam aylarının ortalamasıyla girer;
danışmanlıkta yalnız düzenli ödenen karşı taraflar (pencere aylarının en az
üçte ikisinde ödeme) sayılır, tek seferlik hukuk / proje ödemeleri
girmez. Kargo, üretici ve vergi sabit sayılmaz: ilk ikisi satışla birlikte
durur, vergi bilançoda borç olarak durur.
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
    "reklam",
)
# Yedeğe girmeyen çıkış kategorileri. Her 'out' kategorisi ya FIXED_CATEGORIES'te
# ya burada olmalı (test denetler): yeni kategori eklenince karar verilir.
VARIABLE_CATEGORIES = (
    "uretici",  # satışla birlikte durur
    "kargo",
    "vergi",  # bilançoda ödenecek vergi olarak borçta
    "hizmet_iade",
    "cuzdan_iade",
    "personel_avans",  # geri alınacak avans
    "kredi_karti",  # kart borcu bilançoda; harcama dökümü yok
    "diger_cik",
    "yemek",
    "seyahat",
    "demirbas",
)
# Dağıtılabilir tutarın riske edilebilecek payı; kalanı değerlendirilir (fon / tahvil).
# Genel kural: kaybı şirketi etkilemeyecek tutar, dağıtılabilirin en fazla beşte biri.
RISK_SHARE = Decimal("0.2")
# Yılın tam aylarının ortalamasıyla girenler (son 3 ay dalgalı)
YEAR_AVG = frozenset({"reklam"})
# Yalnız düzenli ödenen karşı tarafların sayıldığı kategoriler
RECURRING_ONLY = frozenset({"danismanlik"})
# Pencerenin en az bu oranındaki aylarda ödeme (3 ayda 2, 6 ayda 4)
RECURRING_SHARE = Decimal("2") / 3
# Düzenli görünse de sabit sayılmayan karşı taraflar (yedeğe girmez).
# Sky Accounting: bize gelir geldikçe onlara ödenir. Startup Law: proje / dava
# bazlı hukuk ödemeleri, rutin değil (kullanıcı kararı).
VARIABLE_PAYEES = frozenset({"sky accounting and consulting llc", "startup law consultancy, inc"})
# İhtiyatlı ortalama: bu pencerelerden aylık sabit gideri yüksek olan seçilir;
# gider artınca 3 ay hızlı yakalar, düşünce 6 ay yedeğin hemen küçülmesini önler.
AVG_WINDOWS = (3, 6)


@dataclass(frozen=True)
class FixedCosts:
    start: date
    end: date
    rows: tuple[tuple[str, Decimal, str], ...]  # (kategori, aylık ortalama USD, not), büyükten küçüğe
    monthly: Decimal
    months: int = AVG_MONTHS  # ortalama penceresi (ay)


@dataclass(frozen=True)
class Reserve:
    cash: Decimal  # brüt: artı bakiyeli banka / fintech / ödeme hesapları
    account_debt: Decimal  # eksi bakiyeli hesaplar (kredi kartı); Genel'deki net nakit = cash − bu
    current_debt: Decimal  # tüm KV borç (account_debt dahil)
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


def year_window(on: date) -> tuple[date, date]:
    """`on` ayından önceki son tam ayın yılı: Ocak 1 – o ayın sonu."""
    end = on.replace(day=1) - timedelta(days=1)
    return end.replace(month=1, day=1), end


def load_start(on: date, months: int = max(AVG_WINDOWS)) -> date:
    """Hesap için yüklenmesi gereken en eski hareket günü."""
    return min(window(on, months)[0], year_window(on)[0])


def _payee(t: FinTransaction) -> str:
    return " ".join((t.counterparty or t.description or "").lower().split())


def fixed_costs(
    txs: Iterable[FinTransaction],
    fx: FxTable,
    scope: Sequence[str],
    on: date,
    months: int = AVG_MONTHS,
) -> FixedCosts:
    """Sabit gider kategorilerinin aylık ortalaması (kapsamdaki şirketler, şirketler arası hariç)."""
    start, end = window(on, months)
    year_start, year_end = year_window(on)
    year_months = year_end.month
    total: dict[str, Decimal] = {}
    payees: dict[str, dict[str, Decimal]] = {}
    payee_months: dict[str, set[int]] = {}
    for t in txs:
        cat = t.category_id
        if cat not in FIXED_CATEGORIES or t.company_id not in scope or t.counterparty_company_id is not None:
            continue
        a, b = (year_start, year_end) if cat in YEAR_AVG else (start, end)
        if not a <= t.booked_at <= b:
            continue
        who = _payee(t)
        if who in VARIABLE_PAYEES:
            continue
        usd = -fx.to_usd(t.amount, t.currency, t.booked_at)
        if cat in RECURRING_ONLY:
            payees.setdefault(cat, {})[who] = payees.get(cat, {}).get(who, ZERO) + usd
            payee_months.setdefault(f"{cat}|{who}", set()).add(t.booked_at.month)
        else:
            total[cat] = total.get(cat, ZERO) + usd
    for cat, by_payee in payees.items():
        need = months * RECURRING_SHARE
        total[cat] = sum((v for who, v in by_payee.items() if len(payee_months[f"{cat}|{who}"]) >= need), ZERO)

    def row(cat: str, v: Decimal) -> tuple[str, Decimal, str]:
        if cat in YEAR_AVG:
            return cat, v / year_months, f"{year_end.year} aylık ortalaması"
        return cat, v / months, "yalnız düzenli ödenenler" if cat in RECURRING_ONLY else ""

    rows = tuple(sorted((row(k, v) for k, v in total.items() if v > 0), key=lambda r: -r[1]))
    return FixedCosts(start, end, rows, sum((r[1] for r in rows), ZERO), months)


def prudent_fixed_costs(
    txs: Iterable[FinTransaction], fx: FxTable, scope: Sequence[str], on: date
) -> FixedCosts:
    """AVG_WINDOWS pencerelerinden aylık sabit gideri en yüksek olanı (eşitlikte kısa pencere)."""
    txs = list(txs)
    options = [fixed_costs(txs, fx, scope, on, m) for m in AVG_WINDOWS]
    return max(options, key=lambda f: (f.monthly, -f.months))


@dataclass(frozen=True)
class Buckets:
    """Net nakdin katmanları: işletme (KV borç karşılığı) + yedek + değerlendirilebilir + riske edilebilir."""

    operating: Decimal  # vadesizde kalır: satıcı / üretici / vergi / maaş
    reserve_held: Decimal  # yedeğin bugün karşılanan kısmı
    reserve_gap: Decimal  # yedeğin eksiği
    invest: Decimal  # fon / tahvil: 1 yıldan uzun dokunulmayacak
    risk: Decimal  # hisse, girişim, yeni iş denemesi


def buckets(r: Reserve) -> Buckets:
    net = r.cash - r.account_debt
    other = r.current_debt - r.account_debt
    held = min(max(r.free, ZERO), r.reserve)
    extra = max(r.distributable, ZERO)
    risk = extra * RISK_SHARE
    return Buckets(min(max(net, ZERO), other), held, r.reserve - held, extra - risk, risk)


def reserve(
    sheet: BalanceSheet, monthly_fixed: Decimal, months: int = RESERVE_MONTHS, account_debt: Decimal = ZERO
) -> Reserve:
    cash = next((g.usd for g in sheet.sections["current_assets"].groups if g.name == CASH), ZERO)
    debt = sheet.sections["current_liabilities"].usd
    free = cash - debt
    need = monthly_fixed * months
    covered = None if monthly_fixed <= 0 else max(free, ZERO) / monthly_fixed
    return Reserve(cash, account_debt, debt, free, need, free - need, covered)

