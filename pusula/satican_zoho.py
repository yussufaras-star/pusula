"""SatıCan'ın Zoho bağlantısı: görüşme sırasında müşteriyi bulur, not, geri arama ve yeni aday yazar.

ElevenLabs ajanı bu işlevleri Pusula'daki araç uçlarından (pusula/web/satican_arac.py) çağırır. Yazılan her kayıt
"SatıCan" başlığı taşır; temsilci ertesi gün müşteriyi aradığında SatıCan'ın konuştuklarını Zoho'da görür.
Önce üye (Contacts), sonra aday (Leads) aranır: aynı numara ikisinde de varsa güncel ilişki üyeliktir.
"""

from __future__ import annotations

import html
import itertools
import os
import re
from datetime import datetime, timedelta
from typing import Any

from pusula.db.identity import normalize_phone
from pusula.metrics import TZ
from pusula.zoho.crm import _request, coql

MODULES = ("Contacts", "Leads")
TITLE = "SatıCan görüşmesi"
NOTES_SHOWN = 3


def _clean_phone(phone: str) -> str:
    e164 = normalize_phone(phone or "")
    if not e164:
        raise ValueError("Geçerli bir telefon numarası değil")
    if e164.lstrip("+") == os.environ.get("VERIMOR_SATICAN_NUMARA", "903129631963"):
        raise ValueError("Bu santralin numarası; müşterinin numarasını ver (giden aramada aranan numara)")
    return e164


def find(phone: str) -> dict[str, Any] | None:
    """Telefona göre kayıt: {"module", "id", "ad", "sahip_id", "sahip", "durum"}; yoksa None."""
    e164 = _clean_phone(phone)
    for module in MODULES:
        r = _request("GET", f"/crm/v7/{module}/search", params={"phone": e164, "fields": _FIELDS})
        rows = r.json().get("data", []) if r.status_code == 200 else []
        if rows:
            return _record(module, rows[0])
    # Arama dizini yeni açılan kaydı bir-iki dakika görmüyor (SatıCan adayı açıp hemen geri arama yazar);
    # doğrudan sorgu hemen görür.
    for module in MODULES:
        hit = next(coql(f"select id from {module} where Phone = '{e164}' or Mobile = '{e164}'"), None)
        if hit:
            r = _request("GET", f"/crm/v7/{module}/{hit['id']}", params={"fields": _FIELDS})
            return _record(module, r.json()["data"][0])
    return None


_FIELDS = "id,Full_Name,Owner,Lead_Status,Customer_Status"


def _record(module: str, row: dict[str, Any]) -> dict[str, Any]:
    owner = row.get("Owner") or {}
    return {"module": module, "id": row["id"], "ad": row.get("Full_Name") or "",
            "sahip_id": owner.get("id"), "sahip": owner.get("name") or "", "sahip_eposta": owner.get("email") or "",
            "durum": row.get("Customer_Status") or row.get("Lead_Status") or ""}


_TAG = re.compile(r"<[^>]+>")
# Notlarda TC, IBAN, kart ve telefon numarası geçebiliyor; SatıCan'a gitmez (telefonda okunmasın).
_LONG_DIGITS = re.compile(r"(?:TR)?\d[\d\s-]{8,}\d")
_PRIVATE_LINE = re.compile(r"\b(TC|T\.C\.|kimlik|adres|IBAN|kart)\b", re.I)


def clean_note(text: str) -> str:
    """HTML'i ve kişisel bilgileri ayıklar."""
    plain = html.unescape(_TAG.sub("\n", text or ""))
    lines = [ln.strip() for ln in plain.splitlines() if ln.strip() and not _PRIVATE_LINE.search(ln)]
    return " ".join(_LONG_DIGITS.sub("[numara]", " ".join(lines)).split())


def _notes(module: str, record_id: str) -> list[str]:
    r = _request("GET", f"/crm/v7/{module}/{record_id}/Notes",
                 params={"fields": "Note_Title,Note_Content,Created_Time", "per_page": NOTES_SHOWN,
                         "sort_by": "Created_Time", "sort_order": "desc"})
    rows = r.json().get("data", []) if r.status_code == 200 else []
    out = [(f"{(n.get('Created_Time') or '')[:10]}: ", clean_note(n.get("Note_Content") or "")[:300]) for n in rows]
    return [day + text for day, text in out if text]


def _upcoming(record: dict[str, Any]) -> list[str]:
    """Bugünden sonraki planlı arama ve toplantılar."""
    link = "Who_Id" if record["module"] == "Contacts" else "What_Id"
    now = datetime.now(TZ).isoformat(timespec="seconds")
    out = []
    calls = coql(f"select Subject, Call_Start_Time from Calls where {link} = '{record['id']}' "
                 f"and Call_Start_Time >= '{now}' order by Call_Start_Time asc")
    out += [f"arama {c.get('Call_Start_Time', '')[:16].replace('T', ' ')}: {c.get('Subject') or ''}"
            for c in itertools.islice(calls, 3)]
    events = coql(f"select Event_Title, Start_DateTime from Events where {link} = '{record['id']}' "
                  f"and Start_DateTime >= '{now}' order by Start_DateTime asc")
    out += [f"toplantı {e.get('Start_DateTime', '')[:16].replace('T', ' ')}: {e.get('Event_Title') or ''}"
            for e in itertools.islice(events, 3)]
    return out


def owner_address(record: dict[str, Any]) -> str:
    """Sorumlu temsilcinin hitabı ('Miray Hanım'); yönetici ya da ad tanınmıyorsa boş (SatıCan 'ekip arkadaşım' der)."""
    from pusula.panel_auth import ADMIN_EMAIL
    from pusula.satican_ad import address

    if (record.get("sahip_eposta") or "").lower() == ADMIN_EMAIL.lower():
        return ""
    return address(record.get("sahip"))


def customer(phone: str) -> dict[str, Any]:
    """SatıCan'a görüşme başında verilen özet."""
    record = find(phone)
    if record is None:
        return {"bulundu": False, "mesaj": "Bu numara Zoho'da yok: yeni müşteri adayı. Adını al, görüşme sonunda yeni_aday ile kaydet."}
    return {"bulundu": True, "tur": "üye" if record["module"] == "Contacts" else "aday", "ad": record["ad"],
            "sorumlu": record["sahip"], "sorumlu_hitap": owner_address(record), "durum": record["durum"],
            "son_notlar": _notes(record["module"], record["id"]),
            "yaklasan": _upcoming(record)}


def add_note(phone: str, text: str) -> dict[str, Any]:
    record = find(phone)
    if record is None:
        raise LookupError("Bu numara Zoho'da yok; önce yeni_aday ile kaydet")
    body = {"data": [{"Note_Title": TITLE, "Note_Content": text.strip()[:4000]}]}
    _request("POST", f"/crm/v7/{record['module']}/{record['id']}/Notes", json=body)
    return {"yazildi": True, "kime": record["ad"]}


def parse_when(when: str, now: datetime | None = None) -> datetime:
    """'2026-12-23T14:00' (İstanbul) → aware datetime; geçmiş ya da 60 günden uzak saat kabul edilmez."""
    try:
        at = datetime.fromisoformat(when.strip())
    except ValueError as exc:
        raise ValueError("Saat biçimi YYYY-AA-GGTSS:DD olmalı") from exc
    at = at.replace(tzinfo=TZ) if at.tzinfo is None else at.astimezone(TZ)
    now = now or datetime.now(TZ)
    if at < now - timedelta(minutes=5) or at > now + timedelta(days=60):
        raise ValueError("Geri arama saati geçmişte ya da 60 günden uzak")
    return at


def schedule_callback(phone: str, when: str, text: str) -> dict[str, Any]:
    """Kaydın sorumlusuna, kararlaştırılan saatte giden arama görevi."""
    record = find(phone)
    if record is None:
        raise LookupError("Bu numara Zoho'da yok; önce yeni_aday ile kaydet")
    at = parse_when(when)
    link = ({"Who_Id": {"id": record["id"]}} if record["module"] == "Contacts"
            else {"What_Id": {"id": record["id"]}, "$se_module": "Leads"})
    call = {"Subject": f"{TITLE}: geri arama", "Call_Type": "Outbound", "Call_Purpose": "Prospecting",
            "Call_Start_Time": at.isoformat(timespec="seconds"), "Description": text.strip()[:2000], **link}
    if record["sahip_id"]:
        call["Owner"] = {"id": record["sahip_id"]}
    _request("POST", "/crm/v7/Calls", json={"data": [call]})
    return {"planlandi": True, "saat": at.strftime("%d.%m %H:%M"), "sorumlu": record["sahip"],
            "sorumlu_hitap": owner_address(record)}


def create_lead(name: str, phone: str, text: str) -> dict[str, Any]:
    """Zoho'da olmayan yeni müşteri adayı; varsa yenisini açmaz."""
    e164 = _clean_phone(phone)
    if find(e164):
        return {"yeni": False, "mesaj": "Bu numara zaten kayıtlı; not_ekle kullan."}
    parts = name.strip().split()
    if not parts:
        raise ValueError("Ad gerekli")
    lead = {"First_Name": " ".join(parts[:-1]) or None, "Last_Name": parts[-1], "Phone": e164, "Mobile": e164,
            "Description": f"{TITLE}: {text.strip()[:3000]}"}
    r = _request("POST", "/crm/v7/Leads", json={"data": [lead]})
    return {"yeni": True, "id": r.json()["data"][0]["details"]["id"]}


def person_email(name: str) -> str | None:
    """Ekipten kişinin e-postası: Pusula temsilci listesinde adı tek eşleşen aktif kişi."""
    from pusula.churn import name_key
    from pusula.config import get_org_id
    from pusula.panel_data import connect

    key = name_key(name)
    if not key:
        return None
    with connect() as conn:
        rows = conn.execute("SELECT full_name, email FROM reps WHERE org_id = %s AND active AND email IS NOT NULL",
                            (get_org_id(),)).fetchall()
    exact = [email for full, email in rows if name_key(full) == key]
    if len(exact) == 1:
        return exact[0]
    first = [email for full, email in rows if name_key(full).split(" ")[:1] == key.split(" ")[:1]]
    return first[0] if len(first) == 1 else None


def notify_team(phone: str, text: str, person: str = "", *, send: Any = None) -> dict[str, Any]:
    """Müşteri temsilciyle görüşmek istiyor: istenen kişiye ya da kaydın sorumlusuna Cliq mesajı."""
    from pusula.block_share import apply_shadow, post_cliq

    record = find(phone)
    target = person_email(person) if person.strip() else None
    if target is None and record:
        target = record.get("sahip_eposta") or None
    if target is None:
        from pusula.panel_auth import ADMIN_EMAIL

        target = ADMIN_EMAIL
    who = record["ad"] if record else "Yeni bir müşteri"
    link = f"\n[Zoho kaydı](https://crm.zoho.com/crm/tab/{record['module']}/{record['id']})" if record else ""
    body = f"SatıCan: {who} ({_clean_phone(phone)}) sizinle görüşmek istiyor.\n{text.strip()[:1500]}{link}"
    text_out, shadow, is_shadow = apply_shadow(body, target)
    (send or post_cliq)(text_out, shadow if is_shadow else target)
    return {"iletildi": True, "kime": person.strip() or (record or {}).get("sahip") or "ekip"}
