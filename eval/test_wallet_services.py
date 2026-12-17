from decimal import Decimal

from pusula.finance import wallet_services


def _log(i, desc, tx="adminDebit", currency="USD", amount="450", uid=7):
    return {"id": i, "transactionType": tx, "type": "seller", "currency": currency, "amount": amount,
            "description": desc, "userId": uid, "firstName": "Ada", "lastName": "Kaya",
            "createdAt": "2026-11-23T21:30:00Z"}


def test_service_debits_picked_and_others_skipped() -> None:
    logs = [
        _log(1, "RE-CO İÇİN CEKİLDİ "),
        _log(2, "RE-CO ve 2 kişilik kamp İÇİN ÇEKİLDİ"),
        _log(3, "YENİ PREMİUM PAKET"),
        _log(4, "Kamp için 2 kişilik ödeme Çekildi"),
        _log(5, "İptal edilen sipariş için işlem tersine çevrildi. İşlem: productRevenue"),
        _log(6, "borçtan düşüldü"),
        _log(7, "RE-CO İÇİN CEKİLDİ", tx="adminCredit"),
        _log(8, "RE-CO İÇİN CEKİLDİ", currency="TRY"),
        _log(9, "RE-CO yanlış çekildi, geri alındı"),
        _log(10, "RE-CO İÇİN CEKİLDİ", uid=99),
    ]
    rows = wallet_services.from_logs(logs, own=frozenset({99}))
    assert [r["log_id"] for r in rows] == [1, 2, 3, 4]
    assert rows[0]["amount"] == Decimal("450") and rows[0]["name"] == "Ada Kaya"
    # İstanbul saatiyle ertesi gün
    assert rows[0]["day"].isoformat() == "2026-11-24"
