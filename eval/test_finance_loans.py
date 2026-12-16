"""Girişimci alacakları: Rexven cüzdanına borç olarak yüklenen bakiye, açık tutar,
bilanço satırı ve net varlık; taramada siparişin girişimcisi."""

from datetime import date
from decimal import Decimal

from pusula.db.models import FinFxRate
from pusula.finance import loans, platforms, tax
from pusula.finance.fx import FxTable
from pusula.finance.loans import LoanEntry
from pusula.finance.snapshot import OTHER_RECEIVABLE, build_week_lines

D = Decimal
_ids = iter(range(1, 10_000))
FX = FxTable([FinFxRate(date=date(2026, 1, 1), currency="TRY", usd_rate=D("0.025"))])


def admin(tx, amount, desc, user=7, kind="seller", currency="USD", at="2026-11-28T10:00:00Z"):
    return {
        "id": next(_ids), "createdAt": at, "userId": user, "firstName": "Ali", "lastName": "Veli", "type": kind,
        "currency": currency, "transactionType": tx, "amount": str(amount), "description": desc, "platformOrderId": None,
    }


def test_loan_credits_and_repayments_from_wallet_logs() -> None:
    logs = [
        admin("adminCredit", 5000, "5000 dolar borç verildi"),
        admin("adminCredit", 500, "önden ekleme "),
        admin("adminCredit", 1500, "kontrol edilecek"),
        admin("adminDebit", 712.19, "borçtan düşüldü"),
        # borç değil: doğrulanmış havale, kendi hesabımız, aktarma, iptal, üretici cüzdanı
        admin("adminCredit", 2000, "kontrol edildi"),
        admin("adminCredit", 1000, "Bizim hesap"),
        admin("adminCredit", 500, "üretici cüzdanından eklendi"),
        admin("adminCredit", 450, "x@y.com - dan aktarma"),
        admin("adminCredit", 0, "İptal edilen sipariş için işlem tersine çevrildi. İşlem: productPayment borç"),
        admin("adminCredit", 300, "borç", kind="supplier"),
        admin("adminCredit", 900, "borç verildi", user=19),
    ]
    rows = loans.from_logs(logs, own=frozenset({19}))
    assert [(r["kind"], r["amount"]) for r in rows] == [
        ("verilen", D("5000")), ("verilen", D("500")), ("verilen", D("1500")), ("odeme", D("712.19")),
    ]
    assert rows[0]["company_id"] == "llc" and rows[0]["seller_id"] == 7 and rows[0]["name"] == "Ali Veli"
    assert rows[0]["day"] == date(2026, 11, 28)
    assert loans.from_logs([admin("adminCredit", 100, "önden yükleme", currency="TRY")])[0]["company_id"] == "tr"


def test_open_balance_never_negative_per_seller_and_by_day() -> None:
    entries = [
        LoanEntry("llc", "id:1", date(2026, 11, 1), D("1000"), "USD"),
        LoanEntry("llc", "id:1", date(2026, 11, 10), D("-400"), "USD"),
        # dönem öncesi borcun ödemesi: alacağı eksiltmez
        LoanEntry("llc", "id:2", date(2026, 11, 5), D("-300"), "USD"),
        LoanEntry("llc", "ad:x", date(2026, 11, 20), D("4000"), "TRY"),
        LoanEntry("tr", "id:3", date(2026, 11, 1), D("50"), "USD"),
    ]
    assert loans.open_usd(entries, "llc", FX) == (D("700"), 2)
    assert loans.open_usd(entries, "llc", FX, date(2026, 11, 5)) == (D("1000"), 1)
    # ödeme yuvarlanınca kalan kuruş borç sayılmaz (2.440,08 TL borç, 2.440 TL ödeme)
    rounded = [LoanEntry("tr", "id:4", date(2026, 9, 28), D("2440.08"), "TRY"), LoanEntry("tr", "id:4", date(2026, 12, 8), D("-2440"), "TRY")]
    assert loans.open_usd(rounded, "tr", FX) == (D("0"), 0)


def test_oldest_open_loan_after_fifo_repayment() -> None:
    items = [(date(2026, 10, 1), D("100")), (date(2026, 10, 20), D("200")), (date(2026, 11, 1), D("-150"))]
    assert loans.fifo_open_since(items) == date(2026, 10, 20)
    assert loans.fifo_open_since(items + [(date(2026, 11, 2), D("-150"))]) is None


def test_loans_on_balance_sheet_and_net_assets() -> None:
    lines = build_week_lines("llc", [], [], loans=(D("2500"), 3))
    assert [(l.section, l.group_name, l.label, l.amount, l.origin) for l in lines] == [
        ("current_assets", OTHER_RECEIVABLE, "Girişimci alacakları · 3 kişi", D("2500"), "loan")
    ]
    assert build_week_lines("llc", [], [], loans=(D("0"), 0)) == []
    entries = [LoanEntry("llc", "id:1", date(2026, 11, 1), D("1000"), "USD")]
    assets = tax.net_assets("llc", [], [], FX, loans=entries)
    assert assets.loans_usd == D("1000") and assets.net == D("1000")


def test_scan_keeps_seller_of_each_order() -> None:
    def pay(tx, amount, order, user, kind="seller"):
        log = admin(tx, amount, f"Satıcı: 1-SHOP - Sipariş ID: {order}", user=user, kind=kind)
        return log | {"platformOrderId": order}

    agg = platforms.aggregate([
        pay("productPayment", 20, "4239280001", 7), pay("productRevenue", 15, "4239280001", 186, "supplier"),
        pay("productPayment", 30, "4239280002", 19), pay("productRevenue", 25, "4239280002", 186, "supplier"),
    ], own=frozenset({19}))
    day = date(2026, 11, 28)
    assert agg.seller_of == {(day, "4239280001"): 7}
    assert agg.seller_names == {7: "Ali Veli"}


def test_wrong_wallet_credit_reversed_is_correction_not_loan() -> None:
    # 50.000 TL yanlışlıkla USD cüzdanına yüklendi, 22 sn sonra "yanlış" ile geri alındı
    rows = loans.from_logs([
        admin("adminCredit", 50000, "50.000 TL borç verildi"),
        admin("adminDebit", 50000, "yanlış"),
        admin("adminCredit", 50000, "50.000 TL borç verildi", currency="TRY"),
    ])
    assert [(r["kind"], r["currency"], r["status"]) for r in rows] == [
        ("verilen", "USD", "bekliyor"), ("odeme", "USD", "red"), ("verilen", "TRY", "bekliyor"),
    ]
