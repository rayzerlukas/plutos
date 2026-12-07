// The time ranges every page offers, and how they are worded.
import type { Range } from "./api/client";
import { clock, dayMonth, monthYear, weekdayClock } from "./format";

export const RANGES: readonly Range[] = ["1D", "1W", "1M", "3M", "6M", "1Y", "5Y", "All"];

/** Behind a figure: "+4.0% in the last month". */
export const WORDS: Record<Range, string> = {
  "1D": "today",
  "1W": "this week",
  "1M": "in the last month",
  "3M": "in the last 3 months",
  "6M": "in the last 6 months",
  "1Y": "in the last year",
  "5Y": "in the last 5 years",
  All: "since the start",
};

/** As a column head. */
export const HEADS: Record<Range, string> = {
  "1D": "Today",
  "1W": "Last 7 days",
  "1M": "Last month",
  "3M": "Last 3 months",
  "6M": "Last 6 months",
  "1Y": "Last year",
  "5Y": "Last 5 years",
  All: "Since the start",
};

const DAY_MS = 86_400_000;

/**
 * How the time of a point is written: by the clock within a day, by date beyond it, by
 * month where the line is long. `end` is the time of the last point.
 */
export function whenOf(range: Range, intraday: boolean, end: string, timeZone: string) {
  const last = new Date(end).getTime();
  return (point: { t: string }) => {
    const at = new Date(point.t);
    if (range === "1D" && intraday) return clock(at, timeZone);
    if (range === "1W" && intraday) return weekdayClock(at, timeZone);
    const daysBack = (last - at.getTime()) / DAY_MS;
    return daysBack > 300 ? monthYear(at, timeZone) : dayMonth(at, timeZone);
  };
}
