/** Pusula logosu: iğne açılışta sallanıp yerine oturur, arada bir hafifçe titrer, üstüne gelince yeniden döner (CSS: .logo). */
export function Logo({ size = 26 }: { size?: number }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="1.8" />
      <circle className="logo-ring" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="1.8" />
      <g className="logo-needle">
        <path d="M15.5 8.5 13 13l-4.5 2.5L11 11z" fill="currentColor" />
      </g>
      <circle cx="12" cy="12" r="1.1" fill="var(--page)" />
    </svg>
  );
}
