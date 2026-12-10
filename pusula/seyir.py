"""Seyir defteri: finans operasyonunun tekrar eden işleri ve işaretlenmesi.

Bir iş üç ritimden birine sahiptir:
- gunluk: her iş günü (Pzt–Cum).
- haftalik: haftanın bir günü (day_from, 1=Pzt … 7=Paz).
- aylik: ayın bir günü (day_from) ya da gün aralığı (day_from–day_to). Ayda o
  gün yoksa (31 Şubat) ayın son günü sayılır.

Her tekrar bir "durak"tır; anahtarı vadesi (due). Hafta sonuna ya da işin
takvimindeki banka tatiline (calendar: tr, us ya da tr+us; bkz. tatiller) denk
gelen aylık ya da haftalık durak bir önceki iş gününe alınır (shown) ve nedeni
yazılır (reason); anahtar değişmez. Günlük iş tatilde düşmez. İşaretleme
(fin_seyir_done) iş + vade başınadır.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from psycopg.rows import dict_row

from pusula import tatiller
from pusula.config import get_org_id
from pusula.panel_data import connect

Cadence = Literal["gunluk", "haftalik", "aylik"]
CADENCES: tuple[Cadence, ...] = ("gunluk", "haftalik", "aylik")
CALENDARS: dict[str, tuple[tatiller.Region, ...]] = {"tr": ("tr",), "us": ("us",), "tr+us": ("tr", "us")}
UPCOMING_DAYS = 14

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_seyir_tasks (
    id          bigserial PRIMARY KEY,
    org_id      text NOT NULL DEFAULT 'rexven',
    title       text NOT NULL,
    note        text,
    cadence     text NOT NULL,
    day_from    smallint,
    day_to      smallint,
    owner       text,
    active      boolean NOT NULL DEFAULT true,
    created_by  text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS fin_seyir_done (
    task_id    bigint NOT NULL REFERENCES fin_seyir_tasks (id) ON DELETE CASCADE,
    due        date NOT NULL,
    done_by    text NOT NULL,
    done_name  text,
    note       text,
    done_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (task_id, due)
);
ALTER TABLE fin_seyir_tasks ADD COLUMN IF NOT EXISTS calendar text NOT NULL DEFAULT 'tr';
ALTER TABLE fin_seyir_tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_seyir_done ENABLE ROW LEVEL SECURITY;
"""

TASK_COLS = "id, title, note, cadence, day_from, day_to, owner, calendar, active"

_ready = False


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    cadence: Cadence
    day_from: int | None = None
    day_to: int | None = None
    note: str | None = None
    owner: str | None = None
    calendar: str = "tr"


@dataclass(frozen=True)
class Stop:
    task_id: int
    due: date  # anahtar: işaretleme bu tarihe yazılır
    shown: date  # takvimde göründüğü gün (hafta sonu / tatil → önceki iş günü)
    until: date  # aralığın son günü (tek günlükte due)
    reason: str | None = None  # neden öne alındı ya da neye dikkat


def validate(cadence: str, day_from: int | None, day_to: int | None) -> tuple[int | None, int | None]:
    """Ritme göre gün alanlarını denetler; temizlenmiş (day_from, day_to) döner."""
    if cadence == "gunluk":
        return None, None
    if cadence == "haftalik":
        if day_from is None or not 1 <= day_from <= 7:
            raise ValueError("Haftalık iş için gün 1 (Pzt) – 7 (Paz) olmalı")
        return day_from, None
    if cadence == "aylik":
        if day_from is None or not 1 <= day_from <= 31:
            raise ValueError("Aylık iş için gün 1–31 olmalı")
        if day_to is not None and not day_from < day_to <= 31:
            raise ValueError("Aralığın bitişi başlangıçtan sonra ve en çok 31 olmalı")
        return day_from, day_to
    raise ValueError(f"Bilinmeyen ritim: {cadence}")


def _closed(d: date, regions: tuple[tatiller.Region, ...]) -> tuple[tatiller.Region, str] | None:
    for region in regions:
        name = tatiller.closed(d, region)
        if name:
            return region, name
    return None


def business_day_before(d: date, calendar: str = "tr") -> tuple[date, str | None]:
    """d iş günüyse kendisi; değilse önceki iş günü ve nedeni."""
    regions = CALENDARS.get(calendar, ("tr",))
    reason: str | None = None
    while True:
        holiday = _closed(d, regions)
        if holiday is None and d.weekday() < 5:
            break
        if holiday and reason is None:
            region, name = holiday
            reason = (
                f"ABD banka tatili ({name}): transferi bir iş günü önce çıkar"
                if region == "us"
                else f"{name}: bir iş günü öne alındı"
            )
        d -= timedelta(days=1)
    for region in regions:
        eve = tatiller.half_day(d, region)
        if eve:
            reason = f"{reason} · " if reason else ""
            reason += f"{eve}: bankalar öğlene kadar"
            break
    return d, reason


def _month_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def stops(task: Task, start: date, end: date) -> list[Stop]:
    """[start, end] arasında vadesi düşen duraklar."""
    out: list[Stop] = []
    if task.cadence == "gunluk":
        d = start
        while d <= end:
            if d.weekday() < 5 and _closed(d, CALENDARS.get(task.calendar, ("tr",))) is None:
                out.append(Stop(task.id, d, d, d))
            d += timedelta(days=1)
    elif task.cadence == "haftalik" and task.day_from:
        d = start + timedelta(days=(task.day_from - 1 - start.weekday()) % 7)
        while d <= end:
            shown, reason = business_day_before(d, task.calendar)
            out.append(Stop(task.id, d, shown, d, reason))
            d += timedelta(days=7)
    elif task.cadence == "aylik" and task.day_from:
        y, m = start.year, start.month
        while (y, m) <= (end.year, end.month):
            due = _month_day(y, m, task.day_from)
            until = _month_day(y, m, task.day_to) if task.day_to else due
            if start <= due <= end:
                if until == due:
                    shown, reason = business_day_before(due, task.calendar)
                    out.append(Stop(task.id, due, shown, until, reason))
                else:
                    out.append(Stop(task.id, due, due, until))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def status(stop: Stop, done: bool, today: date) -> str:
    """done / gecikti / bugun (aralığın içindeyiz dahil) / yaklasiyor."""
    if done:
        return "done"
    if stop.until < today:
        return "gecikti"
    if stop.shown <= today:
        return "bugun"
    return "yaklasiyor"


def _ensure(conn: Any) -> None:
    global _ready
    if not _ready:
        conn.execute(SCHEMA_SQL)
        conn.commit()
        _ready = True


def load_tasks(*, active_only: bool = True) -> list[dict[str, Any]]:
    where = "org_id = %s" + (" AND active" if active_only else "")
    with connect() as conn:
        _ensure(conn)
        with conn.cursor(row_factory=dict_row) as cur:
            return cur.execute(
                f"SELECT {TASK_COLS} FROM fin_seyir_tasks WHERE {where} "
                "ORDER BY CASE cadence WHEN 'aylik' THEN 0 WHEN 'haftalik' THEN 1 ELSE 2 END, day_from NULLS LAST, id",
                (get_org_id(),),
            ).fetchall()


def load_done(task_ids: list[int], start: date, end: date) -> dict[tuple[int, date], dict[str, Any]]:
    if not task_ids:
        return {}
    with connect() as conn:
        _ensure(conn)
        with conn.cursor(row_factory=dict_row) as cur:
            rows = cur.execute(
                "SELECT task_id, due, done_by, done_name, note, done_at FROM fin_seyir_done "
                "WHERE task_id = ANY(%s) AND due BETWEEN %s AND %s",
                (task_ids, start, end),
            ).fetchall()
    return {(r["task_id"], r["due"]): r for r in rows}


def _calendar(calendar: str) -> str:
    if calendar not in CALENDARS:
        raise ValueError(f"Bilinmeyen takvim: {calendar}")
    return calendar


def create_task(*, title: str, cadence: str, day_from: int | None, day_to: int | None,
                note: str | None, owner: str | None, created_by: str, calendar: str = "tr") -> int:
    day_from, day_to = validate(cadence, day_from, day_to)
    calendar = _calendar(calendar)
    with connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "INSERT INTO fin_seyir_tasks (org_id, title, note, cadence, day_from, day_to, owner, calendar, created_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (get_org_id(), title, note, cadence, day_from, day_to, owner, calendar, created_by),
        ).fetchone()
        conn.commit()
    return int(row[0])


def update_task(task_id: int, *, title: str, cadence: str, day_from: int | None, day_to: int | None,
                note: str | None, owner: str | None, calendar: str = "tr") -> None:
    day_from, day_to = validate(cadence, day_from, day_to)
    calendar = _calendar(calendar)
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "UPDATE fin_seyir_tasks SET title = %s, note = %s, cadence = %s, day_from = %s, day_to = %s, "
            "owner = %s, calendar = %s, updated_at = now() WHERE org_id = %s AND id = %s AND active",
            (title, note, cadence, day_from, day_to, owner, calendar, get_org_id(), task_id),
        )
        conn.commit()
    if cur.rowcount == 0:
        raise LookupError(task_id)


def archive_task(task_id: int) -> None:
    """Silmek yerine kapatır: geçmiş işaretler kalır."""
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            "UPDATE fin_seyir_tasks SET active = false, updated_at = now() WHERE org_id = %s AND id = %s AND active",
            (get_org_id(), task_id),
        )
        conn.commit()
    if cur.rowcount == 0:
        raise LookupError(task_id)


def mark(task_id: int, due: date, *, email: str, name: str | None, note: str | None) -> None:
    with connect() as conn:
        _ensure(conn)
        found = conn.execute(
            "SELECT 1 FROM fin_seyir_tasks WHERE org_id = %s AND id = %s", (get_org_id(), task_id)
        ).fetchone()
        if found is None:
            raise LookupError(task_id)
        conn.execute(
            "INSERT INTO fin_seyir_done (task_id, due, done_by, done_name, note) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (task_id, due) DO UPDATE SET done_by = EXCLUDED.done_by, done_name = EXCLUDED.done_name, "
            "note = EXCLUDED.note, done_at = now()",
            (task_id, due, email, name, note),
        )
        conn.commit()


def unmark(task_id: int, due: date) -> None:
    with connect() as conn:
        _ensure(conn)
        conn.execute(
            "DELETE FROM fin_seyir_done d USING fin_seyir_tasks t "
            "WHERE d.task_id = t.id AND t.org_id = %s AND d.task_id = %s AND d.due = %s",
            (get_org_id(), task_id, due),
        )
        conn.commit()


def _task(row: dict[str, Any]) -> Task:
    return Task(row["id"], row["title"], row["cadence"], row["day_from"], row["day_to"], row["note"], row["owner"],
                row.get("calendar") or "tr")


def _holidays(start: date, end: date) -> list[dict[str, Any]]:
    return [
        {"date": d, "region": region, "name": name, "half": half}
        for d, region, name, half in tatiller.between(start, end, ("tr", "us"))
    ]


def view(month_start: date, today: date) -> dict[str, Any]:
    """Seçilen ayın aylık/haftalık durakları + bugünün listesi (günlükler dahil).

    Bugün listesi: bugün görünen ya da aralığı süren duraklar, bu ayın gecikenleri
    ve günlük işler. Ay bugünün ayı değilse de bugün listesi bugüne göredir.
    """
    month_end = _month_day(month_start.year, month_start.month, 31)
    rows = load_tasks()
    tasks = [_task(r) for r in rows]
    today_from = today.replace(day=1)
    lo, hi = min(month_start, today_from), max(month_end, today)
    done = load_done([t.id for t in tasks], lo, hi)

    def item(stop: Stop) -> dict[str, Any]:
        mark_row = done.get((stop.task_id, stop.due))
        return {
            "task_id": stop.task_id,
            "due": stop.due,
            "shown": stop.shown,
            "until": stop.until,
            "status": status(stop, mark_row is not None, today),
            "reason": stop.reason,
            "done": None if mark_row is None else {
                "by": mark_row["done_by"], "name": mark_row["done_name"], "at": mark_row["done_at"], "note": mark_row["note"],
            },
        }

    month = [
        item(s)
        for t in tasks if t.cadence != "gunluk"
        for s in stops(t, month_start, month_end)
    ]
    month.sort(key=lambda x: (x["shown"], x["task_id"]))

    todays: list[dict[str, Any]] = []
    for t in tasks:
        if t.cadence == "gunluk":
            todays += [item(s) for s in stops(t, today, today)]
            continue
        for s in stops(t, today_from, today):
            it = item(s)
            if it["status"] in ("gecikti", "bugun") or (it["status"] == "done" and s.shown <= today <= s.until):
                todays.append(it)
    order = {"gecikti": 0, "bugun": 1, "done": 2}
    todays.sort(key=lambda x: (order.get(x["status"], 3), x["shown"], x["task_id"]))

    years = {month_start.year, today.year, (today + timedelta(days=UPCOMING_DAYS)).year}
    return {
        "today": today,
        "month": month_start,
        "tasks": rows,
        "stops": month,
        "todays": todays,
        "holidays": _holidays(month_start, month_end),
        "upcoming": _holidays(today, today + timedelta(days=UPCOMING_DAYS)),
        # Türkiye'nin dini bayramları bu yıl tabloda yoksa ekranda uyarı
        "uncovered": sorted(y for y in years if not tatiller.covered(y)),
    }
