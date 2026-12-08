"""Gün sonu zaman kayıtları özeti — satış Cliq kanalına.

Kullanım:
    python scripts/time_digest.py            # bugünün özetini yazdırır
    python scripts/time_digest.py --send     # mesai bittiyse kanala gönderir (günde bir kez)
    python scripts/time_digest.py --day 2026-12-08 --send

Akşam kartıyla (card-snapshots, 18:30) çalışır. Mesai bitmeden, pazar ve o gün
zaten gönderildiyse atlar. O gün hiç kayıt yoksa gönderilmez.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from pusula import time_entries as te
from pusula.leaves import load_leaves
from pusula.metrics import TZ, Span, shift_bounds
from pusula.panel_data import load_reps


def main() -> int:
    parser = argparse.ArgumentParser(description="Gün sonu zaman kayıtları özeti.")
    parser.add_argument("--day", type=date.fromisoformat, default=None, help="Gün (YYYY-AA-GG); varsayılan bugün")
    parser.add_argument("--send", action="store_true", help="Satış kanalına gönder")
    args = parser.parse_args()
    load_dotenv()
    now = datetime.now(TZ)
    day = args.day or now.date()
    bounds = shift_bounds(day)
    if bounds is None:
        print(f"atlandı: {day} mesai günü değil")
        return 0
    if args.day is None and now < bounds[1]:
        print(f"atlandı: mesai {bounds[1]:%H:%M}'de bitiyor")
        return 0
    if args.send and te.digest_sent(day):
        print(f"atlandı: {day} özeti zaten gönderildi")
        return 0
    span = Span.day(day)
    on_leave = {rep_id for rep_id, _ in load_leaves(span)}
    names = {rep.rep_id: rep.full_name for rep in load_reps() if rep.rep_id not in on_leave}
    # Özette o gün girilen kayıtlar; geçmiş günün kaybını kapatan telafi de girildiği günde
    # (hangi günü kapattığı satırda yazar).
    entries = [
        e for items in te.load_entries(span, statuses=tuple(te.STATUSES)).values() for e in items if e.day == day
    ]
    text = te.digest_text(day, entries, names)
    if text is None:
        print(f"atlandı: {day} hiç zaman kaydı yok")
        return 0
    print(text)
    if args.send:
        from pusula.block_share import apply_shadow, post_cliq
        from pusula.card_share import post_channel_text, share_channel

        body, shadow, is_shadow = apply_shadow(text, f"#{share_channel()}")
        if is_shadow:
            post_cliq(body, shadow)
        else:
            post_channel_text(body)
        te.mark_digest(day)
    return 0


if __name__ == "__main__":
    sys.exit(main())
