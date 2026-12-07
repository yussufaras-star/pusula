"""Finans senkronu — ECB kurları + Mercury / Wise / Stripe / Revolut hesapları.

Kullanım:
    python scripts/finance_sync.py
    python scripts/finance_sync.py --account 3 --days 30
    python scripts/finance_sync.py --provider rexven   # NetBird'e bağlı bilgisayarda

Sağlayıcı anahtarları ortam değişkeninden okunur (finance-sync.yml tek tek
verir). İsteğe bağlı FIN_SECRETS_JSON (JSON nesnesi) verilirse yalnız
MERCURY_TOKEN_*, WISE_TOKEN_*, STRIPE_KEY_*, REVOLUT_*_* adları ortama alınır.

GitHub Actions'ta (depo herkese açık, kayıtlar da) rapordaki tutarlar gizlenir.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from pusula.finance.sync import load_provider_secrets, run_finance_sync


# Raporda tutar taşıyan alanlar (hesap bakiyesi, bekleyen tahsilat)
MONEY_KEYS = frozenset({"balance", "lidio", "iyzico"})


def redact(value: object) -> object:
    """Tutarları '***' yapar; durum, sayı ve hata metinleri kalır."""
    if isinstance(value, dict):
        return {k: "***" if k in MONEY_KEYS and _is_number(v) else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def _is_number(value: object) -> bool:
    try:
        float(str(value))
    except ValueError:
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Finans senkronu.")
    parser.add_argument("--account", type=int, default=None, help="Yalnız bu hesap (fin_accounts.id)")
    parser.add_argument("--days", type=int, default=None, help="Geriye bakış (gün); boşsa son senkrondan")
    parser.add_argument("--provider", default=None, help="Yalnız bu sağlayıcı (ör. rexven)")
    parser.add_argument("--budget", type=float, default=240.0, help="Hesap başlatma süresi (sn)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv()
    loaded = load_provider_secrets(os.environ.pop("FIN_SECRETS_JSON", None))
    if loaded:
        print(f"saglayici anahtarlari: {', '.join(loaded)}")

    report = run_finance_sync(account_id=args.account, days=args.days, budget_sec=args.budget, provider=args.provider)
    shown = redact(report) if os.environ.get("GITHUB_ACTIONS") == "true" else report
    print(json.dumps(shown, ensure_ascii=False, indent=2, default=str))
    if "skipped" in report:
        return 0
    failed = [str(r.get("name")) for r in report.get("accounts", []) if r.get("error")]
    if not report.get("fx", {}).get("ok"):
        failed.append("kurlar")
    if report.get("wallets", {}).get("ok") is False:
        failed.append("cuzdanlar")
    if report.get("receivables", {}).get("ok") is False:
        failed.append("tahsilatlar")
    # Masaüstü görevi başarısız çalışmayı bir saat sonra yeniden dener: yarım tarama da sayılır.
    if report.get("payouts", {}).get("ok") is False:
        failed.append("uretici odemeleri")
    if report.get("platforms", {}).get("ok") is False and not report["platforms"].get("skipped"):
        failed.append("platform taramasi")
    if failed:
        print(f"hata: basarisiz: {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
