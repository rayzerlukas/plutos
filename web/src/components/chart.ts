// The arithmetic of the line chart, kept apart from the drawing so it can be tested alone.
// The plot is a 1000 x 260 box that the browser stretches to the available width.

export const PLOT_WIDTH = 1000;
export const PLOT_HEIGHT = 260;

export type ChartPoint = {
  /** ISO time of the point. */
  t: string;
  value: number;
  /** Performance since the first point in percent, with added money left out. */
  performance_pct?: number | null;
};

export type Scale = { low: number; high: number };

/** The value range of the plot: the data with a tenth of headroom above and below. */
export function scaleOf(values: readonly number[]): Scale {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const pad = (max - min) * 0.1 || 1;
  return { low: min - pad, high: max + pad };
}

export function xOf(index: number, count: number): number {
  return count < 2 ? 0 : (index / (count - 1)) * PLOT_WIDTH;
}

export function yOf(value: number, scale: Scale): number {
  return PLOT_HEIGHT - ((value - scale.low) / (scale.high - scale.low)) * PLOT_HEIGHT;
}

export function linePath(values: readonly number[], scale: Scale): string {
  const count = values.length;
  return values
    .map((v, i) => `${i ? "L" : "M"}${xOf(i, count).toFixed(1)} ${yOf(v, scale).toFixed(1)}`)
    .join(" ");
}

export function areaPath(values: readonly number[], scale: Scale): string {
  return `${linePath(values, scale)} L${PLOT_WIDTH} ${PLOT_HEIGHT} L0 ${PLOT_HEIGHT} Z`;
}

export const EURO_STEPS = [
  1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2000, 5000, 10_000, 25_000, 50_000, 100_000, 250_000,
  500_000, 1_000_000,
];

/** Round grid values inside the scale: the smallest step that gives at most four lines. */
export function ticksOf(scale: Scale, steps: readonly number[] = EURO_STEPS): number[] {
  const span = scale.high - scale.low;
  const step = steps.find((s) => span / s <= 4) ?? steps[steps.length - 1] ?? 1;
  const out: number[] = [];
  for (let t = Math.ceil(scale.low / step) * step; t <= scale.high; t += step) {
    out.push(Math.round(t * 100) / 100);
  }
  return out;
}

/** The point nearest to a horizontal position, given as a fraction of the plot width. */
export function indexAt(fraction: number, count: number): number {
  const clamped = Math.min(1, Math.max(0, fraction));
  return Math.round(clamped * (count - 1));
}

export type Measure = {
  from: number;
  to: number;
  /** Change of the value between the two points. */
  change: number;
  /** Performance between the two points in percent. */
  performancePct: number;
};

/**
 * The gain between two points, whichever was clicked first.
 *
 * Where the points carry a performance, that is chained, so money added in between does
 * not count; otherwise the performance is the plain change of the value.
 */
export function measure(points: readonly ChartPoint[], a: number, b: number): Measure | null {
  const from = Math.min(a, b);
  const to = Math.max(a, b);
  const first = points[from];
  const last = points[to];
  if (!first || !last) return null;
  const p0 = first.performance_pct;
  const p1 = last.performance_pct;
  let performancePct = first.value ? (last.value / first.value - 1) * 100 : 0;
  if (typeof p0 === "number" && typeof p1 === "number") {
    performancePct = ((1 + p1 / 100) / (1 + p0 / 100) - 1) * 100;
  }
  return { from, to, change: last.value - first.value, performancePct };
}

/** How far down the plot a value sits, as a CSS percentage. */
export function topOf(value: number, scale: Scale): string {
  return `${(yOf(value, scale) / (PLOT_HEIGHT / 100)).toFixed(2)}%`;
}

/** A position inside the plot as CSS percentages. */
export function positionOf(points: readonly ChartPoint[], index: number, scale: Scale) {
  const value = points[index]?.value ?? scale.low;
  return {
    left: `${(xOf(index, points.length) / (PLOT_WIDTH / 100)).toFixed(2)}%`,
    top: topOf(value, scale),
  };
}
