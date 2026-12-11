import { Seat } from "../api";

interface Props { seats: Seat[]; selected: Set<number>; mine: Set<number>; disabled: boolean; onToggle: (id: number) => void }

export default function SeatMap({ seats, selected, mine, disabled, onToggle }: Props) {
  const rows = new Map<string, Seat[]>();
  for (const s of seats) rows.set(s.label[0], [...(rows.get(s.label[0]) ?? []), s]);
  return (
    <div className="seatmap">
      <div className="stage">STAGE</div>
      {[...rows.entries()].map(([row, list]) => (
        <div className="row" key={row}>
          <span className="rowlabel">{row}</span>
          {list.map((s) => {
            const isMine = mine.has(s.id);
            const isSel = selected.has(s.id);
            const cls = isMine ? "mine" : isSel ? "selected" : s.status.toLowerCase();
            const clickable = !disabled && s.status === "AVAILABLE";
            return (
              <button key={s.id} className={`seat ${cls}`} disabled={!clickable && !(isSel && !disabled)}
                title={`${s.label}: ${s.status.toLowerCase()}`} aria-label={`Seat ${s.label} ${s.status.toLowerCase()}`}
                onClick={() => onToggle(s.id)}>
                {s.status === "HELD" && !isMine ? "×" : s.label.slice(1)}
              </button>
            );
          })}
          <span className="rowlabel">{row}</span>
        </div>
      ))}
      <div className="legend">
        <span><i className="seat available" />Available</span>
        <span><i className="seat selected" />Selected</span>
        <span><i className="seat mine" />Your hold</span>
        <span><i className="seat held">×</i>Held by others</span>
        <span><i className="seat booked" />Sold</span>
      </div>
    </div>
  );
}
