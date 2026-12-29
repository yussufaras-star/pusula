"""SatıCan ekip denemesi: ekip üyesini panelden telefonla aratır (Yapay zekâ satışçı > Aramalar).

Numaralar Zoho People çalışan kaydından (Mobile, yoksa Work_phone; saatlik ingest'te
people_leaves'le birlikte). People'da numarası olmayana panelden elle numara yazılır.
Yalnız Türkiye numaraları aranır; santralin ana numarası kişi numarası sayılmaz.
Ekip dışından deneme kişisi (kaynak 'elle') add_guest ile eklenir; People senkronu ona dokunmaz.

Her üye Zoho'da müşteri adayı olarak durur ki SatıCan gerçek görüşmedeki gibi kaydı
bulsun: numara zaten kayıtlıysa o kayıt kullanılır, yoksa "SatıCan deneme" etiketli ve
Lead Status'u "SatıCan Deneme" olan,
iş akışı tetiklemeyen bir aday açılır (sahibi yönetici). Bu etiket toplu aramada atlanır.
Görüşme ElevenLabs'te üyenin e-postasıyla işaretlenir; bulut rutini her görüşmeyi puanlar.

İki tür: "satis" (üye müşteri rolüne girer, açılış gerçek görüşmedeki gibi) ve "tanisma"
(SatıCan ekibe katıldığını duyurur; satış ekibine ayrıca "aynı ekipteyiz" der). Hitap
People'daki cinsiyet alanından (Bey/Hanım); alan boşsa yalnız ad.
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any

import httpx
from psycopg.rows import dict_row

from pusula.config import get_org_id
from pusula.metrics import TZ
from pusula.panel_data import connect
from pusula.satican_arama import API, phone_e164

TAG = "SatıCan deneme"
STATUS = "SatıCan Deneme"  # Zoho Lead_Status seçeneği (28 Ara eklendi)
LABEL = "Ekip denemesi"
PEOPLE_URL = "https://people.zoho.com/people/api/forms/employee/getRecords"
MAIN_NUMBER_ENV = "VERIMOR_SATICAN_NUMARA"
MAIN_NUMBER = "903129631963"
SALES_UNIT = "Satış & Onboarding"
KINDS = ("satis", "tanisma")
CALL_TIMEOUT = 45  # sn; Vercel işlevi 60 sn'de kesilir
RATE_RETRIES = 2
RATE_WAIT = 3
HONORIFIC = {"erkek": "Bey", "male": "Bey", "kadın": "Hanım", "female": "Hanım"}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS satican_ekip (
    org_id        text NOT NULL,
    eposta        text NOT NULL,
    ad            text NOT NULL,
    birim         text,
    telefon       text,
    elle_telefon  text,
    lead_id       text,
    aktif         boolean NOT NULL DEFAULT true,
    guncellendi   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, eposta)
);
ALTER TABLE satican_ekip ENABLE ROW LEVEL SECURITY;
ALTER TABLE satican_ekip ADD COLUMN IF NOT EXISTS hitap text;
ALTER TABLE satican_ekip ADD COLUMN IF NOT EXISTS kaynak text NOT NULL DEFAULT 'people';
"""


def _ensure(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


def member_phone(rec: dict[str, Any]) -> str | None:
    """Saf: People kaydından aranabilir Türkiye numarası (Mobile, yoksa Work_phone); ana numara sayılmaz."""
    main = os.environ.get(MAIN_NUMBER_ENV, MAIN_NUMBER)
    for key in ("Mobile", "Work_phone"):
        phone = phone_e164(str(rec.get(key) or ""))
        if phone and phone != main:
            return phone
    return None


def unit_name(department: str | None) -> str | None:
    """People departmanı → birim. Mentorların derecesi yok (yönetici, 28 Aralık): "1. Derece Mentör" → "Mentor"."""
    d = (department or "").strip()
    if not d:
        return None
    return "Mentor" if "mentör" in d.lower() or "mentor" in d.lower() else d


def people_members(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Saf: People getRecords sonucu → etkin çalışanlar {eposta, ad, birim, telefon}."""
    out = []
    for item in records:
        for value in item.values():
            rec = value[0] if isinstance(value, list) and value else value
            if not isinstance(rec, dict) or not rec.get("EmailID") or rec.get("Employeestatus") != "Active":
                continue
            name = " ".join(x for x in (rec.get("FirstName"), rec.get("LastName")) if x).strip()
            out.append({"eposta": rec["EmailID"].strip().lower(), "ad": name or rec["EmailID"],
                        "birim": unit_name(rec.get("Department")), "telefon": member_phone(rec),
                        "hitap": HONORIFIC.get(str(rec.get("Gender") or "").strip().lower())})
    return out


def sync_people() -> dict[str, int]:
    """Zoho People çalışanlarını satican_ekip'e yazar; listeden çıkanlar pasif olur."""
    from pusula.ingest.people_leaves import _token, enabled

    if not enabled():
        return {"atlandi": 1}
    r = httpx.get(PEOPLE_URL, params={"sIndex": 1, "limit": 200},
                  headers={"Authorization": f"Zoho-oauthtoken {_token()}"}, timeout=30)
    r.raise_for_status()
    members = people_members((r.json().get("response") or {}).get("result") or [])
    with connect() as conn:
        _ensure(conn)
        for m in members:
            conn.execute(
                """INSERT INTO satican_ekip (org_id, eposta, ad, birim, telefon, hitap) VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (org_id, eposta) DO UPDATE SET ad = EXCLUDED.ad, birim = EXCLUDED.birim,
                       telefon = EXCLUDED.telefon, hitap = EXCLUDED.hitap, aktif = true, guncellendi = now()""",
                (get_org_id(), m["eposta"], m["ad"], m["birim"], m["telefon"], m["hitap"]),
            )
        conn.execute("UPDATE satican_ekip SET aktif = false WHERE org_id = %s AND kaynak = 'people' AND NOT (eposta = ANY(%s))",
                     (get_org_id(), [m["eposta"] for m in members]))
        conn.commit()
    return {"kisi": len(members), "numarali": sum(1 for m in members if m["telefon"])}


def load_team() -> list[dict[str, Any]]:
    """Panel listesi: etkin ekip, numara (elle yazılan önce) ve son deneme araması."""
    with connect() as conn:
        _ensure(conn)
        rows = conn.cursor(row_factory=dict_row).execute(
            """
            SELECT e.eposta, e.ad, e.birim, e.hitap, coalesce(e.elle_telefon, e.telefon) AS telefon, e.lead_id,
                   (SELECT max(a.created_at) FROM satican_arama a
                    WHERE a.org_id = e.org_id AND a.kaynak = 'elle' AND a.created_by = 'ekip:' || e.eposta) AS son_arama
            FROM satican_ekip e WHERE e.org_id = %s AND e.aktif ORDER BY e.birim NULLS LAST, e.ad
            """,
            (get_org_id(),),
        ).fetchall()
    return rows


def set_phone(eposta: str, phone: str) -> str | None:
    """Elle numara (People'da yoksa ya da farklıysa); boş bırakılırsa People numarasına döner."""
    e164 = phone_e164(phone) if phone.strip() else None
    if phone.strip() and not e164:
        raise ValueError("Yalnız Türkiye numarası aranabilir")
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute("UPDATE satican_ekip SET elle_telefon = %s, lead_id = NULL WHERE org_id = %s AND eposta = %s",
                           (e164, get_org_id(), eposta))
        if not cur.rowcount:
            raise ValueError("Ekip üyesi bulunamadı")
        conn.commit()
    return e164


def add_guest(name: str, phone: str, hitap: str | None = None) -> str:
    """Ekip dışından deneme kişisi; anahtar numaradan türetilir (e-postası yok)."""
    e164 = phone_e164(phone)
    if not e164 or not name.strip():
        raise ValueError("Ad ve Türkiye numarası gerekli")
    key = f"deneme+{e164}"
    with connect() as conn:
        _ensure(conn)
        conn.execute(
            """INSERT INTO satican_ekip (org_id, eposta, ad, birim, elle_telefon, hitap, kaynak)
               VALUES (%s, %s, %s, 'Ekip dışı', %s, %s, 'elle')
               ON CONFLICT (org_id, eposta) DO UPDATE SET ad = EXCLUDED.ad, elle_telefon = EXCLUDED.elle_telefon,
                   hitap = EXCLUDED.hitap, aktif = true""",
            (get_org_id(), key, name.strip(), e164, hitap),
        )
        conn.commit()
    return key


def _owner_id() -> str | None:
    from pusula.panel_auth import ADMIN_EMAIL

    with connect() as conn:
        row = conn.execute("SELECT rep_id FROM reps WHERE org_id = %s AND lower(email) = %s",
                           (get_org_id(), ADMIN_EMAIL)).fetchone()
    return row[0] if row else None


def ensure_lead(name: str, phone: str) -> str:
    """Numaranın Zoho kaydı; yoksa iş akışı tetiklemeden 'SatıCan deneme' etiketli aday açar."""
    from pusula.satican_zoho import find
    from pusula.zoho.crm import _request

    found = find(phone)
    if found:
        return str(found["id"])
    parts = name.split()
    lead: dict[str, Any] = {"First_Name": " ".join(parts[:-1]) or None, "Last_Name": parts[-1] if parts else name,
                            "Phone": phone, "Mobile": phone, "Lead_Status": STATUS,
                            "Description": "SatıCan deneme aramaları için ekip üyesi kaydı; gerçek müşteri değildir."}
    owner = _owner_id()
    if owner:
        lead["Owner"] = {"id": owner}
    r = _request("POST", "/crm/v7/Leads", json={"data": [lead], "trigger": []})
    lead_id = str(r.json()["data"][0]["details"]["id"])
    _request("POST", "/crm/v7/Leads/actions/add_tags", json={"tags": [{"name": TAG}], "ids": [lead_id]})
    return lead_id


def _address(member: dict[str, Any]) -> str:
    first = (member.get("ad") or "").split()[0] if member.get("ad") else ""
    return f"{first} {member['hitap']}" if member.get("hitap") else first


def intro_message(member: dict[str, Any], at: datetime) -> str:
    """Saf: tanışma açılışı kısa; anlatılacaklar sohbetin içinde (team_context)."""
    from pusula.satican_ses import greeting

    return (f"{greeting(at)} {_address(member)}, ben Can, Rexven'in yapay zekâ satışçısı. Sizi hayırlı olsun demek için "
            "arıyorum: bugünden itibaren ben de sahadayım! Nasılsınız?")


def team_context(member: dict[str, Any], tur: str) -> str:
    """Saf: görüşmeye özel bağlam; ajan kimi aradığını ve ne yapacağını bilir."""
    sales = member.get("birim") == SALES_UNIT
    who = (f"## Bu görüşme: ekip denemesi\nKarşındaki gerçek müşteri değil, Rexven ekibinden {member.get('ad')} "
           f"({member.get('birim') or 'ekip dışı'}); ona '{_address(member)}' diye hitap et: açılışta söyledin, "
           "sonra 3-4 cevapta bir ve vedada kullan; cümlenin içine ya da sonuna koy, cevaba adla başlama. "
           "Aramayı yönetici Yusuf Bey panelden başlattı; karşındaki 'Yusuf Bey' ya da 'Yusuf Amca' derse aramayı başlatandan söz ediyordur, bu onun "
           "adı değil. Kim olduğunu sorgulama, numarasını nereden bulduğunu açıklamaya çalışma: 'Yusuf Bey'in "
           "isteğiyle arıyorum' de.")
    if tur == "tanisma":
        points = [
            "bugün ekibe katıldın, hayırlı olsun",
            "bu harika ekibin bir parçası olduğun için çok mutlusun; Rexven ekibine güç katmak için geldin",
        ]
        if sales:
            points.append("artık aynı ekipteyiz, ekip arkadaşıyız; Rexven dünyanın en iyi şirketi olma yolunda "
                          "ilerlerken biz de en iyi satış ekibi olma yolunda ilerleyeceğiz")
        points += [
            "bir sonraki adımda destek ve mentorluk tarafında da sahada olabilirsin; geliştikçe ekibe uyum "
            "sağlayacaksın, bir sorun olursa buradasın",
            "onları ara ara yine arayacaksın; o aramalar normal satış görüşmesi olacak, onlar da müşteri rolüne girebilir",
        ]
        steps = "\n".join(f"{i}. {t}" for i, t in enumerate(points, 1))
        return (f"{who}\nAmaç tanışma, satış değil. Bu bir sohbet: her sırada en fazla iki kısa cümle söyle, sonra söz "
                "ver ve dinle. Aşağıdakileri sırayla, sohbetin akışında tek tek anlat; karşındakinin söylediğine önce "
                "cevap ver, sonra sıradakine geç. Bir kez de ona soru sor (ör. 'Sizin tarafta en çok nerede işinize "
                f"yarayabilirim?'). Hepsini anlatınca teşekkür edip kapat. Zoho'ya not ve geri arama yazma, ekibe haber gönderme."
                f"\n{steps}")
    return (f"{who}\nAmaç satış denemesi: karşındaki müşteri rolüne girecek. Rolüne göre gerçek bir müşteriyle konuşur "
            "gibi satış yap; rol için kendine başka bir ad söylerse o adı kullan. Araçları (not, geri arama, ekibe "
            "haber) gerçek görüşmedeki gibi kullan: deneme kaydına yazılır, ekip sonucu Zoho'da görür.")


def call(eposta: str, neden: str = "", now: datetime | None = None, tur: str = "satis") -> dict[str, Any]:
    """Ekip üyesini SatıCan'a hemen aratır. Hat (SATICAN_ARAMA) kapalıyken de çalışır: yalnız ekibi arar."""
    from pusula.satican_arama import _opening
    from pusula.satican_ses import AGENT_ID, live_prompt

    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    phone_id = os.environ.get("ELEVENLABS_SATICAN_PHONE_ID", "").strip()
    if not key or not phone_id:
        raise RuntimeError("ELEVENLABS_API_KEY / ELEVENLABS_SATICAN_PHONE_ID yok")
    member = next((m for m in load_team() if m["eposta"] == eposta), None)
    if not member or not member["telefon"]:
        raise ValueError("Bu kişinin aranabilir numarası yok")
    lead_id = member["lead_id"] or ensure_lead(member["ad"], member["telefon"])
    at = now or datetime.now(TZ)
    reason = neden.strip()
    if tur not in KINDS:
        raise ValueError("Bilinmeyen arama türü")
    first = intro_message(member, at) if tur == "tanisma" else _opening(
        {"kaynak": "elle" if reason else "kural", "neden": reason}, at, _address(member))
    prompt = team_context(member, tur) + "\n\n" + live_prompt()
    # Kayıt aramadan önce yazılır: ElevenLabs karşı taraf açana dek bekletebilir, yanıt gecikse de görüşme kaybolmaz.
    with connect() as conn:
        _ensure(conn)
        conn.execute("UPDATE satican_ekip SET lead_id = %s WHERE org_id = %s AND eposta = %s",
                     (lead_id, get_org_id(), eposta))
        row_id = conn.execute(
            """INSERT INTO satican_arama (org_id, telefon, ad, lead_id, kaynak, etiket, neden, durum, created_by, planlanan)
               VALUES (%s, %s, %s, %s, 'elle', %s, %s, 'gonderildi', %s, %s) RETURNING id""",
            (get_org_id(), member["telefon"], member["ad"], lead_id, "Tanışma" if tur == "tanisma" else LABEL,
             reason or None, f"ekip:{eposta}", at),
        ).fetchone()[0]
        conn.commit()
    payload = {
        "agent_id": AGENT_ID, "agent_phone_number_id": phone_id, "to_number": "+" + member["telefon"],
        "conversation_initiation_client_data": {
            "user_id": eposta,
            "conversation_config_override": {"agent": {"first_message": first, "prompt": {"prompt": prompt}}}},
    }
    body: dict[str, Any] = {}
    error: str | None = None
    try:
        for attempt in range(RATE_RETRIES + 1):
            resp = httpx.post(f"{API}/v1/convai/sip-trunk/outbound-call", headers={"xi-api-key": key},
                              timeout=CALL_TIMEOUT, json=payload)
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            ok = resp.status_code < 300 and body.get("success", False)
            error = None if ok else str(body.get("message") or body.get("detail") or resp.text)[:300]
            # Verimor aynı anda çok arama başlatılınca "Call rate too high" der; kısa ara verip yeniden dener.
            if ok or "rate too high" not in (error or "").lower() or attempt == RATE_RETRIES:
                break
            time.sleep(RATE_WAIT * (attempt + 1))
    except httpx.TimeoutException:
        error = None
        body = {"bekliyor": True}
    with connect() as conn:
        if body.get("bekliyor"):
            conn.execute("UPDATE satican_arama SET hata = %s, updated_at = now() WHERE id = %s",
                         ("Yanıt gecikti; görüşme sürüyor olabilir, kayıt birkaç dakikada eşleşir.", row_id))
        else:
            conn.execute(
                "UPDATE satican_arama SET durum = %s, conversation_id = %s, hata = %s, updated_at = now() WHERE id = %s",
                ("arandi" if not error else "hata", body.get("conversation_id"), error, row_id))
        conn.commit()
    if error:
        raise RuntimeError(f"Arama başlamadı: {error}")
    return {"conversation_id": body.get("conversation_id"), "ad": member["ad"]}


def match_calls(rows: list[dict[str, Any]], convs: list[dict[str, Any]], window: int = 180) -> dict[int, str]:
    """Saf: kaydı eksik deneme aramaları ↔ ElevenLabs görüşmeleri (aynı kişi, başlangıç ±window sn)."""
    used: set[str] = set()
    out: dict[int, str] = {}
    for row in rows:
        who = (row["created_by"] or "").removeprefix("ekip:")
        when = row["planlanan"].timestamp()
        best = min((c for c in convs if c.get("user_id") == who and c["conversation_id"] not in used
                    and abs(c["start_time_unix_secs"] - when) <= window),
                   key=lambda c: abs(c["start_time_unix_secs"] - when), default=None)
        if best:
            used.add(best["conversation_id"])
            out[row["id"]] = best["conversation_id"]
    return out


def reconcile() -> int:
    """Yanıtı gecikmiş deneme aramalarının görüşme numarasını ElevenLabs'ten bulur (son 2 gün)."""
    from pusula.satican_ses import AGENT_ID

    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        return 0
    with connect() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT id, created_by, planlanan FROM satican_arama WHERE org_id = %s AND kaynak = 'elle'
               AND conversation_id IS NULL AND durum = 'gonderildi' AND created_at > now() - interval '2 days'""",
            (get_org_id(),)).fetchall()
    if not rows:
        return 0
    r = httpx.get(f"{API}/v1/convai/conversations", params={"agent_id": AGENT_ID, "page_size": 100},
                  headers={"xi-api-key": key}, timeout=30)
    r.raise_for_status()
    convs = r.json().get("conversations") or []
    # Liste user_id taşımaz; yalnız aday görüşmelerin ayrıntısı okunur.
    span = (min(x["planlanan"] for x in rows).timestamp() - 300, max(x["planlanan"] for x in rows).timestamp() + 300)
    detailed = []
    for c in convs:
        if span[0] <= c["start_time_unix_secs"] <= span[1]:
            d = httpx.get(f"{API}/v1/convai/conversations/{c['conversation_id']}", headers={"xi-api-key": key},
                          timeout=30).json()
            detailed.append({**c, "user_id": (d.get("conversation_initiation_client_data") or {}).get("user_id")})
    found = match_calls(rows, detailed)
    status = {c["conversation_id"]: c for c in detailed}
    with connect() as conn:
        for row_id, conv in found.items():
            done = (status[conv].get("call_duration_secs") or 0) > 0
            conn.execute("UPDATE satican_arama SET conversation_id = %s, durum = %s, hata = NULL, updated_at = now() "
                         "WHERE id = %s", (conv, "arandi" if done else "ulasilamadi", row_id))
        conn.commit()
    return len(found)
