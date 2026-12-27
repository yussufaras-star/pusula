"""Aylık satış yarışması: takımlar, skor, fark, yarış eğrisi, ay sonu tahmini.

Kural (yönetici, 9 Aralık 2026):
- Puan = prim kartında sayılan satış adedi (Kapandı Kazanıldı Rexven-Premium,
  Rexven-Plus, Rexven-Premium-Kamp; pusula.commission ile aynı). Yalnız "Kamp"
  paketi sayılmaz.
- Re-Co (yenileme) 1/3 puan: 3 Re-Co = 1 satış; takım skoruna sayılır, ekip eşiğine (bonus) sayılmaz (yönetici, 27 Aralık; Eylül–Aralık 2026'da
  ekip ayda ~12 yeni satış, Nihat ~36 Re-Co; bilet ~46 bin / ~18 bin TL). Elde tutma ekibi
  (paket.OWNERS) takımlara eklenebilir.
- Takım puanı = üyelerin toplamı (takımlar farklı büyüklükte olabilir).
- Yarışmalar contests tablosunda; yönetici panelden kurar, düzenler, siler (10 Aralık).
  Ay tanımı yoksa kart görünmez. SEED ilk açılışta tabloya bir kez yazılır.
- Kart temsilcilerin Canlı panelinde de görünür; Cliq'e yönetici gönderir.
- Her takımın bir ekip sorumlusu olabilir (yönetici, 27 Aralık); takımın üyelerinden biri.

Bonus (yönetici, 27 Aralık 2026; Ocak 2027'den):
- Ekip eşiği: o ayın satış ekibi hedefi, 2026 çeyrek ortalaması × 1,5 (Orta) ve
  × 1,8 (İyi), çeyrek içinde aylık sabit (TEAM_TARGET). Ekip = yarışmadaki tüm takımlar.
- Yalnız kazanan takım alır: ekip Orta'yı geçtiyse üye başı 5.000 TL, İyi'yi
  geçtiyse 10.000 TL; Orta altında ve berabere bitişte bonus yok.
- Bonus maaşla ödenir (Finans → Maaş ve prim → Ay ödeme tablosu).
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from pusula.commission import COUNTED_PACKAGES, as_of_moment, elapsed_workdays
from pusula.config import get_org_id
from pusula.churn import RENEWAL_PACKAGE
from pusula.metrics import TZ
from pusula.paket import OWNERS as RETENTION_OWNERS
from pusula.panel_ciro import month_first, month_last
from pusula.panel_data import Rep, connect, load_reps
from pusula.sifir_satis import WON_STAGE

RECO_PACKAGE = RENEWAL_PACKAGE
RECO_WEIGHT = 1 / 3


def contest_reps() -> list[Rep]:
    """Takımlara seçilebilenler: satış ekibi + elde tutma ekibi (Re-Co yapanlar)."""
    sales = load_reps()
    known = {r.rep_id for r in sales}
    with connect() as conn:
        rows = conn.execute(
            "SELECT rep_id, full_name FROM reps WHERE org_id = %s AND active AND full_name = ANY(%s) ORDER BY full_name",
            (get_org_id(), list(RETENTION_OWNERS)),
        ).fetchall()
    return sales + [Rep(str(r[0]), str(r[1])) for r in rows if str(r[0]) not in known]

# Ekip satış eşiği (Orta, İyi): 2026 çeyrek ortalaması × 1,5 / × 1,8 (2027 OKR).
_Q = {1: (58, 70), 2: (72, 86), 3: (81, 97), 4: (98, 117)}
TEAM_TARGET: dict[str, tuple[int, int]] = {f"2027-{m:02d}": _Q[(m - 1) // 3 + 1] for m in range(1, 13)}
# Kazanan takımda üye başı bonus (TL): Orta, İyi.
BONUS_TRY = (5000, 10000)

# Takım renkleri (web: .ct-team-<renk>).
RENKLER: tuple[str, ...] = ("altin", "mor", "mavi", "yesil", "kirmizi", "turkuaz")
MIN_TEAMS, MAX_TEAMS = 2, 6


@dataclass(frozen=True)
class Team:
    key: str  # yarışma içinde tekil kimlik
    ad: str
    ikon: str
    slogan: str
    renk: str
    # (Zoho user id, kartta görünen ad); id sabit, isim değişse de takım bozulmaz.
    uyeler: tuple[tuple[str, str], ...]
    # Ekip sorumlusunun rep_id'si; boşsa yok.
    sorumlu: str = ""


@dataclass(frozen=True)
class Contest:
    ad: str
    odul: str
    takimlar: tuple[Team, ...]


# Panelden yönetime geçmeden önce kodda kurulan yarışma; tabloya bir kez yazılır.
SEED: dict[str, Contest] = {
    "2026-12": Contest(
        ad="Aralık Düellosu",
        odul="Büyük Ödül",
        takimlar=(
            Team(
                key="kartal",
                ad="Kartallar",
                ikon="🦅",
                slogan="Yüksekten bakar, ilk vuran olur",
                renk="altin",
                uyeler=(("6847331000049858071", "Abdullah"), ("6847331000013134001", "Serkan")),
            ),
            Team(
                key="rexven",
                ad="Rexvenistler",
                ikon="🚀",
                slogan="Rexven ruhu, durmak yok",
                renk="mor",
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

# silindi: yumuşak silme; SEED silinen ayı geri yazmasın.
SCHEMA = """
CREATE TABLE IF NOT EXISTS contests (
    org_id     text NOT NULL,
    month      date NOT NULL,
    ad         text NOT NULL,
    odul       text NOT NULL,
    takimlar   jsonb NOT NULL,
    silindi    boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by text,
    PRIMARY KEY (org_id, month)
);
ALTER TABLE contests ENABLE ROW LEVEL SECURITY;
"""

_ready = False


def _ensure(conn: Any) -> None:
    global _ready
    if _ready:
        return
    conn.execute(SCHEMA)
    for key, contest in SEED.items():
        conn.execute(
            """
            INSERT INTO contests (org_id, month, ad, odul, takimlar, updated_by)
            VALUES (%s, %s, %s, %s, %s::jsonb, 'kod')
            ON CONFLICT (org_id, month) DO NOTHING
            """,
            (get_org_id(), date.fromisoformat(f"{key}-01"), contest.ad, contest.odul, json.dumps(teams_json(contest))),
        )
    conn.commit()
    _ready = True


def teams_json(contest: Contest) -> list[dict[str, Any]]:
    return [
        {
            "key": t.key,
            "ad": t.ad,
            "ikon": t.ikon,
            "slogan": t.slogan,
            "renk": t.renk,
            "uyeler": [{"rep_id": rid, "ad": name} for rid, name in t.uyeler],
            "sorumlu": t.sorumlu,
        }
        for t in contest.takimlar
    ]


def contest_from_row(ad: str, odul: str, takimlar: list[dict[str, Any]]) -> Contest:
    return Contest(
        ad=ad,
        odul=odul,
        takimlar=tuple(
            Team(
                key=str(t["key"]),
                ad=str(t["ad"]),
                ikon=str(t.get("ikon") or ""),
                slogan=str(t.get("slogan") or ""),
                renk=str(t.get("renk") or RENKLER[i % len(RENKLER)]),
                uyeler=tuple((str(m["rep_id"]), str(m["ad"])) for m in t["uyeler"]),
                sorumlu=str(t.get("sorumlu") or ""),
            )
            for i, t in enumerate(takimlar)
        ),
    )


def parse_month(value: str) -> date:
    try:
        return date.fromisoformat(f"{value}-01")
    except ValueError as exc:
        raise ValueError("Ay YYYY-AA olmalı") from exc


def _text(value: Any, label: str, limit: int, required: bool = True) -> str:
    text = " ".join(str(value or "").split())
    if required and not text:
        raise ValueError(f"{label} boş olamaz")
    if len(text) > limit:
        raise ValueError(f"{label} en fazla {limit} karakter")
    return text


def validate(payload: dict[str, Any], reps: dict[str, str]) -> Contest:
    """Saf: panelden gelen yarışmayı denetler. reps: aktif satış ekibi {rep_id: tam ad}.
    Hata ValueError; mesaj kullanıcıya gösterilir."""
    ad = _text(payload.get("ad"), "Yarışma adı", 60)
    odul = _text(payload.get("odul"), "Ödül", 80)
    raw = payload.get("takimlar") or []
    if not MIN_TEAMS <= len(raw) <= MAX_TEAMS:
        raise ValueError(f"{MIN_TEAMS}–{MAX_TEAMS} takım olmalı")
    seen_names: set[str] = set()
    seen_reps: dict[str, str] = {}
    teams = []
    for i, t in enumerate(raw):
        name = _text(t.get("ad"), f"{i + 1}. takımın adı", 40)
        if name.casefold() in seen_names:
            raise ValueError(f"İki takım aynı adı taşıyor: {name}")
        seen_names.add(name.casefold())
        renk = str(t.get("renk") or "")
        if renk not in RENKLER:
            raise ValueError(f"{name}: renk seçilmeli")
        members = []
        for m in t.get("uyeler") or []:
            rid = str(m.get("rep_id") or "")
            if rid not in reps:
                raise ValueError(f"{name}: satış ekibinde olmayan kişi")
            if rid in seen_reps:
                raise ValueError(f"{reps[rid]} iki takımda: {seen_reps[rid]} ve {name}")
            seen_reps[rid] = name
            shown = _text(m.get("ad"), "Görünen ad", 30, required=False) or reps[rid].split()[0]
            members.append((rid, shown))
        if not members:
            raise ValueError(f"{name}: en az bir kişi seçilmeli")
        sorumlu = str(t.get("sorumlu") or "")
        if sorumlu and sorumlu not in {rid for rid, _ in members}:
            raise ValueError(f"{name}: ekip sorumlusu takımın üyesi olmalı")
        teams.append(
            Team(
                key=f"t{i + 1}",
                ad=name,
                ikon=_text(t.get("ikon"), "İkon", 8, required=False) or "🏁",
                slogan=_text(t.get("slogan"), "Slogan", 80, required=False),
                renk=renk,
                uyeler=tuple(members),
                sorumlu=sorumlu,
            )
        )
    return Contest(ad=ad, odul=odul, takimlar=tuple(teams))


def get_contest(conn: Any, month: date) -> Contest | None:
    _ensure(conn)
    row = conn.execute(
        "SELECT ad, odul, takimlar FROM contests WHERE org_id = %s AND month = %s AND NOT silindi",
        (get_org_id(), month_first(month)),
    ).fetchone()
    return contest_from_row(row[0], row[1], row[2]) if row else None


def list_contests() -> list[dict[str, Any]]:
    with connect() as conn:
        _ensure(conn)
        rows = conn.execute(
            """
            SELECT month, ad, odul, takimlar, updated_at, updated_by
            FROM contests WHERE org_id = %s AND NOT silindi ORDER BY month DESC
            """,
            (get_org_id(),),
        ).fetchall()
    return [
        {"month": f"{r[0]:%Y-%m}", "ad": r[1], "odul": r[2], "takimlar": r[3], "guncellendi": r[4], "guncelleyen": r[5]}
        for r in rows
    ]


def save_contest(month: date, contest: Contest, by: str) -> None:
    with connect() as conn:
        _ensure(conn)
        conn.execute(
            """
            INSERT INTO contests (org_id, month, ad, odul, takimlar, silindi, updated_at, updated_by)
            VALUES (%s, %s, %s, %s, %s::jsonb, false, now(), %s)
            ON CONFLICT (org_id, month) DO UPDATE SET
                ad = EXCLUDED.ad, odul = EXCLUDED.odul, takimlar = EXCLUDED.takimlar,
                silindi = false, updated_at = now(), updated_by = EXCLUDED.updated_by
            """,
            (get_org_id(), month_first(month), contest.ad, contest.odul, json.dumps(teams_json(contest)), by),
        )
        conn.commit()


def delete_contest(month: date, by: str) -> bool:
    with connect() as conn:
        _ensure(conn)
        cur = conn.execute(
            """
            UPDATE contests SET silindi = true, updated_at = now(), updated_by = %s
            WHERE org_id = %s AND month = %s AND NOT silindi
            """,
            (by, get_org_id(), month_first(month)),
        )
        conn.commit()
        return cur.rowcount > 0


def cache_state() -> tuple[Any, Any]:
    """Tek bağlantıda (deal'lerin son değişimi, yarışmaların son değişimi): /api/contest
    önbellek anahtarı; panelden kayıt her Vercel örneğinde hemen görünür."""
    from pusula.ingest.deal_packages import SOURCE

    with connect() as conn:
        _ensure(conn)
        row = conn.execute(
            """
            SELECT (SELECT last_synced_at FROM sync_state WHERE org_id = %(o)s AND source_name = %(s)s),
                   (SELECT max(updated_at) FROM contests WHERE org_id = %(o)s)
            """,
            {"o": get_org_id(), "s": SOURCE},
        ).fetchone()
    return row[0], row[1]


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


def team_bonus(total: float, target: tuple[int, int] | None) -> int:
    """Saf: ekip toplamına göre kazanan takımın üye başı bonusu (TL)."""
    if not target:
        return 0
    mid, high = target
    return BONUS_TRY[1] if total >= high else BONUS_TRY[0] if total >= mid else 0


def standings(
    contest: Contest,
    sales: list[tuple[str, date]],
    month: date,
    upto: date,
    today: date | None,
    elapsed: float,
    month_wd: int,
) -> dict[str, Any]:
    """Saf: skor tablosu. sales: sayılan satışlar (rep_id, kapanış günü[, puan]), en yeni önce;
    puan verilmezse 1 (Re-Co 1/3).
    upto: skorun kapandığı gün (ay sonu, bugün veya geçmiş gün). today: "bugün" sayacı
    için gün; geçmiş gün görünümünde o gün. elapsed/month_wd: tahmin için iş günü."""
    first, last = month_first(month), month_last(month)
    owner = {rid: team.key for team in contest.takimlar for rid, _ in team.uyeler}
    display = {rid: name for team in contest.takimlar for rid, name in team.uyeler}
    counted = [(s[0], s[1], s[2] if len(s) > 2 else 1.0) for s in sales if s[0] in owner and first <= s[1] <= upto]
    per_rep: Counter[str] = Counter()
    per_rep_today: Counter[str] = Counter()
    for rid, d, w in counted:
        per_rep[rid] += w
        if d == today:
            per_rep_today[rid] += w

    n_days = (upto - first).days + 1
    series: dict[str, list[int]] = {}
    for team in contest.takimlar:
        daily = [0.0] * n_days
        for rid, d, w in counted:
            if owner[rid] == team.key:
                daily[(d - first).days] += w
        run, cum = 0.0, []
        for v in daily:
            run += v
            cum.append(round(run, 2))
        series[team.key] = cum

    remaining_wd = max(month_wd - elapsed, 0.0)
    finished = upto >= last and remaining_wd == 0
    teams = []
    for team in contest.takimlar:
        total = round(sum(per_rep[rid] for rid, _ in team.uyeler), 2)
        forecast = total / elapsed * month_wd if elapsed > 0 and not finished else float(total)
        teams.append(
            {
                "key": team.key,
                "ad": team.ad,
                "ikon": team.ikon,
                "slogan": team.slogan,
                "renk": team.renk,
                "sorumlu": team.sorumlu,
                "puan": total,
                "bugun": round(sum(per_rep_today[rid] for rid, _ in team.uyeler), 2),
                "tahmin": round(forecast, 1),
                "uyeler": [
                    {"rep_id": rid, "ad": name, "puan": round(per_rep[rid], 2), "bugun": round(per_rep_today[rid], 2)}
                    for rid, name in team.uyeler
                ],
                "seri": series[team.key],
            }
        )

    ranked = sorted(teams, key=lambda t: t["puan"], reverse=True)
    gap = round(ranked[0]["puan"] - ranked[1]["puan"], 2) if len(ranked) > 1 else ranked[0]["puan"]
    leader = ranked[0]["key"] if gap > 0 else None
    chaser = ranked[1] if leader and len(ranked) > 1 else None

    best = round(max(per_rep.values(), default=0), 2)
    mvp = [name for rid, name in display.items() if best and round(per_rep[rid], 2) == best]
    target = TEAM_TARGET.get(f"{first:%Y-%m}")
    # Ekip eşiği 2026 satış ekibinin yeni satışından; Re-Co (1/3 puan) eşiğe sayılmaz.
    team_total = round(sum(w for _, _, w in counted if w >= 1), 2)
    team_forecast = team_total / elapsed * month_wd if elapsed > 0 and not finished else float(team_total)
    bonus_now = team_bonus(team_total, target)
    hedef = (
        {
            "orta": target[0],
            "iyi": target[1],
            "ekip": team_total,
            "ekip_tahmin": round(team_forecast, 1),
            "bonus": bonus_now,
            "tahmin_bonus": team_bonus(team_forecast, target),
            "bonus_tl": list(BONUS_TRY),
            # Ay bitince kazananın üyelerine ödenecek bonus.
            "odenecek": (
                [{"rep_id": m["rep_id"], "ad": m["ad"], "bonus": bonus_now} for m in next(t for t in teams if t["key"] == leader)["uyeler"]]
                if finished and leader and bonus_now
                else []
            ),
        }
        if target
        else None
    )


    team_of = {rid: next(t for t in contest.takimlar if t.key == owner[rid]) for rid in owner}
    feed = [
        {"ad": display[rid], "takim": team_of[rid].key, "renk": team_of[rid].renk, "ikon": team_of[rid].ikon, "gun": d, "reco": w < 1}
        for rid, d, w in counted[:FEED_SIZE]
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
        "hedef": hedef,
    }


def load_contest(month: date, now: datetime, asof: date | None = None) -> dict[str, Any]:
    """asof: paneldeki geçmiş gün; skor o günün sonuna kadar."""
    first, last = month_first(month), month_last(month)
    if asof:
        now = as_of_moment(asof)
    today = now.astimezone(TZ).date()
    upto = max(min(asof or today, last), first)
    with connect() as conn:
        contest = get_contest(conn, month)
        if contest is None:
            return {"month": first, "contest": None}
        ids = [rid for team in contest.takimlar for rid, _ in team.uyeler]
        exists = conn.execute("SELECT to_regclass('deal_packages')").fetchone()
        rows = (
            conn.execute(
                """
                SELECT owner_rep_id,
                       coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date) AS gun,
                       package
                FROM deal_packages
                WHERE org_id = %s AND stage = %s AND package = ANY(%s) AND owner_rep_id = ANY(%s)
                  AND coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date)
                      BETWEEN %s AND %s
                ORDER BY gun DESC, updated_at DESC NULLS LAST
                """,
                (get_org_id(), WON_STAGE, [*COUNTED_PACKAGES, RECO_PACKAGE], ids, first, upto),
            ).fetchall()
            if exists and exists[0]
            else []
        )
    elapsed, month_wd = elapsed_workdays(month, now)
    board = standings(
        contest,
        [(str(r[0]), r[1], RECO_WEIGHT if r[2] == RECO_PACKAGE else 1.0) for r in rows],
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
