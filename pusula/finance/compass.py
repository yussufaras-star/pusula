"""Maaş ve prim pusulası: maaş belirlerken yol gösteren çalışma ekranı.

Maaşları takip etmez; 2027 zammını kurallarla önerir ve gerekçesini yazar.

Kurallar (yıl bazlı, 1 Ocak'ta yürürlüğe girer):
- Ülke tabanı: Türkiye'de yaşayan (AŞ bordrosu, LLC TL sözleşmesi) beklenen
  TÜFE kadar; Almanya'da yaşayan (GmbH) Almanya artışı kadar.
- Türkiye'de yaşayıp döviz alanın artışı, eline geçenin TL karşılığı 2026
  ortalamasından 2027 ortalamasına TÜFE kadar büyüyecek şekilde (TL alanla aynı ölçü).
- Almanya'da yaşayan: yalnız Almanya tabanı; oranlama ve prim katma yok.
- C-Level: kural önerisi yok, zam elle girilir; son 12 ay prim ortalaması referans.
- Asgari ücrete bağlı satırlar (asgari ücretli bordro, Bağ-Kur) yasal artışı alır.
- AŞ asgari ücret + döviz paketi (kurucular, Erkam): sözleşmeli gibi, USD paketi
  olarak değerlendirilir. Paket döviz kuralıyla büyür; 2027'de tamamı LLC'den ödenir,
  AŞ'deki asgari ücret bordrosu kapanır (LLC + AŞ ikili ödeme yok).
- Kıdem payı yok; 2026'da girenlerin taban artışı çalışılan aya oranlanır (maaşları
  giriş ayının fiyatlarıyla kuruldu).
- Kişiye özel karar (zam yok, eşitlik düzeltmesi) kuralı geçersiz kılar.
- Prim (2027): satış ve mentorlar KPI primi alır; C-Level aylık prim almaz (yıl sonu
  toplu prim); kalanın 2026 aylık ortalama primi önce maaşa eklenir, kural zammı ve
  kişiye özel ek zam bunun üstüne uygulanır.
- LLC'den TL karşılığı alanlar USD'ye bağlanır: dolar maaşı, yıl ortalamasında TL
  karşılığı kuralın TL artışına eşit olacak şekilde (2027 ortası beklenen kurla).
- Piyasa: bugünkü maaş, pozisyonun yaşanan ülkedeki ortalamasına göre.

Geçmiş (fin_comp_history) prim tablosundan aylık yüklenir: Rexven kârı, havuz,
donation (şirket geneli); kişi başı havuz primi (USD), satış primi ve maaş +
multinet paketi (TL).
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date
from typing import Annotated, Any, Literal

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from pusula.finance.fx import FxTable
from pusula.finance.payroll import TR, FinPayroll, _net_to_brut, de_brut_to_net, de_net_to_brut, line_cost, tr_brut_to_net

PLAN_YEAR = 2027
# Prim geçmişinin başı: TL tutarlar o ayın kuruyla çevrilir
FX_SINCE = date(2025, 6, 1)
ASGARI_NET_2026 = 28075.50

PrimPolicy = Literal["kpi", "maas", "yil_sonu"]
HistoryKind = Literal["kar", "havuz", "donation", "havuz_prim", "satis_prim", "paket"]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fin_comp_history (
    id        bigserial PRIMARY KEY,
    month     date NOT NULL CHECK (extract(day FROM month) = 1),
    person    text,
    kind      text NOT NULL CHECK (kind IN ('kar', 'havuz', 'donation', 'havuz_prim', 'satis_prim', 'paket')),
    currency  text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    amount    numeric(18, 2) NOT NULL
);
CREATE INDEX IF NOT EXISTS fin_comp_history_month ON fin_comp_history (month);
ALTER TABLE fin_comp_history ENABLE ROW LEVEL SECURITY;
CREATE TABLE IF NOT EXISTS fin_comp_plan (
    year        integer PRIMARY KEY,
    params      jsonb NOT NULL DEFAULT '{}',
    people      jsonb NOT NULL DEFAULT '{}',
    updated_at  timestamptz NOT NULL DEFAULT now(),
    approved_at timestamptz,
    approved_by text
);
ALTER TABLE fin_comp_plan ENABLE ROW LEVEL SECURITY;
"""

Rate = Annotated[float, Field(ge=-0.5, le=2)]


class PlanParams(BaseModel):
    """Zam kuralları. None: veriden türetilir."""

    tr: Rate = 0.30  # 2026 TÜFE beklentisi (kesin rakam 3 Ocak)
    de: Rate = 0.04  # Almanya: enflasyon (%2,8) + ~1 puan reel
    asgari: Rate | None = None  # 2027 asgari ücret artışı; None → tr
    c_level_usd: Rate | None = None  # kurucuların döviz paketi; None → alım gücü kuralı
    kur_artis: Rate | None = None  # yıllık TL değer kaybı; None → son 12 ay
    # 2027 prim düzeni: bu birimler KPI primi alır; C-Level yıl sonu toplu prim; kalanın
    # 2026 primi maaşa eklenir, zam üstüne
    kpi_units: list[Annotated[str, Field(max_length=60)]] = ["Satış", "Mentor"]
    llc_usd: bool = True  # LLC'den TL karşılığı alanlar USD'ye bağlanır
    bagkur_end: bool = True  # şirket 2027'de kimsenin Bağ-Kur'unu ödemez
    # Piyasanın belirgin üstündekiler kuralın bir kısmını alır (piyasa da TÜFE kadar artar, yine üstte kalırlar)
    high_ratio: Annotated[float, Field(ge=1, le=3)] = 1.3  # piyasa ortalamasının bu katı ve üstü
    high_share: Annotated[float, Field(ge=0, le=1)] = 1.0  # kuralın ne kadarı (1 = tamamı)
    # Prim 2027'de maaşa katılınca zammın parçası sayılır: hedef maaşa TÜFE, prim bunu karşılıyorsa ek zam yok
    # (False: prim önce maaşa eklenir, TÜFE onun da üstüne)
    prim_in_raise: bool = True


class PersonPlan(BaseModel):
    pct: Rate | None = None  # sabit toplam artış (ör. 0 = zam yok)
    adj: Annotated[float, Field(ge=-0.5, le=1)] = 0.0  # ek düzeltme (eşitlik, telafi)
    # 2027 aylık tutar (listede yazılan para biriminde: TR net multinet dahil, Almanya brüt, paket USD);
    # pct bundan türetilir
    amount: Annotated[float, Field(gt=0)] | None = None
    basis: Literal["net", "brut"] = "net"  # tutar net mi brüt mü (brüt: bordroda vergi öncesi, multinet hariç)
    fold: bool | None = None  # 2026 primi maaşa eklensin mi; None → birim kuralı (KPI birimleri ve C-Level hariç)
    llc: bool = False  # TL maaşı (AŞ bordrosu / TL sözleşme) 2027'de LLC'den dolarla ödensin
    note: Annotated[str, Field(max_length=300)] = ""


class CompPlan(BaseModel):
    params: PlanParams = PlanParams()
    people: dict[str, PersonPlan] = {}


def ensure_schema(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT to_regclass('fin_comp_plan')").fetchone()
    if row is None or row[0] is None:
        conn.execute(SCHEMA_SQL)
        return
    # Geçiş: plan onayı (fazla nakit yedeği onaylı planı kullanır)
    has = conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'fin_comp_plan' AND column_name = 'approved_at'"
    ).fetchone()
    if has is None:
        conn.execute(
            "ALTER TABLE fin_comp_plan ADD COLUMN IF NOT EXISTS approved_at timestamptz, "
            "ADD COLUMN IF NOT EXISTS approved_by text"
        )


def load_approval(conn: psycopg.Connection, year: int = PLAN_YEAR) -> dict[str, Any] | None:
    """Planın onayı: kim, ne zaman; plan onaydan sonra değiştiyse changed. Onaysızsa None."""
    row = conn.execute(
        "SELECT approved_at, approved_by, updated_at FROM fin_comp_plan WHERE year = %s AND approved_at IS NOT NULL",
        (year,),
    ).fetchone()
    if row is None:
        return None
    return {"at": row[0], "by": row[1], "changed": row[2] is not None and row[2] > row[0]}


def set_approval(conn: psycopg.Connection, by: str | None, year: int = PLAN_YEAR) -> None:
    """Planı onaylar (by) ya da onayı kaldırır (None). Plan satırı yoksa varsayılanla açılır."""
    conn.execute(
        """INSERT INTO fin_comp_plan (year, approved_at, approved_by) VALUES (%s, CASE WHEN %s::text IS NULL THEN NULL ELSE now() END, %s)
           ON CONFLICT (year) DO UPDATE SET approved_at = EXCLUDED.approved_at, approved_by = EXCLUDED.approved_by""",
        (year, by, by),
    )


def load_plan(conn: psycopg.Connection, year: int = PLAN_YEAR) -> CompPlan:
    row = conn.execute("SELECT params, people FROM fin_comp_plan WHERE year = %s", (year,)).fetchone()
    return CompPlan(params=row[0], people=row[1]) if row else CompPlan()


def save_plan(conn: psycopg.Connection, plan: CompPlan, year: int = PLAN_YEAR) -> None:
    conn.execute(
        """INSERT INTO fin_comp_plan (year, params, people) VALUES (%s, %s, %s)
           ON CONFLICT (year) DO UPDATE SET params = EXCLUDED.params, people = EXCLUDED.people, updated_at = now()""",
        (year, Jsonb(plan.params.model_dump()), Jsonb({k: v.model_dump() for k, v in plan.people.items()})),
    )


def load_history(conn: psycopg.Connection) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT month, person, kind, currency, amount FROM fin_comp_history ORDER BY month, person")
        return [{**r, "amount": float(r["amount"])} for r in cur.fetchall()]


# --- yardımcılar -----------------------------------------------------------------------


def _months_between(start: date, end: date) -> int:
    """Tam ay; ayın 15'inden sonra girilen ay sayılmaz."""
    months = (end.year - start.year) * 12 + end.month - start.month - (1 if start.day > 15 else 0)
    return max(months, 0)


def kidem_years(start: date | None, on: date) -> int:
    return _months_between(start, on) // 12 if start else 0


def kidem_label(start: date | None, on: date) -> str:
    if not start:
        return "—"
    m = _months_between(start, on)
    years, months = divmod(m, 12)
    if years and months:
        return f"{years} yıl {months} ay"
    return f"{years} yıl" if years else f"{months} ay"


def quarter(month: date) -> str:
    return f"Q{(month.month - 1) // 3 + 1} {month.year}"


def _pct(v: float) -> str:
    return f"%{round(v * 100, 1):g}".replace(".", ",")


def _is_bagkur(line: FinPayroll) -> bool:
    return (line.label or "").lower().startswith("bağ-kur")


def _is_asgari(line: FinPayroll) -> bool:
    if _is_bagkur(line):
        return True
    return line.kind == "bordro" and line.company_id == "tr" and float(line.amount) <= ASGARI_NET_2026 * 1.02


# --- 2027 önerisi ----------------------------------------------------------------------


def _usd(fx: FxTable, currency: str) -> float:
    rate = fx.rate(currency)
    if rate is None:
        fx.missing.add(currency)
        return 0.0
    return float(rate)


def prim_policy(unit: str, c_level: bool, p: PlanParams) -> PrimPolicy:
    if c_level:
        return "yil_sonu"
    return "kpi" if unit in p.kpi_units else "maas"


def _main_index(lines: list[FinPayroll], fx: FxTable) -> int:
    """Primin katılacağı satır: asgari olmayan, USD karşılığı en büyük ödeme."""
    idx = [i for i, x in enumerate(lines) if not _is_asgari(x)] or list(range(len(lines)))
    return max(idx, key=lambda i: float(lines[i].amount) * _usd(fx, lines[i].currency))


def _de_bordro(line: FinPayroll) -> bool:
    return line.company_id == "gmbh" and line.kind == "bordro"


def _movable(line: FinPayroll) -> bool:
    """LLC'ye taşınabilecek TL maaşı: AŞ bordrosu ya da TL sözleşme (asgari ve Bağ-Kur hariç)."""
    return line.company_id == "tr" and line.currency == "TRY" and not _is_asgari(line) and not _is_bagkur(line)


def _take_home(line: FinPayroll) -> float:
    """Eline geçen (net + multinet): LLC'ye taşınınca dolar sözleşmesinin tabanı."""
    return line_cost(line).net + float(line.meal)


def severance(lines: list[FinPayroll], today: date) -> dict[str, Any] | None:
    """Şu an ayrılsa yaklaşık kıdem tazminatı: AŞ bordrosu, her tam yıl ve küsuratı için bir giydirilmiş brüt
    (brüt + multinet), kıdem tavanıyla sınırlı; yalnız damga vergisi kesilir. 1 yılı dolmadıysa hak yok."""
    pay = [x for x in lines if x.company_id == "tr" and x.kind == "bordro" and not _is_bagkur(x)]
    start = min((x.start_date for x in pay if x.start_date), default=None)
    if not pay or start is None:
        return None
    years = (today - start).days / 365.25
    gross = sum(line_cost(x).brut + float(x.meal) for x in pay)
    capped = min(gross, TR.kidem_tavan)
    amount = capped * years if years >= 1 else 0.0
    return {
        "years": round(years, 2),
        "gross": round(gross, 2),
        "capped": round(capped, 2),
        "cap": TR.kidem_tavan,
        "amount": round(amount, 2),
        "net": round(amount * (1 - TR.damga), 2),
    }


def _converts(line: FinPayroll, c_level: bool, p: PlanParams) -> bool:
    """LLC'den TL karşılığı alan Türkiye'deki çalışan 2027'de USD'ye bağlanır."""
    return p.llc_usd and not c_level and line.company_id == "llc" and line.currency == "TRY" and not _is_asgari(line)


def _prim_local(line: FinPayroll, prim_usd: float, fx: FxTable) -> float:
    """2026 aylık primin satırın bugünkü tutarına göre karşılığı (brütte net artış prim kadar)."""
    local = prim_usd / _usd(fx, line.currency) if _usd(fx, line.currency) else 0.0
    if line.kind == "bordro" and line.basis == "brut":
        to_net = de_brut_to_net if line.company_id == "gmbh" else tr_brut_to_net
        amount = float(line.amount)
        return _net_to_brut(to_net(amount) + local, to_net) - amount
    return local


def _try_avg_2026(fx: FxTable, currency: str, start: date | None, today: date) -> float:
    """1 birim paranın 2026'daki aylık ortalama TL karşılığı (girişten bugüne)."""
    if currency == "TRY":
        return 1.0
    first = max(date(PLAN_YEAR - 1, 1, 1), date(start.year, start.month, 1) if start else date.min)
    vals = []
    for m in range(first.month if first.year == PLAN_YEAR - 1 else 1, min(today.month, 12) + 1 if today.year == PLAN_YEAR - 1 else 13):
        day = date(PLAN_YEAR - 1, m, 15)
        cur, tr = fx.rate(currency, day), fx.rate("TRY", day)
        if cur and tr:
            vals.append(float(cur) / float(tr))
    return sum(vals) / len(vals) if vals else 0.0


def pay_now(row: dict[str, Any]) -> dict[str, Any] | None:
    """Bugün eline geçen (TR net multinet dahil, Almanya net, paket USD): tek para biriminde değilse None."""
    if row["package"]:
        return {"currency": "USD", "amount": row["package"]["usd_now"]}
    vals: dict[str, float] = defaultdict(float)
    for x in row["lines"]:
        if x["bagkur"] or not x["amount"]:
            continue
        if x["kind"] == "bordro" and (x["company_id"] == "gmbh" or x["basis"] == "brut"):
            vals[x["currency"]] += x["net"] + (x["meal"] if x["currency"] == "TRY" else 0.0)
        else:
            vals[x["currency"]] += x["amount"] + (x["meal"] if x["currency"] == "TRY" else 0.0)
    if len(vals) != 1:
        return None
    (cur, v), = vals.items()
    return {"currency": cur, "amount": round(v, 2)}


def table_row(row: dict[str, Any], prim_usd: float | None, fx: FxTable, try_usd_27: float = 0.0) -> dict[str, Any] | None:
    """Listenin tek bakışta okunan sütunları: bugün net + prim → 2027 taban (maaş + prim) × kural × ek.

    TL alıp 2027'de dolara bağlanan: hesap TL'de yürür (taban TL, 2027 TL karşılığı beklenen kurla),
    böylece taban × kural × ek = 2027 TL karşılığı; dolar tutarı ayrıca yazılır.
    """
    now, nxt = pay_now(row), row.get("pay27")
    if not now or not nxt:
        return None
    to_now = _usd(fx, now["currency"])
    to_27 = _usd(fx, nxt["currency"])
    peg = now["currency"] == "TRY" and nxt["currency"] != "TRY" and bool(try_usd_27)
    # 2027 tutarının ölçüldüğü para: dolara bağlananda TL (2027 ortası kur), diğerlerinde ödeme parası
    net_tl = round(nxt["amount"] * to_27 / try_usd_27, 2) if peg else None
    calc_cur, calc_to, calc_net = ("TRY", to_now, net_tl) if peg else (nxt["currency"], to_27, nxt["amount"])
    prim_now = prim_usd / to_now if prim_usd and to_now else 0.0
    folded = row["prim_fold"] is not None
    base = now["amount"] * to_now / calc_to if calc_to else 0.0
    if folded and calc_to:
        base += prim_usd / calc_to
    plan = row["plan"]
    decision = plan.get("pct") is not None or plan.get("amount") is not None
    adj = 0.0 if decision or row["open"] else float(plan.get("adj") or 0.0)
    rule = calc_net / base / (1 + adj) - 1 if base else 0.0
    # Toplam zam: 2027 tutarı / bugünkü tutar (aynı parada) — taban × kural × ek ile birebir
    now_calc = now["amount"] * to_now / calc_to if calc_to else 0.0
    return {
        "now_currency": now["currency"],
        "now_net": now["amount"],
        "prim": round(prim_now, 2),
        "currency": nxt["currency"],
        "base_currency": calc_cur,
        "base": round(base, 2),
        "folded": folded,
        "rule": round(rule, 4),
        "adj": adj,
        "decision": decision,
        "net": nxt["amount"],
        "net_tl": net_tl,
        "total": round(calc_net / now_calc - 1, 4) if now_calc else None,
    }


def gross_27(row: dict[str, Any]) -> dict[str, Any] | None:
    """2027 aylık brüt (bordroda vergi öncesi, sözleşmede tutarın kendisi; multinet hariç): tek para biriminde değilse None."""
    if row["package"]:
        return {"currency": "USD", "amount": row["package"]["usd_27"]}
    vals: dict[str, float] = defaultdict(float)
    for x in row["lines"]:
        if x["bagkur"] or not x["new_amount"]:
            continue
        vals[x["new_currency"]] += x["new_gross"]
    if len(vals) != 1:
        return None
    (cur, v), = vals.items()
    return {"currency": cur, "amount": round(v, 2)}


def _tr_gross_27(net: float, asgari: float) -> float:
    """2027 TR brütü: dilimler ve SGK tavanı asgariyle büyür, hesap bu ölçekte doğrusal."""
    k = 1 + asgari
    return _net_to_brut(net / k, tr_brut_to_net) * k


def _tr_net_27(brut: float, asgari: float) -> float:
    k = 1 + asgari
    return tr_brut_to_net(brut / k) * k


def pay_27(row: dict[str, Any]) -> dict[str, Any] | None:
    """Listenin 2027 sütunundaki tutar: tek para biriminde değilse None."""
    if row["package"]:
        return {"currency": "USD", "amount": row["package"]["usd_27"]}
    vals: dict[str, float] = defaultdict(float)
    for x in row["lines"]:
        if x["bagkur"] or not x["new_amount"]:
            continue
        if x["new_net"] is not None and x["kind"] == "bordro":
            vals[x["new_currency"]] += x["new_net"]
        else:
            vals[x["new_currency"]] += x["new_amount"] + (x["new_meal"] if x["new_currency"] == "TRY" else 0.0)
    if len(vals) != 1:
        return None
    (cur, v), = vals.items()
    return {"currency": cur, "amount": round(v, 2)}


def plan_person(
    person: str,
    lines: list[FinPayroll],
    plan: CompPlan,
    fx: FxTable,
    kur_artis: float,
    try_usd_27: float,
    today: date,
    prim_usd: float = 0.0,
) -> dict[str, Any]:
    own = plan.people.get(person, PersonPlan())
    args = (fx, kur_artis, try_usd_27, today, prim_usd)
    if own.amount is None:
        row = _plan_person(person, lines, plan, *args)
        row["pay27"], row["gross27"] = pay_27(row), gross_27(row)
        row["fold_delta"] = None
        if row["fold_can"] and row["pay27"]:
            # Prim eklenirse / çıkarılırsa 2027 maaşı ne kadar değişir (ödeme para biriminde)
            on = row["prim_fold"] is not None
            flip = plan.model_copy(update={"people": {**plan.people, person: own.model_copy(update={"fold": not on})}})
            alt = pay_27(_plan_person(person, lines, flip, *args))
            if alt and alt["currency"] == row["pay27"]["currency"]:
                row["fold_delta"] = round(abs(row["pay27"]["amount"] - alt["amount"]), 2)
        row["llc_alt"] = None
        if row["llc_can"]:
            # Öbür seçenek: LLC'ye geçerse / AŞ'de kalırsa 2027 maaşı ve şirkete maliyeti
            flip = plan.model_copy(update={"people": {**plan.people, person: own.model_copy(update={"llc": not own.llc})}})
            alt_row = _plan_person(person, lines, flip, *args)
            alt = pay_27(alt_row)
            to_tl = _usd(fx, alt["currency"]) / try_usd_27 if alt and alt["currency"] != "TRY" and try_usd_27 else 1.0
            row["llc_alt"] = {
                "pay27": alt,
                "pay27_tl": round(alt["amount"] * to_tl, 2) if alt else None,
                "cost27_usd": alt_row["cost27_usd"],
            }
        return row

    # Tutar kararı: yüzdeyi bul (TR'de net-brüt dilimi, Almanya vergisi doğrusal değil; kiriş yöntemi)
    measure = gross_27 if own.basis == "brut" else pay_27

    def value(pct: float) -> float | None:
        trial = plan.model_copy(update={"people": {**plan.people, person: own.model_copy(update={"pct": pct})}})
        got = measure(_plan_person(person, lines, trial, *args))
        return got["amount"] if got else None

    a, b = 0.0, 0.3
    va, vb = value(a), value(b)
    pct = None
    if va is not None and vb is not None and vb != va:
        for _ in range(8):
            pct = b + (own.amount - vb) * (b - a) / (vb - va)
            vp = value(pct)
            if vp is None or abs(vp - own.amount) < 0.5 or vp == vb:
                break
            a, va, b, vb = b, vb, pct, vp
        vp = value(pct) if pct is not None else None
        if vp is None or abs(vp - own.amount) >= 0.5:
            # Sıçrama (Minijob sınırı vb.): artan fonksiyonda ikiye bölme, hedefi aşmayan en yakın
            lo, hi = -0.5, 3.0
            for _ in range(40):
                mid = (lo + hi) / 2
                vm = value(mid)
                if vm is None:
                    break
                lo, hi = (mid, hi) if vm <= own.amount else (lo, mid)
            pct = lo
    if pct is None:
        row = _plan_person(person, lines, plan, *args)
        row["reasons"].insert(0, "Tutar kararı uygulanamadı: ödeme birden çok para biriminde, yüzde girin")
        row["pay27"], row["gross27"], row["fold_delta"], row["llc_alt"] = pay_27(row), gross_27(row), None, None
        return row
    fixed = plan.model_copy(update={"people": {**plan.people, person: own.model_copy(update={"pct": pct})}})
    row = _plan_person(person, lines, fixed, *args)
    row["plan"] = own.model_dump()
    row["pay27"], row["gross27"], row["fold_delta"], row["llc_alt"] = pay_27(row), gross_27(row), None, None
    hit = measure(row)
    got = hit["amount"] if hit else own.amount
    rate = row["rate_tl"] if row["rate_tl"] is not None else row["rate"]
    text = f"Karar: {'brüt ' if own.basis == 'brut' else ''}tutar {_money(own.amount)} → {_pct(rate)} zam"
    if abs(got - own.amount) >= 1:
        text += f" (tam tutar oluşmuyor, en yakın {_money(got)})"
    row["reasons"][0] = text + (f" — {own.note}" if own.note else "")
    return row


SYMBOL = {"TRY": "₺", "USD": "$", "EUR": "€"}
# Kişinin kendi ödeyeceği en düşük Bağ-Kur (asgari brüt × %29,75, 5 puan teşvikli)
BAGKUR_RATE = 0.2975
# LLC'ye geçiş kıdem tazminatını bu kadar ayda çıkarıyorsa önerilir
LLC_PAYBACK_MONTHS = 12


def _cur(v: float, currency: str) -> str:
    sym = SYMBOL.get(currency, "")
    return f"{sym}{_money(v)}" if sym in ("$", "€") else f"{_money(v)} {sym or currency}"


def advice(row: dict[str, Any], p: PlanParams, fx: FxTable, try_usd_27: float) -> dict[str, Any] | None:
    """Pusula önerisi: kişinin 2027 kararı tek cümlede, altında rakamlı gerekçe ve dikkat edilecekler.

    Prim maaşa katılınca gerçek artış maaş + prime göre ölçülür; LLC'ye geçiş şirketin aylık
    tasarrufu ve AŞ'den çıkışta kıdem tazminatının kaç ayda çıktığıyla tartılır.
    """
    t = row.get("table")
    if not t or row["open"] or t["total"] is None:
        return None
    items: list[dict[str, str]] = []
    acts: list[str] = []
    cur_now, now = t["now_currency"], t["now_net"]
    after = t["net_tl"] if t["net_tl"] is not None else t["net"]
    after_cur = "TRY" if t["net_tl"] is not None else t["currency"]
    paid = f"{_cur(t['net'], t['currency'])} ≈ {_cur(t['net_tl'], 'TRY')}" if t["net_tl"] is not None else _cur(t["net"], t["currency"])

    # 1. Prim: gerçek gelir maaş + prim; katılınca prim garantili maaş olur
    goal = f"2027'de {paid} ({_pct(t['total'])})"
    if t["prim"] and after_cur == cur_now:
        income = now + t["prim"]
        if t["folded"]:
            goal = f"2027'de {paid} (maaşa göre {_pct(t['total'])}, maaş + prime göre {_pct(after / income - 1)})"
            if p.prim_in_raise:
                items.append({"tone": "info", "text": (
                    f"Bugün eline geçen maaş {_cur(now, cur_now)} + ortalama prim {_cur(t['prim'], cur_now)} = {_cur(income, cur_now)}. "
                    f"Prim 2027'de maaşa katılır ve zammın parçası sayılır; ayrıca prim ödenmez.")})
            else:
                items.append({"tone": "info", "text": (
                    f"Bugün eline geçen maaş {_cur(now, cur_now)} + ortalama prim {_cur(t['prim'], cur_now)} = {_cur(income, cur_now)}. "
                    f"Prim maaşa katılınca 2027'de {paid} sabit alır: maaş + prime göre {_pct(after / income - 1)}, "
                    f"yalnız maaşa göre {_pct(t['total'])} artış.")})
            acts.append("primi maaşa kat")
        elif row["prim_policy"] == "kpi":
            items.append({"tone": "info", "text": f"Prim 2027'de KPI'ya bağlı, maaştan ayrı ödenir (2026 ortalaması {_cur(t['prim'], cur_now)} / ay)."})
        elif row["fold_can"] and row.get("fold_delta"):
            items.append({"tone": "info", "text": (
                f"Prim ({_cur(t['prim'], cur_now)} / ay) ayrı kalır; maaş 2027'de {paid} ({_pct(t['total'])}). "
                f"Maaşa katılırsa ayda +{_cur(row['fold_delta'], t['currency'])} daha olur ve prim garantiye döner.")})

    # Almanya: zam brüte, net formülden
    de = [x for x in row["lines"] if x["company_id"] == "gmbh" and x["kind"] == "bordro" and x["gross"]]
    if row["germany"] and de:
        g0, g1 = sum(x["gross"] for x in de), sum(x["new_gross"] for x in de)
        n0 = sum(x["net"] for x in de)
        n1 = sum(x["new_net"] if x["new_net"] is not None else x["new_amount"] for x in de)
        c = de[0]["currency"]
        items.append({"tone": "info", "text": (
            f"Zam brüte uygulanır: brüt {_cur(g0, c)} → {_cur(g1, c)} ({_pct(g1 / g0 - 1)}); "
            f"net {_cur(n0, c)} → {_cur(n1, c)} ({_pct(n1 / n0 - 1)}). Net, Alman gelir vergisi ve sosyal sigorta formülüyle "
            "(vergi sınıfı I, çocuksuz, kilise vergisi yok); gerçek bordroda biraz farklı olabilir.")})

    # Zammın parçaları (TL'de yaşayan): primden, kurdan (dolara bağlanınca), bizim zammımız
    ours = t["rule"]  # bizim zammımız (prim ve kur dışı); parçalar hesaplanamazsa kural
    if not t["decision"] and t["base_currency"] == cur_now and now:
        prim_part = t["base"] / now - 1 if t["folded"] else 0.0
        try_usd_now = _usd(fx, "TRY")
        kur_part = t["net_tl"] * try_usd_now / t["net"] - 1 if t["net_tl"] is not None and t["net"] and try_usd_now else 0.0
        ours = (after / t["base"]) / (1 + kur_part) - 1 if t["base"] else 0.0
        if prim_part or kur_part:
            bits = []
            if prim_part:
                bits.append(f"prim maaşa katılır +{_pct(prim_part)}")
            if kur_part:
                bits.append(f"dolara bağlanınca kur +{_pct(kur_part)} (2027 ortası)")
            bits.append(f"bizim zammımız +{_pct(ours)}" if ours > 0.0005 else "bizim zammımız gerekmez")
            items.append({"tone": "info", "text": f"Zammın parçaları (toplam {_pct(t['total'])}): " + " · ".join(bits) + "."})

    # 2. LLC'ye geçiş: şirket tasarrufu, kıdem tazminatı, geri dönüş süresi
    alt, sev = row.get("llc_alt"), row.get("severance")
    moved = bool(row["plan"].get("llc"))
    try_usd_now = _usd(fx, "TRY")
    sev_usd = (sev["net"] * try_usd_now) if sev and sev["amount"] and try_usd_now else 0.0
    if row["llc_can"] and alt:
        here, there = (alt["cost27_usd"], row["cost27_usd"]) if moved else (row["cost27_usd"], alt["cost27_usd"])
        save = here - there  # AŞ'de kalma maliyeti − LLC maliyeti (aylık USD)
        payback = sev_usd / save if save > 0 else None
        sev_txt = f"; AŞ'den çıkışta kıdem tazminatı ≈ {_cur(sev['net'], 'TRY')} bir kez ödenir" if sev_usd else ""
        pay_txt = f", {max(1, round(payback))} ayda kendini öder" if payback else ""
        if save > 0:
            head = "LLC'ye geçiyor" if moved else "LLC'ye geçerse"
            items.append({"tone": "good", "text": (
                f"{head}: eline geçen aynı, şirkete maliyet {_cur(here, 'USD')} → {_cur(there, 'USD')} / ay "
                f"(yılda {_cur(save * 12, 'USD')} tasarruf){sev_txt}{pay_txt}.")})
            bagkur = TR.asgari_brut * (1 + (p.asgari if p.asgari is not None else p.tr)) * BAGKUR_RATE
            net_save = save - bagkur * try_usd_27
            keep = (f" Bağ-Kur'u maaşına eklenip telafi edilse bile şirket yılda {_cur(net_save * 12, 'USD')} kazanır."
                    if net_save > 0 else " Bağ-Kur telafi edilirse tasarruf kalmaz.")
            items.append({"tone": "warn", "text": (
                f"Dikkat: SGK'lı çalışanlıktan çıkar. Emeklilik ve sağlık primini kendisi öder (en düşük Bağ-Kur ≈ {_cur(bagkur, 'TRY')} / ay), "
                f"gelirinin vergisini kendisi beyan eder; kur riski şirkete geçer.{keep} Kişiyle konuşulmalı, mali müşavire sorulmalı.")})
            if moved or ((payback is None or payback <= LLC_PAYBACK_MONTHS) and net_save > 0):
                acts.append("LLC'ye geçir" if not moved else "LLC'ye geçiyor")

    # 3. Piyasa: çok üstündekine kuralın tamamı şart değil (piyasa da TÜFE kadar artar)
    m = row.get("market")
    if m and m.get("ratio"):
        r = m["ratio"]
        growth = p.de if row["germany"] else p.tr
        where = f"Piyasanın {_pct(r - 1)} üstünde ({m['title']}, ortalama {_cur(m['median'], m['currency'])})"
        if r >= p.high_ratio and row.get("high_share", 1.0) < 1:
            r27 = r * (after / now) / (1 + growth) if now else r
            items.append({"tone": "info", "text": (
                f"{where}: kuralın {_pct(row['high_share'])}'i uygulandı; 2027'de piyasanın ~{_pct(r27 - 1)} üstünde kalır "
                "(piyasa da TÜFE kadar artarsa).")})
            acts.append(f"piyasa üstü, kuralın {_pct(row['high_share'])}'i")
        elif r >= p.high_ratio and not t["decision"] and ours > 0.05:  # zammın çoğu primden / kurdan geliyorsa yarılamak anlamsız
            # Yalnız bizim zammımız yarılanır; prim ve kur parçası olduğu gibi kalır
            half = ours / 2
            k = (1 + half) / (1 + ours)
            half_net = after * k
            r27 = r * (half_net / now) / (1 + growth) if now else r
            save = row["cost27_usd"] * (1 - k) * 12
            adj = k - 1
            items.append({"tone": "info", "text": (
                f"{where}. Bizim zammımız yarı ({_pct(half)}) olsa 2027'de {_cur(half_net, after_cur)} alır, "
                f"piyasanın ~{_pct(r27 - 1)} üstünde kalır (piyasa da TÜFE kadar artarsa); şirkete yılda ≈ {_cur(save, 'USD')} daha az. "
                f"Yalnız ona: ek zam −{_pct(-adj)}; piyasa üstündekilerin hepsine: Kurallar → Piyasa üstündekilere zam.")})
            acts.append("TÜFE'den az zam düşünülebilir")
        elif r >= p.high_ratio:
            items.append({"tone": "info", "text": f"{where}: ek zam gerekmez."})
            acts.append("ek zam yok")
        elif r < 0.85:
            items.append({"tone": "warn", "text": f"Piyasanın {_pct(1 - r)} altında ({m['title']}, ortalama {_cur(m['median'], m['currency'])}): ek zam düşünülebilir, kaybetme riski var."})
            acts.append("ek zam düşün")

    headline = (f"Öneri: {', '.join(acts)}. " if acts else "Öneri: kural yeterli. ") + goal + "."
    return {"headline": headline, "items": items}


def _money(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


def _plan_person(
    person: str,
    lines: list[FinPayroll],
    plan: CompPlan,
    fx: FxTable,
    kur_artis: float,
    try_usd_27: float,
    today: date,
    prim_usd: float = 0.0,
) -> dict[str, Any]:
    p = plan.params
    own = plan.people.get(person, PersonPlan())
    c_level = any(x.c_level for x in lines)
    start = min((x.start_date for x in lines if x.start_date), default=None)
    unit = next((x.unit for x in lines if x.unit), "")
    on = date(PLAN_YEAR, 1, 1)
    asgari = p.asgari if p.asgari is not None else p.tr
    fx_rule = (1 + p.tr) / (1 + kur_artis) - 1  # TR'de yaşayana döviz: TL karşılığı TÜFE kadar
    try_usd_now = _usd(fx, "TRY")
    usd_step = try_usd_27 / try_usd_now if try_usd_now else 1.0  # TL → USD bağlanınca 2027 kuru
    policy = prim_policy(unit, c_level, p)
    # Yalnız asgari ücretli (başka maaş satırı yok) Türkiye'dedir; zam ve prim onun satırına uygulanır
    solo_asgari = all(_is_asgari(x) and not _is_bagkur(x) for x in lines)
    germany = not solo_asgari and all(x.company_id == "gmbh" for x in lines if not _is_asgari(x))

    def adjustable(line: FinPayroll) -> bool:
        return not _is_asgari(line) or (solo_asgari and not _is_bagkur(line))

    # Kişiye özel: TL maaşı 2027'de LLC'den dolarla (AŞ bordrosu / TL sözleşme kapanır)
    llc_can = not germany and not c_level and any(_movable(x) for x in lines)

    def moves(line: FinPayroll) -> bool:
        return llc_can and own.llc and _movable(line)

    def conv_of(line: FinPayroll) -> bool:
        return _converts(line, c_level, p) or moves(line)

    def base_of(line: FinPayroll) -> float:
        return _take_home(line) if moves(line) else float(line.amount)
    # C-Level: kural önerisi yok, zam elle girilir (Ayarla)
    open_ = c_level and own.pct is None
    reasons: list[str] = []

    # Kişiye ait çarpanlar (asgari satırlara uygulanmaz)
    prorate = 1.0
    if start and start >= date(PLAN_YEAR - 1, 1, 1) and not germany:
        prorate = min(1.0, _months_between(start, on) / 12)

    def base_rate(line: FinPayroll) -> float:
        if line.company_id == "gmbh":
            return p.de
        if line.currency == "TRY":
            return p.tr
        if c_level and p.c_level_usd is not None:
            return p.c_level_usd
        return fx_rule

    rates: dict[int, float] = {}
    has_asgari = any(_is_asgari(x) for x in lines)
    fx_lines = [x for x in lines if x.currency != "TRY" and not _is_asgari(x) and x.company_id != "gmbh"]
    package = has_asgari and len(fx_lines) == 1 and len(lines) == 2
    # Piyasa üstü: kuralın bir kısmı (Kurallar'dan; varsayılan tamamı)
    market = market_view(unit, c_level, lines, fx)
    high = bool(market and market["ratio"] >= p.high_ratio and not c_level and not package and p.high_share < 1)
    high_k = p.high_share if high else 1.0
    for idx, line in enumerate(lines):
        rates[idx] = asgari if _is_asgari(line) else base_rate(line) * prorate * high_k

    # Prim maaşa eklenir, kural zammı (maaş + prim) üstüne; kişiye özel ek zam bunun da üstüne.
    fold: dict[str, Any] | None = None
    usd_floor = False
    # Almanya: yalnız Almanya tabanı, 2026 primi kendiliğinden maaşa katılmaz; elle eklenebilir
    fold_default = policy == "maas" and not germany
    fold_can = bool(prim_usd) and own.pct is None and not package and not open_
    if fold_can and (own.fold if own.fold is not None else fold_default):
        i = _main_index(lines, fx)
        line = lines[i]
        amount = base_of(line)
        conv = conv_of(line)
        step = usd_step if conv else 1.0
        rule = (1 + rates[i]) * step - 1  # ödeme para biriminde (USD'ye bağlananda USD)
        prim_local = prim_usd / try_usd_now if moves(line) and try_usd_now else _prim_local(line, prim_usd, fx)
        if _de_bordro(line):
            # Almanya: zam brüte uygulanır; prim de brüt karşılığıyla
            c0 = line_cost(line)
            local = prim_usd / _usd(fx, line.currency) if _usd(fx, line.currency) else 0.0
            amount, prim_local = c0.brut, de_net_to_brut(c0.net + local) - c0.brut
        share = prim_local / amount if amount else 0.0
        if p.prim_in_raise:
            # Prim zammın parçası: hedef maaşa kural zammı; prim onu aşıyorsa maaş + prim korunur (kesinti yok)
            rates[i] = max(rates[i], share)
        else:
            final = (1 + share) * (1 + rule) - 1
            rates[i] = (1 + final) / step - 1
        fold = {"prim_usd": round(prim_usd, 2), "share": round(share, 4), "rule": round(rule, 4)}

    for idx, line in enumerate(lines):
        if own.pct is not None and adjustable(line):
            # Karar ödeme para biriminde: USD'ye bağlanana USD artışı
            rates[idx] = (1 + own.pct) / (usd_step if conv_of(line) else 1.0) - 1
        elif adjustable(line):
            rates[idx] = (1 + rates[idx]) * (1 + own.adj) - 1
            if conv_of(line) and (1 + rates[idx]) * usd_step < 1:
                # Oranlı yeni giriş: dolar maaşı bugünkü dolar karşılığının altına inmez
                rates[idx] = 1 / usd_step - 1
                usd_floor = True
    bagkur_end = p.bagkur_end and any(_is_bagkur(x) for x in lines)
    for idx, line in enumerate(lines):
        if bagkur_end and _is_bagkur(line):
            rates[idx] = -1.0
    if open_:
        rates = {idx: 0.0 for idx in rates}
    if package:
        # Toplam döviz paketi büyür; 2027'de tamamı LLC'den (AŞ asgari bordrosu kapanır)
        fx_line = fx_lines[0]
        rate_fx = _usd(fx, fx_line.currency)
        as_line = next(x for x in lines if _is_asgari(x))
        total0 = float(fx_line.amount) + float(as_line.amount) * try_usd_now / rate_fx
        target = total0 * (1 + rates[lines.index(fx_line)])
        rates[lines.index(as_line)] = -1.0
        rates[lines.index(fx_line)] = target / float(fx_line.amount) - 1 if float(fx_line.amount) else 0.0

    # Türkiye'de yaşayıp dövizle alan: eline geçenin TL karşılığı 2026 ortalamasından 2027
    # ortalamasına TL alanla aynı oranda büyür (döviz satırı bunu tamamlar)
    if fx_lines and not germany and not open_ and own.pct is None and fold is None and try_usd_27:
        tl_26 = sum(base_of(x) * _try_avg_2026(fx, x.currency, start, today) for x in lines)
        goal = tl_26 * (1 + p.tr * prorate * high_k) * (1 + own.adj)
        tl_try = sum(float(x.amount) * (1 + rates[i]) for i, x in enumerate(lines) if x not in fx_lines)
        tl_fx = sum(float(x.amount) * _usd(fx, x.currency) / try_usd_27 for x in fx_lines)
        if tl_fx:
            k = (goal - tl_try) / tl_fx
            for x in fx_lines:
                rates[lines.index(x)] = k - 1
            if package:
                target = float(fx_lines[0].amount) * k

    out_lines = []
    cost_now = cost_27 = value_now = value_27 = 0.0
    for idx, line in enumerate(lines):
        r = rates[idx]
        moved = moves(line)
        amount = base_of(line)
        cost = line_cost(line)
        cur_usd = _usd(fx, line.currency)
        new_amount = amount * (1 + r)
        new_cost = line_cost(line.model_copy(update={"amount": new_amount})) if line.company_id == "gmbh" else None
        # Almanya bordrosu: zam brüte uygulanır, net vergi / sosyal sigorta formülünden (net girilmiş satırda da)
        v_now, v_27 = amount, new_amount
        if _de_bordro(line) and line.basis == "net" and r > -1:
            new_cost = line_cost(line.model_copy(update={"amount": cost.brut * (1 + r), "basis": "brut"}))
            new_amount = new_cost.net
            v_now, v_27 = cost.brut, new_cost.brut
        if r <= -1:
            new_total = 0.0  # kapanan satır (Bağ-Kur, LLC'ye taşınan AŞ bordrosu)
        elif moved:
            new_total = new_amount  # LLC sözleşmesi: işveren yükü yok, multinet tutara katıldı
        elif line.kind == "sozlesme":
            new_total = new_amount + float(line.meal) * (1 + p.tr)
        elif new_cost:
            new_total = new_cost.total
        else:
            # TR bordro: 2027 dilimleri asgariyle büyür; maliyet net artışıyla orantılı
            new_total = (cost.total - float(line.meal)) * (1 + r) + float(line.meal) * (1 + p.tr)
        usd_27 = try_usd_27 if line.currency == "TRY" else cur_usd
        line_now, line_27 = cost.total * cur_usd, new_total * usd_27
        conv = conv_of(line)
        if line.kind == "sozlesme" or moved or new_cost or new_amount <= 0:
            new_gross = new_cost.brut if new_cost else max(new_amount, 0.0)
            new_net = new_cost.net if new_cost else None
        elif line.basis == "brut":
            new_gross, new_net = new_amount, _tr_net_27(new_amount, asgari)
        else:
            new_gross, new_net = _tr_gross_27(new_amount, asgari), None
        cost_now += line_now
        cost_27 += line_27
        value_now += v_now * cur_usd
        value_27 += v_27 * (try_usd_27 if conv else cur_usd)
        out_lines.append(
            {
                "id": line.id,
                "company_id": line.company_id,
                "kind": line.kind,
                "moved": moved,
                "currency": line.currency,
                "basis": line.basis,
                "label": line.label,
                "amount": round(float(line.amount), 2),
                "meal": round(float(line.meal), 2),
                "new_meal": 0.0 if moved else round(float(line.meal) * (1 + p.tr), 2),
                "new_currency": "USD" if conv else line.currency,
                "new_amount": round(new_amount * try_usd_27 if conv else new_amount, 2),
                "rate": round((1 + r) * usd_step - 1 if conv else r, 4),
                "asgari": _is_asgari(line),
                "bagkur": _is_bagkur(line),
                "net": round(cost.net, 2),
                # Almanya brüt gösterilir (sözleşme brüt konuşulur)
                "brut": round(cost.brut, 2) if line.company_id == "gmbh" else None,
                "new_brut": round(new_cost.brut, 2) if new_cost else None,
                # Almanya (ve brüt girilen TR bordrosu) listede net yazılır (diğer satırlarla aynı ölçü)
                "new_net": round(new_net, 2) if new_net is not None else None,
                # Ayarla penceresi: her satırın brütü (sözleşmede tutarın kendisi)
                "gross": round(cost.brut, 2),
                "new_gross": round(new_gross * try_usd_27 if conv else new_gross, 2),
                "cost_usd": round(line_now, 2),
                "cost27_usd": round(line_27, 2),
            }
        )
    rate = value_27 / value_now - 1 if value_now else 0.0
    # Türkiye'de yaşayan: eline geçenin TL karşılığı, 2026 ortalamasından 2027 ortalamasına.
    # Dövizle alanla TL alanı aynı ölçüyle karşılaştırır (doların 2026'daki yükselişi dahil).
    rate_tl = None
    if not all(x.company_id == "gmbh" for x in lines) and try_usd_27:
        tl_26 = sum(base_of(x) * _try_avg_2026(fx, x.currency, start, today) for x in lines)
        tl_27 = 0.0
        for x, o in zip(lines, out_lines):
            per = 1.0 if o["new_currency"] == "TRY" else _usd(fx, o["new_currency"]) / try_usd_27
            tl_27 += o["new_amount"] * per
        rate_tl = round(tl_27 / tl_26 - 1, 4) if tl_26 else None
    if package:
        rate = target / total0 - 1  # paket döviz cinsinden büyür
    converted = any(x["new_currency"] != x["currency"] for x in out_lines)

    if package and market and try_usd_now:
        # Paket USD sözleşme gibi: piyasa da USD karşılığıyla
        market = {**market, "currency": "USD", "median": round(market["median"] * try_usd_now, 2), "own": round(total0, 2)}

    # Gerekçe
    if open_:
        reasons.append("Zam elle girilir: “Ayarla”dan yüzde yazın (kural önerisi yok)")
    elif own.pct is not None:
        reasons.append(f"Karar: {_pct(own.pct)}" + (f" — {own.note}" if own.note else ""))
    else:
        countries = {"gmbh" if x.company_id == "gmbh" else "tr" for x in lines if not _is_asgari(x)}
        if "gmbh" in countries:
            reasons.append(f"Almanya tabanı {_pct(p.de)}" + (" (2026 primi maaşa katılmaz)" if germany and prim_usd and policy == "maas" else ""))
        if any(x.company_id != "gmbh" and x.currency == "TRY" and not _is_asgari(x) for x in lines):
            reasons.append(f"Türkiye tabanı {_pct(p.tr)} (TÜFE)")
        if any(o["moved"] for o in out_lines):
            reasons.append("2027'de LLC'ye geçer: AŞ bordrosu kapanır, eline geçen (net + multinet) dolar sözleşmesi olur")
        if converted:
            kur = f"{1 / try_usd_27:.1f}".replace(".", ",") if try_usd_27 else "?"
            reasons.append(f"2027'de maaş dolarla ödenir; TL karşılığı 2027 ortası beklenen kurla (USD/TRY {kur})")
        if package:
            pct_txt = _pct(p.c_level_usd) + " (kurucu kararı)" if c_level and p.c_level_usd is not None else _pct(target / total0 - 1)
            usd_txt = lambda v: f"${v:,.0f}".replace(",", ".")  # noqa: E731
            reasons.append(f"Sözleşmeli, USD paketi {usd_txt(total0)} → {usd_txt(target)}: {pct_txt}")
            reasons.append("2027'de tamamı LLC'den: AŞ'deki asgari ücret bordrosu kapanır")
        elif fx_lines:
            if c_level and p.c_level_usd is not None:
                reasons.append(f"C-Level döviz paketi {_pct(p.c_level_usd)} (kurucu kararı)")
            else:
                reasons.append(f"Dövizle ödeniyor: TL karşılığı TÜFE kadar büyür → {_pct(fx_rule)}")
        if prorate < 1:
            tl_base = f" (TÜFE {_pct(p.tr)} yerine {_pct(p.tr * prorate)})" if any(x.currency == "TRY" and x.company_id != "gmbh" for x in lines) else ""
            reasons.append(f"{start.strftime('%m.%Y') if start else ''}'de girdi: taban {round(prorate * 12)}/12 oranında{tl_base}")
        if high:
            reasons.append(f"Piyasanın {_pct(market['ratio'] - 1)} üstünde: kuralın {_pct(high_k)}'i uygulanır")
        if usd_floor:
            reasons.append("Dolar maaşı bugünkü dolar karşılığının altına inmez (Ocak'ta TL'de kayıp olmasın)")
        if fold and p.prim_in_raise:
            reasons.append(f"2026 ortalama primi 2027'de maaşa katılır (+{_pct(fold['share'])}); zammın parçası sayılır")
        elif fold:
            reasons.append(f"2026 ortalama primi maaşa eklendi (+{_pct(fold['share'])}); zam bunun üstüne")
        elif fold_can and fold_default and own.fold is False:
            reasons.append("Prim maaşa eklenmedi (kişiye özel karar)")
        if own.adj:
            reasons.append(f"Düzeltme {'+' if own.adj > 0 else ''}{_pct(own.adj)}" + (f" — {own.note}" if own.note else ""))
        elif own.note:
            reasons.append(own.note)
    if bagkur_end:
        reasons.append("Şirketin ödediği Bağ-Kur 2027'de biter; kişi kendisi öder")
    if has_asgari and not package and not open_ and not solo_asgari and not all(_is_bagkur(x) for x in lines if _is_asgari(x)):
        reasons.append(f"Asgari ücrete bağlı kısım yasal artışla ({_pct(asgari)})")
    if policy == "kpi" and not fold:
        reasons.append("Prim ayrı: 2027'de KPI'ya bağlı")
    elif policy == "yil_sonu":
        reasons.append("Aylık prim yok: yıl sonu toplu prim")

    return {
        "person": person,
        "unit": unit,
        "c_level": c_level,
        "start_date": start,
        "kidem": kidem_label(start, today),
        "kidem_years": kidem_years(start, today),
        "companies": sorted({x.company_id for x in lines}),
        "lines": out_lines,
        "rate": round(rate, 4),
        "rate_tl": None if open_ else rate_tl,
        "open": open_,
        "cost_usd": round(cost_now, 2),
        "cost27_usd": round(cost_27, 2),
        "value_usd": round(value_now, 2),
        "reasons": reasons,
        "plan": own.model_dump(),
        "germany": germany,
        "kinds": "+".join(sorted({x.kind for x in lines if not _is_asgari(x)})),
        "prim_policy": policy,
        "prim_fold": fold,
        "fold_can": fold_can,
        "fold_default": fold_default,
        "llc_can": llc_can,
        "high_share": high_k,
        "severance": severance(lines, today),
        "converted": converted,
        "market": market,
        "package": {"usd_now": round(total0, 2), "usd_27": round(target, 2)} if package else None,
    }


# --- 2026 maliyeti -----------------------------------------------------------------------


def cost_2026(lines: list[FinPayroll], fx: FxTable) -> dict[str, float]:
    """2026 aylık ortalama işveren maliyeti (USD), şirket bazında.

    Bugünkü kadro ve tutarlarla (maaşlar Ocak 2026'da kuruldu), her ay o ayın kuruyla;
    yıl içinde girenler giriş ayından itibaren. Yıl içinde ayrılanlar kayıtta yok.
    """
    year = PLAN_YEAR - 1
    out: dict[str, float] = defaultdict(float)
    for line in lines:
        if not line.active:
            continue
        total = line_cost(line).total
        for m in range(1, 13):
            if line.start_date and line.start_date > date(year, m, 28):
                continue
            rate = fx.rate(line.currency, date(year, m, 15))
            if rate is None:
                fx.missing.add(line.currency)
                continue
            out[line.company_id] += total * float(rate) / 12
    return {k: round(v, 2) for k, v in out.items()}


# --- piyasa ----------------------------------------------------------------------------

# Pozisyon ortalaması, aylık. Türkiye: net TL (Kasım–Aralık 2026 maaş anketleri ve ilan
# ortalamaları); Almanya: brüt EUR. Yıl değişince güncellenir.
MARKET: dict[str, dict[str, Any]] = {
    "Yazılım": {"title": "Yazılım geliştirici (tüm kıdemler)", "tr": 95000, "src": "yazilimcimaaslari.org 2026 anketi, 1.223 kişi, net medyan"},
    "Satış": {"title": "Satış temsilcisi (telesatış)", "tr": 45000, "src": "eleman.net 46.000, Yenibiriş 49.957, SecretCV 42.107 (prim hariç)"},
    "Support": {"title": "E-ticaret / müşteri destek uzmanı", "title_de": "Kundenservice-Mitarbeiter", "tr": 48000, "de": 3800, "src": "e-ticaret uzmanı: SecretCV 48.801, eleman.net 47.200; DE Kundenservice 2.900–4.800"},
    "Support Manager": {"title": "Müşteri hizmetleri müdürü", "tr": 80000, "src": "müşteri hizmetleri müdürü: eleman.net 81.800 (61.200–128.700), kariyer.net 55.100"},
    "Onboarding": {"title": "E-ticaret uzmanı (müşteri kurulum)", "title_de": "Kundenservice-Mitarbeiter", "tr": 48000, "de": 3800, "src": "e-ticaret uzmanı: SecretCV 48.801, eleman.net 47.200; DE Kundenservice 2.900–4.800"},
    "Mentor": {"title": "E-ticaret danışmanı / eğitmen (kıdemli)", "title_de": "Business Coach", "tr": 75000, "de": 4700, "src": "e-ticaret uzmanı / eğitmen: junior 35–55, kıdemli 85–120 bin (Mindset), ortalama 47–49 bin; DE Coach medyan 4.671 (gehalt.de)"},
    "Pazarlama": {"title": "Dijital pazarlama uzmanı", "tr": 58000, "src": "dijital pazarlama uzmanı: Yenibiriş 61.523, Biis 62.000, eleman.net 55.000"},
    "Operasyon": {"title": "E-ticaret operasyon uzmanı", "tr": 47400, "src": "e-ticaret operasyon uzmanı: Yenibiriş 47.432"},
    "C-Level": {"title": "Genel müdür / yönetici ortak", "title_de": "Geschäftsführer (1–50 çalışan)", "tr": 175000, "de": 6583, "src": "genel müdür 2026: eleman.net 130.300, Yenibiriş 224.680 (ortası); DE Geschäftsführer 1–50 çalışan medyan 79.000 €/yıl (StepStone)"},
}
MARKET_BANDS = ((0.85, "düşük"), (1.15, "denk"), (1.5, "yüksek"), (float("inf"), "çok yüksek"))


def market_view(unit: str, c_level: bool, lines: list[FinPayroll], fx: FxTable) -> dict[str, Any] | None:
    """Bugünkü maaş + multinet, pozisyonun yaşadığı ülkedeki ortalamasına göre (prim hariç)."""
    ref = MARKET.get("C-Level" if c_level else unit)
    if not ref:
        return None
    pay = [x for x in lines if not (x.label or "").lower().startswith("bağ-kur")]
    if all(x.company_id == "gmbh" for x in pay):
        if "de" not in ref:
            return None
        country, currency, median = "de", "EUR", float(ref["de"])
        title = ref.get("title_de", ref["title"])
        own = sum(float(x.amount) if x.basis == "brut" else line_cost(x).brut for x in pay)
    else:
        country, currency, median = "tr", "TRY", float(ref["tr"])
        title = ref["title"]
        try_usd = _usd(fx, "TRY")
        own = sum((float(x.amount) * _usd(fx, x.currency) + float(x.meal) * try_usd) / try_usd for x in pay) if try_usd else 0.0
    ratio = own / median
    label = next(name for limit, name in MARKET_BANDS if ratio < limit)
    return {"country": country, "currency": currency, "median": median, "own": round(own, 2), "ratio": round(ratio, 3), "label": label, "title": title, "src": ref["src"]}


# --- geçmiş ----------------------------------------------------------------------------


def history_view(rows: list[dict[str, Any]], fx: FxTable) -> dict[str, Any]:
    """Aylık / çeyreklik prim, kâr ve donation (USD) + kişi başı 2026 primi ve 2026 zammı."""
    months: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    prim_by_person: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    paket: dict[str, dict[date, float]] = defaultdict(dict)
    for r in rows:
        m = r["month"]
        rate = float(fx.rate(r["currency"], m) or 0)
        usd = r["amount"] * rate
        if r["kind"] in ("kar", "havuz", "donation"):
            months[m][r["kind"]] += usd
        elif r["kind"] in ("havuz_prim", "satis_prim"):
            months[m][r["kind"]] += usd
            prim_by_person[r["person"]][m] += usd
        elif r["kind"] == "paket":
            paket[r["person"]][m] = r["amount"]

    month_rows = []
    for m in sorted(months):
        v = months[m]
        prim = v["havuz_prim"] + v["satis_prim"]
        month_rows.append(
            {
                "month": m,
                "quarter": quarter(m),
                "kar_usd": round(v["kar"], 2),
                "havuz_prim_usd": round(v["havuz_prim"], 2),
                "satis_prim_usd": round(v["satis_prim"], 2),
                "prim_usd": round(prim, 2),
                "donation_usd": round(v["donation"], 2),
            }
        )
    quarters: dict[str, dict[str, Any]] = {}
    for mr in month_rows:
        q = quarters.setdefault(mr["quarter"], {"quarter": mr["quarter"], "months": 0, **{k: 0.0 for k in mr if k.endswith("_usd")}})
        q["months"] += 1
        for k in mr:
            if k.endswith("_usd"):
                q[k] += mr[k]
    quarter_rows = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in q.items()} for q in quarters.values()]

    # Kişi başı 2026 ortalama aylık prim; 2026 zammı = Ara 2025 → Oca 2026 maaş + multinet
    prim_2026 = {
        person: round(sum(v for m, v in by.items() if m.year == PLAN_YEAR - 1) / max(1, sum(1 for m in by if m.year == PLAN_YEAR - 1)), 2)
        for person, by in prim_by_person.items()
        if any(m.year == PLAN_YEAR - 1 for m in by)
    }
    # Son 12 ay (prim kaydının son ayına kadar) ortalama aylık prim: C-Level'a referans
    last = max((m for by in prim_by_person.values() for m in by), default=None)
    first12 = date(last.year - 1, last.month, 1) if last else None
    prim_12m = {}
    for person, by in prim_by_person.items():
        ms = [m for m in by if first12 and first12 < m <= last]
        if ms:
            prim_12m[person] = round(sum(by[m] for m in ms) / len(ms), 2)
    dec, jan = date(PLAN_YEAR - 2, 12, 1), date(PLAN_YEAR - 1, 1, 1)
    raise_2026 = {
        person: {"old": by[dec], "new": by[jan], "rate": round(by[jan] / by[dec] - 1, 4)}
        for person, by in paket.items()
        if by.get(dec) and by.get(jan)
    }
    return {"months": month_rows, "quarters": quarter_rows, "prim_2026": prim_2026, "prim_12m": prim_12m, "raise_2026": raise_2026}


def _norm(name: str) -> str:
    return name.replace("I", "ı").replace("İ", "i").lower().strip()


def _try_depreciation(fx: FxTable, today: date) -> float | None:
    now, past = fx.rate("TRY", today), fx.rate("TRY", date(today.year - 1, today.month, min(today.day, 28)))
    if not now or not past:
        return None
    return float(past) / float(now) - 1


def compass_view(
    lines: list[FinPayroll],
    history: list[dict[str, Any]],
    plan: CompPlan,
    fx: FxTable,
    scope: list[str],
    today: date,
) -> dict[str, Any]:
    p = plan.params
    observed = _try_depreciation(fx, today)
    kur_artis = p.kur_artis if p.kur_artis is not None else (observed if observed is not None else 0.2)
    # 2027 ortalama kuru: yılın ortasına (1 Temmuz) kadar değer kaybı
    years_to_mid = max(0.0, (date(PLAN_YEAR, 7, 1) - today).days / 365)
    try_usd_now = _usd(fx, "TRY")
    try_usd_27 = try_usd_now / (1 + kur_artis) ** years_to_mid

    by_person: dict[str, list[FinPayroll]] = defaultdict(list)
    for line in lines:
        if line.active:
            by_person[line.person].append(line)
    hist = history_view(history, fx)
    cost26 = cost_2026(lines, fx)
    norm_prim = {_norm(k): v for k, v in hist["prim_2026"].items()}
    norm_raise = {_norm(k): v for k, v in hist["raise_2026"].items()}
    norm_12m = {_norm(k): v for k, v in hist["prim_12m"].items()}

    people = []
    for person, plines in by_person.items():
        if not any(x.company_id in scope for x in plines):
            continue
        prim = norm_prim.get(_norm(person))
        row = plan_person(person, plines, plan, fx, kur_artis, try_usd_27, today, prim or 0.0)
        row["prim_2026_usd"] = prim
        row["table"] = table_row(row, prim, fx, try_usd_27)
        row["advice"] = advice(row, plan.params, fx, try_usd_27)
        row["prim_12m_usd"] = norm_12m.get(_norm(person))
        row["raise_2026"] = norm_raise.get(_norm(person))
        people.append(row)

    # Kıdem tutarsızlığı: aynı birim, ülke ve ödeme türünde en az 6 ay sonra giren biri
    # belirgin (%5+) daha fazla alıyorsa
    for row in people:
        if row["c_level"] or not row["start_date"]:
            continue
        for other in people:
            if (
                other is not row
                and not other["c_level"]
                and (other["unit"], other["germany"], other["kinds"]) == (row["unit"], row["germany"], row["kinds"])
                and other["start_date"]
                and _months_between(row["start_date"], other["start_date"]) >= 6
                and other["value_usd"] > row["value_usd"] * 1.05
            ):
                row.setdefault("flags", []).append(
                    f"Daha kıdemsiz {other['person'].split()[0]} ({other['kidem']}) %{(other['value_usd'] / row['value_usd'] - 1) * 100:.0f} daha fazla alıyor"
                )

    people.sort(key=lambda r: (not r["c_level"], r["unit"], -(r["kidem_years"]), r["person"]))

    companies = []
    for cid in scope:
        cl = [(l, r) for r in people for l in r["lines"] if l["company_id"] == cid]
        now = sum(l["cost_usd"] for l, _ in cl)
        if not now:
            continue
        new = sum(l["cost27_usd"] for l, _ in cl)
        local_old = sum(l["amount"] * _usd(fx, l["currency"]) for l, _ in cl)
        local_new = sum(l["new_amount"] * _usd(fx, l["currency"]) for l, _ in cl)
        members = list({id(r): r for _, r in cl}.values())
        staff = [r for r in members if not r["c_level"]]
        companies.append(
            {
                "company_id": cid,
                "headcount": len(members),
                "staff": len(staff),
                "cost_usd": round(now, 2),
                "cost27_usd": round(new, 2),
                "rate_local": round(local_new / local_old - 1, 4) if local_old else 0.0,
                "median_rate": round(statistics.median([r["rate"] for r in staff]), 4) if staff else None,
            }
        )

    total_now = sum(r["cost_usd"] for r in people)
    total_27 = sum(r["cost27_usd"] for r in people)
    staff = [r for r in people if not r["c_level"]]
    raises_staff = [v["rate"] for k, v in hist["raise_2026"].items() if not _is_c_level_name(k, people)]
    q = {r["quarter"]: r for r in hist["quarters"]}
    months_2026 = [m for m in hist["months"] if m["month"].year == PLAN_YEAR - 1]
    prim_2026 = sum(m["prim_usd"] for m in months_2026)
    return {
        "year": PLAN_YEAR,
        "today": today,
        "params": p.model_dump(),
        "plan_people": {k: v.model_dump() for k, v in plan.people.items()},
        "derived": {
            "kur_artis": round(kur_artis, 4),
            "kur_artis_observed": round(observed, 4) if observed is not None else None,
            "usdtry_now": round(1 / try_usd_now, 4) if try_usd_now else None,
            "usdtry_27": round(1 / try_usd_27, 4) if try_usd_27 else None,
            "asgari": p.asgari if p.asgari is not None else p.tr,
            "fx_rule": round((1 + p.tr) / (1 + kur_artis) - 1, 4),
            "asgari_net_27": round(ASGARI_NET_2026 * (1 + (p.asgari if p.asgari is not None else p.tr)), 2),
            # Bugün dövize bağlanana 2027'de bugünkü dolar karşılığının üstüne gereken artış (TL yolu = yıl ortalaması)
            "usd_index_raise": round((1 + p.tr) * try_usd_27 / try_usd_now - 1, 4) if try_usd_now else None,
        },
        "people": people,
        "companies": companies,
        "totals": {
            "cost26_avg_usd": round(sum(v for k, v in cost26.items() if k in scope), 2),
            "cost26_by_company": {k: v for k, v in cost26.items() if k in scope},
            "cost_usd": round(total_now, 2),
            "cost27_usd": round(total_27, 2),
            "headcount": len(people),
            "staff_rate_median": round(statistics.median([r["rate"] for r in staff]), 4) if staff else None,
            "staff_rate_local": round(sum(r["value_usd"] * (1 + r["rate"]) for r in staff) / sum(r["value_usd"] for r in staff) - 1, 4) if staff else None,
        },
        "history": {
            **{k: v for k, v in hist.items() if k in ("months", "quarters")},
            "q4_2025": q.get(f"Q4 {PLAN_YEAR - 2}"),
            "prim_2026_usd": round(prim_2026, 2),
            "prim_2026_months": len(months_2026),
            "donation_2026_usd": round(sum(m["donation_usd"] for m in months_2026), 2),
            "kar_2026_usd": round(sum(m["kar_usd"] for m in months_2026), 2),
            "raise_2026_median": round(statistics.median(raises_staff), 4) if raises_staff else None,
            "raise_2026_count": len(raises_staff),
            "raise_2026_weighted": _weighted_raise(hist["raise_2026"], people),
        },
    }


def _is_c_level_name(name: str, people: list[dict[str, Any]]) -> bool:
    n = _norm(name)
    return any(r["c_level"] and _norm(r["person"]) == n for r in people)


def _weighted_raise(raises: dict[str, dict[str, float]], people: list[dict[str, Any]]) -> float | None:
    staff = [v for k, v in raises.items() if not _is_c_level_name(k, people)]
    old = sum(v["old"] for v in staff)
    return round(sum(v["new"] for v in staff) / old - 1, 4) if old else None

