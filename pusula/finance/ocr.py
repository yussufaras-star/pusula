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
MAPPING = StatementMapping(date=0, description=1, amount=2, balance=3)
HEADER = ["Tarih", "Açıklama", "Tutar", "Bakiye"]

_DATE = re.compile(r"(?<![\d.,])(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?![\d,])")
# TR biçimi: binlik nokta (OCR bazen boşluk okur), ondalık virgül, 2 hane. OCR
# virgülü nokta okuyabilir: son ayırıcı hangisiyse ardındaki 2 hane kuruştur.
_AMOUNT = re.compile(r"(?<![\d.,])([+-]?)\s?(\d{1,3}(?:[.\s]\d{3})*|\d+)[,.](\d{2})(?![\d])(\s?-)?")
_TIME = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
_CURRENCY = re.compile(r"\b(?:TL|TRY|TI|T1)\b|₺")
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
    """Görüntünün düz ve ters renkli iki okuması (2 kat büyütülmüş, gri)."""
    from PIL import Image, ImageOps

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # Pillow bozuk dosyada çeşitli hatalar fırlatır
        raise StatementError("Görsel açılamadı") from exc
    gray = ImageOps.grayscale(image.convert("RGB"))
    if gray.width < 2000:
        gray = gray.resize((gray.width * 2, gray.height * 2), Image.LANCZOS)
    texts = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, variant in enumerate((gray, ImageOps.invert(gray))):
            path = Path(tmp) / f"v{i}.png"
            ImageOps.autocontrast(variant).save(path)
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
    return ["\n".join(r[i] for r in reads) for i in range(2)] if reads else [""]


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


def _amount(match: re.Match[str]) -> Decimal:
    whole = re.sub(r"[.\s]", "", match.group(2))
    value = Decimal(f"{whole}.{match.group(3)}")
    return -value if match.group(1) == "-" or match.group(4) else value


def _clean(text: str) -> str:
    text = _TIME.sub(" ", text)
    text = _CURRENCY.sub(" ", text)
    text = _NOISE.sub(" ", text)
    return " ".join(text.split()).strip(" -+.,:;")


def text_rows(text: str, bank: bool) -> list[list[object]]:
    """[tarih, açıklama, tutar, bakiye] satırları.

    Tarihli satır hareket başlatır. Tutar aynı satırdan ya da ilk tutarlı alt
    satırdan alınır; hareketin tutarı varken gelen başka bir tutarlı satır (tarihi
    okunamamış başka hareket) atılır, yanlış harekete eklenmez. Banka ekstresinde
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
            day, month, year = (int(g) for g in found.groups())
            try:
                booked = date(year, month, day)
            except ValueError:
                booked = None
        # Tarihler önce çıkar: "06.12.2026" tutar (6,12) sanılmasın
        rest = _DATE.sub(" ", line)
        amounts = [_amount(m) for m in _AMOUNT.finditer(rest)]
        rest = _AMOUNT.sub(" ", rest)
        if booked is not None:
            current = {"date": booked, "text": [], "amounts": amounts, "closed": False}
            items.append(current)
            if _clean(rest):
                current["text"].append(_clean(rest))  # type: ignore[union-attr]
            continue
        if current is None or current["closed"]:
            continue
        if amounts:
            if current["amounts"]:
                current["closed"] = True
                continue
            current["amounts"] = amounts
        if _clean(rest) and len(current["text"]) < 2:  # type: ignore[arg-type]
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
    """Aynı görüntünün okumaları: (tarih, tutar) başına en çok görülen adet kadar satır;
    açıklama en uzun okumadan."""
    best: dict[tuple[object, object], list[list[object]]] = {}
    order: list[tuple[object, object]] = []
    for rows in reads:
        groups: dict[tuple[object, object], list[list[object]]] = {}
        for row in rows:
            groups.setdefault((row[0], row[2]), []).append(row)
        for key, group in groups.items():
            if key not in best:
                order.append(key)
                best[key] = group
            elif len(group) > len(best[key]) or (
                len(group) == len(best[key]) and sum(len(str(r[1])) for r in group) > sum(len(str(r[1])) for r in best[key])
            ):
                best[key] = group
    return [row for key in order for row in best[key]]


def to_sheet(texts: list[str], bank: bool) -> Sheet:
    rows = merge_reads([text_rows(t, bank) for t in texts])
    if not rows:
        raise StatementError("Metinde tarih ve tutar bulunamadı")
    return Sheet(header=list(HEADER), rows=rows, header_index=0)  # type: ignore[arg-type]
