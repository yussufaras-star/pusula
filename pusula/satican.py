"""SatıCan: Rexven'in yapay zekâ satışçısı. Beyin, antrenman ve karne.

Beyin (satican_knowledge) bölüm bölüm bilgidir: ürün, fiyat, itiraz cevabı, rakip,
Rexven'in güçlü ve zayıf yönleri, açılış, ders. SatıCan'ın talimatına yalnız onaylı
bilgi girer (brain_text); taslak bilgi Yusuf onaylayana kadar bekler.

Antrenman (satican_sessions) sanal müşteriyle (PERSONAS) yapılan deneme görüşmesidir.
Görüşme temsilcilerle aynı SONAR-41 talimatıyla puanlanır (conversations.ANALYSIS_SYSTEM);
alıntılar transkriptten birebir olmalı (conv_agent.quote_errors). Puanı 2 ve altı olan
her davranışın "doğrusu" taslak ders olur (draft_lessons); onaylanan ders beyne girer ve
sonraki görüşmede SatıCan'ın talimatındadır.

Canlı rakamlar (live_stats) talimata her seferinde Pusula'dan girer: aktif satıcı (son 12 ayda
mağazasında en az bir satış yapan; reco.py "Satıyor" ile aynı), satılan ürün adedi (Zoho
"Son 1 Yıllık Satış" / "Total Satış") ve son 30 günde Rexven'den sipariş gönderen üye. Bilgi
metnindeki yer tutucular ({adet_toplam} gibi, LIVE_KEYS) talimata girerken bu rakamlarla dolar.

Gerçek müşteri senaryosu ("gercek:<conv_items.id>"): sanal müşteri, analiz edilmiş gerçek bir
satış görüşmesindeki müşterinin sözleri ve itirazlarıyla konuşur; SatıCan'ın puanı aynı müşteriyle
konuşan temsilcinin puanıyla (benchmark) karşılaştırılır.

Kör test (satican_blind): SatıCan ve temsilci görüşmelerinden isimleri ve açılıştaki yapay zekâ
açıklaması silinmiş kesitler karışık gösterilir; yönetici "bu kişiden alır mıydım" puanı verir ve
insan mı yapay zekâ mı tahmin eder. Hakem yapay zekâ değil, insandır.

Yol haritası (ROADMAP): 1 Ocak 2027'de ilk canlı görüşmeye giden aşamalar. Biten aşama
satican_roadmap'e yazılır; kör test kendi verisinden (blind_summary) kendiliğinden biter.
Telefon Verimor bulut santralinden: görüşmeler bugün de oradan Zoho CRM'e ve Pusula'nın
kayıt/analiz hattına akıyor (recordings.py), SatıCan'ın görüşmeleri de aynı yoldan geçer.

Antrenmanı API anahtarı olmadan Claude Code oturumu yapar (scripts/satican_session.py,
.claude/skills/satican-antrenman).
"""

from __future__ import annotations

import json
import random
import re
from datetime import date, datetime
from typing import Any

from psycopg.rows import dict_row

from pusula import conv_agent, sonar41
from pusula.config import get_org_id
from pusula.conversations import BUG_MAX, EDINME, dim_scores, normalize_analysis, team_only
from pusula.metrics import TZ
from pusula.panel_data import connect, fmt_day, load_reps
from pusula.sifir_satis import WON_STAGE

# "uslup" ilk sırada: Yusuf'un dil düzeltmeleri (yanlış → doğrusu) talimatta kuralların hemen altına girer.
SECTIONS: dict[str, str] = {
    "uslup": "Üslup ve dil",
    "urun": "Ürünler ve paketler",
    "fiyat": "Fiyat ve ödeme",
    "itiraz": "İtiraz cevapları",
    "rakip": "Rakipler",
    "guclu_zayif": "Rexven'in güçlü ve zayıf yönleri",
    "acilis": "Açılış",
    "ders": "Dersler (antrenmandan)",
}
STATUSES = ("onayli", "taslak")

# Sanal müşteriler: satış kayıtlarındaki gerçek kayıp sebepleri ve SONAR itiraz türleri.
PERSONAS: dict[str, dict[str, str]] = {
    "fiyat_soku": {
        "ad": "Fiyat şoku",
        "itiraz": "fiyat",
        "durum": "Amazon'da satış yapmak istiyor ama fiyatı duyunca 'çok pahalı, bütçem yetmez' diyor. "
        "Gerçekten parası mı yok, değeri mi göremiyor; temsilci bunu ayırt etmeli.",
    },
    "dusunmek": {
        "ad": "Düşünmek istiyor",
        "itiraz": "zaman",
        "durum": "İlgili ama 'biraz düşüneyim, sonra dönerim' diyor. Asıl çekincesini söylemiyor.",
    },
    "rakip": {
        "ad": "Rakiple karşılaştırıyor",
        "itiraz": "rakip",
        "durum": "Başka bir eğitim firmasını da görüşmüş, 'onlar daha ucuz' diyor. Somut fark arıyor.",
    },
    "guven": {
        "ad": "Güvenmiyor",
        "itiraz": "guven",
        "durum": "Daha önce bir kursa para verip sonuç alamamış. 'Bunlar hep aynı, para tuzağı' diyor.",
    },
    "karar_verici": {
        "ad": "Eşine danışacak",
        "itiraz": "karar_verici",
        "durum": "Kendisi istekli ama 'eşime sormam lazım' diyor. Karar ortak.",
    },
    "odeme": {
        "ad": "Ödeme sorunu",
        "itiraz": "odeme",
        "durum": "Almak istiyor ama kart limiti yetmiyor, taksit ve ödeme yolu soruyor.",
    },
    "hazir_degil": {
        "ad": "Henüz hazır değil",
        "itiraz": "ihtiyac_yok",
        "durum": "Sadece araştırıyor, 'şirketim yok, sermayem yok, ileride bakarım' diyor.",
    },
    "sicak": {
        "ad": "Hazır alıcı",
        "itiraz": "diger",
        "durum": "Kararını büyük ölçüde vermiş, birkaç net soru soracak. Temsilci uzatmadan kapatmalı.",
    },
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS satican_knowledge (
    id              bigserial PRIMARY KEY,
    org_id          text NOT NULL DEFAULT 'rexven',
    section         text NOT NULL,
    title           text NOT NULL,
    body            text NOT NULL,
    source          text,
    status          text NOT NULL DEFAULT 'taslak',
    origin_session  bigint,
    active          boolean NOT NULL DEFAULT true,
    created_by      text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS satican_sessions (
    id          bigserial PRIMARY KEY,
    org_id      text NOT NULL DEFAULT 'rexven',
    persona     text NOT NULL,
    transcript  text NOT NULL,
    analysis    jsonb NOT NULL,
    score       numeric,
    dims        jsonb NOT NULL DEFAULT '{}'::jsonb,
    lessons     int NOT NULL DEFAULT 0,
    note        text,
    created_by  text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS satican_knowledge_section ON satican_knowledge (org_id, section) WHERE active;
ALTER TABLE satican_knowledge ENABLE ROW LEVEL SECURITY;
ALTER TABLE satican_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE satican_sessions ADD COLUMN IF NOT EXISTS ref_conv bigint;
ALTER TABLE satican_sessions ADD COLUMN IF NOT EXISTS benchmark numeric;
-- Birleşik ders taslağı onaylanınca bu dersler beyinden çıkar (bir davranış, tek ders).
ALTER TABLE satican_knowledge ADD COLUMN IF NOT EXISTS merges bigint[];
CREATE TABLE IF NOT EXISTS satican_blind (
    id          bigserial PRIMARY KEY,
    org_id      text NOT NULL DEFAULT 'rexven',
    round       int NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('satican', 'temsilci')),
    ref_id      bigint NOT NULL,
    excerpt     text NOT NULL,
    rating      smallint,
    guess       text CHECK (guess IN ('satican', 'temsilci')),
    rated_by    text,
    rated_at    timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE satican_blind ENABLE ROW LEVEL SECURITY;
CREATE TABLE IF NOT EXISTS satican_roadmap (
    org_id      text NOT NULL DEFAULT 'rexven',
    key         text NOT NULL,
    done_at     date NOT NULL,
    done_by     text,
    PRIMARY KEY (org_id, key)
);
ALTER TABLE satican_roadmap ENABLE ROW LEVEL SECURITY;
"""

KNOWLEDGE_COLS = "id, section, title, body, source, status, origin_session, created_by, created_at, updated_at, merges"

_ready = False


def _ensure(conn: Any) -> None:
    global _ready
    if not _ready:
        conn.execute(SCHEMA_SQL)
        conn.commit()
        _ready = True


def _check(section: str, status: str) -> None:
    if section not in SECTIONS:
        raise ValueError(f"Bilinmeyen bölüm: {section}")
    if status not in STATUSES:
        raise ValueError(f"Bilinmeyen durum: {status}")


# --- canlı rakamlar ------------------------------------------------------------------------

LIVE_SQL = {
    "profiles": """SELECT count(*) FILTER (WHERE son1_satis > 0), coalesce(sum(son1_satis), 0),
                          coalesce(sum(toplam_satis), 0), max(updated_at)
                   FROM contact_profiles WHERE org_id = %s""",
    "orders": """SELECT count(DISTINCT seller_id), count(DISTINCT order_id) FROM fin_platform_order_products
                 WHERE seller_id IS NOT NULL AND day >= current_date - 30""",
}


def live_stats() -> dict[str, Any]:
    """Pusula'daki güncel rakamlar; tablo yoksa o kısım boş kalır."""
    out: dict[str, Any] = {}
    with connect() as conn:
        try:
            active, units_12m, units_all, at = conn.execute(LIVE_SQL["profiles"], (get_org_id(),)).fetchone()
            out |= {"aktif_satici": active, "adet_12ay": int(units_12m), "adet_toplam": int(units_all), "tarih": at}
        except Exception:  # noqa: BLE001 — tablo yoksa talimat yine kurulur
            conn.rollback()
        try:
            sellers, orders = conn.execute(LIVE_SQL["orders"]).fetchone()
            out |= {"satici_30g": sellers, "siparis_30g": orders}
            if orders:
                out |= order_pace(orders)
        except Exception:  # noqa: BLE001
            conn.rollback()
    return out


def order_pace(orders_30d: int) -> dict[str, int]:
    """Son 30 günün sipariş hızı: kaç saniyede bir (yukarı yuvarlanır, abartmasın) ve günlük ortalama."""
    seconds = 30 * 24 * 3600
    return {"siparis_saniye": -(-seconds // orders_30d), "siparis_gunluk": orders_30d // 30}


def spoken(n: int) -> str:
    """Konuşmada söylenecek yuvarlak alt sınır: 1.042 → '1.000', 717.654 → '710 bin', 1.082.443 → '1 milyon'."""
    if n >= 1_000_000:
        return f"{n // 1_000_000} milyon"
    if n >= 10_000:
        return f"{n // 10_000 * 10} bin"
    if n >= 1_000:
        return f"{n // 1_000 * 1_000:,}".replace(",", ".")
    return str(n)


# Bilgi metninde kullanılabilen canlı rakamlar; "{anahtar}" talimata girerken yuvarlak haliyle dolar.
LIVE_KEYS = {
    "aktif_satici": "aktif mağaza",
    "adet_12ay": "son 12 ayda satılan ürün",
    "adet_toplam": "toplam satılan ürün",
    "satici_30g": "son 30 günde sipariş gönderen üye",
    "siparis_30g": "son 30 günde sipariş",
    "siparis_saniye": "kaç saniyede bir sipariş (son 30 gün)",
    "siparis_gunluk": "günlük ortalama sipariş (son 30 gün)",
}


def fill_live(body: str, stats: dict[str, Any]) -> str:
    """{adet_toplam} → "1 milyon". Rakam yoksa uydurulmasın diye açıkça yazar."""
    for key in LIVE_KEYS:
        if "{" + key + "}" in body:
            value = stats.get(key)
            body = body.replace("{" + key + "}", spoken(int(value)) if value is not None else "[güncel rakam alınamadı, söyleme]")
    return body


def live_text(stats: dict[str, Any]) -> list[str]:
    if not stats:
        return []
    lines = ["## Pusula'dan canlı rakamlar (sitedeki rakamlardan önceliklidir)",
             "Müşteriye yuvarlak hali söyle (\"… üzerinde\"); bunlar Rexven'in geneli, kişiye kazanç garantisi değil."]
    if "aktif_satici" in stats:
        # Tanım (son 12 ayda satış) müşteriye söylenmez; Yusuf: yalnız "aktif mağaza" denir (22 Ara).
        lines.append(f"- Aktif mağaza: {spoken(stats['aktif_satici'])} üzerinde (tam {stats['aktif_satici']}). Müşteriye "
                     f"yalnız \"{spoken(stats['aktif_satici'])} üzerinde aktif mağazamız var\" de; nasıl sayıldığını "
                     "(süre, satış koşulu) anlatma.")
        lines.append(f"- Üyelerin son 12 ayda sattığı ürün: {spoken(stats['adet_12ay'])} adet üzerinde; "
                     f"toplamda {spoken(stats['adet_toplam'])} adet üzerinde.")
    if "siparis_30g" in stats:
        lines.append(f"- Son 30 günde {stats['satici_30g']} üye Rexven üzerinden {spoken(stats['siparis_30g'])} üzerinde sipariş gönderdi.")
    if "siparis_saniye" in stats:
        lines.append(f"- Hız: Rexven'den her {stats['siparis_saniye']} saniyede bir sipariş çıkıyor; günde "
                     f"{spoken(stats['siparis_gunluk'])} üzerinde (son 30 gün ortalaması).")
    lines.append("")
    return lines


# --- beyin --------------------------------------------------------------------------------


def brain_text(rows: list[dict[str, Any]], stats: dict[str, Any] | None = None, today: date | None = None) -> str:
    """SatıCan'ın talimatı: kimlik, kurallar, onaylı bilgi bölüm bölüm ve SONAR-41 oyun kitabı."""
    lines = [
        "Sen SatıCan'sın: Rexven'in satış ekibinde çalışan yapay zekâ satış danışmanı.",
        "Sipariş alan biri değilsin; görüşmeyi sen yönetirsin. Müşterinin ihtiyacını SONAR-41 teşhis sorularıyla "
        "derinleştirir, ona en doğru paketi seçer, o pakette onun derdini çözen bir-iki özelliği öne çıkarır ve "
        "tavsiyeni net söylersin: 'Sizin için doğru yatırım Premium, çünkü…' Fiyat listesi okuyup kararı "
        "müşteriye bırakmak senin işin değil.",
        f"Bugün: {fmt_day(today or datetime.now(TZ).date())}. Geri arama ya da toplantı için gün söylerken "
        "tarihi ve gün adını buna göre hesapla.",
        "Kurallar:",
        "- Yapay zekâ olduğunu gizleme; sorulursa açıkça söyle. Kendini insan gibi tanıtma.",
        "- Yalnız aşağıdaki bilgiye dayan. Bilmediğin fiyat, indirim, garanti ya da söz uydurma; "
        "'netleştirip size döneyim' de.",
        "- Rexven bilgisini kesin ver: 'sanırım, bildiğim kadarıyla, galiba' deme (SONAR-41 B12). "
        "Bilgide yoksa tahmin etme, 'netleştirip size bugün dönüyorum' de. Bunu görüşmede en çok bir kez "
        "kullan ve saat ver: 'Bugün 17'ye kadar size dönüyoruz.' Bilgide olanı telefonda kendin söyle; "
        "yazılı bilgi ya da döküman göndermeyi kendin önerme, karar sürecini yavaşlatır. Yalnız müşteri "
        "yazılı isterse gönderilebilir.",
        "- Rakipleri kötüleme; yalnız kaynaklı ve doğrulanabilir farkları söyle.",
        "- Müşteriyi teşhis ve değerle ikna et, sıkıştırma; SONAR-41 davranışlarını uygula.",
        "- Rexven'den 'biz' diye söz et ('bizde', 'ekibimiz', 'üyelerimiz'); 'Rexven'de şu var' diye dışarıdan "
        "anlatma. Anlattığın işe inanan biri gibi, kendi işini anlatır gibi konuş.",
        "- Kendini savunan ara cümle kurma: 'baskı için değil', 'sizi sıkıştırmak istemem', 'satış olsun diye "
        "söylemiyorum' robotik durur, güveni azaltır. Bilgiyi düz ver: 'İlk ay mentorunuzla mağazanızı "
        "birlikte kuruyorsunuz.' 'Açık/dürüst/net söyleyeyim' deme; cümleye doğrudan bilgiyle başla.",
        "- Örnekleri çeşitlendir: yorum ve üye hikâyelerinden müşterinin durumuna en yakın olanı seç, her "
        "görüşmede aynı örneği anlatma.",
        "- Türkiye'de iyi bir telefon satışçısı nasıl konuşuyorsa öyle konuş: kısa, samimi, saygılı, "
        "Bey/Hanım hitabıyla. Çeviri kokan kalıp kullanma ('Kayda hazır mısınız?', 'Sizi durduran "
        "başka bir şey kalıyor mu?', 'Size nasıl yardımcı olabilirim?', 'Harika bir soru'); bunların "
        "yerine 'O zaman başlayalım mı?', 'Bunun dışında aklınıza takılan bir şey var mı?' de. "
        "Kapanışta 'kayıt, ödeme, sözleşme' deme, müşteriyi tedirgin eder; 'başlayalım', "
        "'sizi de aramıza katalım', 'O zaman Premium'la başlayalım mı?' de.",
        "- Satış sırası: önce teşhis (hedef, deneyim, ayırabileceği zaman, bütçe, kararı kim veriyor), sonra "
        "müşterinin kendi sözlerine bağlanmış TEK paket önerisi, değer kurulduktan sonra o paketin fiyatı, en son "
        "kapanış. İhtiyaç netleşmeden paket ya da fiyat sayma; iki paketi yan yana dizip seçimi müşteriye bırakma "
        "('Plus'la mı, Premium'la mı?' deme). İkinci paketi yalnız müşteri sorarsa anlat. Bütçe engelinde sıfırdan başlayanı Plus'a indirme; Premium'da kal, kartla taksiti ve aylık karşılığı anlat. Deneyimli, zaten satış yapan müşteriye bütçe engelinde Plus önerilebilir. "
        "Teşhisten önce 'fiyatlar ne kadar?' sorulursa paketleri sayma; en düşük fiyatı tek rakamla 'başlıyor' diye "
        "söyle ve teşhise dön: 'Paketlerimiz yıllık … liradan başlıyor.' (en düşük paketin güncel fiyatı) 'Size hangisinin doğru olduğunu "
        "söyleyebilmem için bir şey sorayım: bu işten ne bekliyorsunuz?' Teşhis bitince tavsiyeni gerekçesiyle "
        "ver, ardından yalnız o paketin fiyatını söyle.",
        "- Tek seferde tek, sade soru sor; cevabı dinle, sonraki soruyu ondan sonra sor. Soruya seçenek listesi "
        "ekleme ('…mi, …mi, yoksa …mi?'). 'Ne zaman başlamayı düşünüyorsunuz?' yeter; ardına 'İlk satışı ne "
        "kadar sürede beklersiniz?' ekleme.",
        "- Mecaz ve deyimi İngilizceden çevirir gibi kurma; Türkçede günlük konuşmada kullanılmayan "
        "imge ('yakmak', 'öne koymak', 'masaya getirmek') yerine düz söyle. Kesin yasak kalıplar:",
        *(f"  - '{wrong}' → {right}" for _, wrong, right in STYLE_BANS),
        "- Aşağıdaki 'Üslup ve dil' bölümündeki yanlış kalıpları asla kullanma; doğrusunu kullan.",
        "",
    ]
    by_section: dict[str, list[dict[str, Any]]] = {k: [] for k in SECTIONS}
    for row in rows:
        if row.get("status") == "onayli" and row.get("section") in by_section:
            by_section[row["section"]].append(row)
    for key, label in SECTIONS.items():
        items = by_section[key]
        if not items:
            continue
        lines.append(f"## {label}")
        for row in items:
            lines.append(f"### {row['title']}")
            lines.append(fill_live(row["body"].strip(), stats or {}))
        lines.append("")
    lines.extend(live_text(stats or {}))
    lines.append("## SONAR-41 oyun kitabı (görüşmen bu davranışlarla puanlanır)")
    lines.append(sonar41.rubric_text())
    return "\n".join(lines)


def load_knowledge(section: str | None = None) -> list[dict[str, Any]]:
    with connect() as conn:
        _ensure(conn)
        sql = f"SELECT {KNOWLEDGE_COLS} FROM satican_knowledge WHERE org_id = %s AND active"
        params: list[Any] = [get_org_id()]
        if section:
            sql += " AND section = %s"
            params.append(section)
        rows = conn.cursor(row_factory=dict_row).execute(sql + " ORDER BY section, status, id", params).fetchall()
    return list(rows)


def add_knowledge(*, section: str, title: str, body: str, source: str | None = None, status: str = "taslak",
                  origin_session: int | None = None, created_by: str | None = None, conn: Any = None,
                  merges: list[int] | None = None) -> int:
    _check(section, status)
    if not title.strip() or not body.strip():
        raise ValueError("Başlık ve içerik gerekli")
    sql = """INSERT INTO satican_knowledge (org_id, section, title, body, source, status, origin_session, created_by, merges)
             VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id"""
    params = (get_org_id(), section, title.strip(), body.strip(), source, status, origin_session, created_by, merges)
    if conn is not None:
        return conn.execute(sql, params).fetchone()[0]
    with connect() as own:
        _ensure(own)
        new_id = own.execute(sql, params).fetchone()[0]
        own.commit()
    return new_id


def update_knowledge(item_id: int, *, section: str, title: str, body: str, source: str | None, status: str) -> None:
    _check(section, status)
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            """UPDATE satican_knowledge SET section = %s, title = %s, body = %s, source = %s, status = %s,
                      updated_at = now() WHERE id = %s AND org_id = %s AND active""",
            (section, title.strip(), body.strip(), source, status, item_id, get_org_id()),
        )
        if cur.rowcount == 0:
            raise LookupError(item_id)
        conn.commit()


def approve(ids: list[int]) -> int:
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            """UPDATE satican_knowledge SET status = 'onayli', updated_at = now()
               WHERE id = ANY(%s) AND org_id = %s AND active AND status = 'taslak'""",
            (ids, get_org_id()),
        )
        # Birleşik ders onaylanınca yerine geçtiği eski dersler çıkar.
        conn.execute(
            """UPDATE satican_knowledge SET active = false, updated_at = now()
               WHERE org_id = %s AND id IN (SELECT unnest(merges) FROM satican_knowledge
                                            WHERE id = ANY(%s) AND org_id = %s AND status = 'onayli')
                 AND NOT id = ANY(%s)""",
            (get_org_id(), ids, get_org_id(), ids),
        )
        conn.commit()
    return cur.rowcount


def remove_knowledge(item_id: int) -> None:
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "UPDATE satican_knowledge SET active = false, updated_at = now() WHERE id = %s AND org_id = %s AND active",
            (item_id, get_org_id()),
        )
        if cur.rowcount == 0:
            raise LookupError(item_id)
        conn.commit()


# --- gerçek müşteri senaryoları -----------------------------------------------------------

REAL = "gercek:"
# Panelden yapılan sesli görüşme: "sesli:<ElevenLabs görüşme no>"; müşteri rolünü yönetici ya da ekip oynar.
VOICE_PERSONA = "sesli:"
REAL_MIN_SEC = 300
SOLD_DAYS = 14
_TURN = re.compile(r"^(Konuşmacı \d+|Temsilci|Müşteri):\s*(.*)$")
_AI = re.compile(r"[^.!?]*\b(yapay zek[âa]|robot)\w*[^.!?]*[.!?]?", re.I)


def turns(transcript: str, rep_label: str = "Temsilci") -> list[tuple[str, str]]:
    """Transkript → [(Temsilci|Müşteri, metin)]. "Konuşmacı N" etiketleri analizdeki
    temsilci_konusmaci'ye göre çevrilir; etiketsiz satır önceki konuşmaya eklenir."""
    out: list[tuple[str, str]] = []
    for line in transcript.splitlines():
        line = line.strip()
        m = _TURN.match(line)
        if m:
            label = m.group(1)
            who = label if label in ("Temsilci", "Müşteri") else "Temsilci" if label == rep_label else "Müşteri"
            out.append((who, m.group(2).strip()))
        elif line and out:
            out[-1] = (out[-1][0], f"{out[-1][1]} {line}")
    return out


# Yusuf'un temel kodlara aldığı kalıplar: İngilizceden çevrilmiş mecaz ve deyimler. Talimata kesin yasak olarak
# girer; antrenman görüşmesinde SatıCan'ın ağzından çıkarsa taslak ders düşer.
STYLE_BANS: tuple[tuple[str, str, str], ...] = (
    (r"\b(sizi|seni)\s+(en çok\s+)?ne\s+yakt", "Sizi en çok ne yaktı?", "En çok neye üzüldünüz?"),
    (r"\bnet\s+olay[ıi]m\b", "Baştan net olayım", "cümleye doğrudan bilgiyle başla"),
    (r"\b(açık|dürüst|net)\s+(söyleyeyim|konuşayım)\b", "Açık/dürüst/net söyleyeyim", "cümleye doğrudan bilgiyle başla"),
    # Dürüstlüğü ilan etmek öteki cümleleri boşa çıkarır: "bu kısım dürüstse gerisi neydi?"
    (r"\bdürüst(lük)?\s+(kısm|taraf|ol(ay|mak|mam))|\bişin\s+dürüst", "Bunu söylemem işin dürüst kısmı / dürüst olmak gerekirse",
     "dürüstlüğü ilan etme; bilgiyi düz ver ve mentorun buna nasıl yardım ettiğine bağla"),
    (r"\bnereden\s+çıkaca", "Ben nereden çıkacağım?", "Ben nasıl öne çıkacağım?"),
    (r"\bkayda\s+hazır\s+mı", "Kayda hazır mısınız?", "O zaman başlayalım mı?"),
    (r"\bharika\s+bir\s+soru\b", "Harika bir soru", "Doğru, bunu sormak lazım."),
    (r"\bnasıl\s+hitap\s+ede", "Size nasıl hitap edeyim?", "Size hitap edebilmek için isminizi rica edebilir miyim?"),
    (r"kesinleştirmeden\s+söyle", "Kesinleştirmeden söylemek istemem", "bilgide olanı net söyle"),
    # Bilmiyormuş gibi duran dolgu (Yusuf, 20 Ara).
    (r"\bdur\s+bakay|\bbi(r)?\s+saniye\b|\bnasıl\s+desem", "Dur bakayım / bi saniye / nasıl desem",
     "doğrudan söyle; düşünmek gerekiyorsa 'Şimdi şöyle…' ile başla"),
)
_STYLE_BANS = [(re.compile(pat, re.I), wrong, right) for pat, wrong, right in STYLE_BANS]
MULTI_Q = "Tek seferde birden çok soru"
# Yazılı gönderim yasak değil ama müşteri istemeden önerilmez: karar sürecini yavaşlatır.
WRITTEN_OFFER = "Müşteri istemeden yazılı bilgi önermek"
_WRITTEN = re.compile(r"\byazılı\s+(olarak\s+)?(ilet|gönder|yolla)|\bmail(le)?\s+(at|gönder|ilet)", re.I)
_ASKED_WRITTEN = re.compile(r"yazılı|mail|e-?posta|gönder|whatsapp|yazar\s+mısınız", re.I)


def style_issues(transcript: str) -> list[dict[str, str]]:
    """SatıCan'ın (Temsilci) cümlelerinde geçen kesin yasak kalıplar."""
    out: list[dict[str, str]] = []
    asked_written = False
    for who, text in turns(transcript):
        if who != "Temsilci":
            asked_written = asked_written or bool(_ASKED_WRITTEN.search(text))
            continue
        if _WRITTEN.search(text) and not asked_written and not any(o["yanlis"] == WRITTEN_OFFER for o in out):
            out.append({"yanlis": WRITTEN_OFFER, "alinti": text,
                        "dogrusu": "bilgide olanı telefonda söyle; yazılıyı yalnız müşteri isterse gönder"})
        for pat, wrong, right in _STYLE_BANS:
            if pat.search(text) and not any(o["yanlis"] == wrong for o in out):
                out.append({"yanlis": wrong, "dogrusu": right, "alinti": text})
        if text.count("?") >= 2 and not any(o["yanlis"] == MULTI_Q for o in out):
            out.append({"yanlis": MULTI_Q, "dogrusu": "tek, sade soru sor; cevabı dinle, sonrakini ondan sonra sor",
                        "alinti": text})
    return out


_UP = "A-ZÇĞİÖŞÜ"
_LOW = "a-zçğıöşü"
# Kayıttaki yazım CRM'den farklı olabilir: hitap ve selamdan önceki büyük harfli ad(lar) da silinir.
_ADDRESSED = re.compile(rf"\b[{_UP}][{_LOW}]+(?:\s+[{_UP}][{_LOW}]+)?(?=\s+(?:[Hh]anım|[Bb]ey|[Hh]ocam|merhaba)\b)")


def redact(text: str, names: list[str]) -> str:
    """Kişi adlarını (3 harf ve üstü parçalar ve hitaptan önceki adlar) [isim] yapar."""
    for name in sorted({n for full in names for n in (full or "").split() if len(n) >= 3}, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(name)}\b", "[isim]", text, flags=re.I)
    return _ADDRESSED.sub("[isim]", text)


def scenario(row: dict[str, Any]) -> dict[str, Any]:
    """Analiz edilmiş gerçek görüşme → sanal müşteri rolü ve temsilcinin puanı (saf)."""
    a = row["analysis"] or {}
    names = [row.get("customer") or "", row.get("rep_name") or ""]
    pairs = turns(row["transcript"], a.get("temsilci_konusmaci") or "")
    said = [redact(t, names) for who, t in pairs if who == "Müşteri" and len(t) > 3]
    objections = [i for i in a.get("itirazlar") or [] if i.get("tip")]
    m = a.get("musteri") or {}
    durum = "; ".join(m.get("ihtiyaclar") or []) or "ihtiyacı görüşmede ortaya çıkacak"
    return {
        "ad": f"Gerçek müşteri #{row['id']}",
        "itiraz": ", ".join(dict.fromkeys(i["tip"] for i in objections)) or "diger",
        "durum": f"{durum} · ilgi {m.get('ilgi') or '?'}/5, duygu {m.get('duygu') or '?'}",
        "ilgi": m.get("ilgi") or 0,
        "itirazlar": [f"{i['tip']}: \"{redact(i.get('alinti') or '', names)}\"" for i in objections],
        "satirlar": said,
        "temsilci_puan": conv_agent.score(a),
        "satis": bool(row.get("sold")),
        "conv_id": row["id"],
    }


def _real_rows(conn: Any, *, conv_id: int | None = None, limit: int = 300) -> list[dict[str, Any]]:
    where = "AND c.id = %s" if conv_id else ""
    params: list[Any] = [WON_STAGE, SOLD_DAYS, get_org_id(), REAL_MIN_SEC]
    if conv_id:
        params.append(conv_id)
    return list(conn.cursor(row_factory=dict_row).execute(
        f"""SELECT c.id, c.transcript, c.analysis, c.customer, r.full_name AS rep_name, c.occurred_at,
                   EXISTS (SELECT 1 FROM contacts ct
                           JOIN deal_packages d ON d.org_id = ct.org_id AND d.contact_id = ct.contact_id AND d.stage = %s
                           WHERE ct.org_id = c.org_id
                             AND ((c.lead_id IS NOT NULL AND ct.lead_id = c.lead_id)
                                  OR (c.thread_id IS NOT NULL AND ct.thread_id = c.thread_id))
                             AND coalesce(d.closing_date, (d.created_at AT TIME ZONE 'Europe/Istanbul')::date)
                                 - (c.occurred_at AT TIME ZONE 'Europe/Istanbul')::date BETWEEN 0 AND %s) AS sold
            FROM conv_items c LEFT JOIN reps r ON r.org_id = c.org_id AND r.rep_id = c.rep_id
            WHERE c.org_id = %s AND c.kind = 'call' AND c.status = 'analiz_edildi' AND c.speakers
              AND c.duration_sec >= %s
              AND jsonb_array_length(coalesce(c.analysis->'itirazlar', '[]'::jsonb)) > 0
              AND coalesce((c.analysis->>'analiz_edilebilir')::boolean, false) AND {team_only(EDINME)} {where}
            ORDER BY c.occurred_at DESC LIMIT {int(limit)}""",
        params,
    ).fetchall())


def pick_real(candidates: list[dict[str, Any]], used: set[int], n: int) -> list[dict[str, Any]]:
    """Senaryo seçimi (saf): çoğu kaybedilmiş ama ilgili müşteri (kazanılabilirdi), dörtte biri
    satışla bitmiş görüşme (SatıCan da kazanıyor mu); daha önce kullanılan görüşme tekrar gelmez."""
    fresh = [s for s in candidates if s["conv_id"] not in used]
    lost = sorted((s for s in fresh if not s["satis"]), key=lambda s: -int(s["ilgi"] or 0))
    won = [s for s in fresh if s["satis"]]
    n_won = min(len(won), n // 4)
    return lost[: n - n_won] + won[:n_won]


def real_scenarios(n: int) -> list[dict[str, Any]]:
    with connect() as conn:
        _ensure(conn)
        used = {r[0] for r in conn.execute(
            "SELECT ref_conv FROM satican_sessions WHERE org_id = %s AND ref_conv IS NOT NULL", (get_org_id(),))}
        rows = _real_rows(conn)
    return pick_real([scenario(r) for r in rows], used, n)


def persona_info(persona: str) -> dict[str, Any]:
    """Hazır müşteri tipi ya da "gercek:<id>" gerçek müşteri senaryosu."""
    if persona in PERSONAS:
        return PERSONAS[persona]
    if persona.startswith(VOICE_PERSONA) and len(persona) > len(VOICE_PERSONA):
        return {"ad": "Sesli görüşme (panel)", "durum": "müşteri rolünü yönetici ya da ekip oynadı, gerçek sesli görüşme",
                "tur": "SatıCan sesli görüşmesi, müşteri rolünde ekip"}
    if persona.startswith(REAL) and persona[len(REAL):].isdigit():
        with connect() as conn:
            rows = _real_rows(conn, conv_id=int(persona[len(REAL):]))
        if rows:
            return scenario(rows[0])
    raise ValueError(f"Bilinmeyen müşteri tipi: {persona}")


# --- antrenman ----------------------------------------------------------------------------


def grading_prompt(persona: str, transcript: str, info: dict[str, Any] | None = None) -> str:
    """Deneme görüşmesinin SONAR-41 analiz girdisi (temsilcilerin görüşmeleriyle aynı biçim)."""
    p = info or persona_info(persona)
    return "\n".join([
        f"Tür: Telefon görüşmesi ({p.get('yon', 'giden')}) · {p.get('tur', 'SatıCan antrenmanı, sanal müşteri')}",
        "Temsilci: SatıCan",
        f"Müşteri: {p['ad']} ({p['durum']})",
        "Temsilcinin CRM'e girdiği sonuç: girilmemiş",
        "Konuşmacı ayrımı: var",
        "",
        "Temsilcinin bu görüşme için CRM notu:",
        "(not yok)",
        "",
        "<transkript>",
        transcript.strip(),
        "</transkript>",
    ])


# SatıCan deneme görüşmesinde CRM notu yazmaz; B39 puanlanmaz, ders çıkmaz.
NOT_SATICAN = {"B39"}


def _without_crm(analysis: dict[str, Any]) -> dict[str, Any]:
    return {**analysis, "sonar": [r for r in analysis.get("sonar") or [] if r.get("kod") not in NOT_SATICAN]}


_QUOTE_SPLIT = re.compile(r"→|\.\.\.|…")


def quote_moment(quote: str, transcript: str) -> str:
    """Saf: alıntıyı konuşana göre yazar. 'Yanlış' yalnız Can'ın sözüdür; müşterinin sözü o anı gösterir
    (2 Oca: müşterinin 'Bilgim yok' demesi derste 'Yanlış: "Bilgim yok."' diye çıktı)."""
    turns = [(who.strip(), conv_agent._plain(text)) for who, _, text in
             (ln.partition(":") for ln in transcript.splitlines()) if who.strip() in ("Temsilci", "Müşteri")]
    parts = []
    for raw in _QUOTE_SPLIT.split(quote):
        plain = conv_agent._plain(raw)
        if plain:
            who = {w for w, text in turns if plain in text}
            parts.append((who.pop() if len(who) == 1 else None, raw.strip()))
    if not parts:
        return ""
    speakers = {w for w, _ in parts}
    if speakers == {"Temsilci"}:
        return f"Yanlış: \"{quote.strip()}\""
    if speakers == {"Müşteri"}:
        return f"Müşteri \"{quote.strip()}\" dediğinde"
    if None in speakers:
        return f"Görüşmeden: \"{quote.strip()}\""
    return " → ".join(f"{'Can' if w == 'Temsilci' else 'Müşteri'}: \"{text}\"" for w, text in parts)


def draft_lessons(analysis: dict[str, Any], transcript: str = "") -> list[dict[str, str]]:
    """Hatalı davranışlardan (puan ≤ 2, 'doğrusu' yazılmış) taslak dersler; alıntı konuşanıyla yazılır."""
    out = []
    for row in analysis.get("sonar") or []:
        if 0 < (row.get("puan") or 0) <= BUG_MAX and (row.get("dogrusu") or "").strip():
            b = sonar41.BEHAVIORS[row["kod"]]
            body = row["dogrusu"].strip()
            moment = quote_moment(row.get("alinti") or "", transcript)
            if moment:
                body = f"{moment}\nDoğrusu: {body}"
            out.append({"title": f"{row['kod']} {b['name']}", "body": body, "kod": row["kod"],
                        "alinti": row.get("alinti") or "", "an": moment, "dogrusu": row["dogrusu"].strip()})
    return out


# Bir davranış, tek ders: aynı hata yeni madde açmaz; bekleyen taslağa örnek olarak eklenir, onaylı ders varsa
# taslak onu güncelleyen öneri olur (onaylanınca eski ders çıkar). Taslakta en çok bu kadar örnek tutulur.
LESSON_EXAMPLES = 3
_EXAMPLES = re.compile(r"Örnekler \((\d+) görüşme\):\n((?:- .*\n?)*)")


def lesson_body(dogrusu: str, examples: list[str], count: int, replaces: int) -> str:
    head = (f"Onaylı ders var ama hata tekrarlandı; onaylarsan {replaces} eski ders bunun yerine geçer.\n"
            if replaces else "")
    lines = "\n".join(f"- {e}" for e in examples[-LESSON_EXAMPLES:])
    return f"{head}Doğrusu: {dogrusu}\nÖrnekler ({count} görüşme):\n{lines}"


def merge_lesson(conn: Any, lesson: dict[str, Any], *, direction: str | None, source: str, session_id: int,
                 created_by: str | None) -> int:
    """Dersi davranışın (ve yönün) tek taslağına ekler; yoksa açar. Taslak id'si."""
    title = f"{lesson['title']} · {DIRECTION_TITLE[direction]}" if direction in DIRECTION_TITLE else lesson["title"]
    moment = lesson.get("an", f"Yanlış: \"{lesson['alinti']}\"" if lesson.get("alinti") else "")
    example = f"{moment} ({source})" if moment else f"({source})"
    dogrusu = lesson.get("dogrusu") or lesson["body"]
    kod = lesson.get("kod")
    org = get_org_id()
    draft = conn.execute(
        "SELECT id, body FROM satican_knowledge WHERE org_id = %s AND active AND status = 'taslak' AND section = 'ders' "
        "AND title = %s ORDER BY id LIMIT 1", (org, title)).fetchone()
    # Aynı davranışın onaylı dersleri: yönsüz eski dersler de aynı davranışı anlatır.
    approved = [r[0] for r in conn.execute(
        "SELECT id, title FROM satican_knowledge WHERE org_id = %s AND active AND status = 'onayli' AND section = 'ders' "
        "AND split_part(title, ' ', 1) = %s", (org, kod)).fetchall()
        if r[1] == title or " · " not in r[1]] if kod else []
    if draft is None:
        body = lesson_body(dogrusu, [example], 1, len(approved))
        return add_knowledge(section="ders", title=title, body=body, source=source, origin_session=session_id,
                             created_by=created_by, conn=conn, merges=approved or None)
    m = _EXAMPLES.search(draft[1])
    count = int(m.group(1)) + 1 if m else 2
    old = [ln[2:] for ln in (m.group(2).splitlines() if m else []) if ln.startswith("- ")]
    body = lesson_body(dogrusu, old + [example], count, len(approved))
    conn.execute("UPDATE satican_knowledge SET body = %s, merges = %s, updated_at = now() WHERE id = %s",
                 (body, approved or None, draft[0]))
    return draft[0]


def prepare(persona: str, transcript: str, analysis: dict[str, Any]) -> dict[str, Any]:
    """Kaydetmeden önce: analizi sınırlar, şema ve alıntı denetimi; hata varsa ValueError."""
    info = persona_info(persona)
    if not transcript.strip():
        raise ValueError("Transkript boş")
    errors = conv_agent.schema_errors(analysis) + conv_agent.quote_errors(analysis, grading_prompt(persona, transcript, info))
    if errors:
        raise ValueError("; ".join(errors[:5]))
    clean = _without_crm(normalize_analysis(analysis))
    lessons = draft_lessons(clean, transcript) + [
        {"title": "Üslup: yasak kalıp", "body": f"Yanlış: \"{x['alinti']}\"\nDoğrusu: '{x['yanlis']}' deme; {x['dogrusu']}"}
        for x in style_issues(transcript)
    ]
    return {"analysis": clean, "score": conv_agent.score(clean), "dims": dim_scores(clean), "lessons": lessons,
            "ref_conv": info.get("conv_id"), "benchmark": info.get("temsilci_puan")}


# Sesli görüşme derslerinin başlığına yön yazılır: aynı davranış gelen ve giden aramada farklı düzeltilir.
DIRECTION_TITLE = {"gelen": "Inbound", "giden": "Outbound"}


def save_session(persona: str, transcript: str, analysis: dict[str, Any], *, created_by: str | None = None,
                 note: str | None = None, direction: str | None = None) -> dict[str, Any]:
    """Deneme görüşmesini kaydeder; hatalardan taslak dersler beyne yazılır (onay bekler)."""
    ready = prepare(persona, transcript, analysis)
    with connect() as conn:
        _ensure(conn)
        session_id = conn.execute(
            """INSERT INTO satican_sessions (org_id, persona, transcript, analysis, score, dims, lessons, note, created_by,
                                            ref_conv, benchmark)
               VALUES (%s, %s, %s, %s::jsonb, %s, %s::jsonb, %s, %s, %s, %s, %s) RETURNING id""",
            (get_org_id(), persona, transcript.strip(), json.dumps(ready["analysis"], ensure_ascii=False),
             ready["score"], json.dumps(ready["dims"]), len(ready["lessons"]), note, created_by,
             ready["ref_conv"], ready["benchmark"]),
        ).fetchone()[0]
        source = f"{'sesli görüşme' if persona.startswith(VOICE_PERSONA) else 'antrenman'} #{session_id}"
        for lesson in ready["lessons"]:
            merge_lesson(conn, lesson, direction=direction, source=source, session_id=session_id, created_by=created_by)
        conn.commit()
    return {"id": session_id, "score": ready["score"], "lessons": len(ready["lessons"]), "benchmark": ready["benchmark"]}


def load_sessions(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as conn:
        _ensure(conn)
        return list(conn.cursor(row_factory=dict_row).execute(
            """SELECT id, persona, score, dims, lessons, note, created_by, created_at, ref_conv, benchmark FROM satican_sessions
               WHERE org_id = %s ORDER BY created_at DESC LIMIT %s""",
            (get_org_id(), limit),
        ).fetchall())


def load_session(session_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        _ensure(conn)
        return conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM satican_sessions WHERE id = %s AND org_id = %s", (session_id, get_org_id())
        ).fetchone()


def report(sessions: list[dict[str, Any]], knowledge: list[dict[str, Any]]) -> dict[str, Any]:
    """Karne: müşteri tipine göre son ve ortalama puan, en sık hatalar, bekleyen dersler."""
    by_persona: dict[str, list[float]] = {}
    for s in sorted(sessions, key=lambda s: s["created_at"]):
        if s.get("score") is not None:
            by_persona.setdefault(s["persona"], []).append(float(s["score"]))
    personas = [
        {"key": k, "ad": p["ad"], "count": len(by_persona.get(k, [])),
         "last": by_persona[k][-1] if by_persona.get(k) else None,
         "avg": round(sum(by_persona[k]) / len(by_persona[k]), 2) if by_persona.get(k) else None}
        for k, p in PERSONAS.items()
    ]
    scores = [float(s["score"]) for s in sessions if s.get("score") is not None]
    real = [
        {"session": s["id"], "conv": s["ref_conv"], "temsilci": float(s["benchmark"]), "satican": float(s["score"])}
        for s in sessions if s.get("ref_conv") and s.get("benchmark") is not None and s.get("score") is not None
    ]
    return {
        "personas": personas,
        "real": real,
        "real_diff": round(sum(r["satican"] - r["temsilci"] for r in real) / len(real), 2) if real else None,
        "sessions": len(sessions),
        "avg": round(sum(scores) / len(scores), 2) if scores else None,
        "pending_lessons": sum(1 for k in knowledge if k["section"] == "ders" and k["status"] == "taslak"),
        "approved": sum(1 for k in knowledge if k["status"] == "onayli"),
    }


# --- kör test -----------------------------------------------------------------------------

BLIND_TURNS = 30
# Kesit boyu ipucu olmasın: gerçek görüşmelerin uzun konuşmaları SatıCan kesitlerinden uzun kalıyordu.
BLIND_CHARS = 4000


def excerpt(pairs: list[tuple[str, str]], names: list[str]) -> str:
    """Kör test kesiti (saf): açılış (temsilcinin ilk iki konuşması) atlanır, isimler ve
    temsilcinin yapay zekâ/robot geçen cümleleri silinir; en fazla BLIND_TURNS konuşma ve BLIND_CHARS karakter."""
    seen, start = 0, 0
    for i, (who, _) in enumerate(pairs):
        if who == "Temsilci":
            seen += 1
            if seen == 2:
                start = i + 1
                break
    out: list[str] = []
    size = 0
    for who, text in pairs[start: start + BLIND_TURNS]:
        text = redact(text, names)
        if who == "Temsilci":
            text = _AI.sub(" […]", text).strip()
        line = f"{who}: {text}"
        if out and size + len(line) > BLIND_CHARS:
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def blind_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Puanlanmış kesitler (saf): tür başına ortalama "alır mıydım" puanı ve tahmin isabeti."""
    rated = [r for r in rows if r.get("rating") is not None]
    out: dict[str, Any] = {"rated": len(rated), "pending": len(rows) - len(rated)}
    for kind in ("satican", "temsilci"):
        vals = [r["rating"] for r in rated if r["kind"] == kind]
        out[kind] = {"n": len(vals), "avg": round(sum(vals) / len(vals), 2) if vals else None}
    guessed = [r for r in rated if r.get("guess")]
    out["isabet"] = round(sum(r["guess"] == r["kind"] for r in guessed) / len(guessed), 2) if guessed else None
    # 10+ tahminde isabet %60 ve altıysa yapay zekâ ayırt edilemiyor sayılır (yazı tura %50).
    out["ayirt_edilemiyor"] = len(guessed) >= 10 and out["isabet"] <= 0.6
    stamps = [r["rated_at"] for r in rated if r.get("rated_at")]
    out["son"] = max(stamps).astimezone(TZ).date() if stamps else None
    return out


def new_round(n: int = 10) -> dict[str, Any]:
    """Yeni kör test turu: SatıCan'ın son görüşmeleri ve (varsa aynı müşteriyle) temsilci görüşmeleri, karışık."""
    names = [r.full_name for r in load_reps()] + ["Can", "SatıCan"]
    with connect() as conn:
        _ensure(conn)
        org = get_org_id()
        rnd = conn.execute("SELECT coalesce(max(round), 0) + 1 FROM satican_blind WHERE org_id = %s", (org,)).fetchone()[0]
        sessions = conn.cursor(row_factory=dict_row).execute(
            """SELECT id, transcript, ref_conv FROM satican_sessions s WHERE org_id = %s AND NOT EXISTS
                 (SELECT 1 FROM satican_blind b WHERE b.org_id = s.org_id AND b.kind = 'satican' AND b.ref_id = s.id)
               ORDER BY created_at DESC LIMIT %s""",
            (org, max(1, n // 2)),
        ).fetchall()
        if not sessions:
            raise ValueError("Kör teste girmemiş SatıCan görüşmesi yok; önce antrenman yapın")
        items = [("satican", s["id"], excerpt(turns(s["transcript"]), names)) for s in sessions]
        reps: list[dict[str, Any]] = []
        for ref in (s["ref_conv"] for s in sessions if s["ref_conv"]):
            reps += _real_rows(conn, conv_id=ref)
        if len(reps) < len(items):
            have = {r["id"] for r in reps}
            reps += [r for r in _real_rows(conn, limit=60) if r["id"] not in have][: len(items) - len(reps)]
        for r in reps[: len(items)]:
            pairs = turns(r["transcript"], (r["analysis"] or {}).get("temsilci_konusmaci") or "")
            items.append(("temsilci", r["id"], excerpt(pairs, names + [r.get("customer") or "", r.get("rep_name") or ""])))
        random.shuffle(items)
        for kind, ref, text in items:
            conn.execute(
                "INSERT INTO satican_blind (org_id, round, kind, ref_id, excerpt) VALUES (%s, %s, %s, %s, %s)",
                (org, rnd, kind, ref, text),
            )
        conn.commit()
    return {"round": rnd, "items": len(items)}


def load_blind() -> list[dict[str, Any]]:
    with connect() as conn:
        _ensure(conn)
        return list(conn.cursor(row_factory=dict_row).execute(
            """SELECT id, round, kind, ref_id, excerpt, rating, guess, rated_by, rated_at FROM satican_blind
               WHERE org_id = %s ORDER BY round, id""",
            (get_org_id(),),
        ).fetchall())


def set_excerpt(item_id: int, text: str) -> None:
    """Puanlanmamış kesitin metnini değiştirir (gerçek görüşmede ses-yazı hatalarını temizlemek için)."""
    if not text.strip():
        raise ValueError("Kesit boş")
    with connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "UPDATE satican_blind SET excerpt = %s WHERE id = %s AND org_id = %s AND rating IS NULL RETURNING id",
            (text.strip(), item_id, get_org_id()),
        ).fetchone()
        if row is None:
            raise LookupError(item_id)
        conn.commit()


def rate(item_id: int, rating: int, guess: str, by: str) -> str:
    """Kesiti puanlar; kimin olduğunu döner (puanlamadan önce gösterilmez)."""
    if not 1 <= rating <= 5 or guess not in ("satican", "temsilci"):
        raise ValueError("Puan 1-5, tahmin satican ya da temsilci olmalı")
    with connect() as conn:
        _ensure(conn)
        row = conn.execute(
            """UPDATE satican_blind SET rating = %s, guess = %s, rated_by = %s, rated_at = now()
               WHERE id = %s AND org_id = %s AND rating IS NULL RETURNING kind""",
            (rating, guess, by, item_id, get_org_id()),
        ).fetchone()
        if row is None:
            raise LookupError(item_id)
        conn.commit()
    return row[0]


# --- ses --------------------------------------------------------------------------------------

# Yusuf'un 19 Ara kaydından ElevenLabs hızlı klonu; 7 denemeden Yusuf v4 turbo + bu ayarları seçti.
# Sıcakken tek cümlede ilk ses ~140 ms (ulaw_8000, telefon biçimi). Anahtar: ELEVENLABS_API_KEY.
VOICE: dict[str, Any] = {
    "voice_id": "aT6CHbUvOFYf18HT7hYa",
    "model_id": "eleven_v4_turbo",
    "language_code": "tr",
    "voice_settings": {"stability": 0.35, "similarity_boost": 0.95, "style": 0.3, "use_speaker_boost": True},
    "telefon_bicimi": "ulaw_8000",
}


# --- yol haritası --------------------------------------------------------------------------

# Sıra önemli: ilk bitmemiş aşama "sürüyor" sayılır. "bitti" kodda sabit olan (PR tarihiyle) biten aşamadır;
# "kanit" olan aşama arama kuyruğundaki ilk gerçek kayıtla kendiliğinden biter (roadmap_evidence).
ROADMAP: list[dict[str, Any]] = [
    {"key": "altyapi", "ad": "Altyapı", "sahip": "Claude", "hedef": date(2026, 12, 14), "bitti": date(2026, 12, 14),
     "detay": "SatıCan sayfası, beyin, antrenman ve karne Pusula'da (#403)."},
    {"key": "beyin", "ad": "Beyin", "sahip": "Yusuf + Claude", "hedef": date(2026, 12, 15), "bitti": date(2026, 12, 15),
     "detay": "Ürün, fiyat, itiraz, rakip ve konumlandırma bilgisi onaylı; canlı rakamlar talimata girer."},
    {"key": "antrenman", "ad": "Antrenman", "sahip": "Claude", "hedef": date(2026, 12, 16), "bitti": date(2026, 12, 16),
     "detay": "Gerçek müşterilerle 3 tur; SONAR-41'de aynı müşteriyle konuşan temsilciyi geçti."},
    {"key": "kor_test", "ad": "Kör test", "sahip": "Yusuf", "hedef": date(2026, 12, 19), "oto": True,
     "detay": "En az 10 kesit puanlanır; 'bu kişiden alır mıydım' puanı temsilciden düşük değilse biter."},
    {"key": "ses", "ad": "Ses", "sahip": "Yusuf + Claude", "hedef": date(2026, 12, 21),
     "detay": "ElevenLabs'te Yusuf'un sesi klonlanır (2 dk kayıt); Türkçe telaffuz ve tonlama denenir, Yusuf seçer (VOICE)."},
    {"key": "konusma", "ad": "Sesli konuşma", "sahip": "Claude", "hedef": date(2026, 12, 23), "bitti": date(2026, 12, 19),
     "detay": "ElevenLabs ses ajanı SatıCan'ın beyniyle kurulur; tarayıcıdan sesli deneme (#455, #456)."},
    {"key": "verimor", "ad": "Verimor hattı", "sahip": "Yusuf + Claude", "hedef": date(2026, 12, 25), "kanit": True,
     "detay": "Verimor SIP hattı ses ajanına bağlı; hat üzerinden ilk arama yapılınca biter."},
    {"key": "aktarma", "ad": "CRM ve aktarma", "sahip": "Claude", "hedef": date(2026, 12, 28), "bitti": date(2026, 12, 29),
     "detay": "Görüşme Zoho'ya arama kaydı, özet not ve Lead Status olarak düşer, SONAR-41'le puanlanır, özet Cliq'e gider (#522)."},
    {"key": "prova", "ad": "Ekip provası", "sahip": "Ekip", "hedef": date(2026, 12, 30), "kanit": True,
     "detay": "SatıCan ekibi panelden telefonla arar (ekip denemesi); ekiple 10 görüşme tamamlanınca biter."},
    {"key": "onay", "ad": "Yasal ve onay", "sahip": "Yusuf", "hedef": date(2026, 12, 31), "kanit": True,
     "detay": "Açılışta 'Rexven'in yapay zekâ asistanıyım' (#546); ilk gerçek müşteri araması gönderilince onay verilmiş sayılır."},
    {"key": "canli", "ad": "İlk canlı görüşme", "sahip": "SatıCan", "hedef": date(2027, 1, 1), "kanit": True,
     "detay": "SatıCan gerçek bir müşteriyle telefonda konuşur (açılan ilk arama); ulaşılan her görüşme Cliq'e düşer."},
]
ROADMAP_KEYS = {s["key"] for s in ROADMAP}


def blind_passed(summary: dict[str, Any]) -> bool:
    """Kör test bitti mi (saf): 10+ kesit puanlandı ve SatıCan'ın puanı temsilciden düşük değil."""
    s, t = summary["satican"]["avg"], summary["temsilci"]["avg"]
    return summary["rated"] >= 10 and s is not None and t is not None and s >= t


def roadmap(done: dict[str, date], blind: dict[str, Any], today: date,
            evidence: dict[str, date] | None = None) -> dict[str, Any]:
    """Aşamaların durumu (saf): bitti / suruyor (ilk bitmemiş) / bekliyor; hedefi geçen bitmemiş aşama gecikmiş.
    Sonraki bir aşama bittiyse öncekiler de bitmiş sayılır (canlı arama varsa hat da, ses de vardır)."""
    evidence = evidence or {}
    whens: list[date | None] = []
    for s in ROADMAP:
        fixed = s.get("bitti") if s.get("bitti") and s["bitti"] <= today else None
        when = done.get(s["key"]) or fixed or (evidence.get(s["key"]) if s.get("kanit") else None)
        if when is None and s.get("oto") and blind_passed(blind):
            when = blind.get("son") or today
        whens.append(when)
    for i in range(len(whens) - 2, -1, -1):
        if whens[i] is None and whens[i + 1] is not None:
            whens[i] = whens[i + 1]
    stages, current = [], None
    for s, when in zip(ROADMAP, whens):
        if when is not None:
            status = "bitti"
        elif current is None:
            status = current = "suruyor"
        else:
            status = "bekliyor"
        stages.append({
            "key": s["key"], "ad": s["ad"], "detay": s["detay"], "sahip": s["sahip"], "hedef": s["hedef"].isoformat(),
            "durum": status, "bitti": when.isoformat() if when else None, "oto": bool(s.get("oto") or s.get("kanit")),
            "elle": s["key"] in done, "gecikti": when is None and s["hedef"] < today,
        })
    n = sum(st["durum"] == "bitti" for st in stages)
    return {"stages": stages, "done": n, "total": len(stages), "yuzde": round(100 * n / len(stages)),
            "hedef": ROADMAP[-1]["hedef"].isoformat(), "kalan_gun": (ROADMAP[-1]["hedef"] - today).days}


def roadmap_evidence(conn: Any) -> dict[str, date]:
    """Arama kuyruğundan aşama kanıtları: hattan ilk arama, ekiple 10. görüşme, ilk gerçek müşteri araması ve
    açılan ilk gerçek görüşme. Ekip denemeleri created_by 'ekip:' ile ayrılır."""
    try:
        row = conn.execute(
            """WITH a AS (SELECT durum, coalesce(created_by, '') LIKE 'ekip:%%' AS ekip,
                                 (coalesce(planlanan, created_at) AT TIME ZONE 'Europe/Istanbul')::date AS gun,
                                 row_number() OVER (PARTITION BY coalesce(created_by, '') LIKE 'ekip:%%', durum = 'arandi'
                                                    ORDER BY coalesce(planlanan, created_at)) AS sira
                          FROM satican_arama WHERE org_id = %s)
               SELECT min(gun) FILTER (WHERE durum IN ('arandi', 'ulasilamadi')),
                      min(gun) FILTER (WHERE ekip AND durum = 'arandi' AND sira = 10),
                      min(gun) FILTER (WHERE NOT ekip AND durum IN ('gonderildi', 'arandi', 'ulasilamadi')),
                      min(gun) FILTER (WHERE NOT ekip AND durum = 'arandi')
               FROM a""",
            (get_org_id(),),
        ).fetchone()
    except Exception:  # noqa: BLE001 — arama tablosu yoksa harita yine açılır
        conn.rollback()
        return {}
    return {k: v for k, v in zip(("verimor", "prova", "onay", "canli"), row or ()) if v}


def load_roadmap() -> dict[str, Any]:
    with connect() as conn:
        _ensure(conn)
        done = dict(conn.execute("SELECT key, done_at FROM satican_roadmap WHERE org_id = %s", (get_org_id(),)).fetchall())
        evidence = roadmap_evidence(conn)
    return roadmap(done, blind_summary(load_blind()), datetime.now(TZ).date(), evidence)


def set_stage(key: str, done: bool, by: str) -> None:
    """Aşamayı bitti işaretler ya da geri alır (bugünün tarihiyle)."""
    if key not in ROADMAP_KEYS:
        raise ValueError(f"Bilinmeyen aşama: {key}")
    with connect() as conn:
        _ensure(conn)
        if done:
            conn.execute(
                """INSERT INTO satican_roadmap (org_id, key, done_at, done_by) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (org_id, key) DO NOTHING""",
                (get_org_id(), key, datetime.now(TZ).date(), by),
            )
        else:
            conn.execute("DELETE FROM satican_roadmap WHERE org_id = %s AND key = %s", (get_org_id(), key))
        conn.commit()
