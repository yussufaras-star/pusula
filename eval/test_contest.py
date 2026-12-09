"""Aylık satış yarışması: takım skoru, fark, tahmin, kazanan (saf)."""

from datetime import date

from pusula.contest import CONTESTS, Contest, Team, _lead_changes, contest_for, standings

DEC = date(2026, 12, 1)
GAME = Contest(
    ad="Test",
    odul="Büyük Ödül",
    takimlar=(
        Team("a", "Kartallar", "🦅", "", (("r1", "Abdullah"), ("r2", "Serkan"))),
        Team("b", "Rexvenistler", "🚀", "", (("r3", "Miray"), ("r4", "Beytullah"), ("r5", "Ayşe"))),
    ),
)


def test_december_2026_teams() -> None:
    game = contest_for(DEC)
    assert game is not None and game.odul == "Büyük Ödül"
    teams = {t.ad: [name for _, name in t.uyeler] for t in game.takimlar}
    assert teams == {"Kartallar": ["Abdullah", "Serkan"], "Rexvenistler": ["Ayşe", "Miray", "Beytullah"]}
    # Takım üyeleri farklı kişiler.
    ids = [rid for t in game.takimlar for rid, _ in t.uyeler]
    assert len(set(ids)) == 5
    assert contest_for(date(2026, 11, 1)) is None and "2026-12" in CONTESTS


def test_team_score_is_member_sum_and_outsiders_ignored() -> None:
    sales = [
        ("r1", date(2026, 12, 9)),
        ("r3", date(2026, 12, 9)),
        ("r2", date(2026, 12, 8)),
        ("r1", date(2026, 12, 3)),
        ("x9", date(2026, 12, 3)),  # yarışmada olmayan temsilci
    ]
    b = standings(GAME, sales, DEC, date(2026, 12, 9), date(2026, 12, 9), elapsed=8.0, month_wd=26)
    a, r = b["takimlar"]
    assert (a["puan"], r["puan"]) == (3, 1)
    assert (a["bugun"], r["bugun"]) == (1, 1)
    assert [m["puan"] for m in a["uyeler"]] == [2, 1]
    assert b["lider"] == "a" and b["fark"] == 2 and b["takipci"] == "b"
    assert b["mvp"] == ["Abdullah"] and b["mvp_puan"] == 2
    assert b["kazanan"] is None and not b["bitti"]
    # Öne geçmek için 3 satış, kalan 18 iş günü.
    assert b["yetisme"] == round(3 / 18, 2)
    assert a["tahmin"] == round(3 / 8 * 26, 1)
    # Kümülatif eğri 1 Aralık'tan bugüne.
    assert len(a["seri"]) == 9 and a["seri"][-1] == 3 and a["seri"][2] == 1
    assert [f["ad"] for f in b["akis"]][:2] == ["Abdullah", "Miray"]


def test_tie_has_no_leader() -> None:
    sales = [("r1", date(2026, 12, 2)), ("r4", date(2026, 12, 2))]
    b = standings(GAME, sales, DEC, date(2026, 12, 2), date(2026, 12, 2), elapsed=1.0, month_wd=26)
    assert b["lider"] is None and b["fark"] == 0 and b["yetisme"] is None


def test_finished_month_names_winner() -> None:
    sales = [("r3", date(2026, 12, 30)), ("r4", date(2026, 12, 20)), ("r1", date(2026, 12, 5))]
    b = standings(GAME, sales, DEC, date(2026, 12, 31), None, elapsed=26.0, month_wd=26)
    assert b["bitti"] and b["kazanan"] == "b"
    assert b["takimlar"][1]["tahmin"] == 2.0


def test_lead_changes_skip_ties() -> None:
    assert _lead_changes({"a": [1, 1, 1, 2], "b": [0, 1, 2, 2]}) == 1
    assert _lead_changes({"a": [0, 0], "b": [0, 0]}) == 0
