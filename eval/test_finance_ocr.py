"""Tablo olmayan ekstre: ekran görüntüsü / PDF / Word / düz metin → hareketler."""

import io
import shutil
import zipfile
from datetime import date
from decimal import Decimal

import pytest

from pusula.db.models import FinAccount
from pusula.finance import drive, ocr
from pusula.finance.statement import StatementError, apply_mapping, card_signs

D = Decimal

# Koyu tema mobil ekran görüntüsünün OCR çıktısı (Tesseract --psm 6 benzeri):
# tarih ve tutar aynı satırda, açıklama altta; en üstteki vurgulu satırın tarihi soluk.
CARD_OCR = """
07.12.2026 - 10:14 ©
Kredi Kartı Borç Ödeme +254.139,65 TL
06.12.2026 © 869,00 TL ©
APPLE.COM/BILL CORK IRL
05.12.2026 © 21.329,80 TL
FACEBK *39TJWHNNH4 DUBLIN IRL
05.12.2026 [6] 1.740,00 TL
IYZICO/PARASUT.COM ISTANBUL TR
03.12.2026 41.498,00 TL
MEDIA SATURN TR DIJITAL ISTANBUL TR
01.12.2026 © 3.720,77 TL
GOOGLE *ADS2969223796 DUBLIN 4 IRL
"""


def _parsed(text: str, bank: bool, screen: bool = False):
    sheet = ocr.to_sheet([text], bank, screen)
    parsed = apply_mapping(sheet, ocr.MAPPING)
    return parsed if bank else card_signs(parsed)


def test_card_screenshot_text() -> None:
    parsed = _parsed(CARD_OCR, bank=False)
    got = [(t.booked_at, t.amount, t.description) for t in parsed.txs]
    assert got == [
        (date(2026, 12, 7), D("254139.65"), "Kredi Kartı Borç Ödeme"),  # borç ödemesi karta giriş
        (date(2026, 12, 6), D("-869.00"), "APPLE.COM/BILL CORK IRL"),
        (date(2026, 12, 5), D("-21329.80"), "FACEBK *39TJWHNNH4 DUBLIN IRL"),
        (date(2026, 12, 5), D("-1740.00"), "IYZICO/PARASUT.COM ISTANBUL TR"),
        (date(2026, 12, 3), D("-41498.00"), "MEDIA SATURN TR DIJITAL ISTANBUL TR"),
        (date(2026, 12, 1), D("-3720.77"), "GOOGLE *ADS2969223796 DUBLIN 4 IRL"),
    ]


def test_misread_leading_zero_in_day() -> None:
    parsed = _parsed("97.12.2026 - 10:14 +254.139,65 TL\nKredi Kartı Borç Ödeme\n", bank=False)
    assert [(t.booked_at, t.amount) for t in parsed.txs] == [(date(2026, 12, 7), D("254139.65"))]


def test_icon_noise_is_not_description() -> None:
    """Gerçek Kuveyt ekran görüntüsünde tutar, tarih ile açıklama arasında ayrı satır
    okunuyor; simge artıkları ("¢)", "E") açıklama sayılıp asıl satırı itmesin."""
    text = """
06.12.2026 ¢)
869,00 TL E
APPLE.COM/BILL CORK IRL
05.12.2026 ae
1.740,00 TL E
IYZICO/PARASUT.COM ISTANBUL TR
03.12.2026 (5
1.600,00 TL E
PATE GIDA ANKARA TR
"""
    parsed = _parsed(text, bank=False)
    assert [(t.amount, t.description) for t in parsed.txs] == [
        (D("-869.00"), "APPLE.COM/BILL CORK IRL"),
        (D("-1740.00"), "IYZICO/PARASUT.COM ISTANBUL TR"),
        (D("-1600.00"), "PATE GIDA ANKARA TR"),
    ]


def test_amount_without_readable_date_is_not_glued_to_previous_row() -> None:
    text = """
06.12.2026 869,00 TL
APPLE.COM/BILL CORK IRL
+254.139,65 TL
Kredi Kartı Borç Ödeme
05.12.2026 1.740,00 TL
IYZICO
"""
    parsed = _parsed(text, bank=False)
    assert [(t.booked_at, t.amount) for t in parsed.txs] == [
        (date(2026, 12, 6), D("-869.00")),
        (date(2026, 12, 5), D("-1740.00")),
    ]


def test_glued_amount_and_dateless_payment_are_not_merged() -> None:
    """Destek talebi #23: gerçek Kuveyt görüntüsünün okuması. Apple'ın 259,99'u virgülsüz
    ("25999TL") açıklamaya kaçtı, borç ödemesinin tarihi okunamadı; ödemenin tutarı
    Apple satırına yapışıp tek hareket oldu."""
    text = """
08.12.2026 © 25999TL 8
APPLE.COM/BILL CORK IRL
TEBE +254.139,65 TL
Kredi Kartı Borç Ödeme eli
07.12.2026 ©
5.000,00TL £)
VERİMOR TELEKOMÜNİKA İSTANBUL TR
G2 2026860) 21.33149TL
01.12.2026 ©
21.33149TL
FACEBK *GWMJ5HSNH4 DUBLIN IRL
"""
    parsed = _parsed(text, bank=False, screen=True)
    assert [(t.booked_at, t.amount, t.description) for t in parsed.txs] == [
        (date(2026, 12, 8), D("-259.99"), "APPLE.COM/BILL CORK IRL"),
        (date(2026, 12, 7), D("-5000.00"), "VERİMOR TELEKOMÜNİKA İSTANBUL TR"),
        (date(2026, 12, 1), D("-21331.49"), "FACEBK *GWMJ5HSNH4 DUBLIN IRL"),
    ]


def test_amount_after_description_starts_unknown_row() -> None:
    """Ekranda tutarı okunamayan hareket, açıklamasından sonraki tutarı almaz; Word/PDF
    tablosunda tutar açıklamadan sonra gelebilir."""
    text = "08.12.2026 © AZAL\nPAYCELL/TRENDYOL ISTANBUL TR\nTEBE +254.139,65 TL\nKredi Kartı Borç Ödeme\n"
    with pytest.raises(StatementError):
        _parsed(text, bank=False, screen=True)
    assert [t.amount for t in _parsed("06.12.2026\nAPPLE\n869,00\n", bank=False).txs] == [D("-869.00")]


def test_bank_pdf_text_takes_balance_and_infers_sign() -> None:
    text = """
VakıfBank Hesap Hareketleri                       Sayfa 1
Tarih        Açıklama                         Tutar        Bakiye
01.12.2026   EFT GELEN REXVEN                 10.000,00    12.843,22
02.12.2026   VERGİ ÖDEMESİ                     5.000,00     7.843,22
03.12.2026   HAVALE                            1.000,00     8.843,22
"""
    parsed = _parsed(text, bank=True)
    assert [(t.amount, t.balance) for t in parsed.txs] == [
        (D("10000.00"), D("12843.22")),
        (D("-5000.00"), D("7843.22")),
        (D("1000.00"), D("8843.22")),
    ]
    assert parsed.last_balance == D("8843.22")


def test_merge_reads_keeps_rows_seen_in_either_read() -> None:
    a = [[date(2026, 12, 6), "APPLE", D("869.00"), None]]
    b = [[date(2026, 12, 6), "APPLE.COM/BILL", D("869.00"), None], [date(2026, 12, 7), "Borç Ödeme", D("254139.65"), None]]
    merged = ocr.merge_reads([a, b])
    assert [(r[1], r[2]) for r in merged] == [("APPLE.COM/BILL", D("869.00")), ("Borç Ödeme", D("254139.65"))]
    # Bir okumanın yanlış tutarı (869,60) sahte ek hareket olmaz
    c = [[date(2026, 12, 6), "APPLE", D("869.60"), None]]
    assert [r[2] for r in ocr.merge_reads([a, c])] == [D("869.00")]


def _pdf(lines: list[str]) -> bytes:
    """Gömülü metinli en küçük PDF (Helvetica)."""
    content = "BT /F1 10 Tf 40 800 Td 14 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return out.getvalue()


def test_pdf_with_text_is_read_without_ocr() -> None:
    data = _pdf(["Tarih Aciklama Tutar", "06.12.2026 APPLE.COM/BILL 869,00 TL", "05.12.2026 FACEBK 21.329,80 TL"])
    sheet, mapping = drive.read_any("ekstre.pdf", data, bank=False)
    parsed = card_signs(apply_mapping(sheet, mapping))
    assert [(t.booked_at, t.amount) for t in parsed.txs] == [
        (date(2026, 12, 6), D("-869.00")),
        (date(2026, 12, 5), D("-21329.80")),
    ]


def test_word_and_plain_text() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(
            "word/document.xml",
            "<w:document><w:body><w:tbl><w:tr><w:tc><w:p><w:r><w:t>06.12.2026</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>APPLE</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>869,00</w:t></w:r></w:p></w:tc>"
            "</w:tr></w:tbl></w:body></w:document>",
        )
    sheet, mapping = drive.read_any("ekstre.docx", buffer.getvalue(), bank=False)
    assert [(t.description, t.amount) for t in apply_mapping(sheet, mapping).txs] == [("APPLE", D("869.00"))]
    sheet, mapping = drive.read_any("not.txt", "Merhaba\n06.12.2026 APPLE 869,00 TL\n".encode(), bank=False)
    assert len(apply_mapping(sheet, mapping).txs) == 1


class _Conn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params):
        class R:
            def fetchall(_):
                return self.rows

        return R()


def test_known_ids_skip_rows_already_in_account_by_day_and_amount() -> None:
    """Görselden okunmuş gün sonra Excel'le gelince yalnız eksik adet eklenir."""
    account = FinAccount(id=21, company_id="tr", name="K", institution="KuveytTürk", currency="TRY", provider="csv", type="card")
    text = "01.12.2026 144,00 TL\nSHIPINK\n01.12.2026 144,00 TL\nSHIPINK\n01.12.2026 102,00 TL\nSHIPINK\n"
    parsed = _parsed(text, bank=False)
    skip = drive.known_ids(_Conn([(date(2026, 12, 1), D("-144.00"), 1)]), account, parsed)
    kept = [t.amount for t in parsed.txs if t.external_id not in skip]
    assert kept == [D("-144.00"), D("-102.00")]


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract yok (CI'da kurulur)")
def test_real_ocr_on_dark_screenshot() -> None:
    from PIL import Image, ImageDraw, ImageFont

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    font = ImageFont.truetype(font_path, 26) if shutil.os.path.exists(font_path) else ImageFont.load_default()
    rows = [
        ("06.12.2026", "869,00 TL", "APPLE.COM/BILL CORK IRL"),
        ("05.12.2026", "21.329,80 TL", "FACEBK DUBLIN IRL"),
        ("03.12.2026", "41.498,00 TL", "MEDIA SATURN TR DIJITAL ISTANBUL TR"),
    ]
    image = Image.new("RGB", (980, 120 + 100 * len(rows)), (30, 30, 30))
    draw = ImageDraw.Draw(image)
    # Vurgulu (açık zeminli) ilk satır: kart borç ödemesi
    draw.rectangle((5, 10, 975, 100), fill=(227, 242, 253))
    # Gerçek görüntüdeki gibi soluk: zemin ~242, yazı ~205-215 gri
    draw.text((30, 20), "07.12.2026 - 10:14", fill=(200, 212, 225), font=font)
    draw.text((700, 35), "+254.139,65 TL", fill=(190, 225, 195), font=font)
    draw.text((30, 60), "Kredi Kartı Borç Ödeme", fill=(200, 212, 225), font=font)
    for i, (day, amount, desc) in enumerate(rows):
        y = 120 + 100 * i
        draw.text((30, y), day, fill=(255, 255, 255), font=font)
        draw.text((720, y + 15), amount, fill=(255, 255, 255), font=font)
        draw.text((30, y + 40), desc, fill=(200, 200, 200), font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    sheet, mapping = drive.read_any("ekran.png", buffer.getvalue(), bank=False)
    parsed = card_signs(apply_mapping(sheet, mapping))
    got = {(t.booked_at, t.amount) for t in parsed.txs}
    raw = "\n=====\n".join(ocr.image_texts(buffer.getvalue()))
    assert {
        (date(2026, 12, 6), D("-869.00")),
        (date(2026, 12, 5), D("-21329.80")),
        (date(2026, 12, 3), D("-41498.00")),
        (date(2026, 12, 7), D("254139.65")),  # vurgulu soluk satır
    } <= got, raw
    assert "APPLE.COM/BILL CORK IRL" in {t.description for t in parsed.txs}, raw
    assert all(t.booked_at.year == 2026 for t in parsed.txs)


def test_merge_reads_keeps_rows_with_empty_description() -> None:
    """Destek #31: açıklaması hiç okunamayan satır birleştirmede KeyError vermez."""
    day = date(2026, 12, 7)
    reads = [[[day, "", Decimal("254139.65"), None]], [[day, "", Decimal("254139.65"), None]]]
    assert ocr.merge_reads(reads) == [[day, "", Decimal("254139.65"), None]]


def test_screen_rows_without_description_are_dropped(monkeypatch) -> None:
    monkeypatch.setattr(ocr, "text_rows", lambda text, bank, screen=False: [
        [date(2026, 12, 7), "", Decimal("254139.65"), None],
        [date(2026, 12, 6), "APPLE.COM/BILL", Decimal("869.00"), None],
    ])
    assert [r[1] for r in ocr.to_sheet(["x"], bank=False, screen=True).rows] == ["APPLE.COM/BILL"]
    assert len(ocr.to_sheet(["x"], bank=False).rows) == 2


def test_card_signs_tolerates_ocr_noise() -> None:
    """Tek tük okunan eksi işareti ekstreyi işaretli yapmaz; bozuk okunan borç ödemesi giriş kalır."""
    from pusula.finance.statement import Parsed, ParsedTx, external_id

    def tx(desc: str, amount: str, row: int) -> ParsedTx:
        d = date(2026, 12, 11)
        return ParsedTx(d, Decimal(amount), desc, None, row, external_id(d, Decimal(amount), desc, 1))

    parsed = Parsed(txs=[
        tx("HALKOD /OBILET ISTANBUL TR", "770.00", 0),
        tx("TCDD TASIMACILIK A.S ANKARA TR", "-1980.00", 1),
        tx("Kredi Kart: Bore Oderne", "500000.00", 2),
        tx("Kredi Karti Borg Odeme", "254139.65", 3),
        tx("YES OTO KIRALAMA", "8640.00", 4),
        tx("Kredi Karlı Borç Ödeme", "100000.00", 5),
        tx("SGK Borç Ödemesi,SGK No : 1", "5000.00", 6),
    ], skipped=0)
    assert [t.amount for t in card_signs(parsed).txs] == [
        Decimal("-770.00"), Decimal("-1980.00"), Decimal("500000.00"), Decimal("254139.65"), Decimal("-8640.00"),
        Decimal("100000.00"), Decimal("-5000.00"),
    ]
