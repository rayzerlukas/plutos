// Words and geometry for what the reads job stored: how a quarter stood against the
// company's own guidance, and where the marks of the small plots sit.
import type { Changed, Kept, Reaction, Verdict } from "../api/client";
import { amount, pct, percent, points } from "../format";

export const VERDICTS: Record<Verdict, { symbol: string; short: string; long: string }> = {
  more: { symbol: "▲", short: "Did more", long: "Did more than it said" },
  as_said: { symbol: "●", short: "As said", long: "Did what it said" },
  short: { symbol: "▼", short: "Fell short", long: "Fell short of what it said" },
  none: { symbol: "–", short: "No guidance", long: "Gave no guidance" },
};

export const KEPT: Record<Kept["verdict"], { symbol: string; word: string; tone: string }> = {
  above: { symbol: "▲", word: "Above", tone: "up" },
  as_said: { symbol: "●", word: "As said", tone: "flat" },
  short: { symbol: "▼", word: "Short", tone: "down" },
};

const percentOf = (share: number) => `${(share * 100).toFixed(1)}%`;

export type ChangedLine = { label: string; text: string | null; missing: string };

/**
 * The lines of "What changed since last quarter". A line without text says what is
 * missing: a figure is "Not available", a range the company did not give "Not reported".
 */
export function changedLines(changed: Changed, currency: string | null): ChangedLine[] {
  const range = (unit: "money" | "percent", low: number, high: number) =>
    unit === "money"
      ? `${amount(low, currency)} to ${amount(high, currency)}`
      : `${percent(low)} to ${percent(high)}`;
  const against = [
    changed.revenue_on_quarter_pct === null
      ? null
      : `${pct(changed.revenue_on_quarter_pct)} on the previous quarter`,
    changed.revenue_on_year_pct === null
      ? null
      : `${pct(changed.revenue_on_year_pct)} on a year ago`,
  ].filter((part) => part !== null);
  const lines: ChangedLine[] = [
    {
      label: "Revenue",
      text:
        changed.revenue === null
          ? null
          : `${amount(changed.revenue, currency)}${against.length ? `, ${against.join(" and ")}` : ""}.`,
      missing: "Not available",
    },
    {
      label: "Operating margin",
      text:
        changed.operating_margin === null
          ? null
          : changed.operating_margin_points === null
            ? `${percent(changed.operating_margin)}.`
            : `${percent(changed.operating_margin)}, ${points(changed.operating_margin_points)} on a year ago.`,
      missing: "Not available",
    },
    {
      label: "Free cash flow",
      text:
        changed.free_cash_flow === null
          ? null
          : changed.free_cash_flow_margin === null
            ? `${amount(changed.free_cash_flow, currency)} in the quarter.`
            : `${amount(changed.free_cash_flow, currency)} in the quarter, ${percent(changed.free_cash_flow_margin)} of revenue.`,
      missing: "Not available",
    },
  ];
  for (const move of changed.guidance) {
    const now = range(move.unit, move.low, move.high);
    lines.push({
      label: move.label,
      text:
        move.was_low === null || move.was_high === null
          ? `${now}.`
          : `${now}, against ${range(move.unit, move.was_low, move.was_high)} a quarter ago.`,
      missing: "Not reported",
    });
  }
  if (changed.guidance.length === 0) {
    lines.push({ label: "Guidance for next quarter", text: null, missing: "Not reported" });
  }
  return lines;
}

/** How high each bar stands, the largest filling the box; no bar is lower than 4%. */
export function barHeights(values: number[]): string[] {
  const top = Math.max(...values, 0);
  return values.map((value) => `${Math.max(4, top > 0 ? (value / top) * 100 : 0).toFixed(1)}%`);
}

/**
 * Where the band (what the company said) and the mark (what it did) sit on a line that
 * leaves three quarters of the band's width free on both sides.
 */
export function bandOf(low: number, high: number, did: number) {
  const width = high - low || Math.abs(low) * 0.02 || 1;
  const from = Math.min(low, did) - width * 0.75;
  const to = Math.max(high, did) + width * 0.75;
  const at = (value: number) => (value - from) / (to - from);
  return {
    left: percentOf(at(low)),
    width: percentOf(at(high) - at(low)),
    mark: percentOf(at(did)),
  };
}

/** The price line around a report in a box 200 wide and 100 high, with its two marks. */
export function reactionPlot(reaction: Reaction) {
  const closes = reaction.prices.map((p) => p.close);
  const low = Math.min(...closes);
  const high = Math.max(...closes);
  const pad = (high - low) * 0.12 || 1;
  const last = Math.max(closes.length - 1, 1);
  const x = (index: number) => (index / last) * 200;
  const y = (close: number) => 100 - ((close - (low - pad)) / (high - low + 2 * pad)) * 100;
  const indexOf = (day: string) => reaction.prices.findIndex((p) => p.day === day);
  const mark = (day: string) => {
    const index = indexOf(day);
    const point = reaction.prices[index];
    return point
      ? { left: `${(x(index) / 2).toFixed(1)}%`, top: `${y(point.close).toFixed(1)}%` }
      : null;
  };
  return {
    path: closes.map((c, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(c).toFixed(1)}`).join(" "),
    before: mark(reaction.before),
    after: mark(reaction.day),
    daysBefore: Math.max(indexOf(reaction.before), 0),
    daysAfter: closes.length - 1 - Math.max(indexOf(reaction.before), 0),
  };
}

/** Where a day sits on a line from `start` over `days` days, as a share from 0 to 1. */
export function dayShare(day: string, start: string, days: number): number {
  const ms = Date.parse(`${day}T12:00:00Z`) - Date.parse(`${start}T12:00:00Z`);
  return ms / 86_400_000 / days;
}

/** The calendar day `days` after `day`, as 2026-12-07. */
export function addDays(day: string, days: number): string {
  return new Date(Date.parse(`${day}T12:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
}

/** The first days of the months inside a span of days. */
export function monthStarts(start: string, days: number): string[] {
  const out: string[] = [];
  const at = new Date(`${start.slice(0, 7)}-01T12:00:00Z`);
  const end = addDays(start, days);
  for (;;) {
    at.setUTCMonth(at.getUTCMonth() + 1);
    const day = at.toISOString().slice(0, 10);
    if (day > end) return out;
    out.push(day);
  }
}
