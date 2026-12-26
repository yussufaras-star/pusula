"""Mentor primi Cliq mesajları: pazartesi gidişat, ay sonu kesin prim.

Kullanım:
    python scripts/mentor_prim.py                 # bugün gidecek mesajları yazdırır
    python scripts/mentor_prim.py --send          # gönderir (her mesaj bir kez)
    python scripts/mentor_prim.py --day 2027-01-04 --send

Her sabah gun-saati.yml'den çalışır:
- Pazartesi: bu ayın gidişatı her mentora. Ekip hedefi olmayan ayda ya da sipariş verisi
  3 günden eskiyse gitmez (Rexven verisi NetBird'le gelir; eski veriyle prim söylenmez).
- Geçen ayın verisi tamamlandıysa (ayın son günü dahil) kesin prim her mentora ve ödeme
  özeti MENTOR_PRIM_ALICI kişilerine; bir kez.
Gölge mod (PUSULA_SHADOW_EMAIL) hepsini o adrese çevirir; MENTOR_PRIM_LIVE=1 mentorlara gönderir.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from pusula import mentor_prim as mp
from pusula.block_share import post_cliq, shadow_email
from pusula.metrics import TZ

STALE_DAYS = 3


def deliver(text: str, to: str, send: bool) -> bool | None:
    """Gönderir; gölge mi döner. send=False ise yalnız yazdırır (None)."""
    shadow = None if os.environ.get("MENTOR_PRIM_LIVE") == "1" else shadow_email()
    print(f"--- {to}{' (gölge: ' + shadow + ')' if shadow else ''}\n{text}\n")
    if not send:
        return None
    if shadow:
        post_cliq(f"[golge] normalde {to} adresine giderdi\n{text}", shadow)
    else:
        post_cliq(text, to)
    return bool(shadow)


def run_final(month: date, now: datetime, send: bool, emails: dict[str, str]) -> None:
    data = mp.load_mentor_prim(month, now)
    period = mp.month_key(month)
    if data["team"]["hedef"] is None or not data["kapandi"]:
        print(f"kesin prim atlandı: {period} {'hedefi yok' if data['team']['hedef'] is None else 'verisi tamamlanmadı'}")
        return
    done = mp.sent("kesin", period)
    for m in data["mentors"]:
        to = emails.get(m["rep_id"])
        if m["rep_id"] in done or not to:
            continue
        shadow = deliver(mp.final_text(data, m), to, send)
        if shadow is not None:
            mp.mark_sent("kesin", period, m["rep_id"], shadow)
    recipients = os.environ.get("MENTOR_PRIM_ALICI", "").strip()
    if recipients and "ozet" not in done:
        shadow = deliver(mp.summary_text(data), recipients, send)
        if shadow is not None:
            mp.mark_sent("kesin", period, "ozet", shadow)


def run_weekly(day: date, now: datetime, send: bool, emails: dict[str, str]) -> None:
    month = day.replace(day=1)
    data = mp.load_mentor_prim(month, now)
    period = day.isoformat()
    if data["team"]["hedef"] is None or not data["available"]:
        print(f"gidişat atlandı: {mp.month_key(month)} {'hedefi yok' if data['team']['hedef'] is None else 'verisi yok'}")
        return
    if (day - date.fromisoformat(data["veri_sonu"])).days > STALE_DAYS:
        print(f"gidişat atlandı: sipariş verisi {data['veri_sonu']} tarihinde kaldı")
        return
    done = mp.sent("hafta", period)
    for m in data["mentors"]:
        to = emails.get(m["rep_id"])
        if m["rep_id"] in done or not to:
            continue
        shadow = deliver(mp.weekly_text(data, m), to, send)
        if shadow is not None:
            mp.mark_sent("hafta", period, m["rep_id"], shadow)


def main() -> int:
    parser = argparse.ArgumentParser(description="Mentor primi Cliq mesajları.")
    parser.add_argument("--day", type=date.fromisoformat, default=None, help="Gün (YYYY-AA-GG); varsayılan bugün")
    parser.add_argument("--send", action="store_true", help="Cliq'e gönder")
    args = parser.parse_args()
    load_dotenv()
    now = datetime.now(TZ)
    day = args.day or now.date()
    emails = mp.mentor_emails()
    run_final((day.replace(day=1) - timedelta(days=1)).replace(day=1), now, args.send, emails)
    if day.weekday() == 0:
        run_weekly(day, now, args.send, emails)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
