"""SatıCan akşam aramaları: saatlik iş (block-ingest) 19:07'de son kez çalışır; bu iş arama penceresi
kapanana (21:00) dek listeyi aramayı sürdürür, sonra son görüşmelerin sonucunu (Zoho, Cliq) işler.
block-ingest'in 19:07 çalışması başlatır; aynı eşzamanlılık grubunda, o bitince başlar."""

from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

# İş akışı betiği doğrudan çalıştırır: paket kökü yolda olmalı (2 Oca: ilk akşam "No module named 'pusula'").
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv()

from pusula import satican_arama, satican_rapor, satican_sonrasi  # noqa: E402
from pusula.metrics import TZ  # noqa: E402

IDLE = 600  # sn; liste boşsa yeni kural kaydı için bekleme
SETTLE = 600  # sn; pencere kapandıktan sonra son görüşmelerin bitmesi


def main() -> int:
    while satican_arama.in_window(datetime.now(TZ)):
        result = satican_arama.hourly()
        print(f"satican_arama: {result}", flush=True)
        print(f"satican_sonrasi: {satican_sonrasi.process()}", flush=True)
        sent = result["gonderim"]
        if "neden" in sent and sent["neden"] != "arama saati dışı":
            break
        if not sent.get("gonderilen") and not sent.get("hata"):
            time.sleep(IDLE)
    time.sleep(SETTLE)
    print(f"satican_arama: {satican_arama.refresh()}", flush=True)
    print(f"satican_sonrasi: {satican_sonrasi.process()}", flush=True)
    # Gün sonu raporu yöneticiye (Yusuf, 2 Oca 2027); aynı gün ikinci kez gitmez.
    print(f"satican_rapor: {satican_rapor.send_day()}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
