import { useState } from "react";
import { toPng } from "html-to-image";

import { api } from "../api";

/** Görsele girmeyenler. scripts/card_snapshots.py aynı seçiciyi kullanır. */
const SKIP = "[data-share-skip], .link-btn, .cm-orphans";

/** Kartın görselini ekip Cliq kanalına gönderir. Butonun içinde bulunduğu
 * [data-share] kartını çeker; panel eylemleri (bağlantı butonları vb.) görselde yer almaz.
 * donem: haftalık kartın haftası; sunucu gönderimi kaydeder (otomatik iş tekrar göndermez).
 * finans: finans paneli kartı; sunucu yalnız #headquarters kanalına gönderir.
 * buyuk: uzun tablolu kart; görsel sabit genişlikte ve büyük yazıyla çekilir (Cliq'te okunur kalsın).
 * link: finans mesajına eklenecek panel yolu ("#/finans/…"); ayrıntı panelde açılır. */
export function ShareButton({
  kart,
  baslik,
  donem,
  finans,
  buyuk,
  link,
}: {
  kart: string;
  baslik: string;
  donem?: string;
  finans?: boolean;
  buyuk?: boolean;
  link?: string;
}) {
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  const [error, setError] = useState("");
  const target = finans ? "#headquarters kanalına" : "ekip Cliq kanalına";

  async function share(button: HTMLButtonElement) {
    const card = button.closest<HTMLElement>("[data-share]");
    if (!card) return;
    if (!window.confirm(`"${baslik}" kartının görseli ${target} gönderilsin mi?`)) return;
    setState("busy");
    setError("");
    try {
      const background = getComputedStyle(document.body).backgroundColor;
      const options = {
        backgroundColor: background,
        filter: (node: HTMLElement) => !(node instanceof HTMLElement && node.matches(SKIP)),
      };
      if (buyuk) {
        card.classList.add("share-big");
        await new Promise((r) => requestAnimationFrame(() => r(null)));
      }
      let png: string;
      try {
        png = await toPng(card, { ...options, pixelRatio: 2 });
        // Base64 ~4/3 büyür; sunucu sınırı 3 MB.
        if (png.length > 3.9e6) png = await toPng(card, { ...options, pixelRatio: 1 });
      } finally {
        card.classList.remove("share-big");
      }
      if (finans) await api("/api/finance/share-card", { method: "POST", body: JSON.stringify({ kart, baslik, png, link }) });
      else await api("/api/share-card", { method: "POST", body: JSON.stringify({ kart, baslik, png, donem }) });
      setState("done");
      window.setTimeout(() => setState("idle"), 4000);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setState("error");
    }
  }

  return (
    <button
      className="btn share-btn"
      data-share-skip
      disabled={state === "busy"}
      title={state === "error" ? error : `Kartın görselini ${target} gönder`}
      onClick={(e) => share(e.currentTarget)}
    >
      {state === "busy" ? "Gönderiliyor…" : state === "done" ? "Cliq'e gönderildi ✓" : state === "error" ? "Gönderilemedi — tekrar dene" : "Cliq'e gönder"}
    </button>
  );
}
