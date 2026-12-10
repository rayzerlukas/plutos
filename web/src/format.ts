// How figures and times are written, the same on every page. The words and layouts are
// the mockup's (`design/mockup/`): en-GB, the euro sign in front, a real minus sign.

const MINUS = "−";

export function eur(value: number): string {
  const rounded = Math.round(value);
  return `${rounded < 0 ? MINUS : ""}€${Math.abs(rounded).toLocaleString("en-GB")}`;
}

export function signedEur(value: number): string {
  return `${value >= 0 ? "+" : MINUS}${eur(Math.abs(value))}`;
}

export function pct(value: number): string {
  if (Math.abs(value) < 0.05) return "0.0%";
  return `${value >= 0 ? "+" : MINUS}${Math.abs(value).toFixed(1)}%`;
}

/** A share of the whole: 21.9%. */
export function share(value: number): string {
  return `${value.toFixed(1)}%`;
}

/** A price of one share: €149.82, and €1,204 from a thousand up. */
export function price(value: number): string {
  return Math.abs(value) < 1000
    ? `${value < 0 ? MINUS : ""}€${Math.abs(value).toFixed(2)}`
    : eur(value);
}

export function signedPrice(value: number): string {
  return `${value >= 0 ? "+" : MINUS}${price(Math.abs(value))}`;
}

/** Euros with cents where there are any: €574, €573.83. */
export function cents(value: number): string {
  if (Math.abs(value - Math.round(value)) <= 0.004) return eur(value);
  const text = Math.abs(value).toLocaleString("en-GB", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${value < 0 ? MINUS : ""}€${text}`;
}

/**
 * A level on the Market board: 6,912 · $36.40 · 1.164. From a thousand up it is written
 * without digits behind the point.
 */
export function level(value: number, prefix: string, decimals: number): string {
  const text =
    Math.abs(value) >= 1000
      ? Math.round(Math.abs(value)).toLocaleString("en-GB")
      : Math.abs(value).toFixed(decimals);
  return `${value < 0 ? MINUS : ""}${prefix}${text}`;
}

/** A policy rate: 3.89%, 2.5%, 4.0%. */
export function ratePct(value: number): string {
  return `${value.toFixed(2).replace(/0$/, "")}%`;
}

/** A policy rate that is a range: 3.75–4.00%. */
export function rateRange(low: number, high: number): string {
  return `${low.toFixed(2)}–${high.toFixed(2)}%`;
}

/** An index value as it was published: 71, 51.5. */
export function indexValue(value: number): string {
  return `${value < 0 ? MINUS : ""}${Math.abs(value).toFixed(1).replace(/\.0$/, "")}`;
}

/** A change in points: +0.5 pts, −5 points, unchanged. */
export function pointsChange(value: number, unit: string): string {
  if (Math.abs(value) < 0.05) return "unchanged";
  return `${value >= 0 ? "+" : MINUS}${indexValue(Math.abs(value))} ${unit}`;
}

/** An axis label for a share price: €150, €2.5, €1.2K. */
export function priceShort(value: number): string {
  return Math.abs(value) >= 1000 ? `€${value / 1000}K` : `€${value}`;
}

/** A number of shares: 28, 0.5, 1,200. */
export function count(value: number): string {
  return value.toLocaleString("en-GB", { maximumFractionDigits: 4 });
}

/**
 * An amount of bitcoin: 0.0612 BTC, and down to the smallest unit where there is one,
 * 0.06120027 BTC. `digits` cuts it short where there is little room.
 */
export function coins(value: number, digits = 8): string {
  const text = Math.abs(value).toLocaleString("en-GB", {
    minimumFractionDigits: 4,
    maximumFractionDigits: digits,
  });
  return `${value < 0 ? MINUS : ""}${text} BTC`;
}

export function signedCoins(value: number): string {
  return `${value >= 0 ? "+" : MINUS}${coins(Math.abs(value))}`;
}

/** An axis label in percent: +10%, −2.5%, 0%. */
export function pctShort(value: number): string {
  const rounded = Math.round(value * 100) / 100;
  if (rounded === 0) return "0%";
  return `${rounded > 0 ? "+" : MINUS}${Math.abs(rounded)}%`;
}

/** An axis label: €24K, €23.5K, €500. */
export function eurShort(value: number): string {
  const rounded = Math.round(value);
  return Math.abs(rounded) >= 1000 ? `€${rounded / 1000}K` : `€${rounded}`;
}

/** What a Claude run cost. The API bills in US dollars. */
export function usd(value: number): string {
  if (value > 0 && value < 0.01) return "<$0.01";
  return `$${value.toFixed(2)}`;
}

// --- a company's figures, in the currency it reports in ---

const SIGNS: Record<string, string> = { USD: "$", EUR: "€", GBP: "£" };

function sign(currency: string | null): string {
  return currency ? (SIGNS[currency] ?? `${currency} `) : "";
}

/** A large amount: $39.0bn, $1.20tn, $900m, −$1.2bn. */
export function amount(value: number, currency: string | null): string {
  const billions = Math.abs(value) / 1e9;
  let text = `${Math.round(billions * 1000)}m`;
  if (billions >= 1000) text = `${(billions / 1000).toFixed(2)}tn`;
  else if (billions >= 1) text = `${billions.toFixed(1)}bn`;
  return `${value < 0 ? MINUS : ""}${sign(currency)}${text}`;
}

/** An amount a share: $2.46, −$0.44. */
export function perShare(value: number, currency: string | null): string {
  return `${value < 0 ? MINUS : ""}${sign(currency)}${Math.abs(value).toFixed(2)}`;
}

/** A percentage as it stands, without a plus sign: 61.0%, −8.0%, 0.03%. */
export function percent(value: number, decimals = 1): string {
  return `${value < 0 ? MINUS : ""}${Math.abs(value).toFixed(decimals)}%`;
}

/** How many times one figure goes into another: 47.2, 131, or "none" where it says nothing. */
export function times(value: number): string {
  if (!(value > 0 && value < 2000)) return "none";
  return value >= 100 ? String(Math.round(value)) : value.toFixed(1);
}

/** A number of shares a company has out: 24.10bn. */
export function sharesOut(value: number): string {
  return `${(value / 1e9).toFixed(2)}bn`;
}

/** A change of a percentage in points: +2.0 pts, −1.0 pts, unchanged. */
export function points(value: number): string {
  if (Math.abs(value) < 0.05) return "unchanged";
  return `${value >= 0 ? "+" : MINUS}${Math.abs(value).toFixed(1)} pts`;
}

/** How long something took: 310 ms, 3 s, 2.1 s, 4 min 12 s. */
export function took(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const seconds = ms / 1000;
  if (seconds < 10 && Math.round(seconds * 10) % 10 !== 0) return `${seconds.toFixed(1)} s`;
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const whole = Math.round(seconds);
  const rest = whole % 60;
  return rest ? `${Math.floor(whole / 60)} min ${rest} s` : `${Math.floor(whole / 60)} min`;
}

function parts(at: Date, timeZone: string, options: Intl.DateTimeFormatOptions) {
  const out: Record<string, string> = {};
  for (const part of new Intl.DateTimeFormat("en-GB", { timeZone, ...options }).formatToParts(at)) {
    out[part.type] = part.value;
  }
  // en-GB shortens September to four letters; every month here has three, as in the mockup
  if (out.month === "Sept") out.month = "Sep";
  return out;
}

/** 22:05, in the app's time zone (not the browser's). */
export function clock(at: Date, timeZone: string): string {
  const p = parts(at, timeZone, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `${p.hour}:${p.minute}`;
}

/** 6 Dec */
export function dayMonth(at: Date, timeZone: string): string {
  const p = parts(at, timeZone, { day: "numeric", month: "short" });
  return `${p.day} ${p.month}`;
}

/** A calendar day as the API gives it (2026-10-27), written 27 Oct 2026. */
export function calendarDay(day: string): string {
  const p = parts(new Date(`${day}T12:00:00Z`), "UTC", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
  return `${p.day} ${p.month} ${p.year}`;
}

/** The month of a calendar day as the API gives it: Nov 2026, or November 2026. */
export function calendarMonth(day: string, long = false): string {
  const p = parts(new Date(`${day}T12:00:00Z`), "UTC", {
    month: long ? "long" : "short",
    year: "numeric",
  });
  return `${p.month} ${p.year}`;
}

/** Dec 2025 */
export function monthYear(at: Date, timeZone: string): string {
  const p = parts(at, timeZone, { month: "short", year: "numeric" });
  return `${p.month} ${p.year}`;
}

/** Sun, 6 Dec, 22:00 */
export function weekdayClock(at: Date, timeZone: string): string {
  const p = parts(at, timeZone, { weekday: "short", day: "numeric", month: "short" });
  return `${p.weekday}, ${p.day} ${p.month}, ${clock(at, timeZone)}`;
}

/** The calendar day as 2026-12-06, in the app's time zone. */
export function isoDay(at: Date, timeZone: string): string {
  const p = parts(at, timeZone, { year: "numeric", month: "2-digit", day: "2-digit" });
  return `${p.year}-${p.month}-${p.day}`;
}

const DAY_MS = 86_400_000;

/** Today 22:00 · Yesterday 05:30 · 3 Dec 01:10 */
export function dayAndClock(at: Date, now: Date, timeZone: string): string {
  const day = isoDay(at, timeZone);
  let label = dayMonth(at, timeZone);
  if (day === isoDay(now, timeZone)) label = "Today";
  else if (day === isoDay(new Date(now.getTime() - DAY_MS), timeZone)) label = "Yesterday";
  return `${label} ${clock(at, timeZone)}`;
}
