"""LLC: satıcı cüzdanları, üretici bakiyeleri ve vergi senaryoları.

Rexven LLC'nin kasasındaki paranın bir kısmı kendisinin değildir:
- Satıcı cüzdanları: satıcıların Wise / Mercury / Stripe ile yüklediği,
  henüz harcanmamış para. Açıklamada müşteri numarası 'REX-<no>' geçer.
- Üretici bakiyeleri: üreticilere ödenecek tutar (negatifse verilen avans).
Her ikisi de şimdilik elle girilir.

ABD vergisi varlık üzerinden değil yılın kârı üzerinden alınır. LLC nakit
esasıyla beyan eder: gelir tahsil edildiğinde, gider ödendiğinde vergiye girer.
Kâr nakit esası net varlığın değişiminden çıkarılır: net varlık = hesaplar +
girişimci alacakları − satıcı cüzdanları − ödenmemiş geçen yıl vergisi; kâr =
bugünkü − yıl başı net varlık + kâr dağıtımı − konulan sermaye. Satıcı cüzdanı
alınan avanstır: yüklenen para kâr değildir, yalnız harcandıkça kâra döner.
Ödenmemiş üretici borcu ve tahsil edilmemiş Clemta komisyonu (tahakkuk)
matraha girmez; bilançoda ayrıca gösterilir.

Yıl başı net varlık elle girilmediyse hesaplardan çıkarılır: 1 Ocak bakiyesi
= güncel bakiye − yıl içindeki hareketler. Yıl içinde IRS'e ödenen vergi
geçen yılın vergisidir: 1 Ocak'ta borçtur, bu yılın kârını düşürmez.
Ortaklara operating agreement ile ödenen guaranteed payment gider olduğundan
net varlığı zaten düşürür, geri eklenmez. Senaryolar aynı kârı farklı
yapılarda vergiler (ortaklık / C-Corp).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from pusula.db.models import FinAccount, FinTaxSettings, FinTransaction, FinWallet
from pusula.finance.clemta import COMPANY as CLEMTA_COMPANY
from pusula.finance.clemta import Book
from pusula.finance.fx import FxTable
from pusula.finance.loans import LoanEntry, open_usd

ZERO = Decimal("0")
# Satıcı cüzdanı LLC'de (USD: Wise / Mercury / Stripe) ve TR'de (TL: KuveytTürk
# cüzdan hesabına 'REX-<üye no>' açıklamalı havale); GmbH'de 'REX' sınıflanmaz.
WALLET_COMPANIES = ("llc", "tr")
WALLET_CATEGORY = "cuzdan"
# Satıcıya cüzdan parasının geri gönderilmesi (yüklemenin tersi)
WALLET_REFUND_CATEGORY = "cuzdan_iade"
# 'REX-158115', 'Rex 49980', 'REX64976'; 'Rexven' eşleşmez (harften sonra rakam gerekir).
# Mercury notu isme yapışık yazar: 'via mercury.comREX-159943', 'MSZE LLCREX-177509'.
_REF = re.compile(r"(?:(?<![a-z0-9])|(?<=\.com)|(?<=llc))rex[^a-z0-9]{0,3}(\d+)", re.I)
# 'Rex-' ile başlayan açıklama her zaman cüzdan yüklemesi ('REX-Müşteri No136984')
_PREFIX = re.compile(r"^\s*rex\s*-", re.I)
_DIGITS = re.compile(r"\d+")


def wallet_ref(text: str | None) -> str | None:
    """Açıklamadaki satıcı müşteri numarası ('REX-158115'), yoksa None."""
    if not text:
        return None
    match = _REF.search(text)
    if match:
        return f"REX-{int(match.group(1))}"
    digits = _DIGITS.search(text) if _PREFIX.match(text) else None
    return f"REX-{int(digits.group())}" if digits else None


def is_wallet_deposit(tx: FinTransaction) -> bool:
    """Otomatik 'cüzdan yüklemesi' adayı: REX referanslı veya 'Rex-' ile başlayan giriş.

    Kullanıcının düzelttiği, şirketler arası işaretli veya elle verilmiş
    kategorisi olan hareket değişmez (kuralla verilmiş kategori değişebilir).
    """
    if tx.company_id not in WALLET_COMPANIES:
        return False
    if tx.amount <= 0 or tx.user_edited_at is not None or tx.counterparty_company_id:
        return False
    if tx.category_id is not None and tx.category_rule_id is None:
        return False
    if tx.category_id == WALLET_CATEGORY:
        return False
    return wallet_ref(tx.description) is not None or bool(_PREFIX.match(tx.description or ""))


# --- yüklemeler -------------------------------------------------------------------


@dataclass
class Channel:
    account_id: int
    name: str
    usd: Decimal = ZERO
    count: int = 0


@dataclass
class Customer:
    ref: str
    name: str
    usd: Decimal = ZERO
    count: int = 0
    last: date | None = None


@dataclass
class Deposits:
    usd: Decimal = ZERO
    count: int = 0
    refunds_usd: Decimal = ZERO  # cüzdan iadesi + cüzdan kategorisindeki çıkışlar (chargeback)
    without_ref: int = 0  # referanssız yükleme (Stripe vb.)
    channels: list[Channel] = field(default_factory=list)
    customers: list[Customer] = field(default_factory=list)


def deposits(
    txs: Iterable[FinTransaction], accounts: Sequence[FinAccount], fx: FxTable
) -> Deposits:
    """Cüzdan kategorisindeki hareketler: kanal ve müşteri kırılımı (USD, işlem günü kuru)."""
    names = {a.id: a.name for a in accounts}
    out = Deposits()
    channels: dict[int, Channel] = {}
    customers: dict[str, Customer] = {}
    for tx in txs:
        if tx.category_id not in (WALLET_CATEGORY, WALLET_REFUND_CATEGORY):
            continue
        usd = fx.to_usd(tx.amount, tx.currency, tx.booked_at)
        if tx.amount < 0 or tx.category_id == WALLET_REFUND_CATEGORY:
            out.refunds_usd -= usd
            continue
        out.usd += usd
        out.count += 1
        channel = channels.setdefault(tx.account_id, Channel(tx.account_id, names.get(tx.account_id, "")))
        channel.usd += usd
        channel.count += 1
        ref = wallet_ref(tx.description)
        if ref is None:
            out.without_ref += 1
            continue
        customer = customers.setdefault(ref, Customer(ref, (tx.counterparty or "").strip()))
        customer.usd += usd
        customer.count += 1
        if customer.last is None or tx.booked_at > customer.last:
            customer.last = tx.booked_at
            customer.name = (tx.counterparty or customer.name).strip()
    out.channels = sorted(channels.values(), key=lambda c: c.usd, reverse=True)
    out.customers = sorted(customers.values(), key=lambda c: c.usd, reverse=True)
    return out


# --- kâr ---------------------------------------------------------------------------

PARTNER_CATEGORY = "ortak"
CONTRACTOR_CATEGORY = "yuklenici"
CENT = Decimal("0.01")


# Gelir / kurumlar vergisi ödemeleri (ABD IRS, TR kurumlar ve geçici, DE KöSt)
TAX_CATEGORY = "kurumlar"
# Yıl başı bakiyesi hareketlerden çıkarılır; şirketin kayıtları yılın ilk
# haftasından sonra başlıyorsa geçmiş eksiktir, otomatik değer verilmez.
HISTORY_GRACE_DAYS = 7


@dataclass(frozen=True)
class NetAssets:
    cash_usd: Decimal  # aktif hesap bakiyeleri (negatif bakiye düşer)
    seller_usd: Decimal  # satıcı cüzdanları (alınan avans)
    producer_usd: Decimal  # üretici bakiyeleri (avans negatif)
    prior_tax_usd: Decimal = ZERO  # geçen yılın henüz ödenmemiş vergisi
    loans_usd: Decimal = ZERO  # girişimci alacakları: para gelmeden cüzdana yüklenen borç
    affiliate_usd: Decimal = ZERO  # tahakkuk edip henüz ödenmemiş Clemta komisyonu

    @property
    def net(self) -> Decimal:
        """Nakit esası net varlık (vergi matrahının tabanı).

        Girişimci alacağı satıcı cüzdanında parası gelmemiş bakiyeyi dengeler.
        Üretici bakiyesi ve Clemta alacağı tahakkuktur: ödenince / tahsil
        edilince nakitten girer, burada sayılmaz.
        """
        return self.cash_usd + self.loans_usd - self.seller_usd - self.prior_tax_usd


def balance_on(account: FinAccount, txs: Iterable[FinTransaction], day: date) -> Decimal:
    """Hesabın 'day' günü sonundaki bakiyesi: güncel bakiye − sonraki hareketler.

    txs 'day'den sonraki tüm hareketleri içermeli.
    """
    later = sum((t.amount for t in txs if t.account_id == account.id and t.booked_at > day), ZERO)
    return account.current_balance - later


def wallets_on(wallets: Iterable[FinWallet], company_id: str, day: date | None = None) -> list[FinWallet]:
    """(tür, ad) başına 'day'e kadar girilmiş en son bakiye; day None ise en son.

    Aynı cüzdan farklı tarihlerle birden çok kez girilebilir (ör. 1 Ocak ve bugün).
    """
    latest: dict[tuple[str, str], FinWallet] = {}
    for w in wallets:
        if w.company_id != company_id or not w.active or (day is not None and w.as_of > day):
            continue
        key = (w.kind, w.name.strip().lower())
        if key not in latest or w.as_of >= latest[key].as_of:
            latest[key] = w
    return list(latest.values())


def _wallet_totals(wallets: Iterable[FinWallet], fx: FxTable, day: date | None) -> tuple[Decimal, Decimal]:
    seller = producer = ZERO
    for w in wallets:
        if w.kind == "seller":
            seller += fx.to_usd(w.balance, w.currency, day)
        else:
            producer += fx.to_usd(w.balance, w.currency, day)
    return seller, producer


def prior_tax_unpaid(txs: Iterable[FinTransaction], company_id: str, fx: FxTable, day: date) -> Decimal:
    """'day' sonunda ödenmemiş geçen yıl vergisi (USD).

    'day'den sonra, aynı takvim yılı içinde ('day' 31 Aralık ise gelecek yıl)
    IRS'e yapılan ödemeler: yıl içindeki tüm 'kurumlar' çıkışları geçen yılın
    vergisi sayılır.
    """
    year = day.year + 1 if (day.month, day.day) == (12, 31) else day.year
    return -sum(
        (
            fx.to_usd(t.amount, t.currency, t.booked_at)
            for t in txs
            if t.company_id == company_id
            and t.category_id == TAX_CATEGORY
            and t.booked_at.year == year
            and t.booked_at > day
        ),
        ZERO,
    )


def net_assets(
    company_id: str,
    accounts: Iterable[FinAccount],
    wallets: Iterable[FinWallet],
    fx: FxTable,
    *,
    txs: Sequence[FinTransaction] = (),
    day: date | None = None,
    loans: Iterable[LoanEntry] = (),
    affiliate: Book | None = None,
) -> NetAssets:
    """Net varlık (USD). day None: güncel bakiyeler ve son kur. day verilirse o
    günün sonundaki bakiye (hareketlerden geri hesap), o günün kuru, o güne
    kadar girilmiş cüzdanlar, o gün ödenmemiş geçen yıl vergisi ve o gün açık
    girişimci alacakları (satıcı cüzdanındaki borç bakiyesini dengeler) ve tahsil edilmemiş Clemta komisyonu.
    """
    cash = ZERO
    for a in accounts:
        if a.company_id != company_id or not a.active:
            continue
        balance = a.current_balance if day is None else balance_on(a, txs, day)
        cash += fx.to_usd(balance, a.currency, day)
    seller, producer = _wallet_totals(wallets_on(wallets, company_id, day), fx, day)
    prior = ZERO if day is None else prior_tax_unpaid(txs, company_id, fx, day)
    loan_usd, _ = open_usd(loans, company_id, fx, day)
    aff = affiliate.open_on(day) if affiliate is not None and company_id == CLEMTA_COMPANY else ZERO
    return NetAssets(cash, seller, producer, prior, loan_usd, aff)


@dataclass(frozen=True)
class YearStart:
    net: Decimal
    source: str  # manual | auto
    assets: NetAssets | None  # otomatik hesapta kırılım
    history_from: date | None  # şirketin yıl içindeki ilk hareketi


def year_start(
    company_id: str,
    year: int,
    settings: FinTaxSettings,
    accounts: Sequence[FinAccount],
    wallets: Sequence[FinWallet],
    txs: Sequence[FinTransaction],
    fx: FxTable,
    loans: Iterable[LoanEntry] = (),
    affiliate: Book | None = None,
) -> YearStart | None:
    """1 Ocak net varlığı: elle girilen, yoksa hesaplardan geri hesap.

    txs yıl başından bugüne tüm hareketleri içermeli. Kayıtlar yılın ilk
    haftasından sonra başlıyorsa (geçmiş eksik) ve elle girilmemişse None.
    Hesaplar 31 Aralık gün sonuyla, cüzdanlar 1 Ocak'a kadar girilenle.
    """
    first = date(year, 1, 1)
    history = min((t.booked_at for t in txs if t.company_id == company_id and t.booked_at >= first), default=None)
    if settings.year_start_net_assets is not None:
        return YearStart(settings.year_start_net_assets, "manual", None, history)
    if history is None or (history - first).days > HISTORY_GRACE_DAYS:
        return None
    base = net_assets(company_id, accounts, (), fx, txs=txs, day=first - timedelta(days=1), loans=loans, affiliate=affiliate)
    seller, producer = _wallet_totals(wallets_on(wallets, company_id, first), fx, first)
    assets = NetAssets(base.cash_usd, seller, producer, base.prior_tax_usd, base.loans_usd, base.affiliate_usd)
    return YearStart(assets.net, "auto", assets, history)


def outflow_total(
    txs: Iterable[FinTransaction], company_id: str, category: str, since: date, fx: FxTable
) -> Decimal:
    """Kategorinin net çıkışı (USD, pozitif); iade girişleri düşer."""
    return -sum(
        (
            fx.to_usd(t.amount, t.currency, t.booked_at)
            for t in txs
            if t.company_id == company_id and t.category_id == category and t.booked_at >= since
        ),
        ZERO,
    )


@dataclass(frozen=True)
class Profit:
    ytd: Decimal  # yıl başından bugüne
    projected: Decimal  # yıl sonu tahmini (geçen gün oranıyla)
    elapsed_days: int


def profit(net_now: Decimal, start_net: Decimal | None, settings: FinTaxSettings, today: date) -> Profit | None:
    """Yıl başı net varlık bilinmiyorsa None."""
    if start_net is None:
        return None
    ytd = net_now - start_net + settings.distributions - settings.contributions
    start = date(today.year, 1, 1)
    elapsed = (today - start).days + 1
    year_days = (date(today.year + 1, 1, 1) - start).days
    return Profit(ytd, ytd * year_days / elapsed, elapsed)


# --- vergi ------------------------------------------------------------------------

# 2026 ABD gelir vergisi tarifesi (tek kişi, Rev. Proc. 2025-32). Yabancı ortak
# 1040-NR verir, standart indirim yoktur. Üst sınır USD; None = üstü.
BRACKETS_2026: tuple[tuple[Decimal | None, Decimal], ...] = (
    (Decimal("12400"), Decimal("0.10")),
    (Decimal("50400"), Decimal("0.12")),
    (Decimal("105700"), Decimal("0.22")),
    (Decimal("201775"), Decimal("0.24")),
    (Decimal("256225"), Decimal("0.32")),
    (Decimal("640600"), Decimal("0.35")),
    (None, Decimal("0.37")),
)
CORPORATE_RATE = Decimal("0.21")
# FDII (2026'dan itibaren, OBBBA): yurtdışı müşteriye hizmet kârına etkin oran.
FDII_RATE = Decimal("0.14")
# ABD–Türkiye anlaşması: kişi ortağa kâr payında kaynakta kesinti.
DIVIDEND_RATE = Decimal("0.20")
# §1446: ABD'de beyan edilen ortaklık kârında LLC, yabancı kişi ortak payının
# bu oranında çeyreklik peşin stopaj öder (8813 / 8804 / 8805).
WITHHOLDING_1446_RATE = Decimal("0.37")
STRUCTURE_LABEL = {"partnership": "LLC çok ortaklı", "ccorp": "C-Corp çok ortaklı"}


def individual_tax(income: Decimal) -> Decimal:
    tax = ZERO
    low = ZERO
    for top, rate in BRACKETS_2026:
        if income <= low:
            break
        upper = income if top is None else min(income, top)
        tax += (upper - low) * rate
        if top is None:
            break
        low = top
    return tax


@dataclass(frozen=True)
class PartnerTax:
    name: str
    share: Decimal
    income: Decimal  # ortaklık: kâr payı; C-Corp: dağıtılan kâr payı
    tax: Decimal  # ABD vergisi (ortaklık: 1040-NR; C-Corp: kâr payı stopajı)


@dataclass(frozen=True)
class Scenario:
    key: str  # bilançodaki yapı: partnership | ccorp
    title: str
    note: str
    tax: Decimal  # LLC'nin ödeyeceği ABD federal vergisi
    corporate: Decimal = ZERO  # C-Corp: kurumlar vergisi (FDII dahil)
    partners: tuple[PartnerTax, ...] = ()


def partner_rows(settings: FinTaxSettings) -> list[tuple[str, Decimal]]:
    """Ortaklar + kimseye atanmamış kalan pay (toplam %100 değilse)."""
    rows = [(p.name, p.share) for p in settings.partners if p.share > 0]
    rest = Decimal("1") - sum((s for _, s in rows), ZERO)
    if rest > Decimal("0.0001"):
        rows.append(("Atanmamış pay", rest))
    return rows


def _pct(value: Decimal) -> str:
    return f"%{(value * 100).quantize(Decimal('1'))}"


def corporate_tax(profit_usd: Decimal, foreign_share: Decimal) -> Decimal:
    """C-Corp kurumlar vergisi: yurtdışı müşteri payına FDII %14, kalanına %21."""
    p = max(profit_usd, ZERO)
    return p * foreign_share * FDII_RATE + p * (1 - foreign_share) * CORPORATE_RATE


def scenarios(base_profit: Decimal, settings: FinTaxSettings, foreign_share: Decimal) -> list[Scenario]:
    """Aynı kârın iki yapıdaki ABD federal vergisi, LLC tarafından. Kâr ≤ 0 ise vergi 0.

    LLC çok ortaklı: şirket vergi ödemez, kâr ABD'de beyan edilir; her ortak
    payı kadar 1040-NR verir (kademeli %10–37). Vergi ABD'de ödenir.
    C-Corp çok ortaklı: ABD şirketi olarak dünya kârı üzerinden kurumlar
    vergisi (ofisin yeri fark etmez); dağıtılan kâr payından anlaşma oranında stopaj.
    """
    p = max(base_profit, ZERO)
    rows = partner_rows(settings)
    partners = tuple(
        PartnerTax(name, share, (p * share).quantize(CENT), individual_tax(p * share).quantize(CENT))
        for name, share in rows
    )
    corp = corporate_tax(p, foreign_share).quantize(CENT)
    paid_out = (p - corp) * settings.dividend_ratio
    holders = tuple(
        PartnerTax(name, share, (paid_out * share).quantize(CENT), (paid_out * share * DIVIDEND_RATE).quantize(CENT))
        for name, share in rows
    ) if paid_out > 0 else ()
    return [
        Scenario(
            "partnership",
            "LLC · çok ortaklı (ortaklık)",
            "şirket vergisi yok, kâr ABD'de beyan edilir: LLC 1065 + K-1, her ortak payı kadar 1040-NR, kademeli %10–37",
            sum((r.tax for r in partners), ZERO),
            ZERO,
            partners,
        ),
        Scenario(
            "ccorp",
            "C-Corp · çok ortaklı",
            f"ofisin yeri fark etmez, kurumlar vergisi: yurtdışı müşteri payı {_pct(foreign_share)} → %14 (FDII), kalanı %21"
            + (
                f"; vergi sonrası kârın {_pct(settings.dividend_ratio)}'i dağıtılır, "
                f"%{int(DIVIDEND_RATE * 100)} kâr payı stopajı"
                if settings.dividend_ratio > 0
                else "; kâr dağıtılmaz"
            ),
            corp + sum((r.tax for r in holders), ZERO),
            corp,
            holders,
        ),
    ]


# Satıcı adı ABD şirketi gibi görünüyorsa (LLC, Inc, Corp) yurtiçi müşteri sayılır.
_US_ENTITY = re.compile(r"(?<![a-z0-9])(llc|l\.l\.c|inc|corp|corporation)(?![a-z0-9])", re.I)


def foreign_share_estimate(dep: Deposits) -> Decimal | None:
    """REX numaralı yüklemelerde ABD şirketi görünmeyen satıcıların tutar payı (FDII tahmini)."""
    total = sum((c.usd for c in dep.customers), ZERO)
    if total <= 0:
        return None
    foreign = sum((c.usd for c in dep.customers if not _US_ENTITY.search(c.name)), ZERO)
    return (foreign / total).quantize(Decimal("0.0001"))


def structure_tax(base_profit: Decimal, settings: FinTaxSettings, foreign_share: Decimal) -> Decimal:
    """Şirketin bugünkü yapısına göre tahmini vergi (bilanço satırı)."""
    return next(s.tax for s in scenarios(base_profit, settings, foreign_share) if s.key == settings.structure)


# --- yapı önerisi ------------------------------------------------------------------
# C-Corp'a geçiş ancak kâr şirkette kalırken bu kadar vergi kazandırıyorsa önerilir
# (1120 + 5472 beyanı, eyalet ve muhasebe maliyeti karşılığı).
SWITCH_MIN_SAVING = Decimal("25000")
# Yabancı ortak bu payın üstündeyse C-Corp her yıl 5472 verir (eksikse 25.000 $ ceza).
FORM_5472_SHARE = Decimal("0.25")
# Form 8832: seçim en fazla 75 gün geriye işletilebilir.
ELECTION_BACK_DAYS = 75


@dataclass(frozen=True)
class Advice:
    tone: str  # oneri | dikkat | bilgi
    title: str
    text: str


def _usd(value: Decimal) -> str:
    return f"{value.quantize(Decimal('1')):,} $".replace(",", ".")


def _structure_taxes(p: Decimal, settings: FinTaxSettings, foreign: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """(ortaklık, C-Corp kâr şirkette, C-Corp vergi sonrası kârın tamamı dağıtılırsa)."""
    partnership = next(s.tax for s in scenarios(p, settings, foreign) if s.key == "partnership")
    corp = corporate_tax(p, foreign).quantize(CENT)
    return partnership, corp, corp + (max(p, ZERO) - corp) * DIVIDEND_RATE


def switch_profit(settings: FinTaxSettings, foreign: Decimal, step: Decimal = Decimal("10000")) -> Decimal | None:
    """Kâr şirkette kalırken C-Corp'un SWITCH_MIN_SAVING kazandırdığı en düşük yıllık kâr."""
    p = step
    while p <= Decimal("10000000"):
        partnership, corp, _ = _structure_taxes(p, settings, foreign)
        if partnership - corp >= SWITCH_MIN_SAVING:
            return p
        p += step
    return None


def structure_advice(
    projected: Decimal,
    settings: FinTaxSettings,
    foreign: Decimal,
    partners_paid: Decimal,
    irs_paid: Decimal,
    today: date,
) -> list[Advice]:
    """Bu yıl ve gelecek yıl için LLC (ortaklık) / C-Corp önerisi. Yalnız ABD federal vergisi."""
    year = today.year
    partnership, corp, corp_paid_out = _structure_taxes(projected, settings, foreign)
    retained = partnership - corp
    distributing = partners_paid > 0 or settings.dividend_ratio > 0
    out: list[Advice] = []

    late = today > date(year, 1, 1) + timedelta(days=ELECTION_BACK_DAYS - 1)
    if retained >= SWITCH_MIN_SAVING and not distributing and not late:
        out.append(Advice(
            "oneri", f"{year}: C-Corp seçimi değerlendirilmeli",
            f"Kâr şirkette kalırsa C-Corp yılda yaklaşık {_usd(retained)} daha az vergi demek "
            f"(ortaklık {_usd(partnership)}, C-Corp {_usd(corp)}).",
        ))
    else:
        reasons = []
        if projected <= 0:
            reasons.append(
                f"yıl sonu tahmini kâr şu an {_usd(projected)}: vergi doğmuyor, yapı değiştirmenin getirisi yok"
            )
        elif retained < SWITCH_MIN_SAVING:
            reasons.append(
                f"kâr şirkette kalsa bile fark küçük: ortaklık {_usd(partnership)}, C-Corp {_usd(corp)}"
                + (f" ({_usd(retained)} kazanç)" if retained > 0 else "")
            )
        if distributing:
            reasons.append(
                f"ortaklara düzenli ödeme var; C-Corp'ta dağıtılan kâr ikinci kez vergilenir"
                + (f" (tamamı dağıtılırsa {_usd(corp_paid_out)})" if corp_paid_out > 0 else "")
            )
        if late:
            reasons.append("1 Ocak'tan geçerli C-Corp seçimi için süre geçti, ancak IRS'ten geç seçim izniyle olur")
        out.append(Advice("oneri", f"{year}: LLC'de kalın", " ".join(r[0].upper() + r[1:] + "." for r in reasons)))

    deadline = date(year + 1, 1, 1) + timedelta(days=ELECTION_BACK_DAYS - 1)
    threshold = switch_profit(settings, foreign)
    nxt = (
        f"Kâr şirkette kalıp büyümeye harcanacaksa C-Corp yaklaşık {_usd(threshold)} yıllık kârdan itibaren "
        f"{_usd(SWITCH_MIN_SAVING)}+ kazandırır. "
        if threshold
        else ""
    )
    out.append(Advice(
        "bilgi", f"{year + 1} için",
        nxt + f"Yatırımcı alınacaksa ya da ABD'de çalışan veya depo açılacaksa da gündeme gelir. "
        f"{year + 1} başından geçerli olması için Form 8832 en geç {deadline:%d.%m.%Y} tarihine kadar verilmeli.",
    ))

    if settings.structure == "partnership" and partnership > 0:
        out.append(Advice(
            "dikkat", "Peşin stopaj (§1446)",
            f"Kâr ABD'de beyan edildiği için LLC, yabancı ortakların payı üzerinden yıl içinde %{int(WITHHOLDING_1446_RATE * 100)} "
            f"peşin stopaj öder (15 Nisan, Haziran, Eylül, Aralık; Form 8813). Bu yıl yaklaşık "
            f"{_usd(max(projected, ZERO) * WITHHOLDING_1446_RATE)}; nihai vergiyi ({_usd(partnership)}) aşan kısım ortaklara "
            f"1040-NR ile iade edilir. Ödenmezse ceza ve faiz doğar. Muhasebeciyle teyit edin.",
        ))
    big = [p.name for p in settings.partners if p.share >= FORM_5472_SHARE]
    if big:
        out.append(Advice(
            "bilgi", "C-Corp'un ek yükü",
            f"Ayrı kurumlar vergisi beyannamesi (1120) ve %25'in üstündeki yabancı ortak için her yıl 5472 "
            f"({', '.join(n.title() for n in big)}); eksik 5472'nin cezası 25.000 $'dan başlar.",
        ))
    return out
