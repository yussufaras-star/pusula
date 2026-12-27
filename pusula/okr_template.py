"""Önerilen OKR taslağı: 2026 (yıl başı planı) ve 2027 yılı + dört çeyrek.

2026 rakamları yöneticinin yıl başı planıdır (PLAN_2026). 2027: yöneticinin
27 Aralık 2026 kararı (PLAN_2027; Orta ×1,5 hedef, İyi ×1,8 iddialı). 2026 Q4
kaldıraç hedefleri 2026 gerçekleşmesinden türetildi (pusula.sales_report, 19 Ekim):
Q3 ciro 6,92 M TL, 190 satış, ort. satış 36,4 bin TL, ulaşma %66,3,
katılım %36,3, toplantıya dönüş %15,6, satış oranı %4,4, doluluk %38,5,
ort. görüşme 236 sn, döngü 8,6 gün. Ekim'in ilk 15 iş günü 1,95 M TL
(çeyreklik koşu ~10 M). Taslaktır: yönetici panelden değiştirir.

OKR kuralları: hedef nitel ve ilham verici, anahtar sonuç sayısal;
ciro gibi "olmazsa olmaz"lar taahhüt, dönüşüm sıçramaları iddialı.
"""

from __future__ import annotations

from typing import Any


def _kr(title: str, metric: str | None, start: float, target: float, unit: str = "sayi", direction: str = "up") -> dict[str, Any]:
    return {"title": title, "metric": metric, "start": start, "target": target, "unit": unit, "direction": direction}


# 2026 yıl başı satış planı (yönetici, Ocak 2026): aylık yeni müşteri, ciro ve
# lead hedefleri. Plandaki "Hedef Contacts" lead→contact dönüşümü içindi;
# lead artık doğrudan temsilciye aktığından lead hedefi olarak alınır.
# Huni varsayımı: ulaşma %60, take (satış / ulaşılan lead) %3,2.
PLAN_2026 = {
    "ciro": [
        4_464_050, 4_464_050, 4_511_040, 4_745_990, 3_430_270, 3_900_170,
        2_819_400, 3_900_170, 4_839_970, 3_148_330, 5_920_740, 4_370_070,
    ],
    "satis": [95, 95, 96, 101, 73, 83, 60, 83, 103, 67, 126, 93],
    "lead": [4948, 4948, 5000, 5260, 3802, 4323, 3125, 4323, 5365, 3490, 6563, 4844],
}
PLAN_2026_QUARTER_LEADS = {1: 14_896, 2: 13_385, 3: 12_813, 4: 14_896}
PLAN_2026_YEAR = {"ciro": 50_514_250, "satis": 1075, "lead": 55_990}
REACH_PLAN = 60.0
TAKE_PLAN = 3.2


def _mn(v: float) -> str:
    return f"{v / 1_000_000:.2f}".replace(".", ",") + " M TL"


def _plan_krs(months: slice, *, leads: float | None = None) -> list[dict[str, Any]]:
    ciro = PLAN_2026["ciro"][months]
    satis = PLAN_2026["satis"][months]
    lead = PLAN_2026["lead"][months]
    lead_target = leads if leads is not None else sum(lead)
    return [
        {**_kr(f"Ciro {_mn(sum(ciro))}", "ciro", 0, sum(ciro), "tl"), "phasing": ciro},
        {**_kr(f"{sum(satis)} yeni müşteri (satış)", "satis", 0, sum(satis), "adet"), "phasing": satis},
        {**_kr(f"{lead_target:,.0f} lead gelir".replace(",", "."), "gelen_lead", 0, lead_target, "adet"), "phasing": lead},
    ]


def _funnel_krs() -> list[dict[str, Any]]:
    return [
        _kr(f"Ulaşma oranı en az %{REACH_PLAN:.0f}", "ulasma_orani", 0, REACH_PLAN, "yuzde"),
        _kr("Take oranı (yeni müşteri / ulaşılan lead) en az %3,2", "satis_orani", 0, TAKE_PLAN, "yuzde"),
    ]


MONTH_NAMES = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")


def _month_note(q: int) -> str:
    idx = range(3 * q - 3, 3 * q)
    parts = [f"{MONTH_NAMES[i]} {_mn(PLAN_2026['ciro'][i])} / {PLAN_2026['satis'][i]} satış" for i in idx]
    return "Yıl başı planı, aylık: " + " · ".join(parts) + "."


def _year_2026() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [
        {
            "key": "y2026", "quarter": 0, "kind": "taahhut", "status": "aktif",
            "title": "2026 planını teslim et: 50,5 M TL ciro, 1.075 yeni müşteri",
            "description": (
                "Ocak'ta koyduğumuz yıllık plan. Ciro, satış ve lead çeyreklerin toplamıdır. "
                "Lead: Zoho Leads modülüne gelen (contact'a dönüştürülenler dahil, 1-2 Nisan taşıması hariç)."
            ),
            "krs": [
                {**_kr("Ciro 50,51 M TL", "ciro", 0, PLAN_2026_YEAR["ciro"], "tl"), "phasing": PLAN_2026["ciro"]},
                {**_kr("1.075 yeni müşteri (satış)", "satis", 0, PLAN_2026_YEAR["satis"], "adet"), "phasing": PLAN_2026["satis"]},
                {**_kr("55.990 lead gelir", "gelen_lead", 0, PLAN_2026_YEAR["lead"], "adet"), "phasing": PLAN_2026["lead"]},
                *_funnel_krs(),
            ],
        },
    ]
    for q in range(1, 5):
        months = slice(3 * q - 3, 3 * q)
        status = "aktif" if q == 4 else "kapandi"
        out.append(
            {
                "quarter": q, "kind": "taahhut", "status": status, "parent": "y2026",
                "title": f"Q{q} planı: {_mn(sum(PLAN_2026['ciro'][months]))} ciro, {sum(PLAN_2026['satis'][months])} yeni müşteri",
                "description": _month_note(q),
                "krs": _plan_krs(months, leads=PLAN_2026_QUARTER_LEADS[q]),
            }
        )
        out.append(
            {
                "quarter": q, "kind": "taahhut", "status": status, "parent": "y2026",
                "title": "Huni plan oranlarında çalışsın: her lead'e ulaş, ulaştığını satışa çevir",
                "description": "Plan varsayımı: lead × %60 ulaşma × %3,2 take = yeni müşteri.",
                "krs": _funnel_krs(),
            }
        )
    # Q4: planın üstüne kaldıraçlar (iddialı). Bazlar 2026 Q3 gerçekleşmesi.
    out += [
        {
            "quarter": 4, "kind": "iddiali", "status": "aktif", "parent": "y2026",
            "title": "Her toplantı satışa yakın bir toplantı olsun",
            "description": "Toplantıya gelmeyen müşteri boşa giden bir saat demek. Katılımı ve dönüşümü birlikte büyüt.",
            "krs": [
                _kr("Toplantı katılım oranı %36'dan %55'e", "katilim_orani", 36, 55, "yuzde"),
                _kr("Ulaşılan lead'den toplantıya dönüş %15,6'dan %22'ye", "toplanti_donus", 15.6, 22, "yuzde"),
            ],
        },
        {
            "quarter": 4, "kind": "iddiali", "status": "aktif", "parent": "y2026",
            "title": "Mesaiyi müşteriyle geçir: disiplinli ve dolu gün",
            "description": "Satış zamanı en kıt kaynağımız. Boşta geçen dakikayı müşteriyle konuşmaya çevir.",
            "krs": [
                _kr("Doluluk %38,5'ten %80'e", "doluluk", 38.5, 80, "yuzde"),
                _kr("Ortalama görüşme süresi 236 sn'den 300 sn'ye", "sure_ort", 236, 300, "sn"),
            ],
        },
    ]
    return out


# 2027 planı (yönetici, 27 Aralık 2026): 2026 gerçekleşmesi × senaryo çarpanı.
# Taban (deal_packages, Aralık ay sonuna tamamlandı): satış çeyrek 116 / 143 / 161 / 195,
# ciro 7,86 / 9,14 / 9,91 / 11,60 M TL. Orta ×1,5 (hedef), İyi ×1,8 (iddialı).
# Aylık satış hedefi takım yarışı eşiğiyle aynı (pusula.contest.TEAM_TARGET).
# Lead: 2026 ikinci yarısında satış başına ~36 lead; Orta için ayda ~2.800 (Q1 2.300'den).
PLAN_2027 = {
    "orta_satis": [58, 72, 81, 98],
    "iyi_satis": [70, 86, 97, 117],
    "orta_ciro": [11_786_000, 13_707_000, 14_866_000, 17_404_000],
    "iyi_ciro": [14_144_000, 16_448_000, 17_839_000, 20_884_000],
    "lead": [2300, 2800, 2800, 2800],
    # SONAR-41 ortalaması (5 üzerinden): 2026 Q4 ekip 2,46, 3,5+ görüşme payı %1,1.
    "sonar": [2.52, 2.58, 2.64, 2.70],
}
SONAR_2026 = 2.46
SONAR_GOOD_2026 = 1.1


def _n(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


def _quarter_krs(q: int, scenario: str) -> list[dict[str, Any]]:
    monthly = PLAN_2027[f"{scenario}_satis"][q - 1]
    ciro = PLAN_2027[f"{scenario}_ciro"][q - 1]
    krs = [
        {**_kr(f"{3 * monthly} yeni müşteri (ayda {monthly})", "satis", 0, 3 * monthly, "adet"), "phasing": [monthly] * 3},
        {**_kr(f"Ciro {_mn(ciro)}", "ciro", 0, ciro, "tl"), "phasing": [ciro / 3] * 3},
    ]
    if scenario == "orta":
        lead = PLAN_2027["lead"][q - 1]
        krs.append({**_kr(f"{_n(3 * lead)} lead gelir (ayda {_n(lead)})", "gelen_lead", 0, 3 * lead, "adet"), "phasing": [lead] * 3})
        sonar = PLAN_2027["sonar"][q - 1]
        prev = PLAN_2027["sonar"][q - 2] if q > 1 else SONAR_2026
        krs.append(_kr(f"SONAR-41 ortalaması {_dec(prev)} → {_dec(sonar)}", "sonar_ort", prev, sonar, "sayi"))
    return krs


def _dec(v: float) -> str:
    return f"{v:.2f}".replace(".", ",")


def _year_2027() -> list[dict[str, Any]]:
    active = "aktif"
    orta = sum(3 * m for m in PLAN_2027["orta_satis"])
    iyi = sum(3 * m for m in PLAN_2027["iyi_satis"])
    lead_year = sum(3 * v for v in PLAN_2027["lead"])

    def months(key: str) -> list[float]:
        return [v for v in PLAN_2027[key] for _ in range(3)]

    out: list[dict[str, Any]] = [
        # --- yıllık: çeyrek hedefleri bunlara hizalanır ---
        {
            "key": "y_kazanim", "quarter": 0, "kind": "taahhut", "status": active,
            "title": f"Yeni üye kazanımını 1,5 katına çıkar: {_n(orta)} yeni müşteri",
            "description": (
                "2026: ~615 yeni müşteri, ~38,5 M TL ciro. 2027 hedefi Orta senaryo (×1,5); "
                "maaş artışını geri kazanmanın yolu satışın büyümesi. Aylık hedef takım yarışı eşiğiyle aynı."
            ),
            "krs": [
                {**_kr(f"{_n(orta)} yeni müşteri (satış)", "satis", 0, orta, "adet"), "phasing": months("orta_satis")},
                {**_kr(f"Ciro {_mn(sum(PLAN_2027['orta_ciro']))}", "ciro", 0, sum(PLAN_2027["orta_ciro"]), "tl"),
                 "phasing": [v / 3 for v in PLAN_2027["orta_ciro"] for _ in range(3)]},
                _kr("Satış başına lead 36'dan 30'a", None, 36, 30, "sayi", "down"),
            ],
        },
        {
            "key": "y_yakit", "quarter": 0, "kind": "taahhut", "status": active,
            "title": "Satışın yakıtını sağla: daha fazla data, SatıCan ile ilk gün temas",
            "description": (
                "Son 3 ayda ayda ~1.720 lead geldi; Orta hedef için ~2.800 gerekiyor (+%60). "
                "Data artmazsa en iyi ihtimalle Kötü senaryo (×1,2). Pazarlama / data sorumlusunun hedefi, satış primine bağlı değil."
            ),
            "krs": [
                {**_kr(f"{_n(lead_year)} lead gelir", "gelen_lead", 0, lead_year, "adet"), "phasing": months("lead")},
                _kr("SatıCan yeni lead'lerin %100'üne ilk gün ulaşır", None, 0, 100, "yuzde"),
            ],
        },
        {
            "key": "y_kalite", "quarter": 0, "kind": "taahhut", "status": active,
            "title": "Büyürken kaliteyi yükselt: her görüşme daha iyi",
            "description": (
                "2026 Q4: SONAR-41 ortalaması 2,46 / 5, 3,5 ve üstü puanlı görüşme %1,1 (Ağustos–Aralık 2.058 analizli arama). "
                "Daha çok lead gelirken görüşme kalitesi düşmemeli; puanlar panoda otomatik ölçülür."
            ),
            "krs": [
                _kr(f"SONAR-41 ortalaması {_dec(SONAR_2026)} → {_dec(PLAN_2027['sonar'][-1])}", "sonar_ort", SONAR_2026, PLAN_2027["sonar"][-1], "sayi"),
                _kr("3,5+ puanlı görüşme payı %1,1'den %10'a", "sonar_iyi", SONAR_GOOD_2026, 10, "yuzde"),
            ],
        },
        {
            "key": "y_iyi", "quarter": 0, "kind": "iddiali", "status": active,
            "title": f"İyi senaryoya uzan: {_n(iyi)} yeni müşteri",
            "description": "İyi senaryo (×1,8): data ve SatıCan tam çalışırsa. Ekip bu ayın İyi eşiğini geçerse kazanan takımın bonusu ikiye katlanır.",
            "krs": [
                {**_kr(f"{_n(iyi)} yeni müşteri (satış)", "satis", 0, iyi, "adet"), "phasing": months("iyi_satis")},
                {**_kr(f"Ciro {_mn(sum(PLAN_2027['iyi_ciro']))}", "ciro", 0, sum(PLAN_2027["iyi_ciro"]), "tl"),
                 "phasing": [v / 3 for v in PLAN_2027["iyi_ciro"] for _ in range(3)]},
            ],
        },
    ]
    titles = {
        1: "Yıla sağlam başla",
        2: "Hızlan: SatıCan ve data tam devrede",
        3: "Yaz çukuru yok",
        4: "Yılı rekorla kapat",
    }
    for q in range(1, 5):
        out.append({
            "quarter": q, "kind": "taahhut", "status": active, "parent": "y_kazanim",
            "title": f"{titles[q]}: ayda {PLAN_2027['orta_satis'][q - 1]} satış",
            "krs": _quarter_krs(q, "orta"),
        })
        out.append({
            "quarter": q, "kind": "iddiali", "status": active, "parent": "y_iyi",
            "title": f"İyi eşiği: ayda {PLAN_2027['iyi_satis'][q - 1]} satış",
            "krs": _quarter_krs(q, "iyi"),
        })
    return out


TEMPLATES = {2026: _year_2026, 2027: _year_2027}


def template_for(year: int) -> list[dict[str, Any]] | None:
    build = TEMPLATES.get(year)
    return build() if build else None
