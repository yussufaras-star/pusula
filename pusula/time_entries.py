"""Temsilcinin kendi girdiği zaman kayıtları: mola, eğitim, kesinti, telafi.

Yönetici kararları (8 Aralık 2026):
- Mola: onaysız geçer. Girilen mola o günün otomatik 75 dk molasının yerine
  geçer; 75 dk'yı aşan kısım kayıptır.
- Eğitim: onaylanınca muaf süre gibi hesaptan düşülür (dolu da kayıp da değil).
- Kesinti (elektrik, internet, sistem): onaylanınca şeritte ayrıca görünür ama
  kayıp zamandır (kayip_dk içinde, kesinti_dk ayrıca).
- Telafi: mesai dışında çalışılan süre. Onaylanınca seçilen günün kaybını kapatır
  (önce kesinti, sonra en uzun kayıp); kapanan kısım dolu sayılır. Telafi
  çalışılan gün ve saatle girilir; kapatacağı gün aynı haftadan (pazartesi–
  çalışılan gün) seçilir, varsayılan aynı gün (yönetici kararı, 8 Aralık).
  Telafi girilen kadar değil, onay anında ölçülen dolu süre kadar sayılır
  (doluluk kuralıyla; credited_min). Veri telafinin bitişini kapsamadan onaylanmaz.
- Eğitim, kesinti ve telafi yöneticiye Cliq'ten onaya düşer. Gün sonunda
  kayıtların özeti satış kanalına gider.

Tablo ilk yazmada oluşur; yoksa okuma boş döner.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.metrics import TZ, Span, shift_bounds
from pusula.panel_data import connect

logger = logging.getLogger(__name__)

KINDS = {"mola": "Mola", "egitim": "Eğitim", "kesinti": "Kesinti", "telafi": "Telafi"}
NEEDS_APPROVAL = frozenset({"egitim", "kesinti", "telafi"})
STATUSES = {"bekliyor": "Onay bekliyor", "onayli": "Onaylandı", "reddedildi": "Reddedildi"}
# Temsilci bugünü ve bu kadar gün öncesini girebilir.
BACK_DAYS = 3
MAX_TELAFI_MIN = 4 * 60
NOTE_MAX = 120

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rep_time_entries (
    id          bigserial PRIMARY KEY,
    org_id      text NOT NULL DEFAULT 'rexven',
    rep_id      text NOT NULL,
    day         date NOT NULL,
    kind        text NOT NULL,
    start_at    timestamptz NOT NULL,
    end_at      timestamptz NOT NULL,
    note        text,
    status      text NOT NULL DEFAULT 'bekliyor',
    created_by  text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    decided_by  text,
    decided_at  timestamptz,
    CHECK (end_at > start_at)
);
CREATE INDEX IF NOT EXISTS rep_time_entries_day ON rep_time_entries (org_id, day);
-- Telafinin kaybını kapattığı gün; boşsa kaydın günü.
ALTER TABLE rep_time_entries ADD COLUMN IF NOT EXISTS for_day date;
-- Onaylı telafinin sayılan (ölçülen) dakikası.
ALTER TABLE rep_time_entries ADD COLUMN IF NOT EXISTS credited_min real;
CREATE TABLE IF NOT EXISTS time_entry_digests (
    org_id   text NOT NULL DEFAULT 'rexven',
    day      date NOT NULL,
    sent_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, day)
);
"""

_COLS = (
    "id, rep_id, day, kind, start_at, end_at, note, status, created_by, decided_by, decided_at, for_day,"
    " credited_min"
)


@dataclass(frozen=True)
class TimeEntry:
    id: int
    rep_id: str
    day: date
    kind: str
    start: datetime
    end: datetime
    note: str | None
    status: str
    created_by: str | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    for_day: date | None = None
    credited_min: float | None = None

    @property
    def credit(self) -> float:
        """Telafinin kapattığı kayıp: ölçülen süre, yoksa (eski kayıt) girilen süre."""
        return self.credited_min if self.credited_min is not None else self.minutes

    @property
    def target_day(self) -> date:
        """Kaydın etkilediği gün: telafide kapattığı gün, diğerlerinde kendi günü."""
        return self.for_day or self.day

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "start": self.start,
            "end": self.end,
            "note": self.note,
            "status": self.status,
            "minutes": round(self.minutes, 1),
            "for_day": self.for_day if self.for_day and self.for_day != self.day else None,
            "credited_min": None if self.credited_min is None else round(self.credited_min, 1),
        }


def _row(row: Any) -> TimeEntry:
    row_id, rep_id, day, kind, start, end, note, status, created_by, decided_by, decided_at, for_day, credited = row
    return TimeEntry(
        int(row_id), str(rep_id), day, str(kind), start.astimezone(TZ), end.astimezone(TZ),
        note, str(status), created_by, decided_by, decided_at, for_day,
        None if credited is None else float(credited),
    )


def _exists(conn: Any) -> bool:
    found = conn.execute("SELECT to_regclass('rep_time_entries')").fetchone()
    if not found or found[0] is None:
        return False
    _migrate(conn)
    return True


_migrated = False


def _migrate(conn: Any) -> None:
    """#313'te açılan tabloya sonradan eklenen sütunlar (örnek başına bir kez)."""
    global _migrated
    if not _migrated:
        conn.execute("ALTER TABLE rep_time_entries ADD COLUMN IF NOT EXISTS for_day date")
        conn.execute("ALTER TABLE rep_time_entries ADD COLUMN IF NOT EXISTS credited_min real")
        _migrated = True


def load_entries(
    span: Span, *, statuses: tuple[str, ...] = ("onayli",)
) -> dict[tuple[str, date], list[TimeEntry]]:
    """Aralıktaki kayıtlar, (rep_id, gün) başına başlangıca göre sıralı.

    Kaydın günü aralık dışında olsa da kaybını aralıktaki bir güne kapatan telafi
    gelir (kendi gününün anahtarıyla); etkisi için target_day kullanılır.
    """
    with connect() as conn:
        if not _exists(conn):
            return {}
        rows = conn.execute(
            f"""
            SELECT {_COLS} FROM rep_time_entries
            WHERE org_id = %s AND status = ANY(%s)
              AND ((day >= %s AND day < %s) OR (for_day >= %s AND for_day < %s))
            ORDER BY start_at
            """,
            (
                get_org_id(), list(statuses),
                span.start.date(), span.end.date(), span.start.date(), span.end.date(),
            ),
        ).fetchall()
    out: dict[tuple[str, date], list[TimeEntry]] = defaultdict(list)
    for row in rows:
        item = _row(row)
        out[(item.rep_id, item.day)].append(item)
    return dict(out)


def get_entry(entry_id: int) -> TimeEntry | None:
    with connect() as conn:
        if not _exists(conn):
            return None
        row = conn.execute(
            f"SELECT {_COLS} FROM rep_time_entries WHERE org_id = %s AND id = %s",
            (get_org_id(), entry_id),
        ).fetchone()
    return _row(row) if row else None


def validate(
    kind: str,
    day: date,
    start: datetime,
    end: datetime,
    *,
    today: date,
    others: list[TimeEntry],
    for_day: date | None = None,
) -> str | None:
    """Hata metni; geçerliyse None. others: aynı gün temsilcinin reddedilmemiş kayıtları."""
    if kind not in KINDS:
        return "Tür mola, eğitim, kesinti ya da telafi olmalı"
    if end <= start:
        return "Bitiş başlangıçtan sonra olmalı"
    if day > today:
        return "İleri tarihe kayıt girilemez"
    if day < today - timedelta(days=BACK_DAYS):
        return f"En fazla {BACK_DAYS} gün öncesine kayıt girilebilir"
    bounds = shift_bounds(day)
    if kind == "telafi":
        if bounds and start < bounds[1] and end > bounds[0]:
            return "Telafi mesai dışında olmalı (mesai içindeki çalışma zaten sayılıyor)"
        if (end - start) > timedelta(minutes=MAX_TELAFI_MIN):
            return "Telafi en fazla 4 saat olabilir"
        if for_day is not None and for_day != day:
            if for_day > day:
                return "Telafi ileriki bir günün kaybını kapatamaz"
            if for_day.isocalendar()[:2] != day.isocalendar()[:2]:
                return "Telafi yalnız aynı haftanın kaybını kapatabilir"
        if shift_bounds(for_day or day) is None:
            return "Kapatılacak günde mesai yok; telafinin hangi günün kaybını kapatacağını seç"
    else:
        if bounds is None:
            return "Bu gün mesai yok"
        if start < bounds[0] or end > bounds[1]:
            return f"{KINDS[kind]} mesai içinde olmalı ({bounds[0]:%H:%M}–{bounds[1]:%H:%M})"
    for other in others:
        if start < other.end and end > other.start:
            return (
                f"{other.start:%H:%M}–{other.end:%H:%M} arası zaten "
                f"{KINDS.get(other.kind, other.kind).lower()} olarak girili"
            )
    return None


def add_entry(
    rep_id: str,
    day: date,
    kind: str,
    start: time,
    end: time,
    note: str | None,
    *,
    by: str,
    now: datetime,
    for_day: date | None = None,
) -> TimeEntry:
    """Kaydı ekler; geçersizse ValueError. Mola hemen geçer, diğerleri onay bekler."""
    start_at = datetime.combine(day, start, tzinfo=TZ)
    end_at = datetime.combine(day, end, tzinfo=TZ)
    note = (note or "").strip()[:NOTE_MAX] or None
    status = "bekliyor" if kind in NEEDS_APPROVAL else "onayli"
    for_day = for_day if kind == "telafi" and for_day != day else None
    with connect() as conn:
        conn.execute(SCHEMA_SQL)
        others = [
            _row(r)
            for r in conn.execute(
                f"""
                SELECT {_COLS} FROM rep_time_entries
                WHERE org_id = %s AND rep_id = %s AND day = %s AND status <> 'reddedildi'
                """,
                (get_org_id(), rep_id, day),
            ).fetchall()
        ]
        error = validate(
            kind, day, start_at, end_at, today=now.astimezone(TZ).date(), others=others, for_day=for_day
        )
        if error:
            raise ValueError(error)
        row = conn.execute(
            f"""
            INSERT INTO rep_time_entries
              (org_id, rep_id, day, kind, start_at, end_at, note, status, created_by, for_day)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {_COLS}
            """,
            (get_org_id(), rep_id, day, kind, start_at, end_at, note, status, by, for_day),
        ).fetchone()
    return _row(row)


def delete_entry(entry_id: int, *, rep_id: str | None) -> bool:
    """rep_id verilirse yalnız o temsilcinin onaylanmamış (ya da mola) kaydı silinir."""
    with connect() as conn:
        if not _exists(conn):
            return False
        sql = "DELETE FROM rep_time_entries WHERE org_id = %s AND id = %s"
        params: list[Any] = [get_org_id(), entry_id]
        if rep_id is not None:
            sql += " AND rep_id = %s AND (status = 'bekliyor' OR kind = 'mola')"
            params.append(rep_id)
        return conn.execute(sql, params).rowcount > 0


def decide(entry_id: int, approve: bool, *, by: str, credited_min: float | None = None) -> TimeEntry | None:
    """Onay bekleyen kaydı onaylar / reddeder. Zaten karar verildiyse olduğu gibi döner.

    credited_min: onaylanan telafinin sayılacak (ölçülen) dakikası.
    """
    with connect() as conn:
        if not _exists(conn):
            return None
        row = conn.execute(
            f"""
            UPDATE rep_time_entries
            SET status = %s, decided_by = %s, decided_at = now(), credited_min = %s
            WHERE org_id = %s AND id = %s AND status = 'bekliyor'
            RETURNING {_COLS}
            """,
            ("onayli" if approve else "reddedildi", by, credited_min if approve else None, get_org_id(), entry_id),
        ).fetchone()
    return _row(row) if row else get_entry(entry_id)


def pending() -> list[TimeEntry]:
    """Onay bekleyen tüm kayıtlar, eskiden yeniye."""
    with connect() as conn:
        if not _exists(conn):
            return []
        rows = conn.execute(
            f"SELECT {_COLS} FROM rep_time_entries WHERE org_id = %s AND status = 'bekliyor' ORDER BY start_at",
            (get_org_id(),),
        ).fetchall()
    return [_row(r) for r in rows]


# --- telafi ölçümü ----------------------------------------------------------------
# Telafi aralığı doluluk kuralıyla ölçülür (arama ±1 dk, toplantı, WhatsApp 3 dk,
# CRM işlemi 2 dk, faaliyetler arası 5 dk'dan kısa boşluk). Ölçüm onay anında
# yapılır: akşam aramaları ertesi sabahki senkrona kadar gelmeyebilir.


@dataclass(frozen=True)
class Measure:
    dolu_min: float
    complete: bool  # veri telafinin bitişini kapsıyor mu
    data_as_of: datetime | None
    calls: list[tuple[datetime, int]]  # (başlangıç, saniye)
    whatsapp: int
    meetings: int
    crm: int

    def credit(self, entry: TimeEntry) -> float:
        return round(min(self.dolu_min, entry.minutes), 1)

    def as_json(self, entry: TimeEntry) -> dict[str, Any]:
        return {
            "dolu_dk": round(self.dolu_min, 1),
            "sayilacak_dk": self.credit(entry),
            "complete": self.complete,
            "data_as_of": self.data_as_of,
            "arama": len(self.calls),
            "whatsapp": self.whatsapp,
            "toplanti": self.meetings,
            "crm": self.crm,
        }


def busy_minutes(intervals: list[tuple[datetime, datetime]], lo: datetime, hi: datetime) -> float:
    """[lo, hi) içindeki dolu dakika: çakışmalar birleşir, aradaki kısa boşluk doludur."""
    from pusula.occupancy import GECIS_MIN, merge

    spans = merge((max(a, lo), min(b, hi)) for a, b in intervals if b > lo and a < hi)
    total = sum((b - a).total_seconds() for a, b in spans)
    short = timedelta(minutes=GECIS_MIN)
    total += sum(
        (a2 - b1).total_seconds() for (_, b1), (a2, _) in zip(spans, spans[1:]) if a2 - b1 < short
    )
    return total / 60.0


def measure(entry: TimeEntry) -> Measure:
    from pusula.live import data_as_of
    from pusula.occupancy import fetch_intervals
    from pusula.temas import duration_sec

    # Aralıktan önce başlayıp içine taşan toplantı/arama da gelsin.
    span = Span(entry.start - timedelta(hours=2), entry.end)
    rows = fetch_intervals(span, rep_ids=[entry.rep_id])
    busy = [(a, b) for items in rows.values() for a, b, kind in items if kind in ("dolu", "toplanti")]
    with connect() as conn:
        events = conn.execute(
            f"""
            SELECT e.channel, e.direction, e.occurred_at, coalesce({duration_sec("e")}, 0)
            FROM events e
            WHERE e.org_id = %s AND e.rep_id = %s AND e.occurred_at >= %s AND e.occurred_at < %s
              AND e.channel IN ('call', 'meeting', 'whatsapp')
            ORDER BY e.occurred_at
            """,
            (get_org_id(), entry.rep_id, entry.start, entry.end),
        ).fetchall()
        crm = 0
        found = conn.execute("SELECT to_regclass('crm_actions')").fetchone()
        if found and found[0] is not None:
            crm = int(
                conn.execute(
                    """
                    SELECT count(*) FROM crm_actions
                    WHERE org_id = %s AND actor_rep_id = %s AND acted_at >= %s AND acted_at < %s
                    """,
                    (get_org_id(), entry.rep_id, entry.start, entry.end),
                ).fetchone()[0]
            )
    as_of = data_as_of()
    return Measure(
        dolu_min=busy_minutes(busy, entry.start, entry.end),
        complete=as_of is not None and as_of >= entry.end,
        data_as_of=as_of,
        calls=[(at.astimezone(TZ), int(sec or 0)) for ch, _, at, sec in events if ch == "call"],
        whatsapp=sum(1 for ch, direction, _, _ in events if ch == "whatsapp" and direction == "outbound"),
        meetings=sum(1 for ch, _, _, _ in events if ch == "meeting"),
        crm=crm,
    )


# --- Cliq onayı -------------------------------------------------------------------
# Bağlantı karar sayfasını açar; karar sayfadaki düğmeyle (POST) verilir. Cliq'in
# bağlantı önizlemesi sayfayı açsa bile kayıt kendiliğinden onaylanmaz.


def _secret() -> bytes:
    value = os.environ.get("PUSULA_SESSION_SECRET", "")
    if len(value) < 32:
        raise RuntimeError("PUSULA_SESSION_SECRET en az 32 karakter olmalı")
    return value.encode("utf-8")


def sign(entry_id: int) -> str:
    return hmac.new(_secret(), f"zaman:{entry_id}".encode("ascii"), hashlib.sha256).hexdigest()[:32]


def verify(entry_id: int, signature: str) -> bool:
    return hmac.compare_digest(sign(entry_id), signature or "")


def decision_url(base: str, entry_id: int) -> str:
    return f"{base.rstrip('/')}/api/zaman/karar?id={entry_id}&imza={sign(entry_id)}"


_DAYS = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")


def _span_text(entry: TimeEntry) -> str:
    return f"{entry.day:%d.%m} {entry.start:%H:%M}–{entry.end:%H:%M} ({_dk(entry.minutes)})"


def _dk(minutes: float) -> str:
    total = int(round(minutes))
    hours, mins = divmod(total, 60)
    if hours and mins:
        return f"{hours} sa {mins} dk"
    return f"{hours} sa" if hours else f"{mins} dk"


def activity_in(entry: TimeEntry) -> int:
    """Kayıt aralığındaki arama/toplantı/WhatsApp sayısı (onaylayana kanıt)."""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT count(*) FROM events
            WHERE org_id = %s AND rep_id = %s AND occurred_at >= %s AND occurred_at < %s
              AND channel IN ('call', 'meeting', 'whatsapp')
            """,
            (get_org_id(), entry.rep_id, entry.start, entry.end),
        ).fetchone()
    return int(row[0]) if row else 0


def lost_on(entry: TimeEntry, now: datetime) -> tuple[float, float] | None:
    """Telafinin kapatacağı günün (kayıp, kesinti) dakikası; onaylı kayıtlarla."""
    from pusula.occupancy import aggregate, timelines_for

    span = Span.day(entry.target_day)
    lines = timelines_for(span, min(now, span.end), rep_ids=[entry.rep_id])
    rows = aggregate(lines, "rep")
    if not rows:
        return None
    return float(rows[0]["kayip_dk"]), float(rows[0]["kesinti_dk"])


def approval_text(
    entry: TimeEntry, rep_name: str, url: str, activity: int | None, lost: tuple[float, float] | None = None
) -> str:
    lines = [f"*Zaman kaydı onayı* · {rep_name}", f"{KINDS[entry.kind]}: {_span_text(entry)}"]
    if entry.kind == "telafi":
        target = "aynı günün" if entry.target_day == entry.day else f"{entry.target_day:%d.%m} {_DAYS[entry.target_day.weekday()]}"
        lines.append(f"→ {target} kaybını kapatacak")
        if lost is not None:
            kayip, kesinti = lost
            detail = f" (kesinti {_dk(kesinti)})" if kesinti else ""
            lines.append(f"O günün şu anki kaybı: {_dk(kayip)}{detail}")
    if entry.note:
        lines.append(f"Not: {entry.note}")
    if entry.kind == "telafi":
        lines.append("Dolu süre onay sayfasında, karar anında ölçülür; onaylarsan ölçülen kadar sayılır.")
    elif activity is not None:
        if activity:
            lines.append(f"Dikkat: bu aralıkta {activity} arama/toplantı/WhatsApp kaydı var.")
    lines.append(f"[Onayla / reddet]({url})")
    return "\n".join(lines)


def notify_approval(entry: TimeEntry, rep_name: str, base: str) -> None:
    """Yöneticiye Cliq mesajı; hata olursa yalnız günlüğe yazılır."""
    from pusula.block_share import apply_shadow, post_cliq
    from pusula.panel_auth import ADMIN_EMAIL

    try:
        try:
            activity: int | None = activity_in(entry)
        except Exception:  # noqa: BLE001 — sayım olmadan da onaya düşsün
            activity = None
        lost = None
        if entry.kind == "telafi":
            try:
                lost = lost_on(entry, datetime.now(TZ))
            except Exception:  # noqa: BLE001 — kayıp hesabı olmadan da onaya düşsün
                logger.exception("telafi günü kaybı hesaplanamadı (#%s)", entry.id)
        text = approval_text(entry, rep_name, decision_url(base, entry.id), activity, lost)
        to = os.environ.get("PUSULA_TIME_APPROVER", "").strip() or ADMIN_EMAIL
        body, shadow, is_shadow = apply_shadow(text, to)
        post_cliq(body, shadow if is_shadow else to)
    except Exception:  # noqa: BLE001 — bildirim yüzünden kayıt düşmesin
        logger.exception("zaman kaydı onayı gönderilemedi (#%s)", entry.id)


def notify_decision(entry: TimeEntry, email: str) -> None:
    """Temsilciye kararı bildirir; hata olursa yalnız günlüğe yazılır."""
    from pusula.block_share import apply_shadow, post_cliq

    if not email:
        return
    verdict = "onaylandı ✅" if entry.status == "onayli" else "reddedildi ❌"
    text = f"{KINDS.get(entry.kind, entry.kind)} kaydın {verdict}\n{_span_text(entry)}"
    if entry.kind == "telafi" and entry.status == "onayli" and entry.credited_min is not None:
        text += f"\nÖlçülen dolu süre {_dk(entry.credited_min)} sayıldı."
    try:
        body, shadow, is_shadow = apply_shadow(text, email)
        post_cliq(body, shadow if is_shadow else email)
    except Exception:  # noqa: BLE001
        logger.exception("zaman kaydı kararı bildirilemedi (#%s)", entry.id)


# --- gün sonu özeti -----------------------------------------------------------------


def digest_text(day: date, entries: list[TimeEntry], names: dict[str, str]) -> str | None:
    """Satış kanalına gün sonu özeti; o gün hiç kayıt yoksa None."""
    if not entries:
        return None
    by_rep: dict[str, list[TimeEntry]] = defaultdict(list)
    for entry in entries:
        by_rep[entry.rep_id].append(entry)
    lines = [f"*Zaman kayıtları · {day:%d.%m.%Y}*"]
    for rep_id in sorted(by_rep, key=lambda r: names.get(r, r)):
        items = sorted(by_rep[rep_id], key=lambda e: e.start)
        totals: dict[str, float] = defaultdict(float)
        for item in items:
            if item.status != "reddedildi":
                totals[item.kind] += item.credit if item.kind == "telafi" and item.status == "onayli" else item.minutes
        summary = " · ".join(f"{KINDS[k]} {_dk(totals[k])}" for k in KINDS if totals.get(k))
        lines.append(f"\n*{names.get(rep_id, rep_id)}*" + (f" — {summary}" if summary else ""))
        for item in items:
            mark = {"onayli": "✓", "bekliyor": "⏳", "reddedildi": "✗"}.get(item.status, "")
            note = f" — {item.note}" if item.note else ""
            if item.target_day != item.day:
                note = f" → {item.target_day:%d.%m} {_DAYS[item.target_day.weekday()]} kaybı için{note}"
            lines.append(
                f"{mark} {KINDS.get(item.kind, item.kind)} {item.start:%H:%M}–{item.end:%H:%M}"
                f" ({_dk(item.minutes)}){note}"
                + (" · onay bekliyor" if item.status == "bekliyor" else "")
                + (
                    f" · {_dk(item.credit)} sayıldı"
                    if item.kind == "telafi" and item.status == "onayli" and item.credited_min is not None
                    else ""
                )
            )
    missing = [names[r] for r in sorted(names, key=lambda r: names[r]) if r not in by_rep]
    if missing:
        lines.append(f"\nKayıt girmeyen: {', '.join(missing)} (otomatik mola uygulandı)")
    return "\n".join(lines)


def digest_sent(day: date) -> bool:
    with connect() as conn:
        found = conn.execute("SELECT to_regclass('time_entry_digests')").fetchone()
        if not found or found[0] is None:
            return False
        row = conn.execute(
            "SELECT 1 FROM time_entry_digests WHERE org_id = %s AND day = %s", (get_org_id(), day)
        ).fetchone()
    return row is not None


def mark_digest(day: date) -> None:
    with connect() as conn:
        conn.execute(SCHEMA_SQL)
        conn.execute(
            "INSERT INTO time_entry_digests (org_id, day) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (get_org_id(), day),
        )
