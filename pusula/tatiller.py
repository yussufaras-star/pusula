"""Banka tatilleri: Türkiye resmi tatilleri ve ABD (Federal Reserve) banka tatilleri.

Türkiye: sabit günler kuralla; Ramazan ve Kurban bayramı ay takvimine göre
kaydığı için RELIGIOUS tablosundan (Diyanet). Arife yarım gündür: tatil sayılmaz,
yalnız uyarı verilir. Tablo bitince covered() False döner ve ekran uyarır;
her yıl için yeni satır eklenmeli.

ABD: Fed'in 11 tatili. Pazara denk gelen Pazartesi kapalıdır; Cumartesiye
denk gelen için Fed Cuma açık kalır (bankalar o hafta sonu zaten kapalı).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

Region = Literal["tr", "us"]

TR_FIXED = {
    (1, 1): "Yılbaşı",
    (4, 23): "Ulusal Egemenlik ve Çocuk Bayramı",
    (5, 1): "Emek ve Dayanışma Günü",
    (5, 19): "Atatürk'ü Anma, Gençlik ve Spor Bayramı",
    (7, 15): "Demokrasi ve Milli Birlik Günü",
    (8, 30): "Zafer Bayramı",
    (10, 29): "Cumhuriyet Bayramı",
}
TR_FIXED_EVE = {(10, 28): "Cumhuriyet Bayramı arifesi"}

# yıl → (bayram adı, arife, bayramın ilk günü, gün sayısı)
RELIGIOUS: dict[int, list[tuple[str, date, date, int]]] = {
    2026: [
        ("Ramazan Bayramı", date(2026, 3, 19), date(2026, 3, 20), 3),
        ("Kurban Bayramı", date(2026, 5, 26), date(2026, 5, 27), 4),
    ],
    2027: [
        ("Ramazan Bayramı", date(2027, 3, 8), date(2027, 3, 9), 3),
        ("Kurban Bayramı", date(2027, 5, 15), date(2027, 5, 16), 4),
    ],
}


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Ayın n. <weekday> günü (0=Pzt); n=-1 son."""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def us_bank(year: int) -> dict[date, str]:
    fixed = {
        date(year, 1, 1): "Yılbaşı",
        date(year, 6, 19): "Juneteenth (Özgürlük Günü)",
        date(year, 7, 4): "Bağımsızlık Günü",
        date(year, 11, 11): "Gaziler Günü",
        date(year, 12, 25): "Noel",
    }
    out = {d + timedelta(days=1) if d.weekday() == 6 else d: name for d, name in fixed.items() if d.weekday() != 5}
    out.update({
        _nth_weekday(year, 1, 0, 3): "Martin Luther King Günü",
        _nth_weekday(year, 2, 0, 3): "Başkanlar Günü",
        _nth_weekday(year, 5, 0, -1): "Anma Günü (Memorial Day)",
        _nth_weekday(year, 9, 0, 1): "Emek Günü (Labor Day)",
        _nth_weekday(year, 10, 0, 2): "Columbus Günü",
        _nth_weekday(year, 11, 3, 4): "Şükran Günü",
    })
    return out


def tr_official(year: int) -> tuple[dict[date, str], dict[date, str]]:
    """(tam gün tatiller, arifeler)."""
    days = {date(year, m, d): name for (m, d), name in TR_FIXED.items()}
    eves = {date(year, m, d): name for (m, d), name in TR_FIXED_EVE.items()}
    for name, eve, first, length in RELIGIOUS.get(year, []):
        eves[eve] = f"{name} arifesi"
        for i in range(length):
            days[first + timedelta(days=i)] = name
    return days, eves


def covered(year: int) -> bool:
    """Türkiye'nin dini bayramları bu yıl için tabloda var mı."""
    return year in RELIGIOUS


_cache: dict[tuple[Region, int], tuple[dict[date, str], dict[date, str]]] = {}


def _year(region: Region, year: int) -> tuple[dict[date, str], dict[date, str]]:
    key = (region, year)
    if key not in _cache:
        _cache[key] = tr_official(year) if region == "tr" else (us_bank(year), {})
    return _cache[key]


def closed(d: date, region: Region) -> str | None:
    """Bankalar o gün tatilse adı."""
    return _year(region, d.year)[0].get(d)


def half_day(d: date, region: Region) -> str | None:
    return _year(region, d.year)[1].get(d)


def between(start: date, end: date, regions: tuple[Region, ...]) -> list[tuple[date, Region, str, bool]]:
    """[start, end] arasındaki tatiller ve arifeler: (gün, bölge, ad, yarım_gün)."""
    out = []
    for region in regions:
        for year in range(start.year, end.year + 1):
            days, eves = _year(region, year)
            out += [(d, region, n, False) for d, n in days.items() if start <= d <= end]
            out += [(d, region, n, True) for d, n in eves.items() if start <= d <= end]
    return sorted(out)
