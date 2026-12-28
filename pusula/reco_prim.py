"""Re-Co primi (Nihat Kemer): o ayki Re-Co cirosu × senaryo oranı.

Kural (yönetici, 27 Aralık 2026): Kötü (Orta'nın altı) %2,5 · Orta %3,5 · İyi %4,5. Eşikler Mehmet
Tek'in abonelik senaryosu: 2026 ortalama Re-Co (478 bin TL/ay) × 1,2 Orta, × 1,3 İyi. Sayılan:
Nihat'ın kazanılmış Re-Co-Premium deal'leri, kapanış gününe göre (deal_packages). Alt sınır ve
tavan yok; tahmin geçen günlerin hızıyla. Ocak 2027'de başlar (2026 primi eski düzende ödendi).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pusula.config import get_org_id
from pusula.mentor_prim import dotted, month_days, pace, scenario_progress
from pusula.metrics import TZ
from pusula.panel_data import connect

KISI = "6847331000000615001"  # Nihat Kemer, Zoho kullanıcı numarası (reps)
UNVAN = "Re-Co (yenileme)"
PACKAGE = "Re-Co-Premium"
# (Kötü sınırı yok, Orta, İyi) TL/ay; üç oran: Kötü, Orta, İyi (Çok kötü yok).
HEDEF = (0, 574_000, 622_000)
ORAN = (0.025, 0.035, 0.045)
START = date(2027, 1, 1)

CIRO_SQL = """
SELECT coalesce(sum(amount), 0)::float, count(*)::int FROM deal_packages
WHERE org_id = %s AND stage = 'Kapandı Kazanıldı' AND package = %s AND owner_rep_id = %s
  AND coalesce(closing_date, (created_at AT TIME ZONE 'Europe/Istanbul')::date) BETWEEN %s AND %s
"""


def load_reco_prim(month: date, now: datetime, asof: date | None = None) -> dict[str, Any]:
    first = month.replace(day=1)
    days = month_days(first)
    last_day = first.replace(day=days)
    today = now.astimezone(TZ).date()
    until = min(last_day, asof or last_day, today)
    org = get_org_id()
    with connect() as conn:
        name = conn.execute("SELECT full_name FROM reps WHERE org_id = %s AND rep_id = %s", (org, KISI)).fetchone()
        ciro, adet = conn.execute(CIRO_SQL, (org, PACKAGE, KISI, first, until)).fetchone() if until >= first else (0.0, 0)
    elapsed = (until - first).days + 1 if until >= first else 0
    team = scenario_progress(total=ciro, hedef=HEDEF if first >= START else None, rates=ORAN, elapsed=elapsed, days=days)
    f_ciro = ciro * pace(elapsed, days)
    rate, f_rate = team["oran"], team["tahmin_oran"]
    return {
        "month": first.isoformat(),
        "kisi": name[0] if name else None,
        "unvan": UNVAN,
        "currency": "TRY",
        "dayanak": f"Re-Co {dotted(ciro)} TL, {adet} yenileme",
        "kapandi": until >= last_day,
        "gecen_gun": elapsed,
        "ay_gunu": days,
        "oranlar": list(ORAN),
        "adet": adet,
        "team": team,
        "prim": round(ciro * rate, 2) if rate is not None else None,
        "tahmin_prim": round(f_ciro * f_rate, 2) if f_rate is not None else None,
        "olursa": [round(f_ciro * r, 2) for r in ORAN] if rate is not None else None,
    }
