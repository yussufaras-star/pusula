"""iyzico / Lidio ödemesi ↔ banka girişi eşleşmesi: para havada kalmasın."""

from datetime import date
from decimal import Decimal

from pusula.db.models import FinReceivable, TransitPayout
from pusula.finance import snapshot, transit
from pusula.finance.providers import rexven

D = Decimal
TODAY = date(2026, 12, 22)
SINCE = date(2026, 12, 8)


def test_payout_matched_by_same_day_bank_inflow() -> None:
    payouts = {date(2026, 12, 16): D("593146.72")}
    inflows = [(date(2026, 12, 16), D("593146.72"))]
    assert transit.unmatched(payouts, inflows, SINCE, TODAY) == []


def test_weekend_payouts_arrive_in_one_transfer() -> None:
    payouts = {date(2026, 12, 19): D("100"), date(2026, 12, 20): D("50"), date(2026, 12, 21): D("25.40")}
    inflows = [(date(2026, 12, 21), D("175.40"))]
    assert transit.unmatched(payouts, inflows, SINCE, TODAY) == []


def test_missing_transfer_stays_in_transit_and_is_late_after_three_days() -> None:
    payouts = {date(2026, 12, 15): D("1000"), date(2026, 12, 21): D("200"), date(2026, 12, 22): D("300")}
    inflows = [(date(2026, 12, 21), D("200"))]
    got = transit.unmatched(payouts, inflows, SINCE, TODAY)
    assert got == [
        TransitPayout(day=date(2026, 12, 15), amount=D("1000"), late=True),
        TransitPayout(day=date(2026, 12, 22), amount=D("300"), late=False),
    ]


def test_iyzico_sub_kurus_payout_rounds_to_two_decimals() -> None:
    # iyzico payoutAmount 2'den fazla ondalık taşır; Money alanı reddetmesin
    got = transit.unmatched({date(2026, 12, 22): D("43159.8712")}, [], SINCE, TODAY)
    assert got == [TransitPayout(day=date(2026, 12, 22), amount=D("43159.87"), late=False)]


def test_inflow_with_different_amount_does_not_match() -> None:
    payouts = {date(2026, 12, 16): D("1000")}
    inflows = [(date(2026, 12, 16), D("990"))]
    assert [t.amount for t in transit.unmatched(payouts, inflows, SINCE, TODAY)] == [D("1000")]


def test_old_and_future_payouts_are_ignored() -> None:
    payouts = {date(2026, 11, 30): D("1"), date(2026, 12, 23): D("2")}
    assert transit.unmatched(payouts, [], SINCE, TODAY) == []


def test_lidio_payouts_sum_payback_rows_by_payback_day() -> None:
    txs = [
        {"paymentInfo": {"paybackTransactionList": [
            {"transDate": "10.12.2026", "paybackDate": "16.12.2026", "paybackAmount": "40.10"},
            {"transDate": "10.12.2026", "paybackDate": "17.12.2026", "paybackAmount": "5"},
        ]}},
        {"paymentInfo": {"paybackTransactionList": [
            {"transDate": "11.12.2026", "paybackDate": "16.12.2026", "paybackAmount": "-10"},
        ]}},
    ]
    assert rexven.lidio_payouts(txs) == {date(2026, 12, 16): D("30.10"), date(2026, 12, 17): D("5")}


def test_iyzico_payouts_include_refund_deduction() -> None:
    days = {
        date(2026, 12, 15): ([], []),
        date(2026, 12, 16): ([], [
            {"payoutType": "MERCHANT_PAYOUT", "payoutAmount": "600"},
            {"payoutType": "MERCHANT_REFUND", "payoutAmount": "-6.85"},
        ]),
    }
    assert rexven.iyzico_payouts(days) == {date(2026, 12, 16): D("593.15")}


def test_balance_sheet_keeps_money_in_transit_as_receivable() -> None:
    row = FinReceivable(
        company_id="tr", source="lidio", as_of=TODAY, amount=D("300000"), in_transit=D("47331.94"),
        transit=[TransitPayout(day=date(2026, 12, 18), amount=D("47331.94"), late=True)],
    )
    lines = snapshot.build_week_lines("tr", [], [], receivables=[row])
    got = {(line.label, line.amount) for line in lines}
    assert ("Lidio · tahsilatı bekleyen", D("300000")) in got
    assert ("Lidio · bankaya yolda", D("47331.94")) in got
