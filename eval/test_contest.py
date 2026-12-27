"""Aylık satış yarışması: takım skoru, fark, tahmin, kazanan, panel doğrulaması (saf)."""

from datetime import date

import pytest

from pusula.contest import (
    SEED,
    Contest,
    Team,
    _lead_changes,
    contest_from_row,
    standings,
    teams_json,
    validate,
)

DEC = date(2026, 12, 1)
GAME = Contest(
    ad="Test",
    odul="Büyük Ödül",
    takimlar=(
        Team("a", "Kartallar", "🦅", "", "altin", (("r1", "Abdullah"), ("r2", "Serkan"))),
        Team("b", "Rexvenistler", "🚀", "", "mor", (("r3", "Miray"), ("r4", "Beytullah"), ("r5", "Ayşe"))),
    ),
)
REPS = {"r1": "Abdullah Benli", "r2": "Serkan Şahin", "r3": "Miray Aksel", "r4": "Beytullah Aras", "r5": "Ayşe Kar"}


def test_december_2026_seed() -> None:
    game = SEED["2026-12"]
    assert game.odul == "Büyük Ödül"
    teams = {t.ad: [name for _, name in t.uyeler] for t in game.takimlar}
    assert teams == {"Kartallar": ["Abdullah", "Serkan"], "Rexvenistler": ["Ayşe", "Miray", "Beytullah"]}
    ids = [rid for t in game.takimlar for rid, _ in t.uyeler]
    assert len(set(ids)) == 5
    # Tabloya yazılan biçimden geri okununca aynı yarışma.
    assert contest_from_row(game.ad, game.odul, teams_json(game)) == game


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
    assert a["renk"] == "altin" and r["renk"] == "mor"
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
    assert b["akis"][1]["renk"] == "mor"


def test_tie_has_no_leader() -> None:
    sales = [("r1", date(2026, 12, 2)), ("r4", date(2026, 12, 2))]
    b = standings(GAME, sales, DEC, date(2026, 12, 2), date(2026, 12, 2), elapsed=1.0, month_wd=26)
    assert b["lider"] is None and b["fark"] == 0 and b["yetisme"] is None


def test_finished_month_names_winner() -> None:
    sales = [("r3", date(2026, 12, 30)), ("r4", date(2026, 12, 20)), ("r1", date(2026, 12, 5))]
    b = standings(GAME, sales, DEC, date(2026, 12, 31), None, elapsed=26.0, month_wd=26)
    assert b["bitti"] and b["kazanan"] == "b"
    assert b["takimlar"][1]["tahmin"] == 2.0


def test_three_teams_leader_against_runner_up() -> None:
    game = Contest(
        "Üçlü",
        "Ödül",
        (
            Team("t1", "A", "", "", "altin", (("r1", "A1"),)),
            Team("t2", "B", "", "", "mor", (("r2", "B1"),)),
            Team("t3", "C", "", "", "mavi", (("r3", "C1"),)),
        ),
    )
    sales = [("r3", date(2026, 12, 4)), ("r3", date(2026, 12, 3)), ("r2", date(2026, 12, 2))]
    b = standings(game, sales, DEC, date(2026, 12, 4), date(2026, 12, 4), elapsed=3.0, month_wd=26)
    assert b["lider"] == "t3" and b["takipci"] == "t2" and b["fark"] == 1


def test_lead_changes_skip_ties() -> None:
    assert _lead_changes({"a": [1, 1, 1, 2], "b": [0, 1, 2, 2]}) == 1
    assert _lead_changes({"a": [0, 0], "b": [0, 0]}) == 0


def _payload(**over):
    body = {
        "ad": "  Ocak   Savaşı ",
        "odul": "Akşam yemeği",
        "takimlar": [
            {"ad": "Kartallar", "ikon": "🦅", "slogan": "", "renk": "altin", "uyeler": [{"rep_id": "r1"}, {"rep_id": "r2", "ad": "Seko"}]},
            {"ad": "Aslanlar", "ikon": "", "renk": "mavi", "uyeler": [{"rep_id": "r3"}]},
        ],
    }
    body.update(over)
    return body


def _second(**over):
    return {"takimlar": [_payload()["takimlar"][0], {**_payload()["takimlar"][1], **over}]}


def test_validate_builds_contest_with_defaults() -> None:
    game = validate(_payload(), REPS)
    assert game.ad == "Ocak Savaşı"
    a, b = game.takimlar
    assert (a.key, b.key) == ("t1", "t2")
    # Görünen ad boşsa ilk ad; ikon boşsa bayrak.
    assert a.uyeler == (("r1", "Abdullah"), ("r2", "Seko"))
    assert b.ikon == "🏁" and b.renk == "mavi"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"ad": " "}, "Yarışma adı boş olamaz"),
        ({"takimlar": [_payload()["takimlar"][0]]}, "2–6 takım olmalı"),
        (_second(uyeler=[{"rep_id": "r2"}]), "Serkan Şahin iki takımda: Kartallar ve Aslanlar"),
        (_second(uyeler=[]), "Aslanlar: en az bir kişi seçilmeli"),
        (_second(uyeler=[{"rep_id": "zz"}]), "satış ekibinde olmayan"),
        (_second(ad="kartallar"), "aynı adı"),
        (_second(renk="pembe"), "renk seçilmeli"),
    ],
)
def test_validate_rejects(change, message) -> None:
    with pytest.raises(ValueError, match=message):
        validate(_payload(**change), REPS)


def test_team_lead_must_be_member() -> None:
    base = {"ad": "Ocak", "odul": "Ödül", "takimlar": [
        {"ad": "A", "renk": "altin", "uyeler": [{"rep_id": "r1"}, {"rep_id": "r2"}], "sorumlu": "r2"},
        {"ad": "B", "renk": "mor", "uyeler": [{"rep_id": "r3"}]},
    ]}
    game = validate(base, REPS)
    assert game.takimlar[0].sorumlu == "r2" and game.takimlar[1].sorumlu == ""
    assert contest_from_row(game.ad, game.odul, teams_json(game)) == game
    base["takimlar"][1]["sorumlu"] = "r1"
    with pytest.raises(ValueError, match="ekip sorumlusu"):
        validate(base, REPS)


def test_reco_counts_one_third() -> None:
    # 3 Re-Co = 1 satış (yönetici, 27 Aralık): r1 bir satış + üç Re-Co = 2 puan.
    sales = [("r1", date(2026, 12, 3), 1 / 3), ("r1", date(2026, 12, 3), 1 / 3), ("r1", date(2026, 12, 2), 1 / 3), ("r1", date(2026, 12, 2)), ("r3", date(2026, 12, 2))]
    b = standings(GAME, sales, DEC, date(2026, 12, 3), date(2026, 12, 3), elapsed=2.0, month_wd=26)
    a = next(t for t in b["takimlar"] if t["key"] == "a")
    assert a["puan"] == 2.0 and a["bugun"] == 0.67 and a["seri"] == [0.0, 1.33, 2.0]
    assert b["fark"] == 1.0 and b["mvp"] == ["Abdullah"] and b["mvp_puan"] == 2.0
    assert [f["reco"] for f in b["akis"]][:2] == [True, True]
def test_team_bonus_thresholds() -> None:
    from pusula.contest import TEAM_TARGET, team_bonus

    assert TEAM_TARGET["2027-01"] == (58, 70) and TEAM_TARGET["2027-12"] == (98, 117)
    assert team_bonus(57, (58, 70)) == 0
    assert team_bonus(58, (58, 70)) == 5000
    assert team_bonus(70, (58, 70)) == 10000
    assert team_bonus(90, None) == 0


def test_finished_2027_month_pays_only_winning_team() -> None:
    jan = date(2027, 1, 1)
    # Ekip 60 (Orta 58 geçildi, İyi 70 değil): kazanan Rexvenistler, üye başı 5.000 TL.
    sales = [("r3", date(2027, 1, 10))] * 35 + [("r1", date(2027, 1, 12))] * 25
    b = standings(GAME, sales, jan, date(2027, 1, 31), None, elapsed=26.0, month_wd=26)
    h = b["hedef"]
    assert (h["orta"], h["iyi"], h["ekip"], h["bonus"]) == (58, 70, 60, 5000)
    assert [(m["ad"], m["bonus"]) for m in h["odenecek"]] == [("Miray", 5000), ("Beytullah", 5000), ("Ayşe", 5000)]
    # Ay bitmeden ödeme listesi boş; 2026'da hedef yok.
    mid = standings(GAME, sales, jan, date(2027, 1, 15), date(2027, 1, 15), elapsed=12.0, month_wd=26)
    assert mid["hedef"]["odenecek"] == []
    assert standings(GAME, [], DEC, date(2026, 12, 31), None, elapsed=26.0, month_wd=26)["hedef"] is None


def test_reco_not_in_team_threshold() -> None:
    # Re-Co takım skoruna sayılır ama ekip eşiğine (bonus) sayılmaz.
    jan = date(2027, 1, 1)
    sales = [("r3", date(2027, 1, 10))] * 50 + [("r1", date(2027, 1, 12), 1 / 3)] * 30
    b = standings(GAME, sales, jan, date(2027, 1, 31), None, elapsed=26.0, month_wd=26)
    assert b["hedef"]["ekip"] == 50 and b["hedef"]["bonus"] == 0
    assert next(x for x in b["takimlar"] if x["key"] == "a")["puan"] == 10.0
