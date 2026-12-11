export default function BarChart({ data }: { data: { label: string; value: number }[] }) {
  if (data.length === 0) return <p className="muted">No sales yet.</p>;
  const W = 640, H = 200, pad = 28;
  const max = Math.max(...data.map((d) => d.value), 1);
  const bw = Math.min(56, (W - pad * 2) / data.length - 10);
  const step = (W - pad * 2) / data.length;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="Tickets sold per day">
      <line x1={pad} y1={H - pad} x2={W - pad} y2={H - pad} stroke="#000" strokeWidth="1.5" />
      {data.map((d, i) => {
        const h = ((H - pad * 2) * d.value) / max;
        const x = pad + i * step + (step - bw) / 2;
        return (
          <g key={d.label}>
            <rect x={x} y={H - pad - h} width={bw} height={h} fill="#000" />
            <text x={x + bw / 2} y={H - pad - h - 6} textAnchor="middle" fontSize="12" fill="#000">{d.value}</text>
            <text x={x + bw / 2} y={H - 8} textAnchor="middle" fontSize="11" fill="#555">{d.label}</text>
          </g>
        );
      })}
    </svg>
  );
}
