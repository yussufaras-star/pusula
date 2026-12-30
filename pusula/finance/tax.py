"""LLC: satıcı cüzdanları, üretici bakiyeleri ve vergi senaryoları.

Rexven LLC'nin kasasındaki paranın bir kısmı kendisinin değildir:
- Satıcı cüzdanları: satıcıların Wise / Mercury / Stripe ile yüklediği,
  henüz harcanmamış para. Açıklamada müşteri numarası 'REX-<no>' geçer.
- Üretici bakiyeleri: üreticilere ödenecek tutar (negatifse verilen avans).
Her ikisi de şimdilik elle girilir.

ABD vergisi varlık üzerinden değil yılın kârı üzerinden alınır. Kâr net
varlık değişiminden çıkarılır: net varlık = hesaplar − satıcı cüzdanları −
üretici bakiyeleri − ödenmemiş geçen yıl vergisi; kâr = bugünkü − yıl başı
net varlık + kâr dağıtımı − konulan sermaye. Satıcı cüzdanı alınan avanstır:
yüklenen para kâr değildir, yalnız harcandıkça (bakiye düştükçe) kâra döner.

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
        return self.cash_usd + self.loans_usd + self.affiliate_usd - self.seller_usd - self.producer_usd - self.prior_tax_usd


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

CORPORATE_RATE = Decimal("0.21")
# FDII (2026'dan itibaren, OBBBA): yurtdışı müşteriye hizmet kârına etkin oran.
FDII_RATE = Decimal("0.14")
# ABD–Türkiye anlaşması: kişi ortağa kâr payında kaynakta kesinti.
DIVIDEND_RATE = Decimal("0.20")
STRUCTURE_LABEL = {"partnership": "LLC çok ortaklı", "ccorp": "C-Corp çok ortaklı"}


@dataclass(frozen=True)
class PartnerTax:
    name: str
    share: Decimal
    income: Decimal  # ortaklık: kâr payı; C-Corp: dağıtılan kâr payı
    tax: Decimal  # ABD vergisi (C-Corp: kâr payı stopajı)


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

    LLC çok ortaklı: ortaklar Türkiye'de, ABD'de ofis, çalışan, depo ya da
    bağımlı acente yok. Kâr ABD faaliyetine bağlı (ECI) değil ve anlaşmaya göre
    ABD'de işyeri yok: ABD vergisi ve §1446 stopajı doğmaz, kâr ortakların
    Türkiye beyanına girer. LLC yalnız bilgi beyanı (1065 + K-1) verir.
    C-Corp çok ortaklı: ABD şirketi olarak dünya kârı üzerinden kurumlar
    vergisi (ofisin yeri fark etmez); dağıtılan kâr payından anlaşma oranında stopaj.
    """
    p = max(base_profit, ZERO)
    rows = partner_rows(settings)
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
            "ABD'de ofis, çalışan, acente yok: ABD vergisi ve stopaj doğmaz, kâr payı ortakların Türkiye beyanına girer; "
            "LLC yalnız 1065 + K-1 bilgi beyanı verir",
            ZERO,
            ZERO,
            tuple(PartnerTax(name, share, (p * share).quantize(CENT), ZERO) for name, share in rows),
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
# Yabancı ortak bu payın üstündeyse C-Corp her yıl 5472 verir (eksikse 25.000 $ ceza).
FORM_5472_SHARE = Decimal("0.25")
# Form 8832: seçim en fazla 75 gün geriye işletilebilir.
ELECTION_BACK_DAYS = 75
# Sınıflandırma seçimi değiştikten sonra 60 ay yeniden değiştirilemez.
ELECTION_LOCK_MONTHS = 60


@dataclass(frozen=True)
class Advice:
    tone: str  # oneri | dikkat | bilgi
    title: str
    text: str


def _usd(value: Decimal) -> str:
    return f"{value.quantize(Decimal('1')):,} $".replace(",", ".")


def structure_advice(
    projected: Decimal,
    settings: FinTaxSettings,
    foreign: Decimal,
    partners_paid: Decimal,
    irs_paid: Decimal,
    today: date,
) -> list[Advice]:
    """LLC çok ortaklı / C-Corp önerisi. Yalnız ABD federal vergisi; Türkiye tarafı dahil değil."""
    year = today.year
    corp = next(s.tax for s in scenarios(projected, settings, foreign) if s.key == "ccorp")
    deadline = date(year + 1, 1, 1) + timedelta(days=ELECTION_BACK_DAYS - 1)
    out: list[Advice] = []

    if settings.structure == "ccorp":
        out.append(Advice(
            "oneri", f"{year}: C-Corp ABD'de vergi doğuruyor",
            (
                f"Yıl sonu tahmini kârla C-Corp vergisi yaklaşık {_usd(corp)}. "
                if corp > 0
                else f"Yıl sonu tahmini kâr {_usd(projected)}: bu yıl vergi doğmuyor. "
            )
            + "ABD'de ofis, çalışan ya da acente olmadığından LLC çok ortaklı yapıda ABD vergisi olmazdı; "
            "kâr payı ortakların Türkiye beyanına girerdi. Karşılaştırmayı Türkiye vergisiyle birlikte yapın.",
        ))
        out.append(Advice(
            "dikkat", "C-Corp'tan ortaklığa dönüş",
            f"Form 8832 ile yapılır; {year + 1} başından geçerli olması için en geç {deadline:%d.%m.%Y}. "
            "Şirket tasfiye edilmiş sayılır: birikmiş kâr ve varlık değer artışı son kez kurumlar vergisine girer, "
            f"ortaklara geçen tutar kâr payı sayılır (%{int(DIVIDEND_RATE * 100)} stopaj). "
            f"Son sınıflandırma seçiminden {ELECTION_LOCK_MONTHS} ay geçmeden yeniden seçim yapılamaz. "
            "Muhasebeciyle teyit edin.",
        ))
    else:
        out.append(Advice(
            "oneri", f"{year}: LLC'de kalın",
            "ABD'de ofis, çalışan ya da acente yokken LLC çok ortaklı yapıda ABD vergisi yok"
            + (f"; C-Corp yaklaşık {_usd(corp)} vergi doğururdu." if corp > 0 else ".")
            + " C-Corp ancak ABD'de ofis/çalışan açılırsa ya da yatırımcı alınırsa gündeme gelir.",
        ))
        if irs_paid > 0:
            out.append(Advice(
                "dikkat", "IRS'e ödeme var",
                f"Bu yıl IRS'e {_usd(irs_paid)} ödenmiş: şirket C-Corp ya da ABD faaliyetine bağlı ortaklık olarak "
                "beyan ediliyor olabilir. Muhasebeciyle teyit edin, gerekirse vergi ayarında yapıyı değiştirin.",
            ))
    if partners_paid > 0 and settings.structure == "ccorp":
        out.append(Advice(
            "bilgi", "Ortak ödemeleri",
            f"Bu yıl ortaklara {_usd(partners_paid)} ödendi. C-Corp'ta bu ödemeler maaş ya da hizmet bedeli değilse "
            "kâr payı sayılır: şirket kârından düşmez ve %20 stopaja tabidir.",
        ))
    big = [p.name for p in settings.partners if p.share >= FORM_5472_SHARE]
    if big and settings.structure == "ccorp":
        out.append(Advice(
            "bilgi", "C-Corp'un ek yükü",
            f"Kurumlar vergisi beyannamesi (1120) ve %25'in üstündeki yabancı ortak için her yıl 5472 "
            f"({', '.join(n.title() for n in big)}); eksik 5472'nin cezası 25.000 $'dan başlar.",
        ))
    return out
