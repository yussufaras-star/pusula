"""Destek #68: müşteri kartı başka bir satış temsilcisindeyken analiz edilmiş edinme
görüşmelerinde satış ve kapanış puanlarını (K2, K3, K4, B34; B12 hariç) geriye dönük kaldırır
ve etkilenen haftaların sayılarını yeniler. Kart sahibi bugünkü sahiptir; eski görüşmede lead
sonradan devredilmiş olabileceği için varsayılan başlangıç 30 Kasım 2026.

    python scripts/kart_satis_yeniden.py            # yalnız sayar
    python scripts/kart_satis_yeniden.py --uygula   # yazar; haftalık anlatılara dokunmaz
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from pusula import conversations as cv  # noqa: E402
from pusula.config import get_org_id  # noqa: E402
from pusula.panel_data import connect  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uygula", action="store_true")
    ap.add_argument("--baslangic", default="2026-11-30")
    args = ap.parse_args()
    changed: list[int] = []
    weeks: set = set()
    with connect() as conn:
        cur = conn.execute(
            """
            SELECT id, rep_id, thread_id, lead_id, occurred_at, analysis FROM conv_items
            WHERE org_id = %s AND status = 'analiz_edildi' AND analysis ? 'sonar'
              AND NOT coalesce((analysis->>'kart_satisci')::boolean, false)
              AND occurred_at >= %s::date
            """,
            (get_org_id(), args.baslangic),
        )
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            item = dict(zip(cols, row))
            if not cv.card_with_sales_rep(conn, item):
                continue
            analysis = item["analysis"]
            cv.drop_note_code(analysis)
            analysis["crm"] = {**(analysis.get("crm") or {}), "gerekmez": True, "gerekmez_neden": "kart"}
            cv.drop_sales_codes(analysis)
            changed.append(item["id"])
            weeks.add(cv.week_start_of(item["occurred_at"].astimezone(cv.TZ).date()))
            if args.uygula:
                conn.execute(
                    "UPDATE conv_items SET analysis = %s::jsonb WHERE id = %s",
                    (json.dumps(analysis, ensure_ascii=False), item["id"]),
                )
        if args.uygula:
            conn.commit()
            for week in sorted(weeks):
                cv.build_weekly(conn, week, narrate=False)
    print(json.dumps({"gorusme": len(changed), "hafta": sorted(str(w) for w in weeks),
                      "yazildi": args.uygula}, ensure_ascii=False))


if __name__ == "__main__":
    main()
