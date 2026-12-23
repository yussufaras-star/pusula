"""Panelde bir rakama sağ tıklanınca görünen kısa kaynak notu: veri ilk nereden geldi, ne zaman.

Hesap bakiyesi (API / Drive ekstresi / elle), bilanço satırı (kökenine göre) ve kargo bakiyesi
için tek satırlık metin üretir. Saf fonksiyonlar; veriyi çağıran yükler.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from pusula.db.models import FinAccount
from pusula.metrics import TZ

PROVIDER = {
    "mercury": "Mercury API",
    "wise": "Wise API",
    "stripe": "Stripe API",
    "revolut": "Revolut API",
    "kuveytturk": "Kuveyt Türk API",
    "garanti": "Garanti API",
    "rexven": "Rexven iç API (NetBird'li senkron)",
    "kontoflux": "Kontoflux API (Commerzbank)",
    "csv": "ekstre yüklemesi",
    "manual": "elle girilen bakiye",
}

LINE_ORIGIN = {
    "planned": "Ödeme planı: elle girilen tek seferlik kalem",
    "intercompany": "Banka hareketlerindeki şirketler arası aktarımların neti",
    "wallet": "Rexven cüzdanları (iç API, günlük)",
    "receivable": "iyzico / Lidio (Rexven iç API, günlük); bankaya yolda: ödendi ama Kuveyt Ana Hesap'ta görünmeyen",
    "tax": "Tahmini vergi: Pusula'nın vergi hesabı (Vergi sekmesi ayarları)",
    "loan": "Girişimci alacakları: Rexven cüzdanına borç yüklemesi + elle onaylı kayıt",
    "payroll": "Personel listesi ve bordro: birikmiş, henüz ödenmemiş hak ediş",
    "manual": "Bilançoya elle girilen satır",
}


def _when(value: datetime | date | None) -> str:
    if value is None:
        return "tarih yok"
    if isinstance(value, datetime):
        return f"{value.astimezone(TZ):%d.%m.%Y %H:%M}"
    return f"{value:%d.%m.%Y}"


def account_source(a: FinAccount, drive: Mapping[str, Any] | None = None) -> str:
    """Ör. "Drive · Kuveyt Kart 7269 · son dosya Kuveyttürk KK 18.12.png (18.12.2026 20:58)"."""
    if drive:
        last = drive.get("last_file")
        head = f"Drive · {drive['folder']}" + (f" · son dosya {last} ({_when(drive.get('last_file_at'))})" if last else " · henüz dosya yok")
    else:
        head = PROVIDER.get(a.provider, a.provider)
    if a.type == "card" and a.provider == "csv":
        base = f"ekstredeki borç ({_when(a.anchor_on)}) + sonraki hareketler" if a.anchor_on else "ilk hareketten bu yana hareketlerin toplamı"
        return f"{head} · kart borcu: {base}"
    if a.type == "card" and a.provider == "mercury":
        return f"{head} · kart borcu: kesinleşmiş borç + bekleyen (pending) harcamalar · {_when(a.balance_at)}"
    return f"{head} · bakiye {_when(a.balance_at)}"


def line_source(line: Mapping[str, Any], accounts: Mapping[str, FinAccount], drive: Mapping[int, Mapping[str, Any]]) -> str:
    """Bilanço satırının kaynağı; hesap satırı hesabın kendi kaynağı."""
    origin = line.get("origin")
    if origin == "account":
        a = accounts.get(str(line.get("label")))
        return account_source(a, drive.get(a.id) if a.id is not None else None) if a else "Hesap bakiyesi"
    if str(line.get("label") or "").startswith("Clemta affiliate"):
        return ("Clemta API: REXVEN koduyla açılan şirketler × şirket başı komisyon (Startup Law ödemelerinin ortalaması)"
                " − Startup Law'dan gelen ödemeler; yeni şirket ya da yeni ödemeyle değişir")
    return LINE_ORIGIN.get(str(origin), str(origin))


def kargo_source(notes: list[tuple[str, date]]) -> str:
    """Kargo bakiyesinin kayıtları: firma paneli dökümü / ekranı, Rexven admin ekranı ya da elle."""
    return " + ".join(f"{note or 'elle'} ({_when(d)})" for note, d in notes) or "bakiye kaydı yok"
