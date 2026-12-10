"""Platform kârlılığı için Rexven cüzdan hareketlerini tarar (NetBird'e bağlı bilgisayarda).

Kullanım:
    python scripts/platform_scan.py --since 2025-04-20            # ilk tarama (saatler sürer)
    python scripts/platform_scan.py --since 2026-11-01 --until 2026-11-15

Sonraki günler Rexven senkronunda (finance_sync.py --provider rexven) kendiliğinden
taranır. Kendi mağazalarımızın satıcı userId'leri PLATFORM_OWN_SELLERS'ta (.env;
"userId=amazon" o mağazanın siparişlerini platformuna bağlar).
Parça parça yazar: yarıda kesilirse aynı komut kaldığı yerden sürdürmez, ama
--since ile son yazılan güne dönülebilir (günler silinip yeniden yazılır).
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    import httpx

    from pusula.finance import platforms
    from pusula.finance.providers import rexven
    from pusula.metrics import TZ
    from pusula.panel_data import connect

    parser = argparse.ArgumentParser()
    parser.add_argument("--since", required=True, type=date.fromisoformat)
    parser.add_argument("--until", type=date.fromisoformat, help="Hariç; verilmezse yarın")
    args = parser.parse_args()
    if not rexven.reachable():
        print("REXVEN_NETBIRD=1 değil: Rexven yalnız NetBird içinden erişilir", file=sys.stderr)
        return 1
    from datetime import datetime

    until = args.until or datetime.now(TZ).date() + timedelta(days=1)
    started = time.monotonic()
    with httpx.Client(timeout=120) as http:

        def fetch(a: date, b: date, page: int) -> dict:
            for attempt in range(20):
                try:
                    return rexven.wallet_logs(http, a, b, page)
                except Exception as exc:  # Wi-Fi kopması vb.: bekleyip yeniden dene
                    print(f"  yeniden ({attempt + 1}): {str(exc)[:80]}", flush=True)
                    time.sleep(15 * min(attempt + 1, 4))
            raise SystemExit("vazgeçildi")

        def progress(a: date, b: date, n: int) -> None:
            print(f"{a} – {b - timedelta(days=1)}: {n} kayıt · {round((time.monotonic() - started) / 60)} dk", flush=True)

        written = platforms.scan(connect, fetch, args.since, until, platforms.own_sellers(), progress, platforms.own_platforms())
        with connect() as conn:
            platforms.save_names(conn, platforms.wallet_names(rexven.wallet_list(http)))
    print(f"bitti: {written} satır", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
