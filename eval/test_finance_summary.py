"""Finans yönetici özeti: biçim, dönem etiketi, gün sonu nakit (veritabanısız)."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from pusula import finance_card
from pusula import finance_summary as fs


class Fx:
    missing: set[str] = set()

    def to_usd(self, amount, currency, day=None):
        return amount / Decimal("40") if currency == "TRY" else amount


def test_usd_format_uses_bin_and_mn() -> None:
    assert fs.usd(882_500) == "$882,5 bin"
    assert fs.usd(1_234_000) == "$1,23 Mn"
    assert fs.usd(-3_365, sign=True) == "−$3,4 bin" and fs.usd(25, sign=True) == "+$25"


def test_period_label() -> None:
    assert fs.period_label({"first": "2026-10-22", "last": "2026-10-22"}) == "22 Ekim Perşembe"
    assert fs.period_label({"first": "2026-10-24", "last": "2026-10-25"}) == "24 Ekim – 25 Ekim"


def test_cash_on_rolls_back_later_transactions() -> None:
    accounts = [
        SimpleNamespace(id=1, company_id="llc", currency="USD", current_balance=Decimal("1000"), active=True),
        SimpleNamespace(id=2, company_id="tr", currency="TRY", current_balance=Decimal("4000"), active=True),
    ]
    txs = [
        SimpleNamespace(account_id=1, booked_at=date(2026, 10, 22), amount=Decimal("300")),
        SimpleNamespace(account_id=1, booked_at=date(2026, 10, 20), amount=Decimal("50")),
    ]
    out = fs.cash_on(accounts, txs, Fx(), date(2026, 10, 21))
    assert out == {"llc": Decimal("700"), "tr": Decimal("100")}


def test_card_shows_stale_company_and_warnings() -> None:  # ve hesapsız şirket
    s = {
        "first": "2026-10-22", "last": "2026-10-22", "nakit": 882_500.0, "nakit_degisim": 44_900.0,
        "giris": 33_800.0, "cikis": 3_500.0, "hareketler": [],
        "ay": {"ad": "Ekim", "giris": 850_800.0, "cikis": 695_800.0, "net": 155_000.0},
        "sirketler": [{"id": "tr", "ad": "Rexven TR", "para": "TRY", "usd": 48_173.0, "yerel": 2_390_761.0,
                       "degisim": -25.0, "eski_veri": "2026-05-25"},
                      {"id": "gmbh", "ad": "Rexven GmbH", "para": "EUR", "usd": None, "yerel": None,
                       "degisim": None, "eski_veri": None, "hesap_yok": True}],
        "projeksiyon": {"en_dusuk_hafta": "2026-10-19", "en_dusuk": 882_500.0, "acik_hafta": None},
        "uyarilar": {"geciken": 2, "geciken_usd": 1_500.0, "hata": [], "eski": ["KuveytTürk Ana Hesap"], "aksiyon": 0},
        "kur_eksik": [],
    }
    html = finance_card.render_html(s)
    assert "Finans Operasyonu Yönetici Özeti" in html and "veri 2026-05-25 tarihli" in html
    assert "2 gecikmiş planlı kalem" in html and "Eski veri: KuveytTürk Ana Hesap" in html
    assert "Rexven GmbH" in html and "bağlı hesap yok" in html
    assert "En büyük hareketler" not in html  # hareket yoksa bölüm yok


def test_card_names_each_stale_account_with_date() -> None:
    row = {"id": "tr", "ad": "Rexven TR", "eski_veri": "2026-02-27",
           "eski_hesaplar": [{"ad": "Garanti Cüzdan", "tarih": "2026-02-27"},
                             {"ad": "Garanti Ana Hesap", "tarih": "2026-11-05"}]}
    assert fs.stale_note(row) == "eski bakiye: Garanti Cüzdan 27 Şubat, Garanti Ana Hesap 5 Kasım"
    assert fs.stale_note({"eski_hesaplar": [{"ad": "Commerzbank", "tarih": None}]}) == "eski bakiye: Commerzbank hiç güncellenmedi"
    assert fs.stale_note({"eski_veri": None, "eski_hesaplar": []}) == ""
    assert fs.no_data({"veri_yok": True}) == "veri yok (bakiye hiç yüklenmedi)"


def test_kargo_lines_normal_and_attention() -> None:
    ok = {"dokum": "2026-11-30", "dokum_eski": False, "uyarilar": [], "borc": [], "normal": True, "fatura": [],
          "gercek": [{"firma": "Parknes (DHL)", "gercek": 27.3, "kayit": 27.7, "kaynak": "firma dökümü"}]}
    assert fs.kargo_lines(ok) == ["her şey normal (etiket dökümü 30 Kasım)", "Parknes (DHL) gerçek marj %27,3 (Rexven kaydı %27,7; firma dökümü)"]
    bad = {"dokum": "2026-11-01", "dokum_eski": True, "normal": False, "fatura": [],
           "uyarilar": [{"firma": "Nestshipper", "tur": "Fiyat artışı", "metin": "etiket başı 6 $ → 8 $"}],
           "borc": [{"firma": "Parknes (DHL)", "usd": -1500.0, "tarih": "2026-11-30"}]}
    lines = fs.kargo_lines(bad)
    assert lines[0] == "Nestshipper · Fiyat artışı: etiket başı 6 $ → 8 $"
    assert lines[1] == "Parknes (DHL) bakiyesi −$1,5 bin: firmaya borç (30 Kasım)"
    assert "kontroller eski" in lines[2]


def test_card_kargo_section() -> None:
    s = {
        "first": "2026-12-01", "last": "2026-12-01", "nakit": 1.0, "nakit_degisim": 0.0, "giris": 0.0, "cikis": 0.0,
        "hareketler": [], "ay": {"ad": "Aralık", "giris": 0.0, "cikis": 0.0, "net": 0.0}, "sirketler": [],
        "projeksiyon": {"en_dusuk_hafta": None, "en_dusuk": None, "acik_hafta": None},
        "uyarilar": {"geciken": 0, "geciken_usd": 0.0, "hata": [], "eski": [], "aksiyon": 0}, "kur_eksik": [],
        "kargo": {"dokum": "2026-11-30", "dokum_eski": False, "uyarilar": [], "borc": [], "fatura": [], "normal": True},
    }
    html = finance_card.render_html(s)
    assert "Kargo" in html and "Her şey normal" in html
    s["kargo"] = None
    assert "Her şey normal" not in finance_card.render_html(s)  # hesaplanamazsa bölüm yok



def test_real_margin_row_flags_when_carrier_charges_more() -> None:
    from decimal import Decimal as D

    from pusula.finance import platforms

    ok = platforms._real_row("Parknes (DHL)", "firma dökümü", date(2026, 8, 21), date(2026, 11, 29), D("101"), 10, D("100"), D("140"))
    assert ok["kayit_marj"] == 28.6 and ok["gercek_marj"] == 27.9 and not ok["uyari"]
    bad = platforms._real_row("X", "avans bakiyesi", date(2026, 12, 1), date(2026, 12, 7), D("110"), 10, D("100"), D("140"))
    assert bad["gercek_marj"] == 21.4 and bad["uyari"]  # firma kayıttan %10 fazla kesmiş: 7 puan düşük


def test_card_monthly_section() -> None:
    s = {
        "first": "2026-12-01", "last": "2026-12-01", "nakit": 1.0, "nakit_degisim": 0.0, "giris": 0.0, "cikis": 0.0,
        "hareketler": [], "ay": {"ad": "Aralık", "giris": 0.0, "cikis": 0.0, "net": 0.0}, "sirketler": [],
        "projeksiyon": {"en_dusuk_hafta": None, "en_dusuk": None, "acik_hafta": None},
        "uyarilar": {"geciken": 0, "geciken_usd": 0.0, "hata": [], "eski": [], "aksiyon": 0}, "kur_eksik": [],
        "aylik": {"ad": "Aralık", "gelir": 3000.0, "favok": 2500.0, "kar": 2000.0, "hizmet": 1000.0, "platform": 2000.0},
    }
    assert "Aralık · gelir tablosu" in finance_card.render_html(s)
    assert "*Aralık net kâr (tahmini):* $2,0 bin" in fs.render(s)
