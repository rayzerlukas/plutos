// The geometry of the "Rates and inflation" plots: a step line for the policy rate and a
// line for inflation over the same months, in a 590 x 200 box as in the mockup.

export const WIDTH = 590;
export const HEIGHT = 200;
const STEP = 2;

export type RateScale = { low: number; high: number; ticks: number[] };
type Values = readonly (number | null)[];

/** From 0 to 6 percent, widened in steps of two where a value lies outside. */
export function scaleOf(...series: Values[]): RateScale {
  const present = series.flat().filter((v): v is number => v !== null);
  const high = Math.max(6, Math.ceil(Math.max(0, ...present) / STEP) * STEP);
  const low = Math.min(0, Math.floor(Math.min(0, ...present) / STEP) * STEP);
  const ticks: number[] = [];
  for (let tick = low; tick <= high; tick += STEP) ticks.push(tick);
  return { low, high, ticks };
}

export function xOf(index: number, count: number): number {
  return count > 1 ? (index / (count - 1)) * WIDTH : 0;
}

export function yOf(value: number, scale: RateScale): number {
  return HEIGHT - ((value - scale.low) / (scale.high - scale.low)) * HEIGHT;
}

/** How far down the plot a value sits, as a CSS percentage. */
export function topOf(value: number, scale: RateScale): string {
  return `${((yOf(value, scale) / HEIGHT) * 100).toFixed(1)}%`;
}

/** How far right the plot a month sits, as a CSS percentage. */
export function leftOf(index: number, count: number): string {
  return `${((xOf(index, count) / WIDTH) * 100).toFixed(2)}%`;
}

/** A line that holds its level and steps where the value changes; months without a
 * value interrupt it. */
export function stepPath(values: Values, scale: RateScale): string {
  const out: string[] = [];
  let before: number | null = null;
  values.forEach((value, i) => {
    if (value === null) {
      before = null;
      return;
    }
    const x = xOf(i, values.length).toFixed(1);
    const y = yOf(value, scale).toFixed(1);
    if (before === null) out.push(`M${x} ${y}`);
    else out.push(value === before ? `H${x}` : `H${x} V${y}`);
    before = value;
  });
  return out.join(" ");
}

/** A line through the months that have a value. */
export function linePath(values: Values, scale: RateScale): string {
  const out: string[] = [];
  values.forEach((value, i) => {
    if (value === null) return;
    const x = xOf(i, values.length).toFixed(1);
    out.push(`${out.length ? "L" : "M"}${x} ${yOf(value, scale).toFixed(1)}`);
  });
  return out.join(" ");
}

/** The month under a pointer: `fraction` is how far right in the plot it is, 0 to 1. */
export function monthAt(fraction: number, count: number): number {
  const clamped = Math.min(1, Math.max(0, fraction));
  return Math.round(clamped * (count - 1));
}
