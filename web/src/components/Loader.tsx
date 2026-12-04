/** Sayfa yüklenirken ortada pusula: iğne kuzeyi arar gibi döner. Kısa yüklemede görünmez (gecikmeli belirir). */
export function Loader({ label = "Yükleniyor", height = 360 }: { label?: string; height?: number }) {
  return (
    <div className="loader" style={{ minHeight: height }} role="status" aria-live="polite">
      <svg width="48" height="48" viewBox="0 0 24 24" fill="none" aria-hidden>
        <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="1.5" opacity="0.25" />
        <path className="loader-arc" d="M12 2a10 10 0 0 1 10 10" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
        <g className="loader-needle">
          <path d="M15.5 8.5 13 13l-4.5 2.5L11 11z" fill="currentColor" />
        </g>
        <circle cx="12" cy="12" r="1.1" fill="var(--page)" />
      </svg>
      <span>{label}</span>
    </div>
  );
}
