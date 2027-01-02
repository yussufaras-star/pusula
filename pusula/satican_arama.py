"""SatıCan'ın giden aramaları: arama listesi, kural, etiketle toplu arama ve ElevenLabs'e gönderim.

Kararlar (yönetici, 26 Ara):
- SatıCan ücretsiz eğitime kaydolanları (Zoho Lead_Source "Register") arar. İlk hafta yalnız mesai dışında
  (hafta içi 09-18, cumartesi 09-15 dışı, pazar) gelen kayıtlar; temsilci o arada aradıysa atlanır. Arama da
  mesai dışına düşmeli: 21:00'den sonra gelen kayıt sabaha kalırsa ekibe bırakılır (son 7 günde mesai dışı 24
  kaydın 21'ini temsilci ertesi sabah aradı; çift arama olmasın).
- Günlük sayı sınırı yok. Etiket bazlı toplu arama: yönetici Zoho etiketini seçer, etiketli adaylar listeye girer.
- "Aranmamalı" ve "Numara Hatalı" etiketli, Türkiye dışı ya da son 7 günde listeye girmiş numara aranmaz.

Merdiven (yönetici, 2 Oca): SatıCan en eski 1.Arama-Ulaşılamadı adayından başlar. Ulaşamadığı aday 2.Arama'ya
geçer ve 48 saat dolmadan bir kez daha aranır; yine ulaşılamazsa Aging'e geçer (satican_sonrasi). Yeni kayıt
kuralı şimdilik beklemede (NEW_LEADS_PAUSED); Gözcü her sabah hatırlatır. Durum listesinden eklenen aday,
aranmadan hemen önce Zoho'da hâlâ o durumdaysa aranır (ekip bu arada dokunduysa atlanır).

Aramalar yalnız arama penceresinde yapılır (CALL_START-CALL_END, her gün). Liste ElevenLabs'in toplu arama
servisine planlı saatle gönderilir; servis aramayı o saatte kendisi başlatır. SATICAN_ARAMA=1 değilse (telefon
hattı açılmadan) liste dolar ama hiçbir şey gönderilmez.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, time, timedelta
from typing import Any

import httpx
from psycopg.rows import dict_row

from pusula.config import get_org_id
from pusula.metrics import TZ
from pusula.panel_data import connect

RULE_SOURCE = "Register"
# İlk hafta: kural yalnız mesai dışı kayıtları alır (2 Oca 2027'den sonra yönetici genişletebilir).
RULE_FROM = date(2026, 12, 26)
RULE_LOOKBACK = timedelta(hours=36)
CALL_START, CALL_END = time(9, 30), time(21, 0)
SKIP_TAGS = {"aranmamalı", "numara hatalı", "satıcan deneme"}
# Bu Lead Status'lardaki adaylar hiç aranmaz (seçenekte de çıkmaz).
SKIP_STATUSES = {"Aranmamalı", "İletişim Kurulamadı/Numara Hatalı", "SatıCan Deneme"}
FILTER_MAX = 2000
REPEAT_GAP = timedelta(days=7)
# Yeni kayıt kuralı beklemede: SatıCan merdiveni bitirene dek yalnız eski adayları arar (Yusuf, 2 Oca).
NEW_LEADS_PAUSED = True
FIRST_TAG, SECOND_TAG = "1.Arama-Ulaşılamadı", "2.Arama-Ulaşılamadı"
# İkinci arama ertesi güne (farklı saate) kalır, 48 saati geçmez; öncelik ondadır.
SECOND_AFTER, SECOND_BY = timedelta(hours=20), timedelta(hours=48)
CALLS_PER_RUN = 30  # saatlik işte tek tek; fazlası bir sonraki saate kalır
CALL_TIMEOUT = 90  # sn; tekli arama karşı taraf açana dek bekletebilir (saatlik iş, Vercel sınırı yok)
CALL_GAP = 5  # sn; aramalar arası (Verimor "Call rate too high")
RATE_RETRIES, RATE_WAIT = 2, 3
API = "https://api.elevenlabs.io"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS satican_arama (
    id               bigserial PRIMARY KEY,
    org_id           text NOT NULL,
    telefon          text NOT NULL,
    ad               text,
    lead_id          text,
    kaynak           text NOT NULL CHECK (kaynak IN ('kural', 'etiket', 'elle')),
    etiket           text,
    neden            text,
    durum            text NOT NULL DEFAULT 'bekliyor'
                     CHECK (durum IN ('bekliyor', 'gonderildi', 'arandi', 'ulasilamadi', 'iptal', 'hata')),
    planlanan        timestamptz,
    batch_id         text,
    conversation_id  text,
    hata             text,
    lead_tarih       timestamptz,
    created_by       text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS satican_arama_durum ON satican_arama (org_id, durum, created_at);
ALTER TABLE satican_arama ENABLE ROW LEVEL SECURITY;
ALTER TABLE satican_arama ADD COLUMN IF NOT EXISTS lead_tarih timestamptz;
-- Biten aramanın özeti (canlı panel ve gün sonu raporu): süre sn, nasıl bitti (satican_sonrasi.call_kind), sonuç kodu.
ALTER TABLE satican_arama ADD COLUMN IF NOT EXISTS sure integer;
ALTER TABLE satican_arama ADD COLUMN IF NOT EXISTS cevap text;
ALTER TABLE satican_arama ADD COLUMN IF NOT EXISTS sonuc text;
-- Açılış A/B denemesi (3 Oca): aramanın hangi açılışla yapıldığı.
ALTER TABLE satican_arama ADD COLUMN IF NOT EXISTS acilis text;
"""


def enabled() -> bool:
    return os.environ.get("SATICAN_ARAMA", "").strip() == "1"


def off_hours(at: datetime) -> bool:
    """Saf: mesai dışı mı (hafta içi 09-18, cumartesi 09-15, pazar ve TR resmi tatil kapalı; İstanbul saati)."""
    from pusula import tatiller

    local = at.astimezone(TZ)
    day, clock = local.weekday(), local.time()
    if day == 6 or tatiller.closed(local.date(), "tr"):
        return True
    end = time(15) if day == 5 else time(18)
    return not (time(9) <= clock < end)


def next_slot(now: datetime) -> datetime:
    """Saf: şimdi ya da arama penceresinin bir sonraki başlangıcı (İstanbul saati)."""
    local = now.astimezone(TZ)
    if CALL_START <= local.time() < CALL_END:
        return local
    day = local.date() if local.time() < CALL_START else local.date() + timedelta(days=1)
    return datetime.combine(day, CALL_START, tzinfo=TZ)


def phone_e164(raw: str | None) -> str | None:
    """Saf: Türkiye cep/sabit numarası → 90XXXXXXXXXX; yurt dışı ya da bozuksa None."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0090"):
        digits = digits[2:]
    if len(digits) == 10 and digits[0] in "23458":
        digits = "90" + digits
    elif len(digits) == 11 and digits.startswith("0"):
        digits = "9" + digits
    return digits if len(digits) == 12 and digits.startswith("90") else None


def _ensure(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


def _recent_phones(conn: Any, phones: list[str]) -> set[str]:
    rows = conn.execute(
        "SELECT telefon FROM satican_arama WHERE org_id = %s AND telefon = ANY(%s) AND created_at > now() - %s",
        (get_org_id(), phones, REPEAT_GAP),
    ).fetchall()
    return {r[0] for r in rows}


def add(conn: Any, items: list[dict[str, Any]], *, kaynak: str, created_by: str, etiket: str | None = None,
        neden: str | None = None) -> dict[str, int]:
    """items: {telefon, ad, lead_id, etiketler?}; elenenler sayılır, kalanlar 'bekliyor' olarak eklenir."""
    _ensure(conn)
    ready: dict[str, dict[str, Any]] = {}
    skipped = {"etiket": 0, "numara": 0, "tekrar": 0}
    for item in items:
        tags = {t.lower() for t in item.get("etiketler") or []}
        if tags & SKIP_TAGS or item.get("durum") in SKIP_STATUSES:
            skipped["etiket"] += 1
            continue
        phone = phone_e164(item.get("telefon"))
        if not phone:
            skipped["numara"] += 1
            continue
        ready.setdefault(phone, {**item, "telefon": phone})
    recent = _recent_phones(conn, list(ready))
    skipped["tekrar"] = len(recent)
    added = 0
    for phone, item in ready.items():
        if phone in recent:
            continue
        conn.execute(
            """INSERT INTO satican_arama (org_id, telefon, ad, lead_id, lead_tarih, kaynak, etiket, neden, created_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (get_org_id(), phone, item.get("ad"), item.get("lead_id"), item.get("lead_tarih"), kaynak, etiket, neden,
             created_by),
        )
        added += 1
    return {"eklendi": added, **{f"atlandi_{k}": v for k, v in skipped.items()}}


# --- Zoho ---------------------------------------------------------------------------------------------

FIELDS = "Full_Name,Phone,Mobile,Tag,Lead_Status,Created_Time"


def _zoho_leads(ids: list[str]) -> list[dict[str, Any]]:
    from pusula.zoho.crm import _request

    out = []
    for start in range(0, len(ids), 100):
        r = _request("GET", "/crm/v7/Leads", params={"ids": ",".join(ids[start:start + 100]),
                                                     "fields": FIELDS})
        out += r.json().get("data", []) if r.status_code == 200 else []
    return out


def _item(row: dict[str, Any]) -> dict[str, Any]:
    return {"telefon": row.get("Mobile") or row.get("Phone"), "ad": row.get("Full_Name"), "lead_id": row.get("id"),
            "etiketler": [t.get("name", "") for t in row.get("Tag") or []], "durum": row.get("Lead_Status"),
            "lead_tarih": row.get("Created_Time")}


def lead_tags() -> list[str]:
    from pusula.zoho.crm import _request

    r = _request("GET", "/crm/v7/settings/tags", params={"module": "Leads"})
    return sorted(t["name"] for t in r.json().get("tags", []))


def lead_statuses(conn: Any) -> list[dict[str, Any]]:
    """Lead Status seçenekleri ve aday sayısı (leads tablosu, Zoho'dan saatlik); aranmayacaklar hariç."""
    rows = conn.execute(
        "SELECT status, count(*) FROM leads WHERE org_id = %s AND status IS NOT NULL GROUP BY 1 ORDER BY 2 DESC",
        (get_org_id(),),
    ).fetchall()
    return [{"ad": st, "sayi": n} for st, n in rows if st not in SKIP_STATUSES]


def _escape(value: str) -> str:
    return re.sub(r"([(),\\])", r"\\\1", value.strip())


def criteria(status: str | None, tag: str | None) -> str:
    """Saf: Zoho arama ölçütü; Lead Status ve/veya etiket."""
    parts = [f"(Lead_Status:equals:{_escape(status)})" if status else "", f"(Tag:equals:{_escape(tag)})" if tag else ""]
    parts = [p for p in parts if p]
    if not parts:
        raise ValueError("Lead Status ya da etiket seçin")
    return parts[0] if len(parts) == 1 else f"({parts[0]}and{parts[1]})"


def filtered_leads(status: str | None, tag: str | None) -> list[dict[str, Any]]:
    """Zoho'da bu Lead Status'taki (ve etiketi taşıyan) adaylar (en fazla 2.000)."""
    from pusula.zoho.crm import _request

    rule = criteria(status, tag)
    out: list[dict[str, Any]] = []
    for page in range(1, FILTER_MAX // 200 + 1):
        r = _request("GET", "/crm/v7/Leads/search", params={"criteria": rule, "fields": FIELDS, "per_page": 200, "page": page})
        if r.status_code != 200:
            break
        body = r.json()
        out += [_item(row) for row in body.get("data", [])]
        if not (body.get("info") or {}).get("more_records"):
            break
    return out


def filter_label(status: str | None, tag: str | None) -> str:
    return " · ".join(x for x in (status, f"#{tag}" if tag else None) if x)


def add_filter(status: str | None, tag: str | None, neden: str, created_by: str) -> dict[str, int]:
    if status in SKIP_STATUSES:
        raise ValueError("Bu durumdaki adaylar aranmaz")
    items = filtered_leads(status, tag)
    with connect() as conn:
        result = add(conn, items, kaynak="etiket", created_by=created_by, etiket=filter_label(status, tag), neden=neden)
        conn.commit()
    return {"bulunan": len(items), **result}


def rule_candidates(conn: Any, now: datetime) -> list[str]:
    """Kurala uyan aday kimlikleri: mesai dışı gelen ücretsiz kayıt, temsilci aramamış, listede değil."""
    since = max(now - RULE_LOOKBACK, datetime.combine(RULE_FROM, time(0), tzinfo=TZ))
    rows = conn.execute(
        """
        SELECT l.lead_id, l.created_at FROM leads l
        WHERE l.org_id = %s AND l.source = %s AND l.created_at >= %s AND l.zoho_removed_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM events e WHERE e.thread_id = l.thread_id AND e.channel = 'call'
                          AND e.direction = 'outbound' AND e.occurred_at >= l.created_at)
          AND NOT EXISTS (SELECT 1 FROM satican_arama a WHERE a.org_id = l.org_id AND a.lead_id = l.lead_id)
        """,
        (get_org_id(), RULE_SOURCE, since),
    ).fetchall()
    # SatıCan yalnız ekip çalışmıyorken arar: gece gelen kayıt sabah 09:30'a kalırsa temsilci de 09:00'da arıyor.
    if not off_hours(next_slot(now)):
        return []
    return [lead_id for lead_id, created in rows if off_hours(created)]


def add_rule(now: datetime | None = None) -> dict[str, Any]:
    if NEW_LEADS_PAUSED:
        return {"beklemede": True}
    now = now or datetime.now(TZ)
    with connect() as conn:
        _ensure(conn)
        ids = rule_candidates(conn, now)
        result = add(conn, [_item(r) for r in _zoho_leads(ids)], kaynak="kural", created_by="kural") if ids else {}
        conn.commit()
    return {"aday": len(ids), **result}


def add_second(now: datetime | None = None) -> dict[str, int]:
    """Merdivenin ikinci basamağı: ilk aramada ulaşılamayıp 2.Arama'ya geçen adayı (en az SECOND_AFTER sonra) bir
    kez daha listeye koyar. Bağlanamayan arama da sayılır (görüşmesi yok, sonucu 'kuyruk:<id>' ile işlenir)."""
    now = now or datetime.now(TZ)
    with connect() as conn:
        _ensure(conn)
        rows = conn.cursor(row_factory=dict_row).execute(
            """
            SELECT a.* FROM satican_arama a
            JOIN satican_sonrasi s ON s.org_id = a.org_id
                 AND s.conversation_id = coalesce(a.conversation_id, 'kuyruk:' || a.id)
            WHERE a.org_id = %s AND a.etiket = %s AND a.durum = 'ulasilamadi' AND s.durum = %s
              AND a.planlanan <= %s
              AND NOT EXISTS (SELECT 1 FROM satican_arama b WHERE b.org_id = a.org_id AND b.telefon = a.telefon
                              AND b.id > a.id)
            ORDER BY a.planlanan
            """,
            (get_org_id(), FIRST_TAG, SECOND_TAG, now - SECOND_AFTER),
        ).fetchall()
        for r in rows:
            conn.execute(
                """INSERT INTO satican_arama (org_id, telefon, ad, lead_id, lead_tarih, kaynak, etiket, neden, created_by)
                   VALUES (%s, %s, %s, %s, %s, 'etiket', %s, %s, 'merdiven')""",
                (get_org_id(), r["telefon"], r["ad"], r["lead_id"], r["lead_tarih"], SECOND_TAG, r["neden"]),
            )
        conn.commit()
    return {"eklendi": len(rows)}


def ladder_mismatch(rows: list[dict[str, Any]], live: dict[str, str | None]) -> list[int]:
    """Saf: durum listesinden eklenip Zoho'da artık o durumda olmayanlar (ekip dokundu). Etiketli ('#') ve lead'i
    olmayan satırlar bu denetime girmez."""
    return [r["id"] for r in rows
            if r["kaynak"] == "etiket" and r.get("lead_id") and r.get("etiket") and "#" not in r["etiket"]
            and r["lead_id"] in live and live[r["lead_id"]] != r["etiket"]]


def _live_statuses(rows: list[dict[str, Any]]) -> dict[str, str | None]:
    ids = [r["lead_id"] for r in rows if r["kaynak"] == "etiket" and r.get("lead_id")]
    return {str(x["id"]): x.get("Lead_Status") for x in _zoho_leads(ids)} if ids else {}


def backfill_lead_dates() -> int:
    """Bekleyen listede Zoho oluşturma tarihi eksik adaylar: sıra en eskiden başlasın."""
    with connect() as conn:
        _ensure(conn)
        ids = [r[0] for r in conn.execute(
            "SELECT DISTINCT lead_id FROM satican_arama WHERE org_id = %s AND durum = 'bekliyor' AND lead_id IS NOT NULL "
            "AND lead_tarih IS NULL", (get_org_id(),)).fetchall()]
        conn.commit()
    found = {str(x["id"]): x.get("Created_Time") for x in _zoho_leads(ids)} if ids else {}
    with connect() as conn:
        for lead_id, created in found.items():
            if created:
                conn.execute("UPDATE satican_arama SET lead_tarih = %s WHERE org_id = %s AND lead_id = %s "
                             "AND lead_tarih IS NULL", (created, get_org_id(), lead_id))
        conn.commit()
    return sum(1 for v in found.values() if v)


# --- ElevenLabs ---------------------------------------------------------------------------------------

# Açılış A/B (Yusuf, 3 Oca): 1-2 Oca'da hattı açanların dörtte üçü 12 sn'lik açılış bitmeden konuşmadan kapattı.
# İkisi de kısa ve "size ulaşamamıştık" der; tek fark yapay zekâ beyanının yeri: A açılışta, B müşterinin ilk
# cevabından hemen sonra (beyan kalkmaz, yalnız ertelenir). Grup numaradan: aynı kişi ikinci aramada da aynı açılışı duyar.
AB_TAGS = {FIRST_TAG, SECOND_TAG}
AB_OPENINGS = {
    "A": "{selam}, Rexven'den Can, yapay zekâ asistanıyım. Daha önce size ulaşamamıştık, bir dakikanız var mı?",
    "B": "{selam}, Rexven'den Can. Daha önce size ulaşamamıştık, bir dakikanız var mı?",
}
AB_PROMPT = {
    "A": "Açılışta yapay zekâ asistanı olduğunu söyledin.",
    "B": ("Açılışta yapay zekâ olduğunu henüz söylemedin. Müşterinin ilk cevabından hemen sonra tek kısa cümleyle "
          "söyle: 'Bu arada ben Rexven'in yapay zekâ asistanıyım.' Sonra konuya devam et. Müşteri daha önce 'bot mu', "
          "'gerçek misin' diye sorarsa hemen dürüstçe yapay zekâ olduğunu söyle; asla insan olduğunu söyleme."),
}


def ab_group(row: dict[str, Any]) -> str | None:
    """Saf: merdiven adayının açılış grubu (numaradan, sabit); denemeye girmeyen arama için None."""
    import hashlib

    if row.get("kaynak") != "etiket" or row.get("etiket") not in AB_TAGS or (row.get("neden") or "").strip():
        return None
    return "AB"[hashlib.sha1(str(row.get("telefon")).encode()).digest()[0] % 2]


def _opening(row: dict[str, Any], at: datetime, address: str = "") -> str:
    """Kural: ücretsiz eğitim açılışı; merdiven: A/B açılışı; etiket ve elle: yöneticinin yazdığı arama nedeni."""
    from pusula.satican_ses import opening, salutation

    if row["kaynak"] == "kural":
        return opening("giden", at, address)
    group = ab_group(row)
    if group:
        return AB_OPENINGS[group].format(selam=salutation(at, address))
    reason = (row.get("neden") or "").strip()
    reason = f"{reason.rstrip('.')}. " if reason else ""
    selam = salutation(at, address)
    return (f"{selam}, ben Can, Rexven'in yapay zekâ asistanıyım. {reason}Size en uygun yolu gösterebilmek için "
            "sizi biraz tanımak istedim. Şu an e-ticarette ne durumdasınız?")


def _agent_override(row: dict[str, Any], at: datetime, address: str, base_prompt: str) -> dict[str, Any]:
    """Saf: açılış; ad düzgünse (satican_ad) açılış adla başlar, ajan görüşme boyunca adı bilir."""
    agent: dict[str, Any] = {"first_message": _opening(row, at, address)}
    lines = []
    if address:
        lines.append(f"Müşterinin Zoho kaydındaki adı {address.split()[0]}; ona '{address}' diye hitap et, açılışta "
                     "söyledin. Müşteri başka bir ad söylerse onu kullan.")
    group = ab_group(row)
    if group:
        lines.append("Bu aday daha önce arandı, ulaşılamadı. Açılışta bir dakikası olup olmadığını sordun; evet derse "
                     "e-ticarette ne durumda olduğunu sor. 'Hâlâ ilgileniyor musunuz' diye sorma.")
        lines.append(AB_PROMPT[group])
    if lines:
        agent["prompt"] = {"prompt": "## Bu görüşme\n" + "\n".join(lines) + f"\n\n{base_prompt}"}
    return agent


# Kural adayı yalnız temsilci dokunmamışken aranır (Lead Status henüz ilk hâlinde).
UNTOUCHED_STATUSES = {"-None-", "Yeni Müşteri Adayı"}


def _stale(conn: Any, rows: list[dict[str, Any]], now: datetime) -> list[int]:
    """Gönderimden hemen önce artık aranmaması gerekenler: Lead Status aranmaz oldu; kuralda ayrıca pencere geçti,
    temsilci aradı ya da Lead Status ilerledi (kuyrukta beklerken ekip devreye girmiş)."""
    found = conn.execute(
        """
        SELECT a.id FROM satican_arama a
        LEFT JOIN leads l ON l.org_id = a.org_id AND l.lead_id = a.lead_id
        WHERE a.id = ANY(%s) AND (
          l.status = ANY(%s)
          OR (a.kaynak = 'kural' AND (
                a.created_at < %s
                OR (l.status IS NOT NULL AND NOT l.status = ANY(%s))
                OR EXISTS (SELECT 1 FROM events e WHERE e.thread_id = l.thread_id AND e.channel = 'call'
                           AND e.direction = 'outbound' AND e.occurred_at >= l.created_at))))
        """,
        ([r["id"] for r in rows], sorted(SKIP_STATUSES), now - RULE_LOOKBACK, sorted(UNTOUCHED_STATUSES)),
    ).fetchall()
    return [row[0] for row in found]


def in_window(now: datetime) -> bool:
    """Saf: arama penceresinin içinde mi (İstanbul saati)."""
    return CALL_START <= now.astimezone(TZ).time() < CALL_END


def dial_failed(error: str | None) -> bool:
    """Saf: hat çaldı ama açılmadı (meşgul, kapalı, cevap yok): hata değil, ulaşılamadı."""
    return bool(error) and error.lower().startswith("dial failed")


def _place_call(key: str, payload: dict[str, Any]) -> tuple[str | None, str | None]:
    """Tek giden arama → (görüşme no, hata). Yanıt gecikirse ikisi de boş döner; refresh görüşmeyi user_id'den bulur."""
    import time as clock

    error: str | None = None
    try:
        for attempt in range(RATE_RETRIES + 1):
            resp = httpx.post(f"{API}/v1/convai/sip-trunk/outbound-call", headers={"xi-api-key": key},
                              timeout=CALL_TIMEOUT, json=payload)
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            if resp.status_code < 300 and body.get("success", False):
                return body.get("conversation_id"), None
            error = str(body.get("message") or body.get("detail") or resp.text)[:300]
            # Verimor aynı anda çok arama başlatılınca "Call rate too high" der; kısa ara verip yeniden dener.
            if "rate too high" not in error.lower() or attempt == RATE_RETRIES:
                break
            clock.sleep(RATE_WAIT * (attempt + 1))
    except httpx.TimeoutException:
        return None, None
    return None, error


# Konuşup erken kesilen görüşme ("diğer"): durum değişmez, aday bir kez, sıranın önünde yeniden aranır (Yusuf, 2 Oca).
REQUEUE_REASON = "Geçen görüşmemiz yarıda kesildi"


def requeue(conn: Any, conversation_id: str) -> int:
    """Kesilen görüşmenin adayını bir kez yeniden sıraya koyar; yeniden aranmış ya da bekleyen aday eklenmez."""
    return conn.execute(
        """INSERT INTO satican_arama (org_id, telefon, ad, lead_id, kaynak, neden, created_by)
           SELECT org_id, telefon, ad, lead_id, 'elle', %s, 'satican' FROM satican_arama a
           WHERE org_id = %s AND conversation_id = %s AND coalesce(neden, '') <> %s
             AND NOT EXISTS (SELECT 1 FROM satican_arama b WHERE b.org_id = a.org_id AND b.telefon = a.telefon
                             AND b.durum = 'bekliyor')""",
        (REQUEUE_REASON, get_org_id(), conversation_id, REQUEUE_REASON)).rowcount


def dispatch(now: datetime | None = None) -> dict[str, Any]:
    """Arama penceresinde bekleyenleri tek tek arar (ElevenLabs toplu araması kullanımdan kalktı); hat kapalıysa
    hiçbir şey yapmaz. Pencere dışında bekleyenler bir sonraki saatlik işe kalır."""
    import time as clock

    if not enabled():
        return {"gonderilen": 0, "neden": "SATICAN_ARAMA kapalı"}
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    phone_id = os.environ.get("ELEVENLABS_SATICAN_PHONE_ID", "").strip()
    if not key or not phone_id:
        return {"gonderilen": 0, "neden": "ELEVENLABS_API_KEY / ELEVENLABS_SATICAN_PHONE_ID yok"}
    at = now or datetime.now(TZ)
    if not in_window(at):
        return {"gonderilen": 0, "neden": "arama saati dışı"}
    from pusula.satican_ad import address
    from pusula.satican_ses import AGENT_ID, live_prompt

    with connect() as conn:
        _ensure(conn)
        # Sıra: yarıda kalan görüşme, 48 saati dolmadan ikinci arama, sonra en eski aday.
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM satican_arama WHERE org_id = %s AND durum = 'bekliyor' AND NOT (%s AND kaynak = 'kural') "
            "ORDER BY coalesce(neden, '') = %s DESC, coalesce(etiket, '') = %s DESC, lead_tarih NULLS LAST, created_at "
            "LIMIT %s",
            (get_org_id(), NEW_LEADS_PAUSED, REQUEUE_REASON, SECOND_TAG, CALLS_PER_RUN),
        ).fetchall()
        conn.commit()
    live = _live_statuses(rows) if rows else {}
    with connect() as conn:
        stale = sorted(set(_stale(conn, rows, at) + ladder_mismatch(rows, live))) if rows else []
        if stale:
            conn.execute("UPDATE satican_arama SET durum = 'iptal', hata = %s, updated_at = now() WHERE id = ANY(%s)",
                         ("Beklerken ekip devreye girdi ya da aranmaz oldu", stale))
            conn.commit()
            rows = [r for r in rows if r["id"] not in stale]
    if not rows:
        return {"gonderilen": 0, "iptal": len(stale)}
    names = {r["id"]: address(r.get("ad")) for r in rows}
    base = live_prompt() if any(names.values()) or any(ab_group(r) for r in rows) else ""
    sent = failed = 0
    began = datetime.now(TZ)
    for i, r in enumerate(rows):
        if i:
            clock.sleep(CALL_GAP)
        started = datetime.now(TZ)
        # Pencere arama arasında kapanırsa kalanlar bekler (akşam işi 21:00'i geçmesin).
        if not in_window(at + (started - began)):
            break
        with connect() as conn:
            conn.execute("UPDATE satican_arama SET durum = 'gonderildi', planlanan = %s, hata = NULL, acilis = %s, "
                         "updated_at = now() WHERE id = %s", (started, ab_group(r), r["id"]))
            conn.commit()
        conv, error = _place_call(key, {
            "agent_id": AGENT_ID, "agent_phone_number_id": phone_id, "to_number": "+" + r["telefon"],
            "conversation_initiation_client_data": {
                "user_id": f"kuyruk:{r['id']}",
                "conversation_config_override": {"agent": _agent_override(r, started, names[r["id"]], base)}}})
        with connect() as conn:
            if dial_failed(error):
                conn.execute("UPDATE satican_arama SET durum = 'ulasilamadi', hata = %s, sure = 0, cevap = 'baglanmadi', "
                             "sonuc = 'ulasilamadi', updated_at = now() WHERE id = %s", (error, r["id"]))
            elif error:
                conn.execute("UPDATE satican_arama SET durum = 'hata', hata = %s, updated_at = now() WHERE id = %s",
                             (error, r["id"]))
            else:
                conn.execute("UPDATE satican_arama SET conversation_id = %s, updated_at = now() WHERE id = %s",
                             (conv, r["id"]))
            conn.commit()
        failed += bool(error) and not dial_failed(error)
        sent += not error or dial_failed(error)
    return {"gonderilen": sent, "hata": failed, "iptal": len(stale)}


def call_state(detail: dict[str, Any]) -> str | None:
    """Saf: biten görüşmenin kuyruk durumu (arandi / ulasilamadi); sürüyorsa None."""
    from pusula.satican_sonrasi import outcome

    if detail.get("status") not in ("done", "failed"):
        return None
    return "ulasilamadi" if outcome(detail)[0] == "ulasilamadi" else "arandi"


def call_summary(detail: dict[str, Any]) -> dict[str, Any]:
    """Saf: biten görüşmenin kuyruğa yazılan özeti (süre, nasıl bitti, sonuç)."""
    from pusula.satican_sonrasi import call_kind, outcome

    return {"sure": int((detail.get("metadata") or {}).get("call_duration_secs") or 0), "cevap": call_kind(detail),
            "sonuc": outcome(detail)[0]}


def refresh(now: datetime | None = None) -> int:
    """Gönderilen aramaların sonucunu (görüşme no, ulaşıldı mı) listeye yazar. Görüşme no'su yanıt gecikmesinden boş
    kalanlar ElevenLabs görüşmelerinde user_id'den (kuyruk:<id>) bulunur; 2 günde bulunamayan hataya düşer."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        return 0
    from pusula.satican_ses import AGENT_ID

    headers = {"xi-api-key": key}
    with connect() as conn:
        _ensure(conn)
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT id, conversation_id, planlanan FROM satican_arama WHERE org_id = %s AND durum = 'gonderildi'
               AND created_by NOT LIKE 'ekip:%%'""", (get_org_id(),)).fetchall()
    if not rows:
        return 0
    missing = [r for r in rows if not r["conversation_id"] and r["planlanan"]]
    found: dict[int, str] = {}
    if missing:
        listed = httpx.get(f"{API}/v1/convai/conversations", params={"agent_id": AGENT_ID, "page_size": 100},
                           headers=headers, timeout=30)
        listed.raise_for_status()
        lo = min(r["planlanan"] for r in missing).timestamp() - 300
        hi = max(r["planlanan"] for r in missing).timestamp() + 300
        for c in listed.json().get("conversations") or []:
            if lo <= c["start_time_unix_secs"] <= hi:
                d = httpx.get(f"{API}/v1/convai/conversations/{c['conversation_id']}", headers=headers, timeout=30).json()
                who = (d.get("conversation_initiation_client_data") or {}).get("user_id") or ""
                if who.startswith("kuyruk:") and who[7:].isdigit():
                    found[int(who[7:])] = c["conversation_id"]
    changed = 0
    cutoff = (now or datetime.now(TZ)) - timedelta(days=2)
    with connect() as conn:
        for r in rows:
            conv = r["conversation_id"] or found.get(r["id"])
            if not conv:
                if r["planlanan"] and r["planlanan"] < cutoff:
                    conn.execute("UPDATE satican_arama SET durum = 'hata', hata = %s, updated_at = now() WHERE id = %s",
                                 ("Görüşme bulunamadı", r["id"]))
                    changed += 1
                continue
            detail = httpx.get(f"{API}/v1/convai/conversations/{conv}", headers=headers, timeout=30)
            state = call_state(detail.json()) if detail.status_code == 200 else None
            done = call_summary(detail.json()) if state else {"sure": None, "cevap": None, "sonuc": None}
            conn.execute("UPDATE satican_arama SET conversation_id = %s, durum = COALESCE(%s, durum), "
                         "sure = COALESCE(%s, sure), cevap = COALESCE(%s, cevap), sonuc = COALESCE(%s, sonuc), "
                         "updated_at = now() WHERE id = %s",
                         (conv, state, done["sure"], done["cevap"], done["sonuc"], r["id"]))
            changed += bool(state)
        conn.commit()
    return changed


def hourly(now: datetime | None = None) -> dict[str, Any]:
    """Saatlik iş: kurala uyanları ve ikinci aramaları listeye ekle, bekleyenleri gönder, sonuçları güncelle."""
    return {"kural": add_rule(now), "merdiven": add_second(now), "gonderim": dispatch(now), "guncellenen": refresh(now)}


def load_queue(limit: int = 100) -> dict[str, Any]:
    with connect() as conn:
        _ensure(conn)
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT id, telefon, ad, kaynak, etiket, durum, planlanan, conversation_id, hata, created_at
               FROM satican_arama WHERE org_id = %s ORDER BY created_at DESC LIMIT %s""", (get_org_id(), limit)).fetchall()
        counts = dict(conn.execute(
            "SELECT durum, count(*) FROM satican_arama WHERE org_id = %s GROUP BY 1", (get_org_id(),)).fetchall())
    return {"acik": enabled(), "sayilar": counts, "liste": rows}


def cancel_pending() -> int:
    with connect() as conn:
        _ensure(conn)
        n = conn.execute("UPDATE satican_arama SET durum = 'iptal', updated_at = now() "
                         "WHERE org_id = %s AND durum = 'bekliyor'", (get_org_id(),)).rowcount
        conn.commit()
    return n
