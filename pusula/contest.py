"""Aylık satış yarışması: takımlar, skor, fark, yarış eğrisi, ay sonu tahmini.

Kural (yönetici, 9 Aralık 2026):
- Puan = prim kartında sayılan satış adedi (Kapandı Kazanıldı Rexven-Premium,
  Rexven-Plus, Rexven-Premium-Kamp; pusula.commission ile aynı).
- Takım puanı = üyelerin toplamı.
- Her ay yeni oyun: CONTESTS'e "YYYY-AA" anahtarıyla bir giriş eklenir; ay
  tanımı yoksa kart görünmez. Kod değişmez.
- Kart temsilcilerin Canlı panelinde de görünür; Cliq'e yönetici gönderir.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from pusula.commission import COUNTED_PACKAGES, as_of_moment, elapsed_workdays
from pusula.config import get_org_id
from pusula.metrics import TZ
from pusula.panel_ciro import month_first, month_last
from pusula.panel_data import connect
from pusula.sifir_satis import WON_STAGE


@dataclass(frozen=True)
class Team:
    key: str  # renk/stil anahtarı (web: .ct-team-<key>)
    ad: str
    ikon: str
    slogan: str
    # (Zoho user id, kartta görünen ad); id sabit, isim değişse de takım bozulmaz.
    uyeler: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Contest:
    ad: str
    odul: str
    takimlar: tuple[Team, ...]


CONTESTS: dict[str, Contest] = {
    "2026-12": Contest(
        ad="Aralık Düellosu",
        odul="Büyük Ödül",
        takimlar=(
            Team(
                key="kartal",
                ad="Kartallar",
                ikon="🦅",
                slogan="Yüksekten bakar, ilk vuran olur",
                uyeler=(("6847331000049858071", "Abdullah"), ("6847331000013134001", "Serkan")),
            ),
            Team(
                key="rexven",
                ad="Rexvenistler",
                ikon="🚀",
                slogan="Rexven ruhu, durmak yok",
                uyeler=(
                    ("6847331000013140001", "Ayşe"),
                    ("6847331000013182011", "Miray"),
                    ("6847331000057509001", "Beytullah"),
                ),
            ),
        ),
    ),
}

# Canlı akışta gösterilen son satış sayısı.
FEED_SIZE = 6


def contest_for(month: date) -> Contest | None:
    return CONTESTS.get(f"{month:%Y-%m}")


def _lead_changes(series: dict[str, list[int]]) -> int:
    """Yarış boyunca liderin kaç kez el değiştirdiği (eşitlik lider saymaz)."""
    keys = list(series)
    days = len(next(iter(series.values()), []))
    leader: str | None = None
    changes = 0
    for i in range(days):
        ranked = sorted(keys, key=lambda k: series[k][i], reverse=True)
        if len(ranked) > 1 and series[ranked[0]][i] == series[ranked[1]][i]:
            continue
        if leader is not None and ranked[0] != leader:
            changes += 1
        leader = ranked[0]
    return changes


def standings(
    contest: Contest,
    sales: list[tuple[str, date]],
    month: date,
    upto: date,
    today: date | None,
    elapsed: float,
    month_wd: int,
) -> dict[str, Any]:
    """Saf: skor tablosu. sales: sayılan satışlar (rep_id, kapanış günü), en yeni önce.
    upto: skorun kapandığı gün (ay sonu, bugün veya geçmiş gün). today: "bugün" sayacı
    için gün; geçmiş gün görünümünde o gün. elapsed/month_wd: tahmin için iş günü."""
    first, last = month_first(month), month_last(month)
    owner = {rid: team.key for team in contest.takimlar for rid, _ in team.uyeler}
    display = {rid: name for team in contest.takimlar for rid, name in team.uyeler}
    counted = [(rid, d) for rid, d in sales if rid in owner and first <= d <= upto]
    per_rep = Counter(rid for rid, _ in counted)
    per_rep_today = Counter(rid for rid, d in counted if d == today)

    n_days = (upto - first).days + 1
    series: dict[str, list[int]] = {}
    for team in contest.takimlar:
        daily = [0] * n_days
        for rid, d in counted:
            if owner[rid] == team.key:
                daily[(d - first).days] += 1
        run, cum = 0, []
        for v in daily:
            run += v
            cum.append(run)
        series[team.key] = cum

    remaining_wd = max(month_wd - elapsed, 0.0)
    finished = upto >= last and remaining_wd == 0
    teams = []
    for team in contest.takimlar:
        total = sum(per_rep[rid] for rid, _ in team.uyeler)
        forecast = total / elapsed * month_wd if elapsed > 0 and not finished else float(total)
        teams.append(
            {
                "key": team.key,
                "ad": team.ad,
                "ikon": team.ikon,
                "slogan": team.slogan,
                "puan": total,
                "bugun": sum(per_rep_today[rid] for rid, _ in team.uyeler),
                "tahmin": round(forecast, 1),
                "uyeler": [
                    {"rep_id": rid, "ad": name, "puan": per_rep[rid], "bugun": per_rep_today[rid]}
                    for rid, name in team.uyeler
                ],
                "seri": series[team.key],
            }
        )

    ranked = sorted(teams, key=lambda t: t["puan"], reverse=True)
    gap = ranked[0]["puan"] - ranked[1]["puan"] if len(ranked) > 1 else ranked[0]["puan"]
    leader = ranked[0]["key"] if gap > 0 else None
    chaser = ranked[1] if leader and len(ranked) > 1 else None

    best = max(per_rep.values(), default=0)
    mvp = [name for rid, name in display.items() if best and per_rep[rid] == best]

    team_of = {rid: next(t for t in contest.takimlar if t.key == owner[rid]) for rid in owner}
    feed = [
        {"ad": display[rid], "takim": team_of[rid].key, "ikon": team_of[rid].ikon, "gun": d}
        for rid, d in counted[:FEED_SIZE]
    ]

    return {
        "lider": leader,
        "fark": gap,
        "kazanan": leader if finished else None,
        "bitti": finished,
        "kalan_is_gunu": round(remaining_wd, 1),
        # Takipçinin ay sonuna kadar öne geçmek için iş günü başına fazladan satışı.
        "yetisme": round((gap + 1) / remaining_wd, 2) if chaser and remaining_wd > 0 else None,
        "takipci": chaser["key"] if chaser else None,
        "el_degisti": _lead_changes(series),
        "mvp": mvp,
        "mvp_puan": best,
        "takimlar": teams,
        "akis": feed,
        "ilk_gun": first,
        "son_gun": last,
    }


def load_contest(month: date, now: datetime, asof: date | None = None) -> dict[str, Any]:
    """asof: paneldeki geçmiş gün; skor o günün sonuna kadar."""
    contest = contest_for(month)
    if contest is None:
        return {"month": month_first(month), "contest": None}
    first, last = month_first(month), month_last(month)
    if asof:
        now = as_of_moment(asof)
    today = now.astimezone(TZ).date()
    upto = max(min(asof or today, last), first)
    ids = [rid for team in contest.takimlar for rid, _ in team.uyeler]
    with connect() as conn:
        exists = conn.execute("SELECT to_regclass('deal_packages')").fetchone()
        rows = (
            conn.execute(
                """
                SELECT owner_rep_id,
                       coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date) AS gun
                FROM deal_packages
                WHERE org_id = %s AND stage = %s AND package = ANY(%s) AND owner_rep_id = ANY(%s)
                  AND coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date)
                      BETWEEN %s AND %s
                ORDER BY gun DESC, updated_at DESC NULLS LAST
                """,
                (get_org_id(), WON_STAGE, list(COUNTED_PACKAGES), ids, first, upto),
            ).fetchall()
            if exists and exists[0]
            else []
        )
    elapsed, month_wd = elapsed_workdays(month, now)
    board = standings(
        contest,
        [(str(r[0]), r[1]) for r in rows],
        month,
        upto,
        today if first <= today <= last else None,
        elapsed,
        month_wd,
    )
    return {
        "month": first,
        "asof": asof,
        "available": bool(exists and exists[0]),
        "contest": {"ad": contest.ad, "odul": contest.odul},
        **board,
    }
