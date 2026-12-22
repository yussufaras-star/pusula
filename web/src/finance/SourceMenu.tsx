import { useEffect, useState } from "react";

const WIDTH = 320;

/** Rakama sağ tık (telefonda uzun basma): verinin ilk geldiği kaynak. data-kaynak taşıyan en yakın
 *  öğenin notu imlecin yanında açılır; tıklama, kaydırma ya da Esc kapatır. Notu olmayan yerde
 *  tarayıcının kendi menüsü açılır. */
export function SourceMenu() {
  const [tip, setTip] = useState<{ x: number; y: number; text: string } | null>(null);
  useEffect(() => {
    const open = (e: MouseEvent) => {
      const el = e.target instanceof Element ? e.target.closest<HTMLElement>("[data-kaynak]") : null;
      const text = el?.dataset.kaynak;
      if (!text) return;
      e.preventDefault();
      setTip({ x: e.clientX, y: e.clientY, text });
    };
    const close = () => setTip(null);
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("contextmenu", open);
    document.addEventListener("click", close);
    document.addEventListener("keydown", key);
    window.addEventListener("scroll", close, true);
    return () => {
      document.removeEventListener("contextmenu", open);
      document.removeEventListener("click", close);
      document.removeEventListener("keydown", key);
      window.removeEventListener("scroll", close, true);
    };
  }, []);
  if (!tip) return null;
  const left = Math.max(8, Math.min(tip.x + 4, window.innerWidth - WIDTH - 8));
  const top = Math.max(8, Math.min(tip.y + 4, window.innerHeight - 140));
  return (
    <div className="src-tip" role="tooltip" style={{ left, top }}>
      <div className="src-tip-head">Kaynak</div>
      {tip.text}
    </div>
  );
}
