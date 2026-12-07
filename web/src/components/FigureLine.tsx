// One row of a company's figures: label, latest value, change and the quarters' line.
// The position page's "Key figures" and the Reports page show the same rows.
import type { FigureRow } from "../api/client";
import { amount, pct, percent, perShare, points, sharesOut, times } from "../format";
import { Sparkline } from "./Sparkline";

export function figure(unit: FigureRow["unit"], value: number, currency: string | null): string {
  switch (unit) {
    case "money":
      return amount(value, currency);
    case "per_share":
      return perShare(value, currency);
    case "percent":
      return percent(value);
    case "percent2":
      return percent(value, 2);
    case "times":
      return times(value);
    case "shares":
      return sharesOut(value);
    case "euros":
      return perShare(value, "EUR");
  }
}

export function changeText(row: FigureRow, currency: string | null): string | null {
  const change = row.change;
  if (!change) return null;
  if (change.kind === "none") return "none";
  if (change.kind === "note") return change.note ?? null;
  if (change.value === null || change.value === undefined) return null;
  if (change.kind === "percent") return pct(change.value);
  if (change.kind === "points") return points(change.value);
  if (change.kind === "was") return `was ${figure(row.unit, change.value, currency)}`;
  return figure(row.unit, change.value, currency);
}

export function FigureLine({ row, currency }: { row: FigureRow; currency: string | null }) {
  const change = changeText(row, currency);
  return (
    <div className="figure-row">
      <span>{row.label}</span>
      {row.value === null ? (
        <span className="figure-none">Not available</span>
      ) : (
        <span className="figure-value">{figure(row.unit, row.value, currency)}</span>
      )}
      {row.value === null ? (
        <span />
      ) : change === null ? (
        <span className="figure-none">Not available</span>
      ) : (
        <span className={`figure-change ${row.change?.tone ?? "flat"}`}>{change}</span>
      )}
      <Sparkline values={row.trend} />
    </div>
  );
}
