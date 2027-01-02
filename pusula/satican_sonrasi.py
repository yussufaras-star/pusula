"""SatıCan görüşme sonrası: her telefon görüşmesi bitince Zoho'ya kendiliğinden yazılanlar.

SatıCan'ın görüşme içindeki araçları (not, geri arama, ekibe haber) aynen kalır; bu adım
onları tamamlar (Yusuf, 29 Ara):
1. Zoho arama kaydı: "SatıCan görüşmesi", süre ve sonuç. Sahibi yönetici: temsilci
   raporlarına SatıCan'ın araması karışmaz.
2. Özet not: ElevenLabs'in görüşme sonu çıkarımı (sonuc + ozet) ve kayıt bağlantısı.
3. Lead Status sonuca göre (yalnız Leads). Ulaşılamadı merdiveni yalnız durum boşken ya
   da zaten ulaşılamadıyken ilerler; ilerlemiş bir adayın durumunu geri çekmez.
4. Sıcak sonuçta (randevu, satış fırsatı) kaydın sorumlusuna Cliq; SatıCan görüşmede
   ekibe_haber çağırdıysa ikinci mesaj gitmez.
5. Ulaşılan her görüşmede yöneticiye Cliq: kim, süre, sonuç, özet, kayıt (Yusuf, 1 Oca).
   Zoho'ya yazma kapalı ya da kayıt yokken de gider; ulaşılamayan ve ekip tanışması gitmez.

Yazma kuralı: SATICAN_ZOHO_YAZ=1 iken her kayıt; kapalıyken yalnız "SatıCan Deneme"
kayıtları (ekip denemesi). Deneme kaydının durumu değişmez, önerilen durum nota yazılır.
Ekip tanışması işlenmez. Her görüşme bir kez işlenir (satican_sonrasi tablosu).
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from typing import Any

import httpx

from pusula.config import get_org_id
from pusula.metrics import TZ
from pusula.panel_data import connect

log = logging.getLogger(__name__)

API = "https://api.elevenlabs.io"
# Bu saatten önceki görüşmeler işlenmez (adım bu tarihte açıldı).
FROM = datetime(2026, 12, 29, 0, 0, tzinfo=TZ)
PAGE = 50
LINK_DAYS = 90
TRIAL_STATUS = "SatıCan Deneme"

# ElevenLabs görüşme sonu veri çıkarımı (ajan ayarı: platform_settings.data_collection).
OUTCOMES = {
    "ilgisiz": "Nitelikli Değil-İlgisiz",
    "dusunecek": "Düşünmek İstiyor",
    "fiyat": "Almadı-Fiyat Şoku/Bütçe Yetersizliği",
    "simdi_degil": "Almadı-Şimdi Değil/Erteleme",
    "musait_degil": "Müsait Olmadığını Belirtti",
    "randevu": "Randevu",
    "satis_firsati": "Satış Fırsatı",
    "aranmamali": "Aranmamalı",
}
OUTCOME_LABEL = {
    "ulasilamadi": "Ulaşılamadı", "ilgisiz": "İlgilenmiyor", "dusunecek": "Düşünecek", "fiyat": "Fiyat itirazı",
    "simdi_degil": "Şimdi değil", "musait_degil": "Müsait değildi", "randevu": "Geri arama/randevu verdi",
    "satis_firsati": "Satın almaya yakın", "aranmamali": "Aranmak istemiyor", "mevcut_uye": "Mevcut üye",
    "diger": "Diğer",
}
HOT = {"randevu", "satis_firsati"}
# Ekip 2.Arama'dan sonra Aging'e alır (3.Arama neredeyse hiç kullanılmıyor; Yusuf, 2 Oca).
UNREACHED = ["1.Arama-Ulaşılamadı", "2.Arama-Ulaşılamadı", "Aging"]
# Ulaşılamadı merdiveninin ilerleyebildiği durumlar (boş = yeni).
UNREACHED_FROM = {"", "-None-", "Yeni Müşteri Adayı", "3.Arama-Ulaşılamadı", *UNREACHED}

DATA_COLLECTION = {
    "sonuc": {
        "type": "string",
        "description": (
            "Görüşmenin sonucu, yalnız şu kodlardan biri: ulasilamadi (açılmadı, telesekreter, konuşma olmadı), "
            "ilgisiz (yalnız müşteri açıkça 'ilgilenmiyorum', 'istemiyorum' dediyse ya da nitelikli değilse), "
            "dusunecek (düşünüp dönecek), fiyat (fiyat/bütçe yüzünden almadı), "
            "simdi_degil (ertelemek istiyor), musait_degil (şu an konuşamadı, 'müsait değilim' dedi ya da tek kısa "
            "cümleyle kapattı; ilgisiz mi müsait değil mi emin değilsen bunu seç), randevu (saatli geri arama ya da "
            "görüşme sözü verdi), satis_firsati (satın almaya yakın, ödeme/paket konuşuldu), aranmamali (bir daha "
            "aranmak istemiyor), mevcut_uye (zaten üye, satış konusu değil), diger."
        ),
    },
    "ozet": {
        "type": "string",
        "description": (
            "Türkçe, 2-3 cümle, olgusal görüşme özeti: müşteri kim, e-ticarette ne durumda, ne istedi, hangi itiraz, "
            "sonraki adım ve saat. Kimlik, adres, kart gibi kişisel bilgi yazma."
        ),
    },
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS satican_sonrasi (
    org_id           text NOT NULL,
    conversation_id  text NOT NULL,
    sonuc            text,
    durum            text,
    yazildi          boolean NOT NULL DEFAULT false,
    neden            text,
    islendi          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, conversation_id)
);
ALTER TABLE satican_sonrasi ENABLE ROW LEVEL SECURITY;
"""


def writes_enabled() -> bool:
    return os.environ.get("SATICAN_ZOHO_YAZ", "").strip() == "1"


def next_status(sonuc: str, current: str | None) -> str | None:
    """Saf: sonuca göre yeni Lead Status; değişmeyecekse None."""
    current = (current or "").strip()
    if sonuc == "ulasilamadi":
        if current not in UNREACHED_FROM:
            return None
        # Eski 3.Arama kaydı da son basamağa (Aging) geçer; Aging'de kalan yerinde kalır.
        step = UNREACHED.index(current) + 1 if current in UNREACHED else len(UNREACHED) if current.startswith("3.") else 0
        new = UNREACHED[min(step, len(UNREACHED) - 1)]
        return new if new != current else None
    new = OUTCOMES.get(sonuc)
    return new if new and new != current else None


# Operatörün sesli mesaj kutusu: hat açılır, konuşan müşteri değil (2 Oca: 53 aramada SatıCan kutuya konuştu,
# 8'i "Müsait değil" diye yazıldı).
VOICEMAIL = re.compile(r"kayıt süresi|sinyal sesinden|sekreter servis|mesajınız kaydedil|sesli mesaj|mesajınızı bırak"
                       r"|şu an(da)? ulaşılam|daha sonra tekrar deneyiniz", re.IGNORECASE)


def _user_words(detail: dict[str, Any]) -> list[str]:
    return [t.get("message") or "" for t in detail.get("transcript") or []
            if t.get("role") == "user" and re.search(r"\w", t.get("message") or "")]


def voicemail(detail: dict[str, Any]) -> bool:
    """Saf: görüşme sesli mesaj kutusuna düştü mü (algılama aracı çağrıldı ya da duyulan her söz operatör anonsu)."""
    if any(c.get("tool_name") == "voicemail_detection"
           for t in detail.get("transcript") or [] for c in t.get("tool_calls") or []):
        return True
    words = _user_words(detail)
    return bool(words) and all(VOICEMAIL.search(w) for w in words)


def customer_spoke(detail: dict[str, Any]) -> bool:
    """Saf: müşteri en az bir kelime söyledi mi ('...' sessizlik, sesli mesaj anonsu müşteri değil)."""
    return bool(_user_words(detail)) and not voicemail(detail)


def answered(detail: dict[str, Any]) -> bool:
    meta = detail.get("metadata") or {}
    return (meta.get("call_duration_secs") or 0) > 0 and (meta.get("phone_call") or {}).get("call_result") != "failed"


def call_kind(detail: dict[str, Any]) -> str:
    """Saf: aramanın nasıl bittiği: baglanmadi (meşgul, kapalı, cevapsız), sesli_mesaj, sessiz (açtı, konuşmadı),
    konustu."""
    if not answered(detail):
        return "baglanmadi"
    if voicemail(detail):
        return "sesli_mesaj"
    return "konustu" if customer_spoke(detail) else "sessiz"


def outcome(detail: dict[str, Any]) -> tuple[str, str]:
    """Saf: ElevenLabs görüşme ayrıntısı → (sonuc kodu, özet)."""
    analysis = detail.get("analysis") or {}
    data = analysis.get("data_collection_results") or {}
    raw = str((data.get("sonuc") or {}).get("value") or "").strip().lower()
    # Açıp tek kelime etmeden kapatan ve sesli mesaja düşen ulaşılamadı sayılır: basamak ilerler (Yusuf, 2 Oca).
    code = "ulasilamadi" if call_kind(detail) != "konustu" else raw if raw in OUTCOME_LABEL else "diger"
    # ElevenLabs'in kendi özeti İngilizce; yalnız ajanın Türkçe çıkarımı (ozet) kullanılır.
    summary = str((data.get("ozet") or {}).get("value") or "").strip()
    return code, summary


def notified(detail: dict[str, Any]) -> bool:
    """Saf: SatıCan görüşmede ekibe_haber çağırdı mı."""
    return any(c.get("tool_name") == "ekibe_haber" for t in detail.get("transcript") or [] for c in t.get("tool_calls") or [])


def note_text(*, at: datetime, direction: str, seconds: int, code: str, summary: str, link: str | None,
              suggested: str | None) -> str:
    """Saf: Zoho notu."""
    yon = "gelen" if direction == "inbound" else "giden"
    lines = [f"SatıCan {yon} görüşme · {at:%d.%m.%Y %H:%M} · {seconds // 60}:{seconds % 60:02d}",
             f"Sonuç: {OUTCOME_LABEL.get(code, code)}"]
    if summary and code != "ulasilamadi":
        lines.append(f"Özet: {summary}")
    if suggested:
        lines.append(f"Önerilen durum (deneme kaydı, değiştirilmedi): {suggested}")
    if link:
        lines.append(f"Kayıt ({LINK_DAYS} gün): {link}")
    return "\n".join(lines)


def success_text(*, who: str, phone: str, at: datetime, direction: str, seconds: int, code: str, summary: str,
                 link: str | None, zoho: str | None) -> str:
    """Saf: ulaşılan görüşmenin yönetici Cliq mesajı."""
    yon = "gelen" if direction == "inbound" else "giden"
    lines = [f"SatıCan {yon} görüşme: {who} ({phone}) · {at:%H:%M} · {seconds // 60}:{seconds % 60:02d}",
             f"Sonuç: {OUTCOME_LABEL.get(code, code)}"]
    if summary:
        lines.append(f"Özet: {summary[:1200]}")
    links = [f"[Kaydı dinle]({link})" if link else "", f"[Zoho kaydı]({zoho})" if zoho else ""]
    if any(links):
        lines.append(" · ".join(filter(None, links)))
    return "\n".join(lines)


def _notify_success(record: dict[str, Any] | None, *, detail: dict[str, Any], code: str, summary: str,
                    at: datetime) -> None:
    from pusula.block_share import post_cliq
    from pusula.panel_auth import ADMIN_EMAIL
    from pusula.satican_ses import share_link
    from pusula.satican_zoho import _clean_phone

    meta = detail.get("metadata") or {}
    call = meta.get("phone_call") or {}
    zoho = f"https://crm.zoho.com/crm/tab/{record['module']}/{record['id']}" if record else None
    text = success_text(who=record["ad"] if record else "Zoho'da kaydı olmayan müşteri",
                        phone=_clean_phone(call.get("external_number") or ""), at=at,
                        direction=call.get("direction") or "outbound", seconds=int(meta.get("call_duration_secs") or 0),
                        code=code, summary=summary, link=share_link(detail["conversation_id"], LINK_DAYS), zoho=zoho)
    post_cliq(text, os.environ.get("SATICAN_CLIQ_USERS") or ADMIN_EMAIL)


def _ensure(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


def queue_key(detail: dict[str, Any]) -> str | None:
    """Saf: kuyruktan başlatılan aramanın anahtarı ('kuyruk:<id>'); bağlanamayan arama bu anahtarla işlenir."""
    who = str((detail.get("conversation_initiation_client_data") or {}).get("user_id") or "")
    return who if who.startswith("kuyruk:") and who[7:].isdigit() else None


def _seen(conn: Any, key: str) -> bool:
    return conn.execute("SELECT 1 FROM satican_sonrasi WHERE org_id = %s AND conversation_id = %s",
                        (get_org_id(), key)).fetchone() is not None


def _done(conn: Any, conv: str, sonuc: str | None, durum: str | None, wrote: bool, why: str | None) -> None:
    conn.execute(
        """INSERT INTO satican_sonrasi (org_id, conversation_id, sonuc, durum, yazildi, neden)
           VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
        (get_org_id(), conv, sonuc, durum, wrote, why),
    )


def _zoho_write(record: dict[str, Any], *, detail: dict[str, Any], code: str, summary: str, at: datetime,
                trial: bool) -> str | None:
    """Arama kaydı, not, durum ve Cliq. Dönen: yazılan yeni durum."""
    from pusula.satican_ekip import _owner_id
    from pusula.satican_ses import share_link
    from pusula.satican_zoho import TITLE, notify_team
    from pusula.zoho.crm import _request

    meta = detail.get("metadata") or {}
    call = meta.get("phone_call") or {}
    seconds = int(meta.get("call_duration_secs") or 0)
    direction = call.get("direction") or "outbound"
    new = next_status(code, record.get("durum")) if record["module"] == "Leads" else None
    link = share_link(detail["conversation_id"], LINK_DAYS) if seconds else None
    text = note_text(at=at, direction=direction, seconds=seconds, code=code, summary=summary, link=link,
                     suggested=new if trial else None)
    ref = ({"Who_Id": {"id": record["id"]}} if record["module"] == "Contacts"
           else {"What_Id": {"id": record["id"]}, "$se_module": "Leads"})
    log_call: dict[str, Any] = {
        "Subject": f"{TITLE}: {OUTCOME_LABEL.get(code, code)}", "Call_Type": "Inbound" if direction == "inbound" else "Outbound",
        "Call_Start_Time": at.isoformat(timespec="seconds"), "Call_Duration": f"{seconds // 60:02d}:{seconds % 60:02d}",
        "Description": text[:2000], **ref,
    }
    owner = _owner_id()
    if owner:
        log_call["Owner"] = {"id": owner}
    _request("POST", "/crm/v7/Calls", json={"data": [log_call], "trigger": []})
    _request("POST", f"/crm/v7/{record['module']}/{record['id']}/Notes",
             json={"data": [{"Note_Title": TITLE, "Note_Content": text[:4000]}]})
    written = None
    if new and not trial:
        _request("PUT", f"/crm/v7/Leads/{record['id']}", json={"data": [{"Lead_Status": new}], "trigger": []})
        written = new
    if code in HOT and not notified(detail):
        notify_team(call.get("external_number") or "", f"{OUTCOME_LABEL[code]}. {summary}"[:600])
    return written


def dial_failures() -> int:
    """Hat bağlanmadı (meşgul, kapalı, cevap yok): görüşme kaydı oluşmaz, ama aday ulaşılamadı sayılır. Zoho'ya
    arama kaydı ve not düşülür, Lead Status bir basamak ilerler (2 Oca: 137 aday 1.Arama'da kalmıştı)."""
    from pusula.satican_zoho import find

    with connect() as conn:
        _ensure(conn)
        rows = conn.execute(
            """SELECT a.id, a.telefon, a.planlanan FROM satican_arama a
               WHERE a.org_id = %s AND a.durum = 'ulasilamadi' AND a.conversation_id IS NULL
                 AND a.hata ILIKE 'dial failed%%' AND a.planlanan >= %s
                 AND NOT EXISTS (SELECT 1 FROM satican_sonrasi s WHERE s.org_id = a.org_id
                                 AND s.conversation_id = 'kuyruk:' || a.id)
               ORDER BY a.id""", (get_org_id(), FROM)).fetchall()
        conn.commit()
    done = 0
    for qid, phone, at in rows:
        key = f"kuyruk:{qid}"
        detail = {"conversation_id": key, "transcript": [],
                  "metadata": {"call_duration_secs": 0,
                               "phone_call": {"external_number": f"+{phone}", "direction": "outbound",
                                              "call_result": "failed"}}}
        why, wrote, status = None, False, None
        try:
            record = find(f"+{phone}")
        except ValueError:
            record = None
        if record is None:
            why = "Zoho'da kayıt yok"
        elif not writes_enabled():
            why = "Zoho'ya yazma kapalı"
        else:
            try:
                status = _zoho_write(record, detail=detail, code="ulasilamadi", summary="", at=at.astimezone(TZ),
                                     trial=record.get("durum") == TRIAL_STATUS)
                wrote = True
            except Exception as exc:  # noqa: BLE001 - bir aramanın hatası diğerlerini durdurmasın
                log.exception("SatıCan bağlanamayan arama yazılamadı: %s", key)
                why = f"hata: {str(exc)[:200]}"
        with connect() as conn:
            _done(conn, key, "ulasilamadi", status, wrote, why)
            conn.commit()
        done += 1
    return done


def process(now: datetime | None = None) -> dict[str, int]:
    """Bitmiş SatıCan telefon görüşmelerini bir kez işler (saatlik ingest ve Ekip denemesi kartı)."""
    from pusula.satican_ses import AGENT_ID
    from pusula.satican_zoho import find

    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        return {}
    headers = {"xi-api-key": key}
    r = httpx.get(f"{API}/v1/convai/conversations", params={"agent_id": AGENT_ID, "page_size": PAGE},
                  headers=headers, timeout=30)
    r.raise_for_status()
    convs = [c for c in r.json().get("conversations") or []
             if c.get("start_time_unix_secs", 0) >= FROM.timestamp() and c.get("status") in ("done", "failed")]
    counts = {"islenen": 0, "yazilan": 0, "baglanamayan": dial_failures()}
    if not convs:
        return counts
    with connect() as conn:
        _ensure(conn)
        seen = {row[0] for row in conn.execute(
            "SELECT conversation_id FROM satican_sonrasi WHERE org_id = %s AND conversation_id = ANY(%s)",
            (get_org_id(), [c["conversation_id"] for c in convs])).fetchall()}
        intro = {row[0] for row in conn.execute(
            "SELECT conversation_id FROM satican_arama WHERE org_id = %s AND etiket = 'Tanışma' "
            "AND conversation_id = ANY(%s)", (get_org_id(), [c["conversation_id"] for c in convs])).fetchall()}
        conn.commit()
    for c in convs:
        conv = c["conversation_id"]
        if conv in seen:
            continue
        detail = httpx.get(f"{API}/v1/convai/conversations/{conv}", headers=headers, timeout=30).json()
        # Bağlanamayan aramanın ElevenLabs'te de görüşmesi olur; aynı arama iki kez işlenip basamak iki kez
        # ilerlemesin (2 Oca: 137 aday ikinci aranmadan Aging'e atladı).
        qkey = queue_key(detail)
        if qkey:
            with connect() as conn:
                twice = _seen(conn, qkey)
                if twice:
                    _done(conn, conv, "ulasilamadi", None, False, f"{qkey} olarak işlendi")
                conn.commit()
            if twice:
                continue
        phone = ((detail.get("metadata") or {}).get("phone_call") or {}).get("external_number")
        code, summary = outcome(detail)
        why, wrote, status, record = None, False, None, None
        if not phone:
            why = "telefon görüşmesi değil"
        elif conv in intro:
            why = "ekip tanışması"
        else:
            try:
                record = find(phone)
            except ValueError:
                record = None
            trial = bool(record) and record.get("durum") == TRIAL_STATUS
            if record is None:
                why = "Zoho'da kayıt yok"
            elif not (trial or writes_enabled()):
                why = "Zoho'ya yazma kapalı"
            else:
                at = datetime.fromtimestamp(c["start_time_unix_secs"], TZ)
                try:
                    status = _zoho_write(record, detail=detail, code=code, summary=summary, at=at, trial=trial)
                    wrote = True
                except Exception as exc:  # noqa: BLE001 - bir görüşmenin hatası diğerlerini durdurmasın
                    log.exception("SatıCan görüşme sonrası yazılamadı: %s", conv)
                    why = f"hata: {str(exc)[:200]}"
        if phone and conv not in intro and code != "ulasilamadi":
            try:
                _notify_success(record, detail=detail, code=code, summary=summary,
                                at=datetime.fromtimestamp(c["start_time_unix_secs"], TZ))
            except Exception:  # noqa: BLE001 - bildirim hatası görüşmenin işlenmesini durdurmasın
                log.exception("SatıCan görüşme bildirimi gönderilemedi: %s", conv)
        with connect() as conn:
            _done(conn, conv, code, status, wrote, why)
            if qkey:
                _done(conn, qkey, code, status, False, f"görüşme {conv} olarak işlendi")
            if code == "diger" and phone and conv not in intro:
                from pusula.satican_arama import requeue

                requeue(conn, conv)
            conn.commit()
        counts["islenen"] += 1
        counts["yazilan"] += int(wrote)
    return counts
