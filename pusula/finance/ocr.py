"""Tablo olmayan ekstre: ekran görüntüsü, PDF, Word, düz metin → hareket satırları.

Muhasebe bankadan ne indirirse (ya da telefondan ne çekerse) Drive'a atar;
burada metne çevrilir ve satırlar tarih + tutar desenlerinden çıkarılır:
tarihli satır yeni hareket başlatır, açıklama aynı satırın ya da altındaki
satırların yazısıdır, tutar TR biçimindeki sayıdır (1.234,56).

Görsel: Tesseract (GitHub senkronunda apt ile kurulur; Vercel'de yoktur →
OcrUnavailable, dosya sonraki GitHub çalışmasına kalır). Koyu tema ekran
görüntüsünde vurgulu satır ters renklidir; görüntü hem düz hem ters okunur,
iki okumanın birleşimi alınır. PDF: önce gömülü metin (pypdf), metin yoksa
(taranmış) sayfalar görüntüye çevrilip okunur.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import date
from decimal import Decimal
from html import unescape
from pathlib import Path

from pusula.finance.statement import Sheet, StatementError, StatementMapping

OCR_TIMEOUT = 120
READS = 3
LIGHT_THRESHOLD = 236
MAPPING = StatementMapping(date=0, description=1, amount=2, balance=3)
HEADER = ["Tarih", "Açıklama", "Tutar", "Bakiye"]

_DATE = re.compile(r"(?<![\d.,])(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?![\d,])")
# TR biçimi: binlik nokta (OCR bazen boşluk okur), ondalık virgül, 2 hane. OCR
# virgülü nokta okuyabilir: son ayırıcı hangisiyse ardındaki 2 hane kuruştur.
_AMOUNT = re.compile(r"(?<![\d.,])([+-]?)\s?(\d{1,3}(?:[.\s]\d{3})*|\d+)[,.](\d{2})(?![\d])(\s?-)?")
# OCR para birimine yapışık tutarın virgülünü düşürebilir ("25999TL" = 259,99 TL,
# "21.33149TL" = 21.331,49 TL): ekranda tutar hep kuruşlu, son 2 hane kuruştur.
_GLUED = re.compile(r"(?<![\d.,])(\d+(?:\.\d{3})*)(\d{2})(?=\s?(?:TL|₺))")
_TIME = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
_CURRENCY = re.compile(r"\b(?:TL|TRY|TI|T1)\b|₺")
# Gerçek açıklamada en az bir 3+ harf/rakamlık sözcük vardır
_WORD = re.compile(r"[0-9A-Za-zÇĞİÖŞÜçğıöşü]{3,}")
_NOISE = re.compile(r"[|•©®@~_=<>{}\[\]]+")


class OcrUnavailable(RuntimeError):
    """Bu ortamda Tesseract / pdftoppm yok; dosya sonra okunur."""


# --- metne çevirme ------------------------------------------------------------


def _tesseract(path: Path) -> str:
    exe = shutil.which("tesseract")
    if exe is None:
        raise OcrUnavailable("tesseract yok")
    langs = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=30).stdout
    lang = "tur+eng" if "tur" in langs.split() else "eng"
    out = subprocess.run(
        [exe, str(path), "stdout", "-l", lang, "--psm", "6"],
        capture_output=True, text=True, timeout=OCR_TIMEOUT,
    )
    if out.returncode != 0:
        raise StatementError("Görsel okunamadı")
    return out.stdout


def image_texts(data: bytes) -> list[str]:
    """Üç okuma (2 kat büyütülmüş, gri): düz, ters renk ve açık zemin eşiği.
    Mobil uygulamanın vurgulu satırı açık zeminde soluk yazıdır (zemin ~242,
    yazı ~200-230); autocontrast bunu açmaz, eşik siyah-beyaza çevirir."""
    from PIL import Image, ImageOps

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # Pillow bozuk dosyada çeşitli hatalar fırlatır
        raise StatementError("Görsel açılamadı") from exc
    gray = ImageOps.grayscale(image.convert("RGB"))
    if gray.width < 2000:
        # Küçük ekran görüntüsünde (~650 px) 2 kat yetmez, rakamlar karışır: en az ~1600 px.
        # 800 px ve üstü eskisi gibi 2 kat; fazlası virgülü düşürebiliyor.
        scale = max(2, -(-1600 // gray.width))
        gray = gray.resize((gray.width * scale, gray.height * scale), Image.LANCZOS)
    texts = []
    with tempfile.TemporaryDirectory() as tmp:
        light = gray.point(lambda v: 255 if v >= LIGHT_THRESHOLD else 0)
        for i, variant in enumerate((ImageOps.autocontrast(gray), ImageOps.autocontrast(ImageOps.invert(gray)), light)):
            path = Path(tmp) / f"v{i}.png"
            variant.save(path)
            texts.append(_tesseract(path))
    return texts


def pdf_texts(data: bytes) -> list[str]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join(page.extract_text(extraction_mode="layout") or "" for page in reader.pages)
    except Exception as exc:  # pypdf bozuk dosyada çeşitli hatalar fırlatır
        raise StatementError("PDF okunamadı") from exc
    if _DATE.search(text):
        return [text]
    # Taranmış PDF: sayfa görüntülerini oku
    exe = shutil.which("pdftoppm")
    if exe is None:
        raise OcrUnavailable("pdftoppm yok")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.pdf"
        src.write_bytes(data)
        subprocess.run([exe, "-r", "200", "-png", str(src), str(Path(tmp) / "p")], check=True, timeout=OCR_TIMEOUT)
        pages = sorted(Path(tmp).glob("p*.png"))
        reads = [image_texts(p.read_bytes()) for p in pages]
    # Sayfa sırası korunur; her okuma türü kendi içinde birleşir
    return ["\n".join(r[i] for r in reads) for i in range(READS)] if reads else [""]


def docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise StatementError("Word dosyası okunamadı") from exc
    # Paragraf ve tablo satırı sonları satır olur, hücreler boşlukla ayrılır
    xml = re.sub(r"</w:p>|</w:tr>", "\n", xml)
    xml = re.sub(r"</w:tc>", "  ", xml)
    return unescape(re.sub(r"<[^>]+>", "", xml))


def is_docx(data: bytes) -> bool:
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "word/document.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


# --- metinden hareketler --------------------------------------------------------


def _ocr_date(day: int, month: int, year: int) -> date | None:
    """OCR soluk yazıda 0'ı 9/8/6 okur ("97.12.2026"): geçersiz gün/ayda onlar basamağı 0 sayılır."""
    if day > 31:
        day %= 10
    if month > 12:
        month %= 10
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _amount(match: re.Match[str]) -> Decimal:
    whole = re.sub(r"[.\s]", "", match.group(2))
    value = Decimal(f"{whole}.{match.group(3)}")
    return -value if match.group(1) == "-" or match.group(4) else value


def _icon(token: str) -> bool:
    """Tek karakter ya da harf/rakam dışı işaret taşıyan kısa parça ("E", "¢)", "(5"); "TR" değil."""
    return len(token) == 1 or (len(token) <= 3 and not token.isalnum())


def _clean(text: str) -> str:
    """Açıklama parçası; uygulama simgelerinin OCR artığı ("¢)", "E", "(5") boş döner."""
    text = _TIME.sub(" ", text)
    text = _CURRENCY.sub(" ", text)
    text = _NOISE.sub(" ", text)
    tokens = text.split()
    # Baştaki/sondaki kısa simge artıkları
    while tokens and _icon(tokens[0]):
        tokens.pop(0)
    while tokens and _icon(tokens[-1]):
        tokens.pop()
    cleaned = " ".join(tokens).strip(" -+.,:;")
    return cleaned if _WORD.search(cleaned) else ""


def text_rows(text: str, bank: bool, screen: bool = False) -> list[list[object]]:
    """[tarih, açıklama, tutar, bakiye] satırları.

    Tarihli satır hareket başlatır. Tutar aynı satırdan ya da ilk tutarlı alt
    satırdan alınır; hareketin tutarı varken ya da açıklama satırından sonra gelen
    başka bir tutarlı satır (tarihi okunamamış başka hareket) atılır, yanlış
    harekete eklenmez (açıklama kuralı yalnız ekran görüntüsünde: orada tutar
    açıklamanın üstünde ya da yanındadır; Word/PDF tablosunda sonda olabilir).
    Banka ekstresinde
    iki tutar varsa sondaki bakiyedir; kartta (bonus, tutar) son tutar alınır.
    """
    items: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        found = _DATE.search(line)
        booked: date | None = None
        if found:
            booked = _ocr_date(*(int(g) for g in found.groups()))
        # Tarihler önce çıkar: "06.12.2026" tutar (6,12) sanılmasın
        rest = _GLUED.sub(r"\1,\2", _DATE.sub(" ", line))
        amounts = [_amount(m) for m in _AMOUNT.finditer(rest)]
        rest = _AMOUNT.sub(" ", rest)
        if booked is not None:
            current = {"date": booked, "text": [], "amounts": amounts, "closed": False, "described": False}
            items.append(current)
            if _clean(rest):
                current["text"].append(_clean(rest))  # type: ignore[union-attr]
            continue
        if current is None or current["closed"]:
            continue
        if amounts:
            # Ekranda açıklamadan sonra gelen tutar tarihi okunamamış sonraki harekettir
            if current["amounts"] or (screen and current["described"]):
                current["closed"] = True
                continue
            current["amounts"] = amounts
        if _clean(rest):
            current["described"] = True
            if len(current["text"]) < 2:  # type: ignore[arg-type]
                current["text"].append(_clean(rest))  # type: ignore[union-attr]
    rows: list[list[object]] = []
    for item in items:
        amounts: list[Decimal] = item["amounts"]  # type: ignore[assignment]
        if not amounts:
            continue
        if bank and len(amounts) >= 2:
            amount, balance = amounts[-2], amounts[-1]
        else:
            amount, balance = amounts[-1], None
        rows.append([item["date"], " ".join(item["text"]), amount, balance])  # type: ignore[arg-type]
    if bank:
        _bank_signs(rows)
    return rows


def _bank_signs(rows: list[list[object]]) -> None:
    """İşaretsiz banka ekstresi: yön ardışık bakiye farkından çıkar."""
    if any(isinstance(r[2], Decimal) and r[2] < 0 for r in rows):
        return
    if len(rows) < 2 or any(r[3] is None for r in rows):
        return
    newest_first = rows[0][0] > rows[-1][0]  # type: ignore[operator]
    ordered = list(reversed(rows)) if newest_first else rows
    for prev, cur in zip(ordered, ordered[1:]):
        delta = cur[3] - prev[3]  # type: ignore[operator]
        if delta == -cur[2]:  # type: ignore[operator]
            cur[2] = -cur[2]  # type: ignore[operator]


def merge_reads(reads: list[list[list[object]]]) -> list[list[object]]:
    """Aynı görüntünün okumaları gün gün birleşir: her gün için en çok hareket bulan
    okuma esas alınır (eşitlikte önceki okuma). Okumaların birleşimi alınmaz: bir
    okumada yanlış okunan tutar (869,60) sahte ek hareket olmasın. Açıklama, aynı
    gün ve tutardaki satırların en uzun okumasından."""
    by_day: dict[object, list[list[object]]] = {}
    order: list[object] = []
    for rows in reads:
        days: dict[object, list[list[object]]] = {}
        for row in rows:
            days.setdefault(row[0], []).append(row)
        for day, group in days.items():
            if day not in by_day:
                order.append(day)
                by_day[day] = group
            elif len(group) > len(by_day[day]):
                by_day[day] = group
    longest: dict[tuple[object, object], str] = {}
    for rows in reads:
        for row in rows:
            key = (row[0], row[2])
            # Boş açıklama da anahtar olur; yoksa birleştirmede KeyError (destek #31)
            if key not in longest or len(str(row[1])) > len(longest[key]):
                longest[key] = str(row[1])
    return [[row[0], longest[(row[0], row[2])], row[2], row[3]] for day in order for row in by_day[day]]


def to_sheet(texts: list[str], bank: bool, screen: bool = False) -> Sheet:
    rows = merge_reads([text_rows(t, bank, screen) for t in texts])
    if screen:
        # Hiçbir okumada açıklaması çıkmayan satır işaretsiz kalır, yönü bilinemez (destek #31)
        rows = [r for r in rows if str(r[1]).strip()]
    if not rows:
        raise StatementError("Metinde tarih ve tutar bulunamadı")
    return Sheet(header=list(HEADER), rows=rows, header_index=0)  # type: ignore[arg-type]
