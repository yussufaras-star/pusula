"""Maaş ve prim pusulası: zam kuralları, kıdem, paket, kişiye özel karar, geçmiş, API."""

from contextlib import nullcontext
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from pusula.db.models import FinFxRate
from pusula.finance import compass, kpi, payroll
from pusula.finance.compass import CompPlan, PersonPlan, PlanParams, compass_view, history_view
from pusula.finance.fx import FxTable
from pusula.finance.payroll import FinPayroll
from pusula.panel_auth import AuthUser
from pusula.web import finance as web_finance
from pusula.web.app import app
from pusula.web.auth import encode_session

SECRET = "test-session-secret-that-is-longer-than-32-characters"
ADMIN = AuthUser(email="yusuf.aras@rexven.com", role="admin", rep_id=None, full_name=None)
TODAY = date(2026, 11, 20)
# TL bir yılda %25 değer kaybetti: 1/40 → 1/50
FX = FxTable(
    [
        FinFxRate(date=date(2025, 11, 1), currency="TRY", usd_rate=Decimal("0.025"), source="ecb"),
        FinFxRate(date=date(2026, 11, 20), currency="TRY", usd_rate=Decimal("0.02"), source="ecb"),
        FinFxRate(date=date(2026, 11, 20), currency="EUR", usd_rate=Decimal("1.1"), source="ecb"),
    ]
)
ALL = ["llc", "gmbh", "tr"]
TL = PlanParams(llc_usd=False)  # LLC TL sözleşmesi TL'de kalsın (kural testleri)
OVER = PlanParams(prim_in_raise=False)  # eski kural: prim önce maaşa eklenir, TÜFE onun da üstüne
TL_OVER = TL.model_copy(update={"prim_in_raise": False})


def _line(**kw) -> FinPayroll:
    base = {"person": "A", "unit": "Mentor", "company_id": "llc", "kind": "sozlesme", "currency": "TRY", "amount": Decimal("100000")}
    return FinPayroll(**{**base, **kw})


def _view(lines, plan=CompPlan(), history=()):
    return compass_view(lines, list(history), plan, FX, ALL, TODAY)


def _person(view, name="A"):
    return next(p for p in view["people"] if p["person"] == name)


def test_tr_base_no_seniority_and_proration() -> None:
    view = _view(
        [
            _line(person="Eski", start_date=date(2022, 3, 1)),
            _line(person="Orta", start_date=date(2024, 8, 5)),
            _line(person="Yeni", start_date=date(2026, 7, 9)),
        ],
        CompPlan(params=TL),
    )
    assert view["derived"]["kur_artis"] == pytest.approx(0.25)
    # Kıdem payı yok: kıdemli de yeni de taban TÜFE alır
    assert _person(view, "Eski")["rate"] == pytest.approx(0.30)
    assert _person(view, "Orta")["rate"] == pytest.approx(0.30)
    yeni = _person(view, "Yeni")
    assert yeni["rate"] == pytest.approx(0.15)  # Temmuz girişi: 6/12
    assert any("6/12" in r and "%15" in r for r in yeni["reasons"])
    assert _person(view, "Eski")["kidem"] == "4 yıl 8 ay"


def test_germany_uses_german_base() -> None:
    view = _view([_line(company_id="gmbh", kind="bordro", currency="EUR", amount=Decimal("4100"), basis="brut", start_date=date(2025, 11, 3))])
    p = _person(view)
    assert p["rate"] == pytest.approx(0.04)
    assert p["cost27_usd"] > p["cost_usd"]


def test_fx_paid_tr_resident_keeps_tl_purchasing_power() -> None:
    # Eline geçenin TL karşılığı 2026 ortalamasından 2027 ortalamasına TÜFE kadar
    view = _view([_line(currency="EUR", amount=Decimal("4000"))])
    assert _person(view)["rate_tl"] == pytest.approx(0.30, abs=1e-4)


def test_minimum_wage_plus_usd_package() -> None:
    lines = [
        _line(company_id="tr", kind="bordro", amount=Decimal("28075.50"), meal=Decimal("7260")),
        _line(currency="USD", amount=Decimal("4000")),
    ]
    p = _person(_view(lines))
    asg, usd_line = p["lines"]
    # 2027'de tamamı LLC'den: AŞ bordrosu kapanır, paket tek USD satırı
    assert asg["asgari"] and asg["new_amount"] == 0 and asg["cost27_usd"] == 0
    assert usd_line["new_amount"] == pytest.approx(p["package"]["usd_27"], abs=0.01)
    # Paket: TL alanla aynı ölçü (TL karşılığı TÜFE kadar)
    assert p["rate_tl"] == pytest.approx(0.30, abs=1e-4)
    assert p["rate"] == pytest.approx(p["package"]["usd_27"] / p["package"]["usd_now"] - 1, abs=1e-4)
    assert any(r.startswith("Sözleşmeli, USD paketi") for r in p["reasons"]), p["reasons"]
    assert not any(r.startswith("Asgari ücrete bağlı") for r in p["reasons"])
    assert p["market"]["currency"] == "USD" and p["market"]["own"] == p["package"]["usd_now"]
    # C-Level: öneri yok; elle girilen yüzde paketin tamamına uygulanır
    founder = [x.model_copy(update={"c_level": True}) for x in lines]
    open_ = _person(_view(founder))
    assert open_["open"] and open_["rate"] == pytest.approx(0.0, abs=1e-4)
    assert open_["lines"][0]["new_amount"] == 0 and open_["lines"][1]["new_amount"] == pytest.approx(open_["package"]["usd_now"], abs=0.01)
    decided = _person(_view(founder, CompPlan(people={"A": PersonPlan(pct=0.10)})))
    assert not decided["open"] and decided["rate"] == pytest.approx(0.10, abs=1e-4)


def test_person_decision_overrides_rule() -> None:
    plan = CompPlan(params=TL, people={"A": PersonPlan(pct=0, note="zam yok"), "B": PersonPlan(adj=0.044, note="eşitlik")})
    view = _view([_line(), _line(person="B")], plan)
    a, b = _person(view, "A"), _person(view, "B")
    assert a["rate"] == 0 and a["reasons"][0].startswith("Karar: %0")
    assert b["rate"] == pytest.approx(1.30 * 1.044 - 1)
    assert view["plan_people"]["A"]["pct"] == 0


def test_amount_decision_sets_2027_pay() -> None:
    # Tutar kararı: yüzde kendiliğinden bulunur, listedeki 2027 tutarı yazılanla aynı
    plan = CompPlan(params=TL, people={"A": PersonPlan(amount=120000, note="tutar")})
    a = _person(_view([_line()], plan))
    assert a["pay27"] == {"currency": "TRY", "amount": pytest.approx(120000, abs=1)}
    assert a["rate"] == pytest.approx(0.2, abs=1e-4)
    assert a["reasons"][0].startswith("Karar: tutar 120.000")
    assert _person(_view([_line()], CompPlan(params=TL)))["pay27"]["amount"] == pytest.approx(130000)


def test_usd_peg_table_in_tl() -> None:
    # Dolara bağlanan: listede kural TL'de (%30, Temmuz girişli %15); 2027 TL karşılığı bugünkü maaş × kural
    view = _view([_line(person="Tam", start_date=date(2024, 1, 1)), _line(person="Yeni", start_date=date(2026, 7, 1))])
    tam, yeni = _person(view, "Tam")["table"], _person(view, "Yeni")["table"]
    assert tam["rule"] == pytest.approx(0.30, abs=1e-3) and tam["net_tl"] == pytest.approx(130000, abs=5)
    assert yeni["rule"] == pytest.approx(0.15, abs=1e-3)
    assert any(r.startswith("2027'de maaş dolarla ödenir") for r in _person(view, "Tam")["reasons"])


def test_fold_toggle_by_person() -> None:
    # Prim kararı kişiye özel: KPI birimine de eklenir, varsayılan birimden çıkarılır; fark 2027'ye yazılır
    prim = [{"month": date(2026, 1, 1), "person": n, "kind": "havuz_prim", "currency": "USD", "amount": 200.0} for n in ("M", "S")]
    lines = [_line(person="M", unit="Mentor", company_id="tr", kind="bordro"), _line(person="S", unit="Support", company_id="tr", kind="bordro")]
    base = _view(lines, CompPlan(params=TL_OVER), prim)
    m0, s0 = _person(base, "M"), _person(base, "S")
    assert m0["prim_fold"] is None and m0["fold_can"] and not m0["fold_default"]
    assert s0["prim_fold"] is not None and s0["fold_default"]
    # 10.000 TL prim × 1,30 = 13.000 TL fark
    assert m0["fold_delta"] == pytest.approx(13000, abs=1) and s0["fold_delta"] == pytest.approx(13000, abs=1)
    flipped = _view(lines, CompPlan(params=TL_OVER, people={"M": PersonPlan(fold=True), "S": PersonPlan(fold=False)}), prim)
    m1, s1 = _person(flipped, "M"), _person(flipped, "S")
    assert m1["prim_fold"] is not None and m1["pay27"]["amount"] == pytest.approx(m0["pay27"]["amount"] + 13000, abs=1)
    assert s1["prim_fold"] is None and s1["pay27"]["amount"] == pytest.approx(s0["pay27"]["amount"] - 13000, abs=1)


def test_llc_move_keeps_tl_raise_and_drops_burden() -> None:
    # AŞ bordrosu LLC'ye geçince: eline geçen (net + multinet) dolara bağlanır, TL karşılığı yine %30;
    # dolar artışı %30'dan küçük (kur koruması), işveren yükü kalkar
    line = _line(company_id="tr", kind="bordro", amount=Decimal("100000"), meal=Decimal("7000"), start_date=date(2022, 1, 1))
    stay = _person(_view([line], CompPlan(params=TL)))
    move = _person(_view([line], CompPlan(params=TL, people={"A": PersonPlan(llc=True)})))
    assert stay["llc_can"] and stay["llc_alt"]["pay27"]["currency"] == "USD"
    assert move["pay27"]["currency"] == "USD" and move["table"]["net_tl"] == pytest.approx(107000 * 1.30, rel=1e-3)
    assert move["table"]["total"] == pytest.approx(0.30, abs=1e-3)
    usd_raise = move["lines"][0]["rate"]
    assert 0 < usd_raise < 0.30
    assert move["cost27_usd"] < stay["cost27_usd"]
    assert move["llc_alt"]["cost27_usd"] == pytest.approx(stay["cost27_usd"])


def test_severance_now() -> None:
    # 4 yıl 10 ay, brüt + multinet tavanı aşar → tavan × yıl; 1 yıldan az → hak yok; LLC → yok
    old = _line(company_id="tr", kind="bordro", amount=Decimal("100000"), meal=Decimal("7000"), start_date=date(2022, 1, 20))
    sev = _person(_view([old]))["severance"]
    assert sev["capped"] == pytest.approx(payroll.TR.kidem_tavan) and sev["years"] == pytest.approx(4.83, abs=0.01)
    assert sev["amount"] == pytest.approx(sev["capped"] * sev["years"], rel=1e-3)
    new = _line(company_id="tr", kind="bordro", amount=Decimal("40000"), start_date=date(2026, 3, 1))
    assert _person(_view([new]))["severance"]["amount"] == 0
    assert _person(_view([_line()]))["severance"] is None


def test_advice_fold_and_llc() -> None:
    # Pusula önerisi: prim katılınca artış maaş + prime göre; LLC tasarrufu kıdemi kısa sürede çıkarıyorsa önerilir
    prim = [{"month": date(2026, 1, 1), "person": "A", "kind": "havuz_prim", "currency": "USD", "amount": 200.0}]
    line = _line(unit="Yazılım", company_id="tr", kind="bordro", amount=Decimal("133000"), meal=Decimal("7000"), start_date=date(2025, 6, 1))
    a = _person(_view([line], CompPlan(params=TL), prim))["advice"]
    assert a["headline"].startswith("Öneri: primi maaşa kat, LLC'ye geçir")
    assert "maaşa göre %30" in a["headline"]
    parts = next(i["text"] for i in a["items"] if i["text"].startswith("Zammın parçaları"))
    assert "prim maaşa katılır" in parts and "bizim zammımız" in parts
    tones = [x["tone"] for x in a["items"]]
    assert tones[:4] == ["info", "info", "good", "warn"]  # prim, zammın parçaları, LLC, dikkat
    assert "kendini öder" in a["items"][2]["text"] and "Bağ-Kur" in a["items"][3]["text"]
    # KPI birimi: prim ayrı; LLC'li TL sözleşmesi: LLC önerisi yok
    k = _person(_view([_line(unit="Mentor")], CompPlan(params=TL), [{**prim[0]}]))["advice"]
    assert k["items"][0]["text"].startswith("Prim 2027'de KPI'ya bağlı") and "LLC" not in k["headline"]


def test_high_earner_rule_and_advice() -> None:
    # Piyasanın %30+ üstündeki (Yazılım ort. 95.000): varsayılan tam TÜFE + öneride yarım zam; kuralla yarısı uygulanır
    line = _line(unit="Yazılım", company_id="tr", kind="bordro", amount=Decimal("150000"), start_date=date(2023, 1, 1))
    full = _person(_view([line], CompPlan(params=TL)))
    assert full["rate"] == pytest.approx(0.30) and full["high_share"] == 1.0
    text = next(i["text"] for i in full["advice"]["items"] if "zammımız yarı" in i["text"])
    assert "ek zam −%11,5" in text and "TÜFE'den az zam" in full["advice"]["headline"]
    half = _person(_view([line], CompPlan(params=TL.model_copy(update={"high_share": 0.5}))))
    assert half["rate"] == pytest.approx(0.15) and any("kuralın %50'i" in r for r in half["reasons"])
    # Piyasaya yakın olan etkilenmez
    near = _person(_view([_line(unit="Yazılım", company_id="tr", kind="bordro", amount=Decimal("90000"))], CompPlan(params=TL.model_copy(update={"high_share": 0.5}))))
    assert near["rate"] == pytest.approx(0.30)


def test_prim_part_of_raise() -> None:
    # Varsayılan: prim 2027'de maaşa katılınca zammın parçası; hedef maaşa %30, kalan bizim zammımız
    prim = [{"month": date(2026, 1, 1), "person": n, "kind": "havuz_prim", "currency": "USD", "amount": v} for n, v in (("A", 200.0), ("B", 800.0))]
    lines = [_line(person="A", unit="Support", company_id="tr", kind="bordro"), _line(person="B", unit="Support", company_id="tr", kind="bordro")]
    view = _view(lines, CompPlan(params=TL), prim)
    a, b = _person(view, "A"), _person(view, "B")
    # A: 100.000 + 10.000 prim → hedef 130.000 (prim 10 puanı karşılar, 20 puan bizim)
    assert a["pay27"]["amount"] == pytest.approx(130000, abs=1) and a["prim_fold"]["share"] == pytest.approx(0.10)
    parts = next(i["text"] for i in a["advice"]["items"] if i["text"].startswith("Zammın parçaları"))
    assert "prim maaşa katılır +%10" in parts and "bizim zammımız +%18,2" in parts
    # B: prim (40.000) hedefi aşar → maaş + prim korunur, ek zam yok
    assert b["pay27"]["amount"] == pytest.approx(140000, abs=1)
    assert "bizim zammımız gerekmez" in next(i["text"] for i in b["advice"]["items"] if i["text"].startswith("Zammın parçaları"))


def test_usd_peg_parts_show_fx() -> None:
    # Dolara bağlanan: zammın bir kısmı kur; dolar artışı + kur = TL'de %30
    p = _person(_view([_line(start_date=date(2024, 1, 1))]))
    parts = next(i["text"] for i in p["advice"]["items"] if i["text"].startswith("Zammın parçaları"))
    assert "dolara bağlanınca kur +" in parts and "bizim zammımız +" in parts


def test_germany_raise_on_gross_even_if_net_entered() -> None:
    # Almanya: net girilmiş satırda da zam brüte uygulanır; net formülden, artan oranlı vergi yüzünden daha az artar
    net_line = _line(company_id="gmbh", kind="bordro", currency="EUR", amount=Decimal("3000"), basis="net", start_date=date(2023, 1, 1))
    gross_line = _line(person="B", company_id="gmbh", kind="bordro", currency="EUR", amount=Decimal("4100"), basis="brut", start_date=date(2023, 1, 1))
    view = _view([net_line, gross_line])
    a, b = _person(view), _person(view, "B")
    for x in (a, b):
        ln = x["lines"][0]
        assert ln["new_gross"] == pytest.approx(ln["gross"] * 1.04, rel=1e-3)
        assert ln["new_net"] / ln["net"] - 1 < 0.04
        assert x["rate"] == pytest.approx(0.04, abs=1e-3)
        assert any(i["text"].startswith("Zam brüte uygulanır") for i in x["advice"]["items"])


def test_gross_amount_decision() -> None:
    # Ayarla'da brüt tutar: TR bordroda yüzde brüt hedefe göre bulunur, net de ona göre yazılır
    line = _line(company_id="tr", kind="bordro", amount=Decimal("60000"))
    base = _person(_view([line], CompPlan(params=TL)))
    assert base["gross27"]["amount"] > base["pay27"]["amount"]
    plan = CompPlan(params=TL, people={"A": PersonPlan(amount=110000, basis="brut")})
    a = _person(_view([line], plan))
    assert a["gross27"] == {"currency": "TRY", "amount": pytest.approx(110000, abs=1)}
    assert a["pay27"]["amount"] < 110000
    assert a["reasons"][0].startswith("Karar: brüt tutar 110.000")
    # Sözleşmede brüt = net
    c = _person(_view([_line()], CompPlan(params=TL, people={"A": PersonPlan(amount=120000, basis="brut")})))
    assert c["pay27"]["amount"] == pytest.approx(120000, abs=1)


def test_tr_gross_line_counts_net() -> None:
    # Brüt girilmiş TR bordrosu: listede eline geçen (net) yazılır, brüt değil
    gross = _line(company_id="tr", kind="bordro", basis="brut", amount=Decimal("80000"))
    a = _person(_view([gross], CompPlan(params=TL)))
    assert a["table"]["now_net"] < 80000
    assert a["pay27"]["amount"] < a["gross27"]["amount"]


def test_minimum_wage_only_person_gets_prim_and_table() -> None:
    # Tek satırı asgari ücret olan Türkiye'dedir: prim maaşa eklenir, ek zam uygulanır, tablo dolar
    prim = [{"month": date(2026, 1, 1), "person": "N", "kind": "havuz_prim", "currency": "USD", "amount": 40.0}]
    line = _line(person="N", unit="Operasyon", company_id="tr", kind="bordro", amount=Decimal("28075.50"), meal=Decimal("7260"))
    plan = CompPlan(params=TL, people={"N": PersonPlan(adj=0.05)})
    n = _person(_view([line], plan, prim), "N")
    assert not n["germany"] and n["prim_fold"] is not None
    t = n["table"]
    assert t["now_net"] == pytest.approx(35335.5) and t["prim"] == pytest.approx(2000) and t["folded"]
    assert t["base"] == pytest.approx(37335.5) and t["adj"] == 0.05
    assert not any("Asgari" in x for x in n["reasons"])


def test_seniority_flag_same_unit_only() -> None:
    view = _view(
        [
            _line(person="Kıdemli", start_date=date(2022, 5, 2), amount=Decimal("70000")),
            _line(person="Yeni", start_date=date(2025, 6, 7), amount=Decimal("84000")),
            _line(person="Başka", unit="Yazılım", start_date=date(2026, 1, 1), amount=Decimal("150000")),
        ]
    )
    assert _person(view, "Kıdemli")["flags"] == ["Daha kıdemsiz Yeni (1 yıl 5 ay) %20 daha fazla alıyor"]
    assert "flags" not in _person(view, "Yeni")


def test_company_rows_and_totals_agree() -> None:
    view = _view(
        [
            _line(company_id="tr", kind="bordro", amount=Decimal("28075.50")),
            _line(currency="USD", amount=Decimal("2000")),
            _line(person="B", company_id="gmbh", kind="bordro", currency="EUR", amount=Decimal("4000")),
        ]
    )
    by = {c["company_id"]: c for c in view["companies"]}
    assert by["llc"]["headcount"] == 1 and by["tr"]["headcount"] == 1 and by["gmbh"]["headcount"] == 1
    assert sum(c["cost_usd"] for c in view["companies"]) == pytest.approx(view["totals"]["cost_usd"], abs=0.05)
    assert sum(c["cost27_usd"] for c in view["companies"]) == pytest.approx(view["totals"]["cost27_usd"], abs=0.05)
    assert _view([_line()], history=()) and compass_view([_line()], [], CompPlan(), FX, ["gmbh"], TODAY)["people"] == []


def test_history_quarters_prim_and_2026_raise() -> None:
    rows = [
        {"month": date(2025, m, 1), "person": None, "kind": k, "currency": "USD", "amount": v}
        for m in (10, 11, 12)
        for k, v in (("kar", 50000.0), ("donation", 3000.0))
    ] + [
        {"month": date(2025, 12, 1), "person": "A", "kind": "havuz_prim", "currency": "USD", "amount": 300.0},
        {"month": date(2026, 1, 1), "person": "A", "kind": "satis_prim", "currency": "TRY", "amount": 10000.0},
        {"month": date(2025, 12, 1), "person": "A", "kind": "paket", "currency": "TRY", "amount": 50000.0},
        {"month": date(2026, 1, 1), "person": "A", "kind": "paket", "currency": "TRY", "amount": 70000.0},
    ]
    h = history_view(rows, FX)
    q4 = h["quarters"][0]
    assert (q4["quarter"], q4["kar_usd"], q4["prim_usd"], q4["donation_usd"]) == ("Q4 2025", 150000, 300, 9000)
    assert h["quarters"][1]["satis_prim_usd"] == pytest.approx(250)  # Ocak 2026 kuru 1/40
    assert h["raise_2026"]["A"]["rate"] == pytest.approx(0.4)
    assert h["prim_2026"]["A"] == pytest.approx(250)
    view = _view([_line()], history=rows)
    assert view["history"]["q4_2025"]["prim_usd"] == 300
    assert _person(view)["raise_2026"]["rate"] == pytest.approx(0.4)


def test_prim_policy_fold_usd_and_market() -> None:
    prim = [
        {"month": date(2026, m, 1), "person": n, "kind": "havuz_prim", "currency": "USD", "amount": v}
        for m in (1, 2)
        for n, v in (("Destek", 200.0), ("Yazılımcı", 200.0), ("Mentor", 500.0), ("Kurucu", 500.0), ("Alman", 300.0))
    ]
    lines = [
        _line(person="Destek", unit="Support", amount=Decimal("50000")),  # LLC TL → USD
        _line(person="Yazılımcı", unit="Yazılım", company_id="tr", kind="bordro", amount=Decimal("100000")),
        _line(person="Mentor", unit="Mentor", amount=Decimal("84000")),
        _line(person="Kurucu", unit="C-Level", c_level=True, currency="USD", amount=Decimal("4000")),
        _line(person="Alman", unit="Support", company_id="gmbh", kind="bordro", currency="EUR", amount=Decimal("4100"), basis="brut"),
    ]
    view = _view(lines, CompPlan(params=OVER), prim)
    step = 1 / view["derived"]["usdtry_27"] / 0.02  # TL → USD 2027 kuru, bugün 1/50
    d, y, m, k, a = (_person(view, n) for n in ("Destek", "Yazılımcı", "Mentor", "Kurucu", "Alman"))

    # LLC TL'li USD'ye bağlanır; prim (200 / 1000 = %20) maaşa eklenir, kural (USD) üstüne
    assert d["lines"][0]["new_currency"] == "USD" and d["converted"]
    assert d["prim_fold"]["rule"] == pytest.approx(1.30 * step - 1, abs=1e-4)
    assert d["prim_fold"]["share"] == pytest.approx(0.20)
    assert d["lines"][0]["new_amount"] == pytest.approx(1200 * 1.30 * step, abs=0.05)
    # Liste TL'de yürür: taban 50.000 + 10.000 prim, kural %30, 2027 TL karşılığı = taban × 1,30
    t = d["table"]
    assert t["base_currency"] == "TRY" and t["base"] == pytest.approx(60000, abs=0.5) and t["folded"]
    assert t["rule"] == pytest.approx(0.30, abs=1e-3) and t["net_tl"] == pytest.approx(78000, abs=5)
    # AŞ bordrosu: 100.000 + %10 prim = 110.000 taban, üstüne %30
    assert y["prim_fold"]["share"] == pytest.approx(0.10) and y["rate"] == pytest.approx(1.10 * 1.30 - 1)
    assert y["lines"][0]["new_currency"] == "TRY" and y["table"]["rule"] == pytest.approx(0.30, abs=1e-4)
    # Mentor KPI primi alır, C-Level yıl sonu; ikisine de katılmaz
    assert m["prim_policy"] == "kpi" and m["prim_fold"] is None and m["lines"][0]["new_currency"] == "USD"
    assert k["prim_policy"] == "yil_sonu" and k["prim_fold"] is None and k["market"]["title"] == "Genel müdür / yönetici ortak"
    # C-Level: öneri yok, zam elle; son 12 ay prim ortalaması referans
    assert k["open"] and k["rate"] == 0 and k["prim_12m_usd"] == 500 and k["reasons"][0].startswith("Zam elle")
    # Almanya: yalnız Almanya tabanı, prim maaşa katılmaz
    assert a["prim_fold"] is None and a["rate"] == pytest.approx(0.04) and a["lines"][0]["new_currency"] == "EUR"
    # Piyasa: ülkesinin ortalamasına göre
    assert y["market"]["label"] == "denk" and y["market"]["country"] == "tr"
    assert a["market"]["country"] == "de" and d["market"]["ratio"] == pytest.approx(50000 / 48000, abs=1e-3)
    # Oranlı yeni giriş dolara geçince bugünkü dolar karşılığının altına inmez
    late = _person(_view([_line(person="Yeni", unit="Satış", start_date=date(2026, 11, 3))]), "Yeni")
    assert late["lines"][0]["new_amount"] == pytest.approx(2000, abs=0.01)


def test_bagkur_ends_equalized_base_and_2026_cost() -> None:
    prim = [{"month": date(2026, 1, 1), "person": n, "kind": "havuz_prim", "currency": "USD", "amount": 300.0} for n in ("F", "R")]
    lines = [
        _line(person="F", unit="Support", amount=Decimal("70000")),
        _line(person="F", unit="Support", amount=Decimal("10899.90"), label="Bağ-Kur"),
        _line(person="R", unit="Support", amount=Decimal("84000")),
    ]
    # Ek zam (maaş + prim) tabanına uygulanır: prim 300 $ = 15.000 TL (1/50)
    plan = CompPlan(params=OVER, people={"F": PersonPlan(adj=(84000 + 15000) / (70000 + 15000) - 1, note="eşitlik")})
    view = _view(lines, plan, prim)
    f, r = _person(view, "F"), _person(view, "R")
    assert f["lines"][1]["new_amount"] == 0 and any("Bağ-Kur" in x for x in f["reasons"])
    # Eşitlenen taban üzerinden aynı kural ve prim payı → aynı dolar maaşı
    assert f["lines"][0]["new_amount"] == pytest.approx(r["lines"][0]["new_amount"], abs=0.01)
    assert f["cost27_usd"] == pytest.approx(r["cost27_usd"], abs=0.01)
    # 2026 ortalaması: her ay o ayın kuruyla (Kasım 2025 → 1/40, 20 Kasım 2026 → 1/50)
    t = _view([_line(amount=Decimal("100000"))])["totals"]
    assert 2000 < t["cost26_avg_usd"] < 2500 and t["cost26_by_company"]["llc"] == t["cost26_avg_usd"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("PUSULA_SESSION_SECRET", SECRET)
    monkeypatch.setenv("DATABASE_URL_POOLED", "postgres://test")
    monkeypatch.delenv("PUSULA_FINANCE_EMAILS", raising=False)
    monkeypatch.setattr(web_finance, "connect", lambda: nullcontext(object()))
    monkeypatch.setattr(compass, "ensure_schema", lambda conn: None)
    monkeypatch.setattr(payroll, "ensure_schema", lambda conn: None)
    saved: list = []
    monkeypatch.setattr(compass, "save_plan", lambda conn, plan: saved.append(plan))
    monkeypatch.setattr(web_finance.store, "load_companies", lambda conn: [])
    monkeypatch.setattr(web_finance, "_scope", lambda company, companies: ALL)
    monkeypatch.setattr(payroll, "load_payroll", lambda conn, on=None: [_line()])
    monkeypatch.setattr(compass, "load_history", lambda conn: [])
    monkeypatch.setattr(compass, "load_plan", lambda conn: CompPlan())
    monkeypatch.setattr(compass, "load_approval", lambda conn: None)
    monkeypatch.setattr(web_finance, "load_fx", lambda conn, since=None: FX)
    monkeypatch.setattr(kpi, "load_sales", lambda conn, people, since, until: [])
    monkeypatch.setattr(kpi, "mentor_baseline", lambda conn, mentors: {"mentors": mentors})
    c = TestClient(app)
    c.cookies.set("pusula_session", encode_session(ADMIN))
    c.saved = saved
    return c


def test_api_view_and_plan_validation(client) -> None:
    body = client.get("/api/finance/compass").json()
    assert body["year"] == 2027 and body["people"][0]["person"] == "A"
    assert body["kpi"]["mentor"] == {"mentors": ["A"]} and body["people"][0]["market"]["title"]
    ok = {"params": {"tr": 0.3, "de": 0.04, "kidem_step": 0.01}, "people": {"A": {"pct": 0, "note": "x"}}}
    assert client.put("/api/finance/compass/plan", json=ok).json() == {"ok": True}
    assert client.saved[0].people["A"].pct == 0
    assert client.put("/api/finance/compass/plan", json={"params": {"tr": 5}}).status_code == 422


def test_market_includes_multinet() -> None:
    line = _line(unit="Satış", company_id="tr", kind="bordro", amount=Decimal("32740"), meal=Decimal("7260"))
    m = compass.market_view("Satış", False, [line], FX)
    assert m["own"] == 40000 and m["title"] == "Satış temsilcisi (telesatış)"


def test_market_c_level_germany() -> None:
    from pusula.finance.compass import market_view

    line = FinPayroll(person="C", unit="C-Level", c_level=True, company_id="gmbh", kind="bordro", currency="EUR", amount=Decimal("6583"), basis="brut")
    m = market_view("C-Level", True, [line], {})
    assert m["country"] == "de" and m["label"] == "denk" and m["title"].startswith("Geschäftsführer")


def test_germany_shows_gross_and_tl_raise_is_comparable() -> None:
    view = _view(
        [
            _line(person="DE", company_id="gmbh", kind="bordro", currency="EUR", amount=Decimal("4000"), basis="net"),
            _line(person="TL", start_date=date(2022, 3, 1)),
            _line(person="USD", currency="USD", amount=Decimal("2000"), start_date=date(2022, 3, 1)),
        ],
        CompPlan(params=TL),
    )
    de = _person(view, "DE")
    assert de["lines"][0]["brut"] > 4000 and de["lines"][0]["new_brut"] == pytest.approx(de["lines"][0]["brut"] * 1.04, rel=0.02)
    assert de["rate_tl"] is None
    # TL alan: TL artışı = kural; dövizle alan: TL karşılığı 2026 ortalamasından 2027 ortalamasına
    assert _person(view, "TL")["rate_tl"] == pytest.approx(0.30)
    assert _person(view, "USD")["rate_tl"] is not None
