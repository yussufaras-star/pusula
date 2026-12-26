"""Destek #53: Garanti hesap dökümünün başlık cümlesi ("Sayın …, … Hesap Hareketleri
bilgileriniz aşağıdaki gibidir") bakiyesiyle birlikte hareket olarak yüklenmişti. Okuma
düzeldi; bu betik daha önce yazılmış bu satırları listeler, --uygula ile siler.

    python scripts/ekstre_baslik_temizle.py            # yalnız listeler
    python scripts/ekstre_baslik_temizle.py --uygula   # siler
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from pusula.panel_data import connect  # noqa: E402

PATTERN = "%Hesap Hareketleri bilgileriniz%"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uygula", action="store_true")
    args = ap.parse_args()
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, booked_at, amount, currency FROM fin_transactions WHERE description ILIKE %s ORDER BY booked_at",
            (PATTERN,),
        ).fetchall()
        if args.uygula and rows:
            conn.execute("DELETE FROM fin_transactions WHERE id = ANY(%s)", ([r[0] for r in rows],))
            conn.commit()
    print(json.dumps({"satir": len(rows), "toplam": str(sum(r[2] for r in rows)),
                      "kayitlar": [[r[0], str(r[1]), str(r[2]), r[3]] for r in rows],
                      "silindi": args.uygula}, ensure_ascii=False))


if __name__ == "__main__":
    main()
