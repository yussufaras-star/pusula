"""Kargo firmasının kendi panel dökümü → fin_carrier_bills (+ etiket başı kesinti, panel bakiyesi).

Drive'daki "Kargo" klasörüne bırakılan dosya (drive.py) ve elle betik (scripts/carrier_bill_import.py)
aynı yoldan geçer. Firma alt klasörün adından ("Kargo/Shipentegra") ya da dosya adından anlaşılır;
Nestshipper'da hesap da adda olmalı (Aspol / Atolye).

Ekran görüntüsü / PDF / okuyucusu olmayan tablo: metne çevrilir, bakiye "Balance / Bakiye"
satırındaki tutardır (FedEx'te borç). "Rexven admin" klasöründeki "Kargo Wallet Bakiyeleri"
ekranı satır satır her firmanın bakiyesidir (son sütun: eksi = firmaya borç). Bakiyenin günü
dosyanın okunduğu gündür.

Parknes: "Shipping Credit Ledger" Excel'i; Credit_Ledger sayfasının son yürüyen bakiyesi (eksi: Parknes'e borç).
Nestshipper: hesap başına wallet-transactions dökümü. ShipHunt: işlem dökümü CSV (Order Ref = Rexven
etiket numarası). InkTeo: fatura dökümü. Mysys: cüzdan dökümü (bakiye). FedEx: TR hesabının fatura
dökümü (TL → USD gönderi gününün kuruyla); depolara toplu gönderim karşılaştırılmaz. ShipStation:
"Shipping Cost Report"; yalnız Rexven siparişleri sipariş numarasıyla eşleşir.
Aynı dosya yeniden yüklenebilir: kapsanan günler yeniden yazılır. Son bakiye firma paneli bakiyesi
olarak elle kayda yazılır (aynı günün Rexven admin bakiyesinin yerine geçer).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import psycopg

from pusula.finance import platforms
from pusula.finance.statement import _fold

PARKNES = "Parknes (DHL)"
PARKNES_NOTE = "Parknes Credit_Ledger (eksi: Parknes'e borç)"
SHIPSTATION = "ShipStation / Stamps.com"

# Dosya adındaki anahtar → döküm türü (ilk eşleşen)
KINDS = (
    ("parknes", "parknes"),
    ("nestshipper", "nestshipper"),
    ("shiphunt", "shiphunt"),
    ("inkteo", "inkteo"),
    ("mysys", "mysys"),
    ("shipstation", "shipstation"),
    ("fedex", "fedex"),
    ("shipentegra", "shipentegra"),
    ("shipink", "shipink"),
    ("rexven", "admin"),
    ("wallet", "admin"),
)
# Döküm türü → Pusula'daki kargo firması adı
CARRIER = {
    "parknes": PARKNES, "nestshipper": "Nestshipper", "shiphunt": "ShipHunt", "inkteo": "InkTeo",
    "mysys": "Mysys Shipping", "shipstation": SHIPSTATION, "fedex": "FedEx", "shipentegra": "Shipentegra", "shipink": "Shipink",
}
# Paneldeki bakiye firmaya borçtur (fatura bakiyesi)
DEBT_KINDS = {"fedex"}
ADMIN_NOTE = "Rexven admin · Kargo Wallet Bakiyeleri"
# Rexven admin ekranındaki satır adı → (firma, not eki); uzun ad önce
ADMIN_ROWS = (
    ("nestshipper atolye", "Nestshipper", " (Atolye)"),
    ("nestshipper", "Nestshipper", " (Aspol)"),
    ("shipstation uk", SHIPSTATION, " (UK)"),
    ("shipstation de", SHIPSTATION, " (DE)"),
    ("shipstation", SHIPSTATION, ""),
    ("shipentegra", "Shipentegra", ""),
    ("inkteo", "InkTeo", ""),
    ("mysys", "Mysys Shipping", ""),
    ("shiphunt", "ShipHunt", ""),
    ("shipink", "Shipink", ""),
    ("parknes", PARKNES, ""),
)
# $1.234,56 · $1,234.56 · $-45,10 · 12.345,00 TL · OCR'ın virgülü düşürdüğü "$2.100 50"
_MONEY = re.compile(r"(?<![\w.,/])([+-]?)\s?[$€£₺]?\s?([+-]?)(\d{1,3}(?:[.,\s]\d{3})+|\d+)[.,\s](\d{2})(?!\d|[./]\d)")
_BALANCE_WORDS = re.compile(r"balance|bakiye|available|wallet|credit|amount due|outstanding|toplam borc|vadesi|depozito|deposit|odeme yap", re.I)
_DUE_WORDS = re.compile(r"amount due|outstanding|borc|vadesi gecmis|past due", re.I)
# ShipStation hesapları (klasör adında); adsız = ABD
SHIPSTATION_ACCOUNTS = ("US", "UK", "DE")
_LEDGER_DATE = re.compile(r"\b(\d{2})[./](\d{2})[./](\d{4})\b")


class DumpError(ValueError):
    """Dosya hangi firmanın dökümü anlaşılamadı ya da okunamadı."""


@dataclass(frozen=True)
class DumpResult:
    carrier: str
    days: int
    labels: int
    balance: Decimal | None
    balance_day: date | None

    def summary(self) -> str:
        bal = f"; bakiye {self.balance} ({self.balance_day:%d.%m})" if self.balance is not None and self.balance_day else ""
        return f"{self.carrier}: {self.days} gün, {self.labels} etiket{bal}"


def detect(filename: str) -> tuple[str, str] | None:
    """(tür, hesap) adından (klasör adı + dosya adı); Nestshipper hesabı adda yoksa None."""
    name = _fold(filename)
    kind = next((k for key, k in KINDS if key in name), None)
    if kind is None:
        return None
    if kind == "nestshipper":
        account = next((a for a in platforms.BILL_ACCOUNTS["Nestshipper"] if _fold(a) in name), None)
        return (kind, account) if account else None
    if kind == "shipstation":
        words = set(re.findall(r"\w+", name))
        return kind, next((a for a in SHIPSTATION_ACCOUNTS if a.lower() in words), "")
    return kind, ""


def _sheets(data: bytes):  # noqa: ANN202 — openpyxl çalışma kitabı
    import openpyxl

    try:
        return openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl bozuk dosyada çeşitli hatalar fırlatır
        raise DumpError("Excel dosyası okunamadı") from exc


def money(text: str) -> list[Decimal]:
    """Satırdaki tutarlar (son iki hane kuruş; binlik ayırıcı nokta, virgül ya da boşluk)."""
    out = []
    for m in _MONEY.finditer(text):
        whole = re.sub(r"[.,\s]", "", m.group(3))
        value = Decimal(f"{whole}.{m.group(4)}")
        out.append(-value if "-" in (m.group(1) + m.group(2)) else value)
    return out


def admin_balances(lines: Sequence[str]) -> list[tuple[str, str, Decimal]]:
    """Rexven admin "Kargo Wallet Bakiyeleri" ekranı: (firma, not, bakiye USD), satırın son tutarı."""
    out: dict[tuple[str, str], Decimal] = {}
    for line in lines:
        name = _fold(line)
        row = next((r for r in ADMIN_ROWS if r[0] in name), None)
        amounts = money(line)
        if row is None or not amounts:
            continue
        out.setdefault((row[1], ADMIN_NOTE + row[2]), amounts[-1])
    return [(c, n, v) for (c, n), v in out.items()]


def panel_balance(lines: Sequence[str], debt: bool) -> tuple[Decimal, str] | None:
    """Tek firmanın panel ekranı: "Balance / Bakiye" satırındaki tutar; satırda yoksa altındaki
    tutarlı satırların toplamı (Mysys: hesap başına depozito), o da yoksa üstündeki ilk tutar
    (FedEx, Shipentegra: etiket tutarın altında). Borç ifadesi (amount due, vadesi geçmiş) ya da
    borç tutan firma (FedEx) eksi yazılır. Para birimi tutar satırından, yoksa ekranın tamamından."""
    whole = " ".join(lines)
    for i, line in enumerate(lines):
        if not _BALANCE_WORDS.search(_fold(line)):
            continue
        value: Decimal | None = None
        text = line
        if money(line):
            value = money(line)[0]
        else:
            below = []
            for nxt in lines[i + 1:]:
                found = money(nxt)
                if not found:
                    break
                below.append((nxt, found[0]))
            if below:
                value, text = sum((v for _, v in below), Decimal("0")), " ".join(t for t, _ in below)
            elif i > 0 and money(lines[i - 1]):
                value, text = money(lines[i - 1])[0], lines[i - 1]
        if value is None:
            continue
        if (debt or _DUE_WORDS.search(_fold(line))) and value > 0:
            value = -value
        if re.search(r"\$|\bUSD\b", text):
            cur = "USD"
        elif "€" in text or "£" in text:
            cur = "EUR" if "€" in text else "GBP"
        else:
            cur = "TRY" if re.search(r"₺|\bTL\b|\bTRY\b", f"{text} {whole}") else "USD"
        return value, cur
    return None


def ledger_balance(lines: Sequence[str]) -> tuple[date, Decimal] | None:
    """Parknes Credit_Ledger satırı (ekran görüntüsü): tarihli satırın son tutarı yürüyen bakiyedir
    (Excel dökümüyle aynı sütun); en yeni tarihli satır."""
    best: tuple[date, Decimal] | None = None
    for line in lines:
        m = _LEDGER_DATE.search(line)
        amounts = money(line)
        if not m or len(amounts) < 2:
            continue
        d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if best is None or d > best[0]:
            best = (d, amounts[-1])
    return best


def _texts(filename: str, data: bytes) -> list[str]:
    """Görsel, PDF ya da tablo → metin satırları (tablo hücreleri boşlukla birleşir)."""
    from pusula.finance import ocr

    head = data[:8]
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM")) or (head[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        texts = ocr.image_texts(data)
    elif head.startswith(b"%PDF"):
        texts = ocr.pdf_texts(data)
    elif head.startswith(b"PK"):
        texts = ["\n".join(" ".join(str(v) for v in row if v is not None) for ws in _sheets(data).worksheets for row in ws.iter_rows(values_only=True))]
    else:
        texts = [data.decode("utf-8-sig", errors="replace").replace(",", " , ").replace(";", " ")]
    # İlk okuma (düz) en temizi; ötekiler yalnız ilkinde bulunamazsa denenir
    return [line for text in texts for line in text.splitlines() if line.strip()]


def import_balance(conn: psycopg.Connection, kind: str, account: str, filename: str, data: bytes, day: date) -> DumpResult:
    """Ekran görüntüsü / PDF / tanınmayan tablo: yalnız bakiye."""
    lines = _texts(filename, data)
    if kind == "admin":
        rows = admin_balances(lines)
        if not rows:
            raise DumpError("Rexven admin ekranında kargo firması satırı okunamadı")
        for carrier, note, value in rows:
            platforms.save_panel_balance(conn, carrier, day, value, note)
        return DumpResult(f"Rexven admin ({len(rows)} firma)", 0, 0, sum((v for _, _, v in rows), Decimal("0")), day)
    carrier = CARRIER[kind]
    if kind == "parknes":
        ledger = ledger_balance(lines)
        if ledger is not None:
            platforms.save_panel_balance(conn, PARKNES, ledger[0], ledger[1], PARKNES_NOTE)
            return DumpResult(PARKNES, 0, 0, ledger[1], ledger[0])
    found = panel_balance(lines, kind in DEBT_KINDS)
    if found is None:
        # Rexven admin tablosundan kırpılmış satır ("ShipStation DE $674,36")
        rows = [r for r in admin_balances(lines) if r[0] == carrier]
        if kind == "shipstation":
            rows = [r for r in rows if r[1].endswith(f"({account})" if account and account != "US" else "Bakiyeleri")]
        if not rows:
            raise DumpError(f"{carrier}: dosyada bakiye (Balance / Bakiye) bulunamadı")
        for c, note, v in rows:
            platforms.save_panel_balance(conn, c, day, v, note)
        return DumpResult(carrier, 0, 0, sum((v for _, _, v in rows), Decimal("0")), day)
    value, currency = found
    note = f"{carrier} {account} panel ekranı" if account else f"{carrier} panel ekranı"
    platforms.save_panel_balance(conn, carrier, day, value, note, currency)
    return DumpResult(carrier, 0, 0, value, day)


def is_table(data: bytes) -> bool:
    head = data[:8]
    return head.startswith((b"PK", b"\xd0\xcf\x11\xe0")) or not (
        head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM", b"%PDF")) or (head[:4] == b"RIFF" and data[8:12] == b"WEBP")
    )


# Etiket dökümü okuyucusu olan türler; ötekilerde (ve görsel / PDF'te) yalnız bakiye okunur
LEDGER_KINDS = {"parknes", "nestshipper", "shiphunt", "inkteo", "mysys", "shipstation", "fedex"}


def import_file(conn: psycopg.Connection, filename: str, data: bytes, day: date, folder: str = "") -> DumpResult:
    """Drive'daki dosya: firma klasör ya da dosya adından; tablo dökümü etiketleriyle, görsel bakiyesiyle."""
    found = detect(f"{folder} {filename}")
    if found is None:
        raise DumpError(
            "Kargo firması anlaşılamadı: dosyayı firmanın klasörüne koyun (Parknes, Nestshipper Aspol / Atolye, ShipHunt,"
            " InkTeo, Mysys, ShipStation, FedEx, Shipentegra, Shipink, Rexven admin)"
        )
    kind, account = found
    if kind in LEDGER_KINDS and is_table(data):
        try:
            return import_dump(conn, f"{folder} {filename}".strip(), data)
        except DumpError:
            # Dökümün biçimi tanınmadı: içinde bakiye satırı varsa onu al
            return import_balance(conn, kind, account, filename, data, day)
    return import_balance(conn, kind, account, filename, data, day)


def import_dump(conn: psycopg.Connection, filename: str, data: bytes) -> DumpResult:
    found = detect(filename)
    if found is None:
        raise DumpError("Dosya adında kargo firması yok (Parknes, Nestshipper Aspol/Atolye, ShipHunt, InkTeo, Mysys, ShipStation, FedEx)")
    kind, account = found
    if kind not in LEDGER_KINDS:
        raise DumpError(f"{CARRIER.get(kind, kind)} için döküm okuyucusu yok; bakiye ekran görüntüsünden okunur")
    source = filename[:200]

    if kind == "parknes":
        wb = _sheets(data)
        days, balance = platforms.parse_parknes((ws.title, ws.iter_rows(values_only=True)) for ws in wb.worksheets)
        platforms.save_bills(conn, PARKNES, days, source)
        if balance:
            platforms.save_panel_balance(conn, PARKNES, balance[0], balance[1], PARKNES_NOTE)
        return DumpResult(PARKNES, len(days), sum(v[0] for v in days.values()), balance[1] if balance else None, balance[0] if balance else None)

    if kind == "fedex":
        from pusula.finance.fx import load_fx

        days_tl, _bulk = platforms.parse_fedex(_sheets(data).worksheets[0].iter_rows(values_only=True))
        if not days_tl:
            raise DumpError("FedEx dökümünde gönderi yok")
        fx = load_fx(conn, min(days_tl) - timedelta(days=7))
        days = {d: (n, fx.to_usd(v, "TRY", d)) for d, (n, v) in days_tl.items()}
        platforms.save_bills(conn, "FedEx", days, source)
        return DumpResult("FedEx", len(days), sum(v[0] for v in days.values()), None, None)

    if kind == "shipstation":
        costs = platforms.parse_shipstation_report(_sheets(data).worksheets[0].iter_rows(values_only=True))
        n, _rest, _rest_usd = platforms.save_order_costs(conn, SHIPSTATION, ("shipstation",), costs)
        return DumpResult(SHIPSTATION, len({d for d, _ in costs.values()}), n, None, None)

    if kind == "shiphunt":
        led = platforms.parse_shiphunt(csv.DictReader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))
        carrier = "ShipHunt"
    elif kind == "nestshipper":
        led = platforms.parse_nestshipper(_sheets(data).worksheets[0].iter_rows(values_only=True))
        carrier, source = "Nestshipper", f"{account}: {filename}"[:200]
    else:
        rows = _sheets(data).worksheets[0].iter_rows(values_only=True)
        led = platforms.parse_inkteo(rows) if kind == "inkteo" else platforms.parse_mysys(rows)
        carrier = "InkTeo" if kind == "inkteo" else "Mysys Shipping"
    days = {d: (v[0], v[1]) for d, v in led.days.items()}
    if not days:
        raise DumpError(f"{carrier} dökümünde etiket yok")
    platforms.save_bills(conn, carrier, days, source, account)
    platforms.save_carrier_labels(conn, carrier, led.labels)
    if led.balance:
        note = f"{carrier} {account} panel dökümü" if account else f"{carrier} panel dökümü"
        platforms.save_panel_balance(conn, carrier, led.balance[0].date(), led.balance[1], note)
    return DumpResult(
        carrier, len(days), sum(v[0] for v in days.values()),
        led.balance[1] if led.balance else None, led.balance[0].date() if led.balance else None,
    )
