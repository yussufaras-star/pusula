"""Rexven'in Mercury / Wise yüklemelerini geçmişe dönük tarar ve banka hareketleriyle eşleştirir.

Kullanım (NetBird'e bağlı bilgisayarda, Rexven senkronu çalışmıyorken):
    python scripts/rexven_deposit_scan.py --since 2025-12-01
    python scripts/rexven_deposit_scan.py --since 2026-06-01 --until 2026-07-01

Sonraki günler Rexven senkronunun platform taramasında kendiliğinden yazılır.
Yalnız fin_rexven_deposits'e yazar; platform kârlılığı tablolarına dokunmaz.
Yarıda kesilirse aynı komut güvenle yeniden çalışır (log_id tekil).
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

CHUNK_DAYS = 7


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    import httpx

    from pusula.finance import deposits, platforms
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

    until = args.until or datetime.now(TZ).date() + timedelta(days=1)
    started = time.monotonic()
    added = 0
    with httpx.Client(timeout=120) as http:

        def fetch(a: date, b: date, page: int) -> dict:
            for attempt in range(20):
                try:
                    return rexven.wallet_logs(http, a, b, page)
                except Exception as exc:  # Wi-Fi kopması vb.: bekleyip yeniden dene
                    print(f"  yeniden ({attempt + 1}): {str(exc)[:80]}", flush=True)
                    time.sleep(15 * min(attempt + 1, 4))
            raise SystemExit("vazgeçildi")

        a = args.since
        while a < until:
            b = min(a + timedelta(days=CHUNK_DAYS), until)
            rows = deposits.from_logs(platforms.fetch_window(fetch, a, b))
            with connect() as conn:
                added += deposits.save(conn, rows)
            print(f"{a} – {b - timedelta(days=1)}: {len(rows)} yükleme · {round((time.monotonic() - started) / 60)} dk", flush=True)
            a = b
    with connect() as conn:
        matched = deposits.apply(conn)
    print(f"bitti: {added} yeni kayıt, {matched} banka hareketi cüzdana alındı", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
