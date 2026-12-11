"""Churn: aboneliği dolan müşterilerden vade gününe kadar yenilemeyenler.

Kural (yönetici, 13 Ekim):
- Abonelik açan satış: kazanılmış Rexven-Premium, Rexven-Plus,
  Rexven-Premium-Kamp veya Re-Co-Premium; her biri satış gününden 12 ay.
- Vade gününe kadar yeni bir abonelik satışı → yeniledi (süre o satıştan 12 ay).
- Ek süre yok: vade geçti ve yenileme yoksa kaybedildi. Sonradan satın
  alırsa "geri kazanıldı" ayrıca sayılır (churn oranından düşülmez).
- Aylık churn = kaybedilen / (yenileyen + kaybedilen), vadesi o ay dolan ve
  vadesi geçmiş müşterilerde. Yıllık: aynı oran 12 ay toplamıyla.
- İadeler churn'e girmez; iade oranı = iade / satış, ayrı.
Kaynak: deal_packages (contact_id ile), contact_profiles (sahip süzmesi).

CRM öncesi müşteriler (yönetici, 14 Ekim; churn operasyonu 2026 başından beri):
satışı CRM'de olmayan abonelik müşteri kaydındaki abonelik bitişinden kurulur.
- CRM'de abonelik satışı varsa ilk satış önceki dönemin yenilemesidir: vade = o
  satışın günü (Re-Co satışı kendi ayına "yeniledi" yazılır).
- CRM'de satış yoksa vade = Zoho "Abonelik Bitiş"; geçtiyse kaybedildi.
Tablo Ocak 2026'dan başlar (öncesinde yenilemeler CRM'de görünmez).

Re-Co (yönetici, 15 Ekim): Deals'teki her kazanılmış Re-Co satışı yenilemedir.
Dönem başında da olsa yok sayılmaz, vadeden sonra gelse de kayıp / geri
kazanma değil "yeniledi" olur (açık dönemin vade ayına yazılır). Müşteri
kaydında abonelik tarihi olmasa da ilk Re-Co önceki dönemin yenilemesidir.

Free (yönetici, 15 Ekim): Zoho müşteri kaydında paketi free'ye çekilmiş müşteri
aboneliğini yenilememiştir; free'ye geçtiği ay Re-Co yapmadığı aydır. Açık
dönemi "kaybedildi" olur ve free'ye geçiş gününe (Zoho timeline, free_since)
yazılır. Geçiş günü son abonelik satışından önceyse paket eskimiştir, yok sayılır.
Geçiş günü henüz okunmadıysa vade ayına yazılır.

Premium / Plus (yönetici, 15 Ekim): paketi Premium veya Plus (Elite de üst
paket) olmayan herkes churn olmuştur: free, Freemium, Inactive... hepsi yukarıdaki
free kuralına girer. Paketi Premium / Plus / Elite olan müşteri kaybedilmemiştir:
CRM'de yenileme satışı görünmese de vadesi geçen dönemi "yeniledi" sayılır.
Paket alanı boş müşteri: Premium'dan boşa çekildiyse free'dir (boşa çekildiği
gün kaybedildi); hiç paket girilmemişse (çoğu yeni satış) satış tarihlerine göre.

Kayıp ayı (4 Aralık): sektördeki yenileme kohortu gibi kayıp aboneliğin bittiği
aya yazılır. Paket vadeden ÖNCE free'ye çekildiyse (erken çıkış) geçiş gününe;
vadeden SONRA çekildiyse (CRM geç güncellendi) vade gününe. Böylece CRM'deki toplu
paket düzeltmeleri aylık oranı bozmaz.

Ücretli churn ve tam churn (yönetici, 4 Aralık): kaybedilen her müşteri bugünkü
durumuna göre üçe ayrılır —
- geri_kazanildi: vadeden sonra yeniden abonelik aldı;
- ucretsiz: ücretli paketi bıraktı ama Rexven'de e-ticarete devam ediyor (son 1
  yılda mağazasında satış var; paket free / Freemium / boş);
- tamamen: hesabı Inactive ya da son 1 yılda hiç satışı yok.
Ücretli churn = kaybedilen / vadesi dolan; tam churn = tamamen / vadesi dolan.
Kaybedilen ciro: kaybedilen dönemi açan son abonelik satışının tutarı.

Ölçülebilir kohort (4 Aralık, yönetici "hesap doğru değil"): oran yalnız vadesi
dolanların tamamı görünen aylardan hesaplanır.
- CRM Ekim 2025'te başladı; CRM'de satışı görülen ilk abonelikler Ekim 2026'da
  doldu. Öncesinde (Ocak–Eylül 2026) yenileyenler Re-Co satışından görünür ama
  yenilemeyen CRM öncesi müşteriler görünmez (Zoho "Abonelik Bitiş" yalnız güncel
  dönemi tutar): o aylar 0–%5 churn gösteriyordu. Tablo ve oran Ekim 2026'dan.
- CRM öncesi müşterinin ilk vadesi, ilk CRM satışının kendisinden kurulur ve hep
  "yeniledi" çıkar (yenilemeyen eşi görünmez): orana girmez.
- Süren ay orana girmez (vade günü gelmemişler yalnız erken yenileyenleri gösterir).

Kayıp sonrası ürün marjı (yönetici, 11 Aralık): ücretsize düşen müşteri abonelik
ödemez ama ürün göndermeye devam eder; Premium / Re-Co üye ürünü üretici
maliyetinin %10 fazlasına alır, ücretsiz pakette fiyat daha yüksektir. Yani kayıp
olmayabilir. Ölçüm: CRM kişisi Rexven satıcısına adıyla eşlenir (tek eşleşme),
vadeden sonraki siparişlerin marjı (fin_platform_order_products, USD) premium
fiyatındaki %10 marjla kıyaslanır. Fazla marj − kaybedilen aylık abonelik = net.
Kayıptan sonra da %15'in altında marjla alan müşteri Rexven'de hâlâ premium
fiyatındadır: paketi Rexven'de düşürülmeli. Her finans senkronundan sonra yeni
çıkanlar müşteri sahibine ve yöneticiye Cliq'ten bir kez bildirilir (price_notify).
Rexven iç API'sinde paket ucu yok; fiyatı Rexven'in kestiği sipariş tutarından görürüz.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Iterable

from pusula.config import get_org_id
from pusula.panel_ciro import add_months, month_first
from pusula.panel_data import connect
from pusula.sifir_satis import WON_STAGE

SUBSCRIPTION_PACKAGES = ("Rexven-Premium", "Rexven-Plus", "Rexven-Premium-Kamp", "Re-Co-Premium")
REFUND_STAGE = "İptaller-İadeler"
TERM_MONTHS = 12
CRM_START = date(2025, 10, 1)
CHURN_START = date(2026, 1, 1)
MEASURE_START = date(2026, 10, 1)
RENEWAL_PACKAGE = "Re-Co-Premium"
ACTIVE_PACKAGES = ("premium", "plus", "elite")


def is_active(paket: str | None) -> bool:
    return (paket or "").strip().lower() in ACTIVE_PACKAGES


def is_free(paket: str | None) -> bool:
    """Paket girilmiş ama Premium / Plus / Elite değil: churn."""
    return bool((paket or "").strip()) and not is_active(paket)


def plus_months(day: date, months: int) -> date:
    first = add_months(month_first(day), months)
    last_day = (add_months(first, 1) - first).days
    return first.replace(day=min(day.day, last_day))


# Yenileme dönemin son 6 ayında (veya sonrasında) yapılan satıştır; dönemin
# başındaki ek satış (ör. aynı hafta ikinci paket) yenileme sayılmaz.
RENEWAL_WINDOW = timedelta(days=183)


def due_events(
    purchases: Iterable[date], today: date, renewals: Iterable[date] = ()
) -> list[dict[str, Any]]:
    """Saf: bir müşterinin abonelik satış tarihleri → vade olayları.

    Sonuç: yeniledi (vadeye kadar yeni satış) | kaybedildi (vade geçti,
    yenileme yok; sonradan satın aldıysa geri_kazanildi) | bekliyor (vade gelmedi).
    renewals: Re-Co satış günleri; her biri açık dönemi "yeniledi" kapatır.
    """
    renewal = set(renewals)
    dates = sorted(set(purchases) | renewal)
    if not dates:
        return []
    events: list[dict[str, Any]] = []
    end = plus_months(dates[0], TERM_MONTHS)
    rest = dates[1:]
    while True:
        rest = [d for d in rest if d in renewal or d > end - RENEWAL_WINDOW]
        if not rest:
            sonuc = "bekliyor" if end >= today else "kaybedildi"
            events.append({"vade": end, "sonuc": sonuc, "geri_kazanildi": False})
            return events
        nxt, rest = rest[0], rest[1:]
        if nxt <= end or nxt in renewal:
            events.append({"vade": end, "sonuc": "yeniledi", "geri_kazanildi": False})
        elif end >= today:
            events.append({"vade": end, "sonuc": "bekliyor", "geri_kazanildi": False})
            return events
        else:
            events.append({"vade": end, "sonuc": "kaybedildi", "geri_kazanildi": True})
        end = plus_months(nxt, TERM_MONTHS)


def pre_crm_start(
    sales: list[tuple[date, str | None]], bas: date | None, bit: date | None
) -> date | None:
    """Saf: CRM öncesi müşterinin varsayılan ilk abonelik günü (vade 12 ay sonra).

    CRM öncesi: abonelik başlangıcı CRM'den önce, ya da CRM'deki ilk abonelik
    satışı Re-Co (yenileme). Satış varsa ilk satış vadedir; yoksa abonelik bitişi.
    """
    first = min(sales)[0] if sales else None
    first_pkg = min(sales)[1] if sales else None
    pre = (bas is not None and bas < CRM_START) or first_pkg == RENEWAL_PACKAGE or (not sales and bit is not None)
    if not pre:
        return None
    due = first if first is not None else bit
    return plus_months(due, -TERM_MONTHS) if due else None


LOST_STATES = ("ucretsiz", "tamamen", "geri_kazanildi")


def lost_state(info: dict[str, Any], event: dict[str, Any]) -> str:
    """Saf: kaybedilen dönemin bugünkü sonucu (LOST_STATES)."""
    if event.get("geri_kazanildi") or is_active(info.get("paket")):
        return "geri_kazanildi"
    if (info.get("paket") or "").strip().lower() == "inactive":
        return "tamamen"
    return "ucretsiz" if (info.get("son1") or 0) > 0 else "tamamen"


def sale_amount(info: dict[str, Any], day: date) -> float:
    """Saf: o güne kadarki son abonelik satışının tutarı (yoksa 0)."""
    amounts = [a for d, a in info.get("amounts") or [] if d <= day]
    return float(amounts[-1]) if amounts else 0.0


def monthly_churn(
    events: Iterable[dict[str, Any]], today: date, months_back: int = 12, months_ahead: int = 3, since: date = CHURN_START
) -> list[dict[str, Any]]:
    """Saf: vade olayları → ay satırları (en fazla 12 ay geri, Ocak 2026'dan; + önümüzdeki 3 ay).
    Kaybedilen olayın "durum"u (LOST_STATES) ve "tutar"ı varsa ayrıca toplanır."""
    start = max(add_months(month_first(today), -(months_back - 1)), since)
    stop = add_months(month_first(today), months_ahead)
    rows: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for e in events:
        m = month_first(e["vade"])
        if start <= m <= stop:
            rows[m][e["sonuc"]] += 1
            if e.get("paket_alani"):
                rows[m]["yeniledi_paket"] += 1
            if e["sonuc"] == "kaybedildi":
                state = e.get("durum") or ("geri_kazanildi" if e.get("geri_kazanildi") else "tamamen")
                rows[m][state] += 1
                rows[m]["kayip_ciro"] += e.get("tutar") or 0
    out = []
    m = start
    while m <= stop:
        r = {k: int(v) if k != "kayip_ciro" else v for k, v in rows.get(m, {}).items()}
        decided = r.get("yeniledi", 0) + r.get("kaybedildi", 0)
        # Gelecek ayda yalnız erken yenileyenler görünür; oran yanıltır.
        shown = bool(decided) and m <= month_first(today)
        out.append(
            {
                "ay": m,
                "vadesi_gelen": decided + r.get("bekliyor", 0),
                "yeniledi": r.get("yeniledi", 0),
                # Yenilemesi satışla değil yalnız Zoho'da paketi hâlâ Premium / Plus olmasıyla görünen.
                "yeniledi_paket": r.get("yeniledi_paket", 0),
                "kaybedildi": r.get("kaybedildi", 0),
                "geri_kazanildi": r.get("geri_kazanildi", 0),
                "ucretsiz": r.get("ucretsiz", 0),
                "tamamen": r.get("tamamen", 0),
                "bekliyor": r.get("bekliyor", 0),
                "kayip_ciro": round(float(r.get("kayip_ciro", 0)), 2),
                "churn": round(100 * r.get("kaybedildi", 0) / decided, 1) if shown else None,
                "tam_churn": round(100 * r.get("tamamen", 0) / decided, 1) if shown else None,
            }
        )
        m = add_months(m, 1)
    return out


def period_churn(rows: list[dict[str, Any]]) -> dict[str, Any]:
    lost = sum(r["kaybedildi"] for r in rows)
    renewed = sum(r["yeniledi"] for r in rows)
    decided = lost + renewed
    full = sum(r.get("tamamen", 0) for r in rows)
    return {
        "yeniledi": renewed,
        "yeniledi_paket": sum(r.get("yeniledi_paket", 0) for r in rows),
        "kaybedildi": lost,
        "geri_kazanildi": sum(r["geri_kazanildi"] for r in rows),
        "ucretsiz": sum(r.get("ucretsiz", 0) for r in rows),
        "tamamen": full,
        "kayip_ciro": round(sum(r.get("kayip_ciro", 0) for r in rows), 2),
        "churn": round(100 * lost / decided, 1) if decided else None,
        "tam_churn": round(100 * full / decided, 1) if decided else None,
        "yenileme": round(100 * renewed / decided, 1) if decided else None,
    }


def contact_events(info: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """Saf: müşteri kaydı (sales, pre, paket) → vade olayları; Re-Co satışları
    yenileme, paketi free'ye çekilmişse açık dönem kaybedildi, Premium / Plus
    ise vadesi geçen açık dönem yeniledi."""
    pre = info.get("pre")
    starts = ([pre] if pre else []) + [d for d, _ in info["sales"]]
    renewals = [d for d, pkg in info["sales"] if pkg == RENEWAL_PACKAGE]
    events = due_events(starts, today, renewals) if starts else []
    if events and is_active(info.get("paket")) and events[-1]["sonuc"] == "kaybedildi":
        # Kanıtı satış değil Zoho paket alanı: kartta ayrıca sayılır.
        events[-1] = {**events[-1], "sonuc": "yeniledi", "paket_alani": True}
    since = info.get("free_since")
    emptied = not (info.get("paket") or "").strip() and since is not None
    if not events or not (is_free(info.get("paket")) or emptied):
        return events
    last_sale = max((d for d, _ in info["sales"]), default=None)
    if since and last_sale and since < last_sale:
        return events
    if since:
        # Vadeden önce çekildiyse erken çıkış (geçiş günü), sonra çekildiyse vade günü.
        end = events[-1]["vade"]
        events[-1] = {"vade": min(since, end), "sonuc": "kaybedildi", "geri_kazanildi": False, "free": True}
    elif events[-1]["sonuc"] == "bekliyor":
        events[-1] = {**events[-1], "sonuc": "kaybedildi", "free": True}
    return events


UPCOMING_DAYS = 60
LOST_DAYS = 120


def action_lists(
    contacts: dict[str, dict[str, Any]], today: date
) -> dict[str, list[dict[str, Any]]]:
    """Saf: müşteri başına satışlar → iş listeleri.

    yaklasan: vadesi önümüzdeki 60 günde dolacak, henüz yenilemeyenler (vade sırası).
    kaybedilen: son 120 günde vadesi geçip yenilemeyen, geri de dönmeyenler (geri
    kazanma listesi; en yeni kayıp önce). Paketi free'ye çekilenlerde vade =
    free'ye geçiş günü (free=True); geçiş günü bilinmiyorsa süre sınırı yok.
    contacts: contact_id → {name, owner, sales: [(gün, paket)], pre: CRM öncesi
    varsayılan başlangıç | None, paket/bas: müşteri kaydından}.
    """
    upcoming: list[dict[str, Any]] = []
    lost: list[dict[str, Any]] = []
    for cid, info in contacts.items():
        sales = sorted(info["sales"])
        pre = info.get("pre")
        events = contact_events(info, today)
        if not events:
            continue
        last = events[-1]
        base = {
            "contact_id": cid,
            "musteri": info.get("name") or "—",
            "sahip": info.get("owner"),
            "paket": sales[-1][1] if sales else (info.get("paket") or "CRM öncesi"),
            "son_satis": sales[-1][0] if sales else (info.get("bas") or pre),
            "satis_sayisi": len(sales),
            "crm_oncesi": pre is not None,
            "vade": last["vade"],
            "free": bool(last.get("free")),
            "paket_zoho": info.get("paket"),
            "son1": info.get("son1"),
            "tutar": sale_amount(info, last["vade"]),
        }
        days = (last["vade"] - today).days
        if last["sonuc"] == "bekliyor" and days <= UPCOMING_DAYS:
            upcoming.append({**base, "kalan_gun": days})
        elif last["sonuc"] == "kaybedildi" and (-days <= LOST_DAYS or (base["free"] and days > 0)):
            lost.append({**base, "gecen_gun": -days, "durum": lost_state(info, last)})
    upcoming.sort(key=lambda r: (r["vade"], r["musteri"]))
    lost.sort(key=lambda r: (r["gecen_gun"], r["musteri"]))
    return {"yaklasan": upcoming, "kaybedilen": lost}


# Premium / Re-Co üyenin ürün fiyatı: üretici maliyeti + %10.
PREMIUM_MARKUP = 0.10
# Kayıptan sonraki son 30 günde marj bunun altındaysa hâlâ premium fiyatından alıyor.
PREMIUM_PRICE_MAX = 0.15
PRICE_WINDOW = 30
PRICE_MIN_ORDERS = 5
# Kayıptan sonra bundan kısa süre geçtiyse aylık rakam oynak: özete girmez.
MIN_AFTER_DAYS = 14
DAYS_PER_MONTH = 30.4

Orders = list[tuple[date, float, float, int]]  # (gün, satış $, üretici maliyeti $, sipariş)


def name_key(name: str | None) -> str:
    """Saf: CRM kişi adı ↔ Rexven satıcı adı eşlemesi için sade biçim."""
    s = (name or "").replace("İ", "i").replace("I", "ı").lower().translate(str.maketrans("ıçğöşü", "icgosu"))
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", s)).strip()


def _sums(xs: Orders) -> tuple[float, float, int]:
    return sum(x[1] for x in xs), sum(x[2] for x in xs), sum(x[3] for x in xs)


def after_churn_margin(lost: list[dict[str, Any]], orders: dict[int, Orders], try_per_usd: float, end: date) -> dict[str, Any]:
    """Saf: ücretsize düşen müşterilerin kayıptan sonraki ürün marjı ↔ kaybedilen abonelik.

    lost: {contact_id, musteri, sahip, vade, tutar (TL, yıllık abonelik), seller_ids}.
    orders: Rexven satıcısı → siparişler (USD); end: sipariş verisinin son günü.
    Tutarlar TL (güncel kurla); aylık = kayıptan sonra geçen güne bölünmüş.
    """
    rows: list[dict[str, Any]] = []
    for item in lost:
        vade = item["vade"]
        sids = item.get("seller_ids") or []
        gun = (end - vade).days
        base = {k: item.get(k) for k in ("contact_id", "musteri", "sahip", "vade", "tutar")}
        abonelik_ay = (item.get("tutar") or 0) / 12
        if len(sids) != 1 or gun < 0:
            rows.append({**base, "eslesti": len(sids) == 1, "gun": gun, "abonelik_ay": round(abonelik_ay)})
            continue
        own = orders.get(sids[0], [])
        sb, kb, nb = _sums([o for o in own if vade - timedelta(days=90) <= o[0] < vade])
        sa, ka, na = _sums([o for o in own if vade <= o[0] <= end])
        sr, kr, nr = _sums([o for o in own if vade <= o[0] <= end and o[0] > end - timedelta(days=PRICE_WINDOW)])
        marj = (sa - ka) * try_per_usd
        fazla = (sa - ka * (1 + PREMIUM_MARKUP)) * try_per_usd
        months = gun / DAYS_PER_MONTH
        fazla_ay = fazla / months if gun >= MIN_AFTER_DAYS else None
        rows.append({
            **base,
            "eslesti": True,
            "gun": gun,
            "siparis_once": nb,
            "marj_once": round(100 * (sb - kb) / kb, 1) if kb else None,
            "siparis": na,
            "marj_orani": round(100 * (sa - ka) / ka, 1) if ka else None,
            "marj": round(marj),
            "fazla": round(fazla),
            "abonelik_ay": round(abonelik_ay),
            "marj_ay": round(marj / months) if fazla_ay is not None else None,
            "fazla_ay": round(fazla_ay) if fazla_ay is not None else None,
            "net_ay": round(fazla_ay - abonelik_ay) if fazla_ay is not None else None,
            "siparis_son": nr,
            "marj_son": round(100 * (sr - kr) / kr, 1) if kr else None,
            "premium_fiyat": nr >= PRICE_MIN_ORDERS and kr > 0 and (sr - kr) / kr < PREMIUM_PRICE_MAX,
        })
    rows.sort(key=lambda r: (r.get("net_ay") is None, -(r.get("net_ay") or 0), r["musteri"] or ""))
    counted = [r for r in rows if r.get("net_ay") is not None]
    abonelik = sum(r["abonelik_ay"] for r in counted)
    fazla_ay = sum(r["fazla_ay"] for r in counted)
    return {
        "musteri": len(lost),
        "eslesen": sum(1 for r in rows if r["eslesti"]),
        "gonderen": sum(1 for r in rows if r.get("siparis")),
        "olculen": len(counted),
        "abonelik_ay": round(abonelik),
        "marj_ay": round(sum(r["marj_ay"] for r in counted)),
        "fazla_ay": round(fazla_ay),
        "net_ay": round(fazla_ay - abonelik),
        "karsilama": round(100 * fazla_ay / abonelik, 1) if abonelik else None,
        "kazandiran": sum(1 for r in counted if r["net_ay"] > 0),
        "premium_fiyat": sum(1 for r in rows if r.get("premium_fiyat")),
        "premium_marj": round(100 * PREMIUM_MARKUP),
        "kur": round(try_per_usd, 2),
        "veri_son": end,
        "satirlar": rows,
    }


def load_after_churn(conn: Any, lost: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Ücretsize düşenlerin Rexven siparişleri; sipariş tablosu ya da kur yoksa None."""
    from pusula.finance.fx import load_fx

    ok = conn.execute(
        "SELECT to_regclass('fin_platform_order_products') IS NOT NULL AND to_regclass('fin_platform_sellers') IS NOT NULL"
    ).fetchone()
    if not lost or not ok or not ok[0]:
        return None
    end = conn.execute("SELECT max(day) FROM fin_platform_order_products").fetchone()[0]
    rate = load_fx(conn, end - timedelta(days=30)).rate("TRY") if end else None
    if not end or not rate:
        return None
    sellers: dict[str, list[int]] = defaultdict(list)
    for sid, name in conn.execute("SELECT seller_id, name FROM fin_platform_sellers").fetchall():
        sellers[name_key(name)].append(int(sid))
    lost = [{**i, "seller_ids": sellers.get(name_key(i["musteri"]), [])} for i in lost]
    ids = sorted({i["seller_ids"][0] for i in lost if len(i["seller_ids"]) == 1})
    orders: dict[int, Orders] = defaultdict(list)
    for sid, day, satis, maliyet, n in conn.execute(
        """
        SELECT seller_id, day, sum(satis)::float, sum(maliyet)::float, count(*) FILTER (WHERE satis > 0)::int
        FROM fin_platform_order_products
        WHERE currency = 'USD' AND seller_id = ANY(%s)
        GROUP BY 1, 2
        """,
        [ids],
    ).fetchall():
        orders[int(sid)].append((day, satis, maliyet, n))
    return after_churn_margin(lost, orders, 1 / float(rate), end)


PRICE_ALERT_LOG_SQL = """
CREATE TABLE IF NOT EXISTS churn_price_alert_log (
    contact_id text NOT NULL,
    vade       date NOT NULL,
    sent_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (contact_id, vade)
);
ALTER TABLE churn_price_alert_log ENABLE ROW LEVEL SECURITY;
"""


def price_alert_text(rows: list[dict[str, Any]], panel: str | None) -> str:
    """Saf: hâlâ premium fiyatından alan eski aboneler için Cliq mesajı."""
    lines = [f"*{len(rows)} eski abone hâlâ premium fiyatından ürün alıyor*",
             f"Ücretli paketi bıraktılar ama son {PRICE_WINDOW} günde ürünü %{round(100 * PREMIUM_PRICE_MAX)}'in altında marjla aldılar."
             " Rexven'de paketleri hâlâ Premium görünüyor olabilir: düşürülmeli ya da yeniden abone yapılmalı."]
    for r in rows:
        lines.append(
            f"• [{r['musteri']}](https://crm.zoho.com/crm/tab/Contacts/{r['contact_id']}) · {r.get('sahip') or 'sahipsiz'}"
            f" · paket bitti {r['vade']:%d.%m} · son {PRICE_WINDOW} gün {r['siparis_son']} sipariş, marj %{r['marj_son']}"
        )
    if panel:
        lines.append(f"[Elde tutma › Churn]({panel.rstrip('/')}/#/elde-tutma)")
    return "\n".join(lines)


def price_notify(conn: Any, today: date, send: Any) -> int:
    """Yeni "hâlâ premium fiyatında" müşterileri sahiplerine ve yöneticiye bir kez bildirir."""
    from pusula.block_share import apply_shadow, load_sales_reps
    from pusula.panel_auth import ADMIN_EMAIL
    from pusula.config import panel_url

    after = load_churn(today).get("kayip_sonrasi") or {}
    flagged = [r for r in after.get("satirlar") or [] if r.get("premium_fiyat")]
    if not flagged:
        return 0
    conn.execute(PRICE_ALERT_LOG_SQL)
    sent = {(c, v) for c, v in conn.execute("SELECT contact_id, vade FROM churn_price_alert_log").fetchall()}
    fresh = [r for r in flagged if (r["contact_id"], r["vade"]) not in sent]
    if not fresh:
        return 0
    emails = {r.full_name: r.email for r in load_sales_reps() if r.email}
    to = ",".join(sorted({ADMIN_EMAIL, *(emails[r["sahip"]] for r in fresh if r.get("sahip") in emails)}))
    body, shadow, is_shadow = apply_shadow(price_alert_text(fresh, panel_url()), to)
    send(body, shadow if is_shadow else to)
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO churn_price_alert_log (contact_id, vade) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            [(r["contact_id"], r["vade"]) for r in fresh],
        )
    return len(fresh)


def load_contacts(conn: Any, owner: str | None = None) -> dict[str, dict[str, Any]]:
    """Abonelik müşterileri: contact_id → {name, owner, sales, amounts, paket, bas,
    free_since, son1, pre}. contact_events / action_lists girdisi."""
    org_id = get_org_id()
    owner_sql = " AND c.owner_name = %s" if owner else ""
    params: list[Any] = [list(SUBSCRIPTION_PACKAGES), org_id, WON_STAGE]
    if owner:
        params.append(owner)
    purchases = conn.execute(
        f"""
        SELECT d.contact_id, coalesce(d.closing_date, (d.created_at AT TIME ZONE 'Europe/Istanbul')::date),
               d.package, c.full_name, c.owner_name, coalesce(d.amount, 0)::float
        FROM deal_packages d
        LEFT JOIN contact_profiles c ON c.org_id = d.org_id AND c.contact_id = d.contact_id
        WHERE d.package = ANY(%s) AND d.org_id = %s AND d.stage = %s
          AND d.contact_id IS NOT NULL {owner_sql}
        """,
        params,
    ).fetchall()
    # CRM öncesi müşteriler: abonelik başlangıç/bitiş müşteri kaydından.
    profiles = conn.execute(
        f"""
        SELECT c.contact_id, c.full_name, c.owner_name, c.paket, c.abonelik_bas, c.abonelik_bit,
               (to_jsonb(c) ->> 'free_since')::date, c.son1_satis
        FROM contact_profiles c
        WHERE c.org_id = %s AND (c.abonelik_bas IS NOT NULL OR c.abonelik_bit IS NOT NULL
               OR NOT lower(coalesce(c.paket, '')) = ANY(%s)) {owner_sql}
        """,
        [org_id, list(ACTIVE_PACKAGES), *([owner] if owner else [])],
    ).fetchall()
    contacts: dict[str, dict[str, Any]] = {}
    for cid, day, package, name, owner_name, amount in purchases:
        if day:
            info = contacts.setdefault(str(cid), {"name": name, "owner": owner_name, "sales": [], "amounts": []})
            info["sales"].append((day, package))
            info["amounts"].append((day, amount))
    for info in contacts.values():
        info["amounts"].sort()
    for cid, name, owner_name, paket, bas, bit, free_since, son1 in profiles:
        info = contacts.get(str(cid))
        if info is None:
            if bit is None:
                continue
            info = contacts.setdefault(str(cid), {"name": name, "owner": owner_name, "sales": []})
        info.update({"paket": paket, "bas": bas, "free_since": free_since, "son1": son1})
        info["pre"] = pre_crm_start(info["sales"], bas, bit)
    for info in contacts.values():
        if "pre" not in info:
            # Müşteri kaydında abonelik tarihi yok: ilk satış Re-Co ise yine yenileme.
            info["pre"] = pre_crm_start(info["sales"], None, None)
    return contacts


def load_churn(today: date, owner: str | None = None) -> dict[str, Any]:
    org_id = get_org_id()
    with connect() as conn:
        ok = conn.execute(
            """SELECT to_regclass('deal_packages') IS NOT NULL AND to_regclass('contact_profiles') IS NOT NULL
                      AND EXISTS (SELECT 1 FROM information_schema.columns
                                  WHERE table_name = 'deal_packages' AND column_name = 'contact_id')"""
        ).fetchone()
        if not ok or not ok[0]:
            return {"available": False}
        contacts = load_contacts(conn, owner)
        owner_sql = " AND c.owner_name = %s" if owner else ""
        refunds = conn.execute(
            f"""
            SELECT date_trunc('month', coalesce(d.closing_date, (d.created_at AT TIME ZONE 'Europe/Istanbul')::date))::date,
                   count(*) FILTER (WHERE d.stage = %s)::int,
                   count(*) FILTER (WHERE d.stage = %s)::int
            FROM deal_packages d
            LEFT JOIN contact_profiles c ON c.org_id = d.org_id AND c.contact_id = d.contact_id
            WHERE d.package = ANY(%s) AND d.org_id = %s {owner_sql}
            GROUP BY 1
            """,
            [REFUND_STAGE, WON_STAGE, list(SUBSCRIPTION_PACKAGES), org_id, *([owner] if owner else [])],
        ).fetchall()
        events = []
        free_lost: list[dict[str, Any]] = []
        pre_count = 0
        for cid, info in contacts.items():
            pre_count += 1 if info.get("pre") else 0
            for i, e in enumerate(contact_events(info, today)):
                if i == 0 and info.get("pre") and info["sales"]:
                    continue  # vade = ilk CRM satışı: hep "yeniledi", yenilemeyen eşi görünmez
                # İlk yenileme: CRM'de satışı görülen müşterinin ilk vadesi (CRM öncesi değil).
                e = {**e, "ilk": i == 0 and not info.get("pre")}
                if e["sonuc"] == "kaybedildi":
                    e = {**e, "durum": lost_state(info, e), "tutar": sale_amount(info, e["vade"])}
                    if e["durum"] == "ucretsiz" and MEASURE_START <= e["vade"] < month_first(today):
                        free_lost.append(
                            {"contact_id": cid, "musteri": info.get("name"), "sahip": info.get("owner"), "vade": e["vade"], "tutar": e["tutar"]}
                        )
                events.append(e)
        # Karttaki "ücretsize düştü" ile aynı küme: kapanmış ölçüm ayları.
        after_churn = load_after_churn(conn, free_lost)
    months = monthly_churn(events, today, since=MEASURE_START)
    closed = month_first(today)
    first_renewal = {
        key: period_churn([r for r in monthly_churn([e for e in events if e["ilk"] == flag], today, since=MEASURE_START)
                           if r["ay"] < closed])
        for key, flag in (("ilk", True), ("sonraki", False))
    }
    refund = {m: (iade, satis) for m, iade, satis in refunds}
    for r in months:
        iade, satis = refund.get(r["ay"], (0, 0))
        r["iade"] = iade
        r["satis"] = satis
        r["iade_orani"] = round(100 * iade / satis, 1) if satis else None
    past = [r for r in months if r["ay"] < closed]
    year = [r for r in past if r["ay"].year == today.year]
    measured = [r["ay"] for r in past if r["yeniledi"] + r["kaybedildi"]]
    return {
        "available": True,
        "owner": owner,
        "aylar": months,
        "son_12_ay": period_churn(past),
        "bu_yil": period_churn(year),
        # Sektörde ayrı izlenir: ilk yenileme (ilk yılın sonu) genelde en zor olanıdır.
        "yenileme_sirasi": first_renewal,
        "musteri": len(contacts),
        "crm_oncesi": pre_count,
        "baslangic": MEASURE_START,
        "olcum": {"bas": measured[0] if measured else None, "bit": measured[-1] if measured else None},
        **action_lists(contacts, today),
        "yaklasan_gun": UPCOMING_DAYS,
        "kaybedilen_gun": LOST_DAYS,
        "packages": SUBSCRIPTION_PACKAGES,
        "kayip_sonrasi": after_churn,
    }
