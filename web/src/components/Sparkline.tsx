/** Küçük eğri: değerler eskiden yeniye, en düşük–en yüksek arası ölçekli; son nokta işaretli. Boşsa çizmez. */
export function Sparkline({ values, label }: { values: number[]; label: string }) {
  if (values.length < 2) return null;
  const w = 140;
  const h = 36;
  // En düşükten en yükseğe ölçek: küçük değişim de görünsün.
  const lo = Math.min(...values);
  const span = Math.max(...values) - lo || 1;
  const pts = values.map((v, i) => [(i / (values.length - 1)) * w, h - 3 - ((v - lo) / span) * (h - 6)] as const);
  const [lx, ly] = pts[pts.length - 1];
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label={label}>
      <polyline points={pts.map(([x, y]) => `${x},${y}`).join(" ")} vectorEffect="non-scaling-stroke" />
      <circle cx={lx} cy={ly} r="2.5" />
    </svg>
  );
}
