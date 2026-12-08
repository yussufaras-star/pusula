"""Zaman çizelgesi doluluğu: dolu, mola ve kayıp dakika.

Temsilcinin mesaisi (hafta içi 09-18, cumartesi 09-15) gerçek zaman
damgalarından bir şeride dökülür:

- Arama: başlangıçtan 1 dk önce (BCW) → bitişten 1 dk sonra (ACW).
  Giden her deneme ve cevaplanan gelen arama. Planlanan / ileri tarihli yok.
- Toplantı: Zoho Meeting'de müşteriyle birlikte geçen süre + en fazla
  10 dk bekleme; boş oda dolu değil (meeting_sessions, busy_interval).
  Katılımı görünmeyen randevuda Bookings planı:
  katılınan veya şu an süren randevu dolu sayılır.
- WhatsApp: giden konuşma başına gönderimden önceki 3 dk (yönetici kararı,
  12 Ekim; Zoho mesajı tek tek değil konuşma olarak tutar).
- Gelmeyen toplantı: Zoho Meeting odası açılmadan CRM'de "katılmadı"
  girildiyse planlanan başlangıçtan 10 dk bekleme dolu (yönetici kuralı).
- Yöneticiyle iç toplantı ("Mentörlük Görüşmesi-<Temsilci>", Zoho Meeting,
  her ayın ilk salısı): temsilcinin katılımı, rapor yoksa planlanan süre
  toplantı sayılır (internal_meetings; yönetici kararı, 3 Kasım).
- CRM işlemi (not, görev, lead/deal/contact oluşturma veya değiştirme):
  işlemden önceki 2 dk dolu. Zoho kayıt başına yalnız son değişikliği
  verdiğinden alt sınırdır.

Çakışan aralıklar birleşir (aynı dakika iki kez sayılmaz). İki faaliyet
arasındaki 5 dk'dan kısa boşluk işin akışıdır (numara çevirme, not) ve dolu
sayılır (yönetici kararı, 16 Ekim). Mesai içindeki diğer
boşlukların en uzunlarından toplam 75 dk mola sayılır, kalan boşluk kayıp
zamandır. Doluluk = dolu / (dolu + kayıp).

Sonucu girilmemiş, bitmiş toplantının süresi kayıptır ve moladan düşülmez;
şeritte ayrı ("girilmemis") görünür, kayip_dk içinde sayılır.

Panelden girilen muaf süre (eğitim, iç toplantı vb.) aralığın tamamıdır: içinde
faaliyet ya da sonucu girilmemiş toplantı olsa da şeritte tek "muaf" blok görünür,
ne dolu ne mola ne kayıp sayılır, doluluk paydasına girmez (yönetici kararı,
3 Kasım). Arama/toplantı sayıları etkilenmez; yalnız zaman hesabı.

Temsilcinin girdiği zaman kayıtları (pusula.time_entries, 8 Aralık): girilen
mola otomatik molanın yerine geçer (en fazla 75 dk, saat sırasıyla); onaylı
kesinti şeritte "kesinti" görünür ve kayıptır; onaylı eğitim muaf süredir;
onaylı telafi aynı günün kaybını kapatır (önce kesinti, sonra en uzun kayıp),
kapanan kısım "telafi" görünür ve dolu sayılır.

Panelden izinli işaretlenen temsilci-günü ölçüme girmez. Hiç faaliyeti
olmayan gün de (işaretlenmemiş izin, rapor) girmez; yalnız süren gün
(bugün) sayılır, çünkü başlamamış olmak da kayıptır.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from pusula.config import get_org_id
from pusula.ingest.zoho_meeting import busy_interval
from pusula.leaves import Excused, load_excused, load_leaves
from pusula.metrics import TZ, Group, Span, shift_bounds
from pusula.panel_data import MOLA_SAAT, _meeting_duration_min_sql, connect
from pusula.time_entries import TimeEntry, load_entries
from pusula.temas import (
    duration_sec,
    is_answered_inbound_sql,
    is_not_future_sql,
    is_not_planned_sql,
)

BCW_SEC = 60
ACW_SEC = 60
WP_SEC_PER_MESAJ = 180
CRM_SEC = 120
NO_SHOW_WAIT_MIN = 10
# Bookings randevusu ile Zoho Meeting oturumu bu kadar dakika içinde eşleşir.
MATCH_MIN = 20
MOLA_DK = MOLA_SAAT * 60
# İki faaliyet arasındaki bundan kısa boşluk dolu sayılır (mola/kayıp değil).
GECIS_MIN = 5

Interval = tuple[datetime, datetime]
# fetch_intervals satırı: (başlangıç, bitiş, "dolu" | "girilmemis")
Tagged = tuple[datetime, datetime, str]


@dataclass
class Segment:
    start: datetime
    end: datetime
    kind: str  # "dolu" | "toplanti" | "mola" | "kayip" | "girilmemis" | "muaf" | "kesinti" | "telafi"

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0


@dataclass
class DayTimeline:
    day: date
    segments: list[Segment] = field(default_factory=list)

    def total(self, kind: str) -> float:
        return sum(s.minutes for s in self.segments if s.kind == kind)

    def by_hour(self, kind: str) -> dict[int, float]:
        out: dict[int, float] = defaultdict(float)
        for seg in self.segments:
            if seg.kind != kind:
                continue
            cursor = seg.start
            while cursor < seg.end:
                edge = min(seg.end, cursor.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
                out[cursor.hour] += (edge - cursor).total_seconds() / 60.0
                cursor = edge
        return dict(out)


def merge(intervals: Iterable[Interval]) -> list[Interval]:
    out: list[list[datetime]] = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return [(a, b) for a, b in out]


def _subtract(
    gap: Interval, covers: list[Interval], covered: str = "girilmemis", free: str = "bos"
) -> list[Tagged]:
    """Aralığı örtülü (covered) ve serbest (free) parçalara böler."""
    pieces: list[Tagged] = []
    cursor = gap[0]
    for a, b in covers:
        a, b = max(a, gap[0]), min(b, gap[1])
        if b <= max(a, cursor):
            continue
        if a > cursor:
            pieces.append((cursor, a, free))
        pieces.append((max(a, cursor), b, covered))
        cursor = b
    if cursor < gap[1]:
        pieces.append((cursor, gap[1], free))
    return pieces


def _minus(spans: list[Interval], off: list[Interval]) -> list[Interval]:
    """Aralıklardan off'u çıkarır."""
    if not off:
        return spans
    return [(a, b) for span in spans for a, b, kind in _subtract(span, off, covered="off") if kind == "bos"]


def day_timeline(
    intervals: Iterable[Interval],
    day: date,
    cut: datetime,
    *,
    pending: Iterable[Interval] = (),
    meetings: Iterable[Interval] = (),
    excused: Iterable[Interval] = (),
    breaks: Iterable[Interval] = (),
    outages: Iterable[Interval] = (),
    makeup_min: float = 0.0,
    mola_dk: float = MOLA_DK,
) -> DayTimeline:
    """Günün şeridi: [09:00, min(mesai sonu, cut)) içinde dolu / mola / kayıp.

    pending: sonucu girilmemiş toplantılar; dolu değil, kayıptır, mola olmaz.
    meetings: dolu aralıkların toplantı olan kısmı; şeritte "toplanti"
    görünür, toplamda dolu sayılır (intervals içinde de olmalıdır).
    excused: muaf süreler; aralığın tamamı "muaf" (içindeki faaliyet dahil).
    breaks: temsilcinin girdiği molalar; verilirse otomatik mola yerine yalnız
    bunların boş kısmı mola olur (saat sırasıyla mola_dk'ya kadar).
    outages: onaylı kesintiler; boş kısmı "kesinti" (kayıp, moladan düşülmez).
    makeup_min: onaylı telafi; bu kadar kayıp "telafi" olur (dolu sayılır).
    """
    timeline = DayTimeline(day)
    bounds = shift_bounds(day)
    if bounds is None:
        return timeline
    lo, hi = bounds[0], min(bounds[1], cut)
    if hi <= lo:
        return timeline
    off = merge((max(a, lo), min(b, hi)) for a, b in excused if b > lo and a < hi)
    busy = _minus(merge((max(a, lo), min(b, hi)) for a, b in intervals if b > lo and a < hi), off)
    covers = _minus(merge((max(a, lo), min(b, hi)) for a, b in pending if b > lo and a < hi), off)
    gaps: list[Interval] = []
    cursor = lo
    for a, b in merge([*busy, *off]):
        if a > cursor:
            gaps.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < hi:
        gaps.append((cursor, hi))
    # Faaliyetten sonraki kısa boşluk (sonrasında faaliyet var ya da gün
    # sürüyor) işin akışıdır: dolu. Gün başı ve mesai sonu boşluğu değil.
    short = timedelta(minutes=GECIS_MIN)
    flow = [
        (a, b)
        for a, b in gaps
        if a > lo and b - a < short and (b < hi or hi < bounds[1])
    ]
    if flow:
        gaps = [g for g in gaps if g not in flow]
        busy = merge([*busy, *flow])
    pieces = [piece for gap in gaps for piece in _subtract(gap, covers)]
    pieces += [(a, b, "muaf") for a, b in off]
    cut_off = merge((max(a, lo), min(b, hi)) for a, b in outages if b > lo and a < hi)
    if cut_off:
        pieces = _split_free(pieces, cut_off, "kesinti")
    entered = merge((max(a, lo), min(b, hi)) for a, b in breaks if b > lo and a < hi)

    remaining = mola_dk
    mola_of: dict[datetime, float] = {}
    if entered:
        # Girilen mola otomatik molanın yerine geçer: saat sırasıyla, baştan kesilir.
        pieces = _split_free(pieces, entered, "girilen")
        chosen = sorted(p for p in pieces if p[2] == "girilen")
    else:
        # Mola serbest boşlukların en uzunlarından; eşitlikte erken olan. Baştan kesilir.
        free = [p for p in pieces if p[2] == "bos"]
        chosen = sorted(free, key=lambda p: (-(p[1] - p[0]).total_seconds(), p[0]))
    for a, b, _ in chosen:
        if remaining <= 0:
            break
        take = min(remaining, (b - a).total_seconds() / 60.0)
        mola_of[a] = take
        remaining -= take

    in_meeting = merge((max(a, lo), min(b, hi)) for a, b in meetings if b > lo and a < hi)
    segments = [
        Segment(a, b, kind)
        for span in busy
        for a, b, kind in _subtract(span, in_meeting, covered="toplanti", free="dolu")
    ]
    for a, b, kind in pieces:
        if kind in ("girilmemis", "muaf", "kesinti"):
            segments.append(Segment(a, b, kind))
            continue
        take = mola_of.get(a, 0.0)
        split = a + timedelta(minutes=take)
        if take > 0:
            segments.append(Segment(a, split, "mola"))
        if split < b:
            segments.append(Segment(split, b, "kayip"))
    if makeup_min > 0:
        segments = _make_up(segments, makeup_min)
    timeline.segments = sorted(segments, key=lambda s: s.start)
    return timeline


def _split_free(pieces: list[Tagged], covers: list[Interval], covered: str) -> list[Tagged]:
    """Serbest ("bos") parçaların covers'a düşen kısmını covered yapar."""
    return [
        piece
        for a, b, kind in pieces
        for piece in (_subtract((a, b), covers, covered=covered) if kind == "bos" else [(a, b, kind)])
    ]


def _make_up(segments: list[Segment], minutes: float) -> list[Segment]:
    """Telafi: önce kesinti, sonra en uzun kayıp baştan "telafi" olur."""
    order = sorted(
        (s for s in segments if s.kind in ("kesinti", "kayip")),
        key=lambda s: (s.kind != "kesinti", -s.minutes, s.start),
    )
    remaining = minutes
    out = [s for s in segments if s.kind not in ("kesinti", "kayip")]
    for seg in order:
        take = min(remaining, seg.minutes)
        if take <= 0:
            out.append(seg)
            continue
        split = seg.start + timedelta(minutes=take)
        out.append(Segment(seg.start, split, "telafi"))
        if split < seg.end:
            out.append(Segment(split, seg.end, seg.kind))
        remaining -= take
    return out


def _bucket(group: Group, rep_id: str, day: date, hour: int | None) -> tuple[str | None, str | None]:
    rep = rep_id if group.startswith("rep") else None
    if group in ("hour", "rep_hour"):
        return rep, str(hour)
    if group in ("day", "rep_day"):
        return rep, day.isoformat()
    return rep, None


_SUM_INTO = {
    "dolu": ("dolu_dk",),
    "toplanti": ("dolu_dk", "toplanti_dk"),
    "mola": ("mola_dk",),
    "kayip": ("kayip_dk",),
    "girilmemis": ("kayip_dk", "girilmemis_dk"),
    "muaf": ("muaf_dk",),
    "kesinti": ("kayip_dk", "kesinti_dk"),
    "telafi": ("dolu_dk", "telafi_dk"),
}


def aggregate(
    timelines: dict[tuple[str, date], DayTimeline],
    group: Group,
    *,
    running_day: date | None = None,
) -> list[dict[str, Any]]:
    """Şeritleri query_kpis kırılımına toplar: dolu, mola, kayıp dakika.

    kayip_dk sonucu girilmemiş toplantıyı ve kesintiyi içerir; girilmemis_dk ve
    kesinti_dk ayrıca verilir. dolu_dk telafiyi içerir (telafi_dk ayrıca).
    Faaliyetsiz temsilci-günü (dolu yok) atlanır; running_day hariç.
    """
    sums: dict[tuple[str | None, str | None], dict[str, float]] = defaultdict(
        lambda: {
            "dolu_dk": 0.0, "toplanti_dk": 0.0, "mola_dk": 0.0, "kayip_dk": 0.0, "girilmemis_dk": 0.0,
            "muaf_dk": 0.0, "kesinti_dk": 0.0, "telafi_dk": 0.0,
        }
    )
    for (rep_id, day), timeline in timelines.items():
        if timeline.total("dolu") + timeline.total("toplanti") + timeline.total("telafi") <= 0 and day != running_day:
            continue
        for kind, names in _SUM_INTO.items():
            if group in ("hour", "rep_hour"):
                for hour, minutes in timeline.by_hour(kind).items():
                    for name in names:
                        sums[_bucket(group, rep_id, day, hour)][name] += minutes
            else:
                for name in names:
                    sums[_bucket(group, rep_id, day, None)][name] += timeline.total(kind)
    return [
        {"rep_id": rep, "bucket": bucket, **{k: round(v, 2) for k, v in vals.items()}}
        for (rep, bucket), vals in sums.items()
    ]


def fetch_intervals(
    span: Span,
    *,
    rep_ids: Sequence[str] | None = None,
    isodow: Sequence[int] | None = None,
) -> dict[tuple[str, date], list[Tagged]]:
    """Temsilci-gün başına aralıklar (birleştirilmemiş): dolu ve girilmemiş."""
    dur = duration_sec("e")
    meet_min = _meeting_duration_min_sql("e")
    local_day = "(e.occurred_at AT TIME ZONE 'Europe/Istanbul')::date"
    call = (
        f"e.channel = 'call' AND {is_not_planned_sql('e')} AND {is_not_future_sql('e')} "
        f"AND (e.direction = 'outbound' OR ({is_answered_inbound_sql('e')}))"
    )
    meet_end = f"e.occurred_at + make_interval(mins => ({meet_min})::int)"
    # Süren toplantının sonucu henüz girilmemiştir; sürerken dolu sayılır.
    meet = (
        "e.channel = 'meeting' AND (e.meta->>'randevu_durumu' = 'katildi' OR "
        f"(e.meta->>'randevu_durumu' = 'sonuc_girilmedi' AND {meet_end} > now()))"
    )
    wp = "e.channel = 'whatsapp' AND e.direction = 'outbound'"
    pending = (
        "e.channel = 'meeting' AND e.meta->>'randevu_durumu' = 'sonuc_girilmedi' "
        f"AND {meet_end} <= now()"
    )
    noshow = "e.channel = 'meeting' AND e.meta->>'randevu_durumu' = 'katilmadi'"
    with connect() as conn:
        exists = conn.execute("SELECT to_regclass('meeting_sessions')").fetchone()
    has_sessions = bool(exists and exists[0])
    if has_sessions:
        # Zoho Meeting'de temsilcinin katılımı görünen randevu planla değil
        # gerçek katılımla sayılır (aşağıdaki ikinci sorgu).
        attended = f"""EXISTS (
            SELECT 1 FROM meeting_sessions ms
            WHERE ms.org_id = e.org_id AND ms.rep_id = e.rep_id
              AND ms.presenter_join IS NOT NULL
              AND ms.planned_start BETWEEN e.occurred_at - interval '{MATCH_MIN} minutes'
                                       AND e.occurred_at + interval '{MATCH_MIN} minutes')"""
        meet = f"({meet}) AND NOT {attended}"
        pending = f"({pending}) AND NOT {attended}"
        noshow = f"({noshow}) AND NOT {attended}"
    extra = ""
    params: list[Any] = [get_org_id(), span.start, span.end]
    if rep_ids:
        extra += " AND e.rep_id = ANY(%s)"
        params.append(list(rep_ids))
    if isodow:
        extra += (
            " AND extract(isodow FROM e.occurred_at AT TIME ZONE 'Europe/Istanbul')::int"
            " = ANY(%s)"
        )
        params.append([int(d) for d in isodow])
    sql = f"""
        SELECT
          e.rep_id,
          {local_day},
          CASE
            WHEN {call} THEN e.occurred_at - make_interval(secs => {BCW_SEC})
            WHEN {wp} THEN e.occurred_at - make_interval(secs => {WP_SEC_PER_MESAJ})
            ELSE e.occurred_at
          END,
          CASE
            WHEN {call} THEN e.occurred_at
              + make_interval(secs => coalesce({dur}, 0) + {ACW_SEC})
            WHEN {meet} THEN least({meet_end}, now())
            WHEN {pending} THEN {meet_end}
            WHEN {noshow} THEN least(
              e.occurred_at + make_interval(mins => {NO_SHOW_WAIT_MIN}), {meet_end}, now())
            ELSE e.occurred_at
          END,
          CASE WHEN {pending} THEN 'girilmemis'
               WHEN ({meet}) OR ({noshow}) THEN 'toplanti' ELSE 'dolu' END
        FROM events e
        JOIN reps r ON r.org_id = e.org_id AND r.rep_id = e.rep_id
        WHERE e.org_id = %s
          AND r.category = 'sales' AND r.active
          AND e.occurred_at >= %s AND e.occurred_at < %s
          AND e.occurred_at <= now()
          AND (({call}) OR ({meet}) OR ({wp}) OR ({pending}) OR ({noshow}))
          {extra}
    """
    out: dict[tuple[str, date], list[Tagged]] = defaultdict(list)
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        if has_sessions:
            for rep_id, day, pj, pl, cj, cl, csec, db_now in conn.execute(
                _presence_sql(extra), params
            ).fetchall():
                busy = busy_interval(pj, pl, cj, cl, float(csec or 0), db_now)
                if busy is not None:
                    rows.append((rep_id, day, busy[0], busy[1], "toplanti"))
        rows.extend(_crm_rows(conn, span, rep_ids=rep_ids, isodow=isodow))
        rows.extend(_internal_rows(conn, span, rep_ids=rep_ids, isodow=isodow))
    for rep_id, day, start, end, kind in rows:
        out[(str(rep_id), day)].append((start.astimezone(TZ), end.astimezone(TZ), kind))
    return dict(out)


def _crm_rows(
    conn: Any,
    span: Span,
    *,
    rep_ids: Sequence[str] | None,
    isodow: Sequence[int] | None,
) -> list[tuple[str, date, datetime, datetime, str]]:
    """CRM işlemleri: işlemden önceki 2 dk dolu. Tablo yoksa boş."""
    exists = conn.execute("SELECT to_regclass('crm_actions')").fetchone()
    if not exists or exists[0] is None:
        return []
    sql = f"""
        SELECT DISTINCT a.actor_rep_id,
               (a.acted_at AT TIME ZONE 'Europe/Istanbul')::date,
               a.acted_at - make_interval(secs => {CRM_SEC}),
               a.acted_at,
               'dolu'
        FROM crm_actions a
        WHERE a.org_id = %s AND a.acted_at >= %s AND a.acted_at < %s
          AND a.acted_at <= now()
    """
    params: list[Any] = [get_org_id(), span.start, span.end]
    if rep_ids:
        sql += " AND a.actor_rep_id = ANY(%s)"
        params.append(list(rep_ids))
    if isodow:
        sql += (
            " AND extract(isodow FROM a.acted_at AT TIME ZONE 'Europe/Istanbul')::int"
            " = ANY(%s)"
        )
        params.append([int(d) for d in isodow])
    return [tuple(row) for row in conn.execute(sql, params).fetchall()]


def _internal_rows(
    conn: Any,
    span: Span,
    *,
    rep_ids: Sequence[str] | None,
    isodow: Sequence[int] | None,
) -> list[tuple[str, date, datetime, datetime, str]]:
    """Yöneticiyle iç toplantılar (internal_meetings): toplantı. Tablo yoksa boş."""
    exists = conn.execute("SELECT to_regclass('internal_meetings')").fetchone()
    if not exists or exists[0] is None:
        return []
    sql = """
        SELECT m.rep_id, m.day, m.start_at, least(m.end_at, now()), 'toplanti'
        FROM internal_meetings m
        JOIN reps r ON r.org_id = m.org_id AND r.rep_id = m.rep_id
        WHERE m.org_id = %s AND r.category = 'sales' AND r.active
          AND m.start_at >= %s AND m.start_at < %s AND m.start_at <= now()
    """
    params: list[Any] = [get_org_id(), span.start, span.end]
    if rep_ids:
        sql += " AND m.rep_id = ANY(%s)"
        params.append(list(rep_ids))
    if isodow:
        sql += " AND extract(isodow FROM m.start_at AT TIME ZONE 'Europe/Istanbul')::int = ANY(%s)"
        params.append([int(d) for d in isodow])
    return [tuple(row) for row in conn.execute(sql, params).fetchall()]


def _presence_sql(extra: str) -> str:
    """Zoho Meeting katılım satırları; dolu aralık busy_interval ile çıkar.

    extra, events sorgusundaki rep / gün tipi filtresi; aynı parametrelerle
    çalışsın diye e.occurred_at yerine katılım anı kullanılır.
    """
    joined = "ms.presenter_join"
    filters = extra.replace("e.occurred_at", joined).replace("e.rep_id", "ms.rep_id")
    return f"""
        SELECT
          ms.rep_id,
          ({joined} AT TIME ZONE 'Europe/Istanbul')::date,
          {joined}, ms.presenter_leave,
          -- Sütunlar senkron ilk çalışınca eklenir; o ana kadar NULL döner.
          (to_jsonb(ms)->>'customer_join')::timestamptz,
          (to_jsonb(ms)->>'customer_leave')::timestamptz,
          ms.customer_sec, now()
        FROM meeting_sessions ms
        JOIN reps r ON r.org_id = ms.org_id AND r.rep_id = ms.rep_id
        WHERE ms.org_id = %s
          AND r.category = 'sales' AND r.active
          AND {joined} >= %s AND {joined} < %s
          AND {joined} <= now()
          {filters}
    """


def timelines_for(
    span: Span,
    cut: datetime,
    *,
    rep_ids: Sequence[str],
    isodow: Sequence[int] | None = None,
    intervals: dict[tuple[str, date], list[Tagged]] | None = None,
    leaves: set[tuple[str, date]] | None = None,
    excused: dict[tuple[str, date], list[Excused]] | None = None,
    entries: dict[tuple[str, date], list[TimeEntry]] | None = None,
) -> dict[tuple[str, date], DayTimeline]:
    """Aralıktaki her mesai günü × temsilci için şerit; izinli günler yok."""
    if intervals is None:
        intervals = fetch_intervals(Span(span.start, min(span.end, cut)), rep_ids=rep_ids, isodow=isodow)
        if leaves is None:
            leaves = load_leaves(span)
        if excused is None:
            excused = load_excused(span)
        if entries is None:
            entries = load_entries(span)
    leaves = leaves or set()
    excused = excused or {}
    entries = entries or {}
    # Telafi kaybını kapattığı güne yazılır (girildiği güne değil).
    makeup: dict[tuple[str, date], float] = defaultdict(float)
    for items in entries.values():
        for x in items:
            if x.kind == "telafi":
                makeup[(x.rep_id, x.target_day)] += x.minutes
    out: dict[tuple[str, date], DayTimeline] = {}
    day = span.start.astimezone(TZ).date()
    last = (min(span.end, cut) - timedelta(microseconds=1)).astimezone(TZ).date()
    wanted = set(isodow) if isodow else None
    while day <= last:
        if shift_bounds(day) is not None and (wanted is None or day.isoweekday() in wanted):
            for rep_id in rep_ids:
                if (rep_id, day) in leaves:
                    continue
                rows = intervals.get((rep_id, day), [])
                own = entries.get((rep_id, day), [])
                out[(rep_id, day)] = day_timeline(
                    [(a, b) for a, b, kind in rows if kind in ("dolu", "toplanti")],
                    day,
                    cut,
                    pending=[(a, b) for a, b, kind in rows if kind == "girilmemis"],
                    meetings=[(a, b) for a, b, kind in rows if kind == "toplanti"],
                    excused=[(x.start, x.end) for x in excused.get((rep_id, day), [])],
                    breaks=[(x.start, x.end) for x in own if x.kind == "mola"],
                    outages=[(x.start, x.end) for x in own if x.kind == "kesinti"],
                    makeup_min=makeup.get((rep_id, day), 0.0),
                )
        day += timedelta(days=1)
    return out


def occupancy_rows(
    span: Span,
    *,
    group: Group,
    rep_ids: Sequence[str],
    now: datetime,
    isodow: Sequence[int] | None = None,
) -> list[dict[str, Any]]:
    """query_kpis ile aynı kırılımda doluluk dakikaları."""
    cut = min(span.end, max(now, span.start))
    timelines = timelines_for(span, cut, rep_ids=rep_ids, isodow=isodow)
    running = now.astimezone(TZ).date() if span.start <= now < span.end else None
    return aggregate(timelines, group, running_day=running)


def attach(rows: list[dict[str, Any]], occ: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Doluluk dakikalarını aynı (rep_id, bucket) KPI satırına ekler.

    KPI satırı olmayan doluluk (yalnız boşluk; arama yok) yeni satır açar.
    """
    index = {(r.get("rep_id"), r.get("bucket")): r for r in rows}
    out = list(rows)
    for item in occ:
        key = (item.get("rep_id"), item.get("bucket"))
        target = index.get(key)
        if target is None:
            target = {"rep_id": key[0], "bucket": key[1]}
            index[key] = target
            out.append(target)
        for name in (
            "dolu_dk", "toplanti_dk", "mola_dk", "kayip_dk", "girilmemis_dk", "muaf_dk", "kesinti_dk", "telafi_dk",
        ):
            target[name] = item[name]
    return out


def gaps_report(timeline: DayTimeline, *, min_minutes: float = 5.0) -> list[dict[str, Any]]:
    """Kayıp ve mola parçaları, uzun olandan kısaya (panelde liste)."""
    items = [
        {"start": s.start, "end": s.end, "kind": s.kind, "minutes": round(s.minutes, 1)}
        for s in timeline.segments
        if s.kind not in ("dolu", "toplanti", "muaf", "telafi") and s.minutes >= min_minutes
    ]
    return sorted(items, key=lambda x: -x["minutes"])
