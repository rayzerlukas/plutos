import { sparkPath } from "./chart";

/** A small line for a table row. `tone` colours it; without one it is grey. */
export function Sparkline({ values, tone }: { values: readonly number[]; tone?: "up" | "down" }) {
  return (
    <svg
      className={`spark ${tone ?? ""}`}
      viewBox="0 0 100 28"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path d={sparkPath(values)} />
    </svg>
  );
}
