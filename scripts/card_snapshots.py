"""Kart görselleri — prim, temsilci tablosu, kayıp zaman ve haftanın tebrikleri ekip Cliq kanalına.

Paneli yerelde açar (uvicorn + derlenmiş arayüz), tek seferlik yönetici
oturumuyla kartların ekran görüntüsünü alır ve kanala gönderir.
Önce: npm --prefix web run build. Varsayılan gönderir; --out DIR yalnız kaydeder.
--cards prim,temsilciler,kayip hangi kartların gideceğini seçer; --sync önce
paneldeki "Verileri güncelle" ile aynı senkronu çalıştırır (güncel veri).
Tebrik kartı yalnız biten hafta tamamen analiz edilmiş ve daha önce gönderilmemişse gider
(pusula.praise.due_week); gönderilince kaydedilir, bir hafta bir kez gider.
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
# Görsele girmeyenler; web/src/components/ShareButton.tsx ile aynı.
SKIP = "[data-share-skip], .link-btn, .cm-orphans"
# (kart, başlık, sayfa)
CARDS = [
    ("prim", "Aylık prim hedefi", "canli"),
    ("temsilciler", "Temsilciler ve kayıp zaman", "canli"),
    ("tebrik", "Haftanın tebrikleri", "gorusmeler"),
]
# Kayıp zaman şeridi 23 Ekim'den beri Temsilciler tablosunda (ayrı kart yok).
ALIASES = {"kayip": "temsilciler"}


def _wait_up(proc: subprocess.Popen, timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("Panel sunucusu kapandı")
        try:
            urllib.request.urlopen(f"{BASE}/api/health", timeout=2)
            return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError("Panel sunucusu açılmadı")


def capture(out: Path | None, cards: list[tuple[str, str, str]], week: str | None = None) -> None:
    """week: Görüşme Analizleri'nde seçilecek hafta (YYYY-AA-GG)."""
    from playwright.sync_api import sync_playwright

    from pusula.metrics import TZ
    from pusula.panel_auth import ADMIN_EMAIL, AuthUser
    from pusula.web.auth import COOKIE_NAME, encode_session

    # Bu çalıştırmaya özel imza anahtarı: oturum yalnız bu yerel sunucuda geçer.
    os.environ["PUSULA_SESSION_SECRET"] = secrets.token_urlsafe(48)
    os.environ.pop("VERCEL", None)
    cookie = encode_session(AuthUser(email=ADMIN_EMAIL, role="admin", rep_id=None, full_name="Pusula"))
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "pusula.web.app:app", "--port", str(PORT), "--log-level", "warning"],
        env=os.environ.copy(),
    )
    try:
        _wait_up(server)
        stamp = datetime.now(TZ).strftime("%d.%m %H:%M")
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1440, "height": 1000},
                device_scale_factor=2,
                color_scheme="light",
                locale="tr-TR",
                timezone_id="Europe/Istanbul",
            )
            context.add_cookies([{"name": COOKIE_NAME, "value": cookie, "url": BASE}])
            page = context.new_page()
            shot = [_shoot(page, out, [c for c in cards if c[2] == r], r, week, stamp) for r in dict.fromkeys(c[2] for c in cards)]
            if not any(shot):
                raise RuntimeError("Hiçbir kart bulunamadı")
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)


def _shoot(page, out: Path | None, cards: list[tuple[str, str, str]], route: str, week: str | None, stamp: str) -> bool:
    """Sayfadaki kartları çeker ve gönderir (ya da kaydeder); hiçbiri bulunamazsa False."""
    from pusula.card_share import post_channel_image

    page.goto(f"{BASE}/#/{route}")
    if route == "gorusmeler" and week:
        # Sayfa en son analiz edilen haftayla açılır; gönderilecek hafta seçilir.
        page.wait_for_selector("select[aria-label='Hafta']", timeout=90_000)
        page.select_option("select[aria-label='Hafta']", week)
    ready = []
    for kart, baslik, _route in cards:
        try:
            page.wait_for_selector(f"[data-share='{kart}'] .card-body > :not(.skeleton)", timeout=90_000)
            ready.append((kart, baslik))
        except Exception as exc:  # noqa: BLE001 — bir kart bulunamazsa diğerleri yine gitsin
            print(f"{kart}: kart bulunamadı, atlandı ({type(exc).__name__})")
    if not ready:
        return False
    page.wait_for_load_state("networkidle")
    page.wait_for_function("!document.querySelector('[data-share] .skeleton')", timeout=60_000)
    # Yapışkan üst menü kartın başlığının üstüne biniyor; görselde menü yok.
    page.add_style_tag(content=f"{SKIP}, header{{display:none !important}}")
    for kart, baslik in ready:
        png = page.locator(f"[data-share='{kart}']").screenshot()
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{kart}.png").write_bytes(png)
            print(f"{kart}: {len(png)} bayt kaydedildi")
            continue
        ids = post_channel_image(png, f"pusula-{kart}.png", f"{baslik} · {stamp}")
        print(f"{kart}: kanala gönderildi {ids}")
        if kart == "tebrik" and week:
            from pusula.praise import mark_shared

            mark_shared(date.fromisoformat(week), "pusula")
    return True


def sync() -> None:
    """Paneldeki 'Verileri güncelle' ile aynı senkron; hata görseli durdurmaz."""
    from pusula.db.client import reset_pool
    from pusula.live_ingest import run_live_ingest
    from pusula.metrics import TZ

    try:
        report = run_live_ingest(datetime.now(TZ), force=True, all_steps=True)
    except Exception as exc:  # noqa: BLE001 — eski veriyle de görsel gitsin
        print(f"senkron başarısız: {exc}")
        return
    finally:
        # Panel sunucusu kendi havuzunu açar; pooler'ın 15 bağlantı sınırı.
        reset_pool()
    failed = [k for k, v in (report.get("steps") or {}).items() if isinstance(v, dict) and v.get("error")]
    status = report.get("skipped") or f"{report.get('seconds')} sn"
    print(f"senkron: {status}; hata: {failed or 'yok'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Göndermeden bu klasöre kaydet")
    parser.add_argument("--cards", default="prim,temsilciler", help="Virgülle kart adları")
    parser.add_argument("--sync", action="store_true", help="Önce verileri güncelle")
    args = parser.parse_args()
    wanted = {ALIASES.get(c.strip(), c.strip()) for c in args.cards.split(",") if c.strip()}
    unknown = wanted - {c[0] for c in CARDS}
    if unknown or not wanted:
        parser.error(f"Bilinmeyen kart: {', '.join(sorted(unknown)) or 'boş'}")
    week = None
    if "tebrik" in wanted:
        from pusula.praise import due_week

        try:
            due = due_week()
        except Exception as exc:  # noqa: BLE001 — tebrik denetimi diğer kartları durdurmasın
            print(f"tebrik: denetlenemedi ({exc})")
            due = None
        if due:
            week = due.isoformat()
        else:
            wanted.discard("tebrik")
            print("tebrik: gönderilecek hafta yok (analiz bitmedi, tebrik alan yok ya da gönderildi)")
            if not wanted:
                return
    if args.sync:
        sync()
    capture(args.out, [c for c in CARDS if c[0] in wanted], week)


if __name__ == "__main__":
    main()
