"""Elde tutma yaşam döngüsü mailleri: aboneliğin belli günlerinde otomatik Zoho şablonu.

Talep (Nihat Kemer, 5 Aralık; destek #3): müşteri yalnız ödeme zamanı aranmasın.
Abonelik başlarken onboarding, aralarda "her şey yolunda mı, mağaza açıldı mı,
satışlar nasıl" (ör. 3. ve 6. ay), bitişe 1 ay kala bilgilendirme ve fiyat teklifi.

- Adım = (çapa, gün, şablon): "başlangıçtan N gün sonra" ya da "bitişe N gün kala".
- Abonelik dönemi churn kuralındandır (pusula/churn.py): açık dönem (vadesi
  gelmemiş, yenilenmemiş) bitiş = vade, başlangıç = vadeden 12 ay önce. Erken
  yenileyenin dönemi yeni satıştan başlar; paketi free'ye çekilen dönem kapanmıştır.
- Gönderim adımı kuran kişinin KENDİ Zoho hesabından (toplu mail bağlantısı,
  pusula/mail_campaigns.py); her müşteriye bir dönemde bir adım bir kez gider
  (mail_lifecycle_sends anahtarı adım + müşteri + dönem bitişi). Hata kaydı
  gönderilmiş sayılmaz, sonraki saat yeniden denenir.
- Çalışma saatlik akışta (block-ingest, 09–19). Adım günü kaçarsa GRACE_DAYS
  içinde yine gider; daha eskisi gitmez (yeni kurulan adım geçmişe yığılmaz).
- E-postası olmayan ve "Email Opt Out" işaretli müşteri atlanır (kayda geçer).
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from pusula import mail_campaigns as mc
from pusula.churn import TERM_MONTHS, contact_events, is_free, load_contacts, plus_months
from pusula.config import get_org_id
from pusula.panel_data import connect

ANCHORS = ("baslangic", "bitis")
AUDIENCES = ("hepsi", "yeni", "yenileyen")
GRACE_DAYS = 7
MAX_DAYS = 365
MAX_PER_RUN = 150
RUN_BUDGET_SEC = 25 * 60

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mail_lifecycle_steps (
    id             bigserial PRIMARY KEY,
    org_id         text NOT NULL,
    created_by     text NOT NULL,
    name           text NOT NULL,
    anchor         text NOT NULL CHECK (anchor IN ('baslangic', 'bitis')),
    days           int NOT NULL CHECK (days BETWEEN 0 AND 365),
    audience       text NOT NULL DEFAULT 'hepsi' CHECK (audience IN ('hepsi', 'yeni', 'yenileyen')),
    owner_name     text,
    template_id    text NOT NULL,
    template_name  text,
    subject        text,
    active         boolean NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mail_lifecycle_sends (
    step_id      bigint NOT NULL REFERENCES mail_lifecycle_steps(id) ON DELETE CASCADE,
    contact_id   text NOT NULL,
    period_end   date NOT NULL,
    name         text,
    email        text,
    status       text NOT NULL CHECK (status IN ('teslim', 'atlandi', 'hata')),
    detail       text,
    message_id   text,
    sent_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (step_id, contact_id, period_end)
);
"""

STEP_KEYS = ("id", "created_by", "name", "anchor", "days", "audience", "owner_name", "template_id",
             "template_name", "subject", "active", "created_at")


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA_SQL)


# --- saf kurallar -----------------------------------------------------------------------------


def open_periods(contacts: dict[str, dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Saf: churn müşteri kaydı → süren abonelik dönemleri.

    yeni: ilk dönemi (CRM'de satışı görülen, öncesi olmayan) — onboarding için.
    """
    out = []
    for cid, info in contacts.items():
        if is_free(info.get("paket")):
            continue
        events = contact_events(info, today)
        if not events or events[-1]["sonuc"] != "bekliyor":
            continue
        end = events[-1]["vade"]
        out.append({
            "contact_id": cid,
            "name": info.get("name"),
            "owner": info.get("owner"),
            "start": plus_months(end, -TERM_MONTHS),
            "end": end,
            "yeni": len(events) == 1 and not info.get("pre"),
        })
    return out


def fire_day(step: dict[str, Any], period: dict[str, Any]) -> date:
    if step["anchor"] == "baslangic":
        return period["start"] + timedelta(days=step["days"])
    return period["end"] - timedelta(days=step["days"])


def matches(step: dict[str, Any], period: dict[str, Any]) -> bool:
    if step.get("owner_name") and period.get("owner") != step["owner_name"]:
        return False
    if step["audience"] == "yeni":
        return period["yeni"]
    if step["audience"] == "yenileyen":
        return not period["yeni"]
    return True


def due(
    steps: Iterable[dict[str, Any]],
    periods: Sequence[dict[str, Any]],
    today: date,
    sent: set[tuple[int, str, date]],
    *,
    grace: int = GRACE_DAYS,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Saf: bugün gönderilecek (adım, dönem) çiftleri; adım günü bugün ya da son
    `grace` gün içinde, dönem içinde, daha önce gönderilmemiş."""
    out = []
    for step in steps:
        if not step.get("active"):
            continue
        for p in periods:
            day = fire_day(step, p)
            if not (p["start"] <= day <= p["end"] and day <= today <= day + timedelta(days=grace)):
                continue
            if today > p["end"] or not matches(step, p):
                continue
            if (int(step["id"]), p["contact_id"], p["end"]) in sent:
                continue
            out.append((step, p))
    out.sort(key=lambda sp: (fire_day(*sp), sp[0]["id"], sp[1]["contact_id"]))
    return out


def upcoming(
    steps: Iterable[dict[str, Any]], periods: Sequence[dict[str, Any]], today: date, days: int = 14
) -> dict[int, list[dict[str, Any]]]:
    """Saf: önümüzdeki `days` günde her adıma düşecek müşteriler (önizleme)."""
    out: dict[int, list[dict[str, Any]]] = {}
    stop = today + timedelta(days=days)
    for step in steps:
        rows = []
        for p in periods:
            day = fire_day(step, p)
            if p["start"] <= day <= p["end"] and today <= day <= stop and matches(step, p):
                rows.append({"contact_id": p["contact_id"], "name": p["name"], "owner": p["owner"],
                             "tarih": day, "bitis": p["end"]})
        rows.sort(key=lambda r: (r["tarih"], r["name"] or ""))
        out[int(step["id"])] = rows
    return out


def describe(step: dict[str, Any]) -> str:
    """Saf: adım zamanının okunur hâli."""
    n = step["days"]
    if step["anchor"] == "baslangic":
        return "abonelik başladığı gün" if n == 0 else f"başlangıçtan {n} gün sonra"
    return "abonelik bittiği gün" if n == 0 else f"bitişe {n} gün kala"


# --- kayıtlar ---------------------------------------------------------------------------------


def steps(conn: Any, user_email: str | None = None) -> list[dict[str, Any]]:
    ensure_schema(conn)
    who = " AND created_by = %s" if user_email else ""
    rows = conn.execute(
        f"SELECT {', '.join(STEP_KEYS)} FROM mail_lifecycle_steps WHERE org_id = %s{who}"
        " ORDER BY anchor <> 'baslangic', CASE WHEN anchor = 'baslangic' THEN days ELSE -days END, id",
        [get_org_id(), *([user_email] if user_email else [])],
    ).fetchall()
    return [dict(zip(STEP_KEYS, r)) for r in rows]


def step_stats(conn: Any, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    rows = conn.execute(
        """SELECT step_id, count(*) FILTER (WHERE status = 'teslim'), count(*) FILTER (WHERE status = 'atlandi'),
                  count(*) FILTER (WHERE status = 'hata'), max(sent_at)
           FROM mail_lifecycle_sends WHERE step_id = ANY(%s) GROUP BY step_id""",
        (list(ids),),
    ).fetchall()
    return {int(r[0]): {"teslim": r[1], "atlandi": r[2], "hata": r[3], "son": r[4]} for r in rows}


def save_step(conn: Any, user_email: str, data: dict[str, Any], step_id: int | None = None,
              scope: str | None = None) -> int:
    """Yeni adım ya da güncelleme. scope None ise (yönetici) başkasının adımını da düzenler."""
    ensure_schema(conn)
    if data["anchor"] not in ANCHORS or data["audience"] not in AUDIENCES or not 0 <= data["days"] <= MAX_DAYS:
        raise mc.MailError("Adım geçersiz")
    values = (data["name"], data["anchor"], data["days"], data["audience"], data.get("owner_name") or None,
              data["template_id"], data.get("template_name"), data.get("subject"), data.get("active", True))
    if step_id is None:
        row = conn.execute(
            """INSERT INTO mail_lifecycle_steps (org_id, created_by, name, anchor, days, audience, owner_name,
                                                 template_id, template_name, subject, active)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (get_org_id(), user_email, *values),
        ).fetchone()
        return int(row[0])
    who = " AND created_by = %s" if scope else ""
    row = conn.execute(
        f"""UPDATE mail_lifecycle_steps SET name = %s, anchor = %s, days = %s, audience = %s, owner_name = %s,
                   template_id = %s, template_name = %s, subject = %s, active = %s, updated_at = now()
            WHERE org_id = %s AND id = %s{who} RETURNING id""",
        [*values, get_org_id(), step_id, *([scope] if scope else [])],
    ).fetchone()
    if row is None:
        raise mc.MailError("Adım bulunamadı")
    return step_id


def set_active(conn: Any, step_id: int, active: bool, scope: str | None) -> None:
    ensure_schema(conn)
    who = " AND created_by = %s" if scope else ""
    row = conn.execute(
        f"UPDATE mail_lifecycle_steps SET active = %s, updated_at = now() WHERE org_id = %s AND id = %s{who} RETURNING id",
        [active, get_org_id(), step_id, *([scope] if scope else [])],
    ).fetchone()
    if row is None:
        raise mc.MailError("Adım bulunamadı")


def delete_step(conn: Any, step_id: int, scope: str | None) -> None:
    ensure_schema(conn)
    who = " AND created_by = %s" if scope else ""
    conn.execute(f"DELETE FROM mail_lifecycle_steps WHERE org_id = %s AND id = %s{who}",
                 [get_org_id(), step_id, *([scope] if scope else [])])


def sends(conn: Any, step_id: int, scope: str | None, limit: int = 200) -> list[dict[str, Any]]:
    ensure_schema(conn)
    who = " AND s.created_by = %s" if scope else ""
    rows = conn.execute(
        f"""SELECT x.contact_id, x.name, x.email, x.status, x.detail, x.sent_at, x.period_end
            FROM mail_lifecycle_sends x JOIN mail_lifecycle_steps s ON s.id = x.step_id
            WHERE s.org_id = %s AND s.id = %s{who} ORDER BY x.sent_at DESC LIMIT %s""",
        [get_org_id(), step_id, *([scope] if scope else []), limit],
    ).fetchall()
    keys = ("contact_id", "name", "email", "status", "detail", "sent_at", "bitis")
    return [dict(zip(keys, r)) for r in rows]


def load_periods(today: date) -> list[dict[str, Any]]:
    with connect() as conn:
        return open_periods(load_contacts(conn), today)


# --- günlük çalışma ---------------------------------------------------------------------------


def run(http: httpx.Client, now: datetime, *, dry_run: bool = False, limit: int = MAX_PER_RUN) -> dict[str, Any]:
    """Bugün günü gelen adımları gönderir. Her adım kuranın Zoho hesabından."""
    started = time.monotonic()
    today = now.date()
    with connect() as conn:
        all_steps = [s for s in steps(conn) if s["active"]]
        if not all_steps:
            return {"adim": 0, "gonderilecek": 0}
        sent = {(int(a), str(b), c) for a, b, c in conn.execute(
            "SELECT step_id, contact_id, period_end FROM mail_lifecycle_sends WHERE step_id = ANY(%s) AND status <> 'hata'",
            ([s["id"] for s in all_steps],),
        ).fetchall()}
        periods = open_periods(load_contacts(conn), today)
        links = {s["created_by"]: mc.connection(conn, s["created_by"]) for s in all_steps}
    todo = due(all_steps, periods, today, sent)
    report: dict[str, Any] = {"adim": len(all_steps), "gonderilecek": len(todo), "teslim": 0, "atlandi": 0,
                              "hata": 0, "baglanti_yok": sorted({s["created_by"] for s in all_steps if not links[s["created_by"]]})}
    if dry_run:
        report["liste"] = [{"adim": s["name"], "musteri": p["name"], "gun": fire_day(s, p).isoformat()} for s, p in todo]
        return report
    todo = [(s, p) for s, p in todo if links[s["created_by"]]][:limit]
    info = mc.contact_emails(sorted({p["contact_id"] for _, p in todo})) if todo else {}
    stopped: set[str] = set()
    for step, p in todo:
        if time.monotonic() - started > RUN_BUDGET_SEC:
            break
        owner = step["created_by"]
        if owner in stopped:
            continue
        link = links[owner]
        c = info.get(p["contact_id"])
        email = c["email"] if c else None
        if c is None or not email:
            status, detail, message_id = "atlandi", "Zoho'da e-posta adresi yok", None
        elif c["opt_out"]:
            status, detail, message_id = "atlandi", "Email Opt Out işaretli", None
        else:
            camp = {"from_email": link["email"], "from_name": link.get("name"),
                    "template_id": step["template_id"], "subject": step.get("subject")}
            try:
                r = mc._zoho(http, owner, link, "POST", f"/crm/v7/Contacts/{int(p['contact_id'])}/actions/send_mail",
                             json=mc.mail_body(camp, c["name"] or p["name"], email, None))
                try:
                    body = r.json()
                except ValueError:
                    body = {}
                status, detail, message_id = mc.send_result(r.status_code, body)
            except mc.MailError as exc:
                stopped.add(owner)  # yetki düştü: bu kişinin kalan adımları beklesin
                report.setdefault("yetki_hatasi", []).append(f"{owner}: {exc}")
                continue
            if status == "hata" and "LIMIT" in (detail or ""):
                stopped.add(owner)  # günlük sınır: yarın GRACE_DAYS içinde yeniden denenir
                report["sinir"] = True
                continue
        if status == "hata":
            report.setdefault("hatalar", []).append(f"{p['name']}: {detail}")
        # Hata kaydı panelde görünür ama gönderilmiş sayılmaz: sonraki saat yeniden denenir.
        with connect() as conn:
            conn.execute(
                """INSERT INTO mail_lifecycle_sends (step_id, contact_id, period_end, name, email, status, detail, message_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (step_id, contact_id, period_end) DO UPDATE SET email = EXCLUDED.email,
                     status = EXCLUDED.status, detail = EXCLUDED.detail, message_id = EXCLUDED.message_id,
                     sent_at = now()""",
                (step["id"], p["contact_id"], p["end"], (c or {}).get("name") or p["name"], email, status, detail,
                 message_id),
            )
        report[status] += 1
    return report
