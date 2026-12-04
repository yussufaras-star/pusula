"""Elde tutma toplu mail: Zoho şablonu + kişi listesi + zamanlama.

Gönderim kişinin KENDİ Zoho hesabından (yönetici, 4 Aralık: "mailler Nihat'ın
kendi adresinden"): elde tutma temsilcisi panelden bir kez "Zoho hesabımı bağla"
der, Zoho'da onaylar; refresh token mail_zoho_tokens'a yazılır. Ana Zoho anahtarı
(ingest) yalnız okur, mail gönderemez; ona dokunulmaz.

- Şablonlar Zoho'dadır (Kişiler modülü); panelde düzenlenmez, seçilir.
- Kişiler churn / Re-Co listelerinden seçilir; e-posta ve "Email Opt Out" gönderim
  anında Zoho'dan okunur (opt-out ve e-postası olmayan atlanır).
- Zamanlama Zoho'nundur: her mail send_mail'e scheduled_time ile teslim edilir;
  Zoho o saatte gönderir ve kişinin kartına yazar. Panelde cron yok. Planlanmış
  mail Zoho'da (kişi kartı → E-postalar) iptal edilir.
- Teslim panelden parça parça (Vercel 60 sn): her çağrı en fazla PUSH_BATCH kişi.

Ortam: ZOHO_MAIL_CLIENT_ID, ZOHO_MAIL_CLIENT_SECRET, ZOHO_MAIL_REDIRECT_URI
(Zoho API Console'da "Server-based Application", dönüş adresi
<panel>/api/mail/zoho/callback). Hesap alanı ZOHO_ACCOUNTS_DOMAIN.
"""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from pusula.config import get_org_id
from pusula.panel_data import connect
from pusula.zoho.crm import coql

SCOPES = (
    "ZohoCRM.send_mail.contacts.CREATE",
    "ZohoCRM.settings.emails.READ",
    "ZohoCRM.settings.email_templates.READ",
)
STATE_TTL = timedelta(minutes=15)
MAX_RECIPIENTS = 200
PUSH_BATCH = 20
PUSH_BUDGET_SEC = 35.0
# Bu kadar ileride değilse hemen gönderilir (Zoho geçmiş saate planlamaz).
SCHEDULE_MIN_AHEAD = timedelta(minutes=3)
HIDDEN_FOLDERS = ("Zoho Sign",)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mail_oauth_states (
    state       text PRIMARY KEY,
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mail_zoho_tokens (
    org_id         text NOT NULL,
    user_email     text NOT NULL,
    zoho_email     text,
    zoho_name      text,
    refresh_token  text NOT NULL,
    api_domain     text NOT NULL,
    accounts_url   text NOT NULL,
    updated_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_email)
);
CREATE TABLE IF NOT EXISTS mail_campaigns (
    id             bigserial PRIMARY KEY,
    org_id         text NOT NULL,
    created_by     text NOT NULL,
    template_id    text NOT NULL,
    template_name  text,
    subject        text,
    from_email     text NOT NULL,
    from_name      text,
    scheduled_at   timestamptz NOT NULL,
    audience       text,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mail_recipients (
    campaign_id  bigint NOT NULL REFERENCES mail_campaigns(id) ON DELETE CASCADE,
    contact_id   text NOT NULL,
    name         text,
    email        text,
    status       text NOT NULL DEFAULT 'bekliyor'
                 CHECK (status IN ('bekliyor', 'teslim', 'atlandi', 'hata')),
    detail       text,
    message_id   text,
    pushed_at    timestamptz,
    PRIMARY KEY (campaign_id, contact_id)
);
"""

_access: dict[str, tuple[str, float]] = {}


class MailError(RuntimeError):
    """Kullanıcıya gösterilecek hata."""


def configured() -> bool:
    return all(os.environ.get(k) for k in ("ZOHO_MAIL_CLIENT_ID", "ZOHO_MAIL_CLIENT_SECRET", "ZOHO_MAIL_REDIRECT_URI"))


def _env(key: str) -> str:
    value = os.environ.get(key)
    if not value:
        raise MailError(f"Toplu mail kurulmadı: {key} eksik")
    return value


def _accounts_url() -> str:
    return (os.environ.get("ZOHO_ACCOUNTS_DOMAIN") or "https://accounts.zoho.com").rstrip("/")


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


# --- bağlama (kişi başına bir kez) ------------------------------------------------------------


def start_connect(conn: Any, user_email: str) -> str:
    """Zoho onay adresi. state veritabanında bekler (dönüşte strict çerez gelmez)."""
    ensure_schema(conn)
    state = secrets.token_urlsafe(24)
    conn.execute("DELETE FROM mail_oauth_states WHERE created_at < now() - %s", (STATE_TTL,))
    conn.execute("INSERT INTO mail_oauth_states (state, created_by) VALUES (%s, %s)", (state, user_email))
    query = {
        "client_id": _env("ZOHO_MAIL_CLIENT_ID"),
        "redirect_uri": _env("ZOHO_MAIL_REDIRECT_URI"),
        "response_type": "code",
        "scope": ",".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{_accounts_url()}/oauth/v2/auth?{urlencode(query)}"


def finish_connect(conn: Any, http: httpx.Client, state: str, code: str, accounts_server: str = "") -> str:
    """Dönüş: state tek kullanımlık; kod refresh token'a çevrilir, gönderen adres okunur."""
    ensure_schema(conn)
    row = conn.execute(
        "DELETE FROM mail_oauth_states WHERE state = %s AND created_at > now() - %s RETURNING created_by",
        (state, STATE_TTL),
    ).fetchone()
    if row is None:
        raise MailError("Bağlantı zaman aşımına uğradı; panelden yeniden başlatın")
    user_email = row[0]
    # Zoho çok merkezli: dönüşte hesabın sunucusunu verir (yalnız zoho alan adları).
    accounts = accounts_server.rstrip("/") if accounts_server.startswith("https://accounts.zoho.") else _accounts_url()
    data = _token_request(http, accounts, {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": _env("ZOHO_MAIL_REDIRECT_URI"),
    })
    if not data.get("refresh_token"):
        raise MailError("Zoho kalıcı yetki vermedi; yeniden bağlayın")
    api_domain = (data.get("api_domain") or os.environ.get("ZOHO_API_DOMAIN") or "https://www.zohoapis.com").rstrip("/")
    sender = _own_address(http, api_domain, data["access_token"])
    conn.execute(
        """INSERT INTO mail_zoho_tokens (org_id, user_email, zoho_email, zoho_name, refresh_token, api_domain, accounts_url)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (org_id, user_email) DO UPDATE SET zoho_email = EXCLUDED.zoho_email,
             zoho_name = EXCLUDED.zoho_name, refresh_token = EXCLUDED.refresh_token,
             api_domain = EXCLUDED.api_domain, accounts_url = EXCLUDED.accounts_url, updated_at = now()""",
        (get_org_id(), user_email, sender.get("email"), sender.get("user_name"), data["refresh_token"], api_domain, accounts),
    )
    _access[user_email] = (data["access_token"], time.monotonic() + max(int(data.get("expires_in") or 3600) - 60, 30))
    return user_email


def disconnect(conn: Any, user_email: str) -> None:
    ensure_schema(conn)
    conn.execute("DELETE FROM mail_zoho_tokens WHERE org_id = %s AND user_email = %s", (get_org_id(), user_email))
    _access.pop(user_email, None)


def _token_request(http: httpx.Client, accounts: str, form: dict[str, str]) -> dict[str, Any]:
    r = http.post(f"{accounts}/oauth/v2/token", data={
        **form, "client_id": _env("ZOHO_MAIL_CLIENT_ID"), "client_secret": _env("ZOHO_MAIL_CLIENT_SECRET"),
    })
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or data.get("error") or not data.get("access_token"):
        raise MailError(f"Zoho yetkisi alınamadı ({data.get('error') or r.status_code}); hesabınızı yeniden bağlayın")
    return data


def _own_address(http: httpx.Client, api_domain: str, token: str) -> dict[str, Any]:
    """Kişinin kendi adresi (from_addresses'te org_email olmayan, varsayılan önce)."""
    r = http.get(f"{api_domain}/crm/v7/settings/emails/actions/from_addresses",
                 headers={"Authorization": f"Zoho-oauthtoken {token}"})
    if r.status_code != 200:
        raise MailError(f"Zoho gönderen adresi okunamadı (HTTP {r.status_code})")
    return pick_sender(r.json().get("from_addresses") or [])


def pick_sender(addresses: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Saf: kurumsal (org_email) değil kişinin kendi adresi; varsayılan önce."""
    own = [a for a in addresses if a.get("type") != "org_email" and a.get("email")]
    own.sort(key=lambda a: not a.get("default"))
    if not own:
        raise MailError("Zoho hesabınızda gönderen adres yok")
    return own[0]


def connection(conn: Any, user_email: str) -> dict[str, Any] | None:
    ensure_schema(conn)
    row = conn.execute(
        "SELECT zoho_email, zoho_name, refresh_token, api_domain, accounts_url, updated_at FROM mail_zoho_tokens"
        " WHERE org_id = %s AND user_email = %s",
        (get_org_id(), user_email),
    ).fetchone()
    if row is None:
        return None
    keys = ("email", "name", "refresh_token", "api_domain", "accounts_url", "updated_at")
    return dict(zip(keys, row))


def _token(http: httpx.Client, user_email: str, link: dict[str, Any]) -> str:
    cached = _access.get(user_email)
    if cached and cached[1] > time.monotonic():
        return cached[0]
    data = _token_request(http, link["accounts_url"], {"grant_type": "refresh_token", "refresh_token": link["refresh_token"]})
    _access[user_email] = (data["access_token"], time.monotonic() + max(int(data.get("expires_in") or 3600) - 60, 30))
    return data["access_token"]


def _zoho(http: httpx.Client, user_email: str, link: dict[str, Any], method: str, path: str, **kw: Any) -> httpx.Response:
    for attempt in range(3):
        r = http.request(method, f"{link['api_domain']}{path}",
                         headers={"Authorization": f"Zoho-oauthtoken {_token(http, user_email, link)}"}, **kw)
        if r.status_code == 401 and attempt == 0:
            _access.pop(user_email, None)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(1 + attempt * 2)
            continue
        return r
    return r


# --- şablonlar ve kişiler ---------------------------------------------------------------------


def templates(http: httpx.Client, user_email: str, link: dict[str, Any]) -> list[dict[str, Any]]:
    r = _zoho(http, user_email, link, "GET", "/crm/v7/settings/email_templates", params={"module": "Contacts"})
    if r.status_code == 204:
        return []
    if r.status_code != 200:
        raise MailError(f"Zoho şablonları okunamadı (HTTP {r.status_code})")
    return template_rows(r.json().get("email_templates") or [])


def template_rows(raw: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Saf: Zoho şablonları → seçim listesi (Zoho Sign klasörü hariç, klasör ve ada göre)."""
    out = []
    for t in raw:
        folder = (t.get("folder") or {}).get("name") or ""
        if folder in HIDDEN_FOLDERS or not t.get("id"):
            continue
        out.append({
            "id": str(t["id"]),
            "name": t.get("name") or "—",
            "subject": t.get("subject") or "",
            "folder": folder,
            "modified": (t.get("modified_time") or "")[:10],
            "by": (t.get("modified_by") or t.get("created_by") or {}).get("name"),
        })
    out.sort(key=lambda t: (t["folder"] != "Re-Co Paketler", t["folder"], t["name"]))
    return out


def contact_emails(ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Gönderim anında Zoho'dan e-posta ve opt-out (ana anahtar, yalnız okuma)."""
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(ids), 50):
        chunk = [str(int(x)) for x in ids[i:i + 50]]  # COQL'e yalnız sayı girer
        query = f"select id, Full_Name, Email, Email_Opt_Out from Contacts where id in ({', '.join(chunk)})"
        for rec in coql(query):
            out[str(rec["id"])] = {
                "name": rec.get("Full_Name"),
                "email": (rec.get("Email") or "").strip() or None,
                "opt_out": bool(rec.get("Email_Opt_Out")),
            }
    return out


# --- kampanya ---------------------------------------------------------------------------------


def create_campaign(
    conn: Any,
    *,
    user_email: str,
    link: dict[str, Any],
    template: dict[str, Any],
    recipients: Sequence[dict[str, Any]],
    scheduled_at: datetime,
    audience: str,
) -> int:
    ensure_schema(conn)
    unique = {str(r["contact_id"]): r for r in recipients if str(r.get("contact_id") or "").isdigit()}
    if not unique:
        raise MailError("Kişi seçilmedi")
    if len(unique) > MAX_RECIPIENTS:
        raise MailError(f"Bir seferde en çok {MAX_RECIPIENTS} kişiye gönderilir")
    row = conn.execute(
        """INSERT INTO mail_campaigns (org_id, created_by, template_id, template_name, subject, from_email, from_name,
                                       scheduled_at, audience)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (get_org_id(), user_email, template["id"], template.get("name"), template.get("subject"),
         link["email"], link.get("name"), scheduled_at, audience),
    ).fetchone()
    cid = int(row[0])
    for contact_id, r in unique.items():
        conn.execute(
            "INSERT INTO mail_recipients (campaign_id, contact_id, name) VALUES (%s, %s, %s)",
            (cid, contact_id, r.get("name")),
        )
    return cid


def mail_body(campaign: dict[str, Any], to_name: str | None, to_email: str, when: datetime | None) -> dict[str, Any]:
    """Saf: send_mail gövdesi. Konu ve içerik şablondan; zamanlanmışsa scheduled_time."""
    item: dict[str, Any] = {
        "from": {"user_name": campaign["from_name"] or campaign["from_email"], "email": campaign["from_email"]},
        "to": [{"user_name": to_name or to_email, "email": to_email}],
        "template": {"id": campaign["template_id"]},
        "mail_format": "html",
    }
    if campaign.get("subject"):
        item["subject"] = campaign["subject"]
    if when is not None:
        item["scheduled_time"] = when.isoformat(timespec="seconds")
    return {"data": [item]}


def send_result(status: int, body: dict[str, Any]) -> tuple[str, str | None, str | None]:
    """Saf: Zoho yanıtı → (durum, ayrıntı, message_id)."""
    item = (body.get("data") or [{}])[0] if isinstance(body.get("data"), list) else body
    code = item.get("code") or body.get("code")
    if status < 300 and code == "SUCCESS":
        return "teslim", item.get("message"), (item.get("details") or {}).get("message_id")
    if code in ("NOT_ALLOWED", "NO_PERMISSION"):
        return "atlandi", "Kişi mail almak istemiyor (opt-out / izin yok)", None
    return "hata", f"{code or status}: {item.get('message') or body.get('message') or ''}"[:300], None


def _campaign(conn: Any, campaign_id: int, user_email: str | None) -> dict[str, Any]:
    ensure_schema(conn)
    row = conn.execute(
        """SELECT id, created_by, template_id, template_name, subject, from_email, from_name, scheduled_at
           FROM mail_campaigns WHERE org_id = %s AND id = %s""",
        (get_org_id(), campaign_id),
    ).fetchone()
    if row is None or (user_email is not None and row[1] != user_email):
        raise MailError("Gönderim bulunamadı")
    keys = ("id", "created_by", "template_id", "template_name", "subject", "from_email", "from_name", "scheduled_at")
    return dict(zip(keys, row))


def push(http: httpx.Client, campaign_id: int, user_email: str, now: datetime,
         *, batch: int = PUSH_BATCH, budget_sec: float = PUSH_BUDGET_SEC) -> dict[str, Any]:
    """Bekleyen alıcıların bir parçasını Zoho'ya teslim eder; kalan sayıyı döner."""
    started = time.monotonic()
    with connect() as conn:
        camp = _campaign(conn, campaign_id, user_email)
        link = connection(conn, user_email)
        if link is None:
            raise MailError("Zoho hesabınız bağlı değil")
        if link["email"] != camp["from_email"]:
            raise MailError("Gönderen adres değişti; yeni bir gönderim oluşturun")
        pending = conn.execute(
            "SELECT contact_id, name FROM mail_recipients WHERE campaign_id = %s AND status = 'bekliyor'"
            " ORDER BY contact_id LIMIT %s",
            (campaign_id, batch),
        ).fetchall()
    when = camp["scheduled_at"] if camp["scheduled_at"] - now > SCHEDULE_MIN_AHEAD else None
    info = contact_emails([p[0] for p in pending]) if pending else {}
    results: list[tuple[str, str, str | None, str | None, str | None]] = []
    for contact_id, name in pending:
        if time.monotonic() - started > budget_sec:
            break
        c = info.get(contact_id)
        if c is None or not c["email"]:
            results.append((contact_id, "atlandi", "Zoho'da e-posta adresi yok", None, None))
            continue
        if c["opt_out"]:
            results.append((contact_id, "atlandi", "Email Opt Out işaretli", c["email"], None))
            continue
        r = _zoho(http, user_email, link, "POST", f"/crm/v7/Contacts/{contact_id}/actions/send_mail",
                  json=mail_body(camp, c["name"] or name, c["email"], when))
        try:
            body = r.json()
        except ValueError:
            body = {}
        status, detail, message_id = send_result(r.status_code, body)
        results.append((contact_id, status, detail, c["email"], message_id))
        if status == "hata" and "LIMIT" in (detail or ""):
            break  # günlük sınır: kalanlar bekler, yarın yeniden teslim edilir
    with connect() as conn:
        for contact_id, status, detail, email, message_id in results:
            conn.execute(
                """UPDATE mail_recipients SET status = %s, detail = %s, email = coalesce(%s, email),
                          message_id = %s, pushed_at = now()
                   WHERE campaign_id = %s AND contact_id = %s""",
                (status, detail, email, message_id, campaign_id, contact_id),
            )
        left = conn.execute(
            "SELECT count(*) FROM mail_recipients WHERE campaign_id = %s AND status = 'bekliyor'", (campaign_id,)
        ).fetchone()[0]
    limit_hit = any(s == "hata" and "LIMIT" in (d or "") for _, s, d, _, _ in results)
    return {"islenen": len(results), "kalan": int(left), "sinir": limit_hit}


def send_test(http: httpx.Client, user_email: str, template: dict[str, Any], contact_id: str) -> dict[str, Any]:
    """Şablonu seçili ilk kişinin bilgileriyle kişinin KENDİ adresine yollar (hemen)."""
    with connect() as conn:
        link = connection(conn, user_email)
    if link is None:
        raise MailError("Zoho hesabınız bağlı değil")
    camp = {"from_email": link["email"], "from_name": link.get("name"), "template_id": template["id"],
            "subject": f"[TEST] {template.get('subject') or ''}".strip()}
    r = _zoho(http, user_email, link, "POST", f"/crm/v7/Contacts/{int(contact_id)}/actions/send_mail",
              json=mail_body(camp, link.get("name"), link["email"], None))
    try:
        body = r.json()
    except ValueError:
        body = {}
    status, detail, _ = send_result(r.status_code, body)
    if status != "teslim":
        raise MailError(f"Test maili gönderilemedi: {detail}")
    return {"to": link["email"]}


def history(conn: Any, user_email: str | None, limit: int = 30) -> list[dict[str, Any]]:
    """Son gönderimler; user_email None ise herkesinki (yönetici)."""
    ensure_schema(conn)
    who = " AND c.created_by = %s" if user_email else ""
    rows = conn.execute(
        f"""SELECT c.id, c.created_by, c.template_name, c.subject, c.from_email, c.scheduled_at, c.created_at, c.audience,
                   count(r.*) AS toplam,
                   count(r.*) FILTER (WHERE r.status = 'teslim') AS teslim,
                   count(r.*) FILTER (WHERE r.status = 'atlandi') AS atlandi,
                   count(r.*) FILTER (WHERE r.status = 'hata') AS hata,
                   count(r.*) FILTER (WHERE r.status = 'bekliyor') AS bekliyor
            FROM mail_campaigns c LEFT JOIN mail_recipients r ON r.campaign_id = c.id
            WHERE c.org_id = %s{who}
            GROUP BY c.id ORDER BY c.created_at DESC LIMIT %s""",
        [get_org_id(), *([user_email] if user_email else []), limit],
    ).fetchall()
    keys = ("id", "created_by", "template_name", "subject", "from_email", "scheduled_at", "created_at", "audience",
            "toplam", "teslim", "atlandi", "hata", "bekliyor")
    return [dict(zip(keys, r)) for r in rows]


def recipients(conn: Any, campaign_id: int, user_email: str | None) -> list[dict[str, Any]]:
    _campaign(conn, campaign_id, user_email)
    rows = conn.execute(
        "SELECT contact_id, name, email, status, detail, pushed_at FROM mail_recipients WHERE campaign_id = %s"
        " ORDER BY status <> 'hata', status <> 'atlandi', name",
        (campaign_id,),
    ).fetchall()
    keys = ("contact_id", "name", "email", "status", "detail", "pushed_at")
    return [dict(zip(keys, r)) for r in rows]
