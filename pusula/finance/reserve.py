"""Fazla nakit (eski adı dağıtılabilir nakit): kasadaki para − kısa vadeli borçlar − önümüzdeki 6 ayın sabit gideri.

Kısa vadeli borçlar bilançodan gelir; satıcı cüzdanları (alınan avans),
üretici bakiyeleri (ticari borç), tahmini vergi, birikmiş maaş ve kart
borçları zaten bu bölümdedir.

Yedek ileriye dönüktür: önümüzdeki RESERVE_MONTHS ayın (gelecek aydan
başlar; bu ayın maaşı birikmiş maaş olarak borçta) her biri ayrı hesaplanır.
- Personel (maaş, SGK, stopaj, yüklenici, ortak, yan hak): bankadan ödenenin
  yılın tam aylarındaki aylık ortalaması (Ocak'ta geçen yılın 12 ayı); banka
  kaydı yoksa Personel listesinin işveren maliyeti. Maaş pusulasının planı
  onaylıysa plan yılının aylarında ortalama planın artış oranıyla büyür (yalnız
  plan yılı henüz gelmemişken). Liste bankadan çok saparsa uyarı verilir.
- Diğer sabit giderler: son biten ayın gerçekleşeni, karşı taraf bazında.
  Yılda / üç ayda bir ödenenler son 12 aya yayılır (toplam / 12); düzenli
  ödenip son 3 ayda hiç ödenmeyen iptal sayılır. Danışmanlıkta yalnız düzenli
  ödenenler girer. Reklam satışı sürdürmenin tabanı: yılın tam aylarının
  ortalaması.
Kargo, üretici ve vergi sabit sayılmaz: ilk ikisi satışla birlikte durur,
vergi bilançoda borç olarak durur.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pusula.db.models import FinTransaction
from pusula.finance.fx import FxTable
from pusula.finance.snapshot import CASH, BalanceSheet

ZERO = Decimal("0")
RESERVE_MONTHS = 6
FIXED_CATEGORIES = (
    "maas",
    "sgk",
    "stopaj",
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
# Personel kategorileri: bankadan yılın aylık ortalaması
PAYROLL_CATEGORIES = frozenset({"maas", "sgk", "stopaj", "ortak", "yuklenici", "personel_yan"})
PAYROLL_KEY = "personel"
# Personel listesi banka ortalamasından bu oranda saparsa uyarı
PAYROLL_TOLERANCE = Decimal("0.15")
# Yedeğe girmeyen çıkış kategorileri. Her 'out' kategorisi ya FIXED_CATEGORIES'te
# ya burada olmalı (test denetler): yeni kategori eklenince karar verilir.
VARIABLE_CATEGORIES = (
    "uretici",  # satışla birlikte durur
    "kargo",
    "vergi",  # diğer vergi ve harçlar: düzensiz
    "kdv1",  # satışla birlikte; bilançoda ödenecek vergi
    "kdv2",
    "kurumlar",  # bilançoda ödenecek vergi olarak borçta
    "hizmet_iade",
    "cuzdan_iade",
    "personel_avans",  # geri alınacak avans
    "kredi_karti",  # kart borcu bilançoda; harcama dökümü yok
    "diger_cik",
    "yemek",
    "seyahat",
    "demirbas",
)
# Fazla nakdin riske edilebilecek payı; kalanı değerlendirilir (fon / tahvil).
# Genel kural: kaybı şirketi etkilemeyecek tutar, fazla nakdin en fazla beşte biri.
RISK_SHARE = Decimal("0.2")
# Yılın tam aylarının ortalamasıyla girenler (aydan aya dalgalı)
YEAR_AVG = frozenset({"reklam"})
# Yalnız düzenli (aylık) ödenen karşı tarafların sayıldığı kategoriler
RECURRING_ONLY = frozenset({"danismanlik"})
# Düzenli görünse de sabit sayılmayan karşı taraflar (yedeğe girmez).
# Sky Accounting: bize gelir geldikçe onlara ödenir. Startup Law: proje / dava
# bazlı hukuk ödemeleri, rutin değil (kullanıcı kararı).
VARIABLE_PAYEES = frozenset({"sky accounting and consulting llc", "startup law consultancy, inc"})
# Bu kadar ay geriye bakılır: 12 aylık yayma + geçen yılın aynı ayı (yıllık ödeme)
LOOKBACK_MONTHS = 13


@dataclass(frozen=True)
class Payroll:
    """Personel listesinin aylık işveren maliyeti (USD) ve onaylı plan."""

    now: Decimal
    planned: Decimal  # plan yılının maliyeti (onaysızsa bilgi için)
    plan_from: date  # plan yılının 1 Ocak'ı
    approved: bool


@dataclass(frozen=True)
class FixedCosts:
    start: date  # ilk öngörülen ay
    end: date  # son öngörülen ayın son günü
    rows: tuple[tuple[str, Decimal, str], ...]  # (kategori, aylık ortalama USD, not), büyükten küçüğe
    monthly: Decimal  # öngörülen ayların ortalaması
    months: tuple[tuple[date, Decimal], ...] = ()  # ay ay toplam
    basis_start: date | None = None  # diğer giderlerin baz ayı (son biten ay)
    basis_end: date | None = None
    payroll: Payroll | None = None
    payroll_bank: Decimal | None = None  # bankadan personel ödemesi, yılın tam aylarının aylık ortalaması
    payroll_months: int = 0  # ortalamanın ay sayısı
    plan_applied: bool = False

    @property
    def total(self) -> Decimal:
        return sum((v for _, v in self.months), ZERO)


@dataclass(frozen=True)
class Reserve:
    cash: Decimal  # brüt: artı bakiyeli banka / fintech / ödeme hesapları
    account_debt: Decimal  # eksi bakiyeli hesaplar (kredi kartı); Genel'deki net nakit = cash − bu
    current_debt: Decimal  # tüm KV borç (account_debt dahil)
    free: Decimal  # nakit − KV borç
    reserve: Decimal  # önümüzdeki RESERVE_MONTHS ayın sabit gideri
    distributable: Decimal  # serbest − yedek (eksiyse yedek eksik)
    months_covered: Decimal | None  # serbest nakit kaç aylık sabit gideri karşılar


def window(on: date, months: int = 1) -> tuple[date, date]:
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


def load_start(on: date) -> date:
    """Hesap için yüklenmesi gereken en eski hareket günü."""
    return min(window(on, LOOKBACK_MONTHS)[0], year_window(on)[0])


def next_months(on: date, n: int = RESERVE_MONTHS) -> list[date]:
    """`on` ayından sonraki n ayın ilk günleri."""
    out, d = [], on.replace(day=1)
    for _ in range(n):
        d = (d + timedelta(days=32)).replace(day=1)
        out.append(d)
    return out


def _payee(t: FinTransaction) -> str:
    return " ".join((t.counterparty or t.description or "").lower().split())


def _mi(d: date) -> int:
    return d.year * 12 + d.month


def other_costs(
    txs: Iterable[FinTransaction], fx: FxTable, scope: Sequence[str], on: date
) -> list[tuple[str, Decimal, str]]:
    """Personel dışı sabit giderlerin aylık tutarı: (kategori, USD, not)."""
    last = _mi(window(on)[0])
    year_start, year_end = year_window(on)
    by: dict[tuple[str, str], dict[int, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    year: dict[str, Decimal] = defaultdict(Decimal)
    for t in txs:
        cat = t.category_id
        if (
            cat not in FIXED_CATEGORIES
            or cat in PAYROLL_CATEGORIES
            or t.company_id not in scope
            or t.counterparty_company_id is not None
        ):
            continue
        usd = -fx.to_usd(t.amount, t.currency, t.booked_at)
        if cat in YEAR_AVG:
            if year_start <= t.booked_at <= year_end:
                year[cat] += usd
            continue
        who = _payee(t)
        if who in VARIABLE_PAYEES or not last - LOOKBACK_MONTHS < _mi(t.booked_at) <= last:
            continue
        by[(cat, who)][_mi(t.booked_at)] += usd

    total: dict[str, Decimal] = defaultdict(Decimal)
    for (cat, _), paid in by.items():
        months = {m for m, v in paid.items() if v > 0}
        n12 = sum(1 for m in months if m > last - 12)
        recent = bool(months & {last - 1, last - 2})
        if last in months and recent:
            amount = paid[last]  # aylık: biten ayın tutarı
        elif cat in RECURRING_ONLY:
            continue  # tek seferlik / düzensiz danışmanlık girmez
        elif last in months and n12 == 1:
            # geçen yıl aynı ay da ödendiyse yıllık (yayılır), değilse yeni başlayan aylık
            amount = paid[last] / 12 if (last - 12) in months else paid[last]
        elif n12 >= 3 and not months & {last, last - 1, last - 2}:
            continue  # düzenliydi, son 3 ayda yok: iptal
        else:
            amount = sum((v for m, v in paid.items() if m > last - 12), ZERO) / 12  # üç aylık / yıllık: yayılır
        total[cat] += amount

    rows = [(cat, v, "") for cat, v in total.items() if v > 0]
    rows += [(cat, v / year_end.month, f"{year_end.year} aylık ortalaması") for cat, v in year.items() if v > 0]
    for i, (cat, v, note) in enumerate(rows):
        if cat in RECURRING_ONLY:
            rows[i] = (cat, v, "yalnız düzenli ödenenler")
    return rows


def _payroll_view(conn: Any, scope: Sequence[str], on: date) -> dict[str, Any]:
    from pusula.finance import compass, payroll
    from pusula.finance.fx import load_fx

    payroll.ensure_schema(conn)
    compass.ensure_schema(conn)
    lines = payroll.load_payroll(conn, on)
    return compass.compass_view(
        lines, compass.load_history(conn), compass.load_plan(conn), load_fx(conn, compass.FX_SINCE), list(scope), on
    )


def payroll_by_company(conn: Any, scope: Sequence[str], on: date) -> dict[str, Decimal]:
    """Personel listesinin bugünkü aylık işveren maliyeti, şirket başına (USD)."""
    return {c["company_id"]: Decimal(str(c["cost_usd"])) for c in _payroll_view(conn, scope, on)["companies"]}


def payroll_forecast(conn: Any, scope: Sequence[str], on: date) -> Payroll:
    """Personel listesinin bugünkü ve plan yılı işveren maliyeti (kapsamdaki şirketler), plan onayı."""
    from pusula.finance import compass

    view = _payroll_view(conn, scope, on)
    now = Decimal(str(sum(c["cost_usd"] for c in view["companies"])))
    # Plan yılı başladıysa satırlar zaten o yılın maaşları; zam ikinci kez uygulanmaz.
    started = on >= date(compass.PLAN_YEAR, 1, 1)
    return Payroll(
        now=now,
        planned=now if started else Decimal(str(sum(c["cost27_usd"] for c in view["companies"]))),
        plan_from=date(compass.PLAN_YEAR, 1, 1),
        approved=compass.load_approval(conn) is not None,
    )


def payroll_bank(txs: Iterable[FinTransaction], fx: FxTable, scope: Sequence[str], on: date) -> tuple[Decimal, int]:
    """Bankadan ödenen maaş, SGK, stopaj, yüklenici, ortak ve yan hak (USD): yılın tam aylarının
    aylık ortalaması ve ay sayısı."""
    a, b = year_window(on)
    total = -sum(
        (
            fx.to_usd(t.amount, t.currency, t.booked_at)
            for t in txs
            if t.category_id in PAYROLL_CATEGORIES
            and t.company_id in scope
            and t.counterparty_company_id is None
            and a <= t.booked_at <= b
        ),
        ZERO,
    )
    return total / b.month, b.month


def forward_costs(
    txs: Iterable[FinTransaction], fx: FxTable, scope: Sequence[str], on: date, payroll: Payroll
) -> FixedCosts:
    """Önümüzdeki RESERVE_MONTHS ayın sabit gideri, ay ay."""
    txs = list(txs)
    others = other_costs(txs, fx, scope, on)
    other_total = sum((v for _, v, _ in others), ZERO)
    months = next_months(on)
    bank, n = payroll_bank(txs, fx, scope, on)
    base = bank if bank > 0 else payroll.now
    # Plan yalnız henüz başlamamış yıl için: ortalama planın artış oranıyla büyür
    applied = payroll.approved and on < payroll.plan_from
    planned = base * payroll.planned / payroll.now if payroll.now > 0 else base
    pay = [planned if applied and m >= payroll.plan_from else base for m in months]
    detail = tuple((m, p + other_total) for m, p in zip(months, pay))
    pay_avg = sum(pay, ZERO) / len(months)
    note = f"bankadan ödenen, {year_window(on)[1].year} aylık ortalaması ({n} ay)" if bank > 0 else "Personel listesi"
    if any(m >= payroll.plan_from for m in months):
        if applied:
            note += f" · {payroll.plan_from.year} onaylı zamlarla"
        elif on < payroll.plan_from:
            note += f" · {payroll.plan_from.year} zammı onay bekliyor"
    rows = [(PAYROLL_KEY, pay_avg, note), *others]
    rows.sort(key=lambda r: -r[1])
    last_a, last_b = window(on)
    end = (months[-1] + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return FixedCosts(
        start=months[0],
        end=end,
        rows=tuple(rows),
        monthly=pay_avg + other_total,
        months=detail,
        basis_start=last_a,
        basis_end=last_b,
        payroll=payroll,
        payroll_bank=bank if bank > 0 else None,
        payroll_months=n,
        plan_applied=applied,
    )


def payroll_gap(fixed: FixedCosts) -> Decimal | None:
    """Banka ortalamasının Personel listesinden sapması (oran); tolerans içindeyse None."""
    if fixed.payroll is None or fixed.payroll_bank is None or fixed.payroll.now <= 0:
        return None
    gap = fixed.payroll_bank / fixed.payroll.now - 1
    return gap if abs(gap) > PAYROLL_TOLERANCE else None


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
