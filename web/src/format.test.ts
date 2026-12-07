import { describe, expect, it } from "vitest";
import {
  clock,
  dayAndClock,
  dayMonth,
  eur,
  eurShort,
  isoDay,
  monthYear,
  pct,
  signedEur,
  took,
  usd,
  weekdayClock,
} from "./format";

const BERLIN = "Europe/Berlin";

describe("money and percent", () => {
  it("writes euros whole, with the sign in front", () => {
    expect(eur(24000)).toBe("€24,000");
    expect(eur(1234.56)).toBe("€1,235");
    expect(eur(-50)).toBe("−€50");
    expect(signedEur(2104.4)).toBe("+€2,104");
    expect(signedEur(-312)).toBe("−€312");
    expect(signedEur(0)).toBe("+€0");
  });

  it("writes percent with one decimal and no sign on zero", () => {
    expect(pct(9.64)).toBe("+9.6%");
    expect(pct(-0.31)).toBe("−0.3%");
    expect(pct(0.04)).toBe("0.0%");
    expect(pct(-0.04)).toBe("0.0%");
  });

  it("shortens axis values", () => {
    expect(eurShort(24000)).toBe("€24K");
    expect(eurShort(23500)).toBe("€23.5K");
    expect(eurShort(500)).toBe("€500");
  });

  it("writes Claude cost in dollars", () => {
    expect(usd(0.84)).toBe("$0.84");
    expect(usd(0)).toBe("$0.00");
    expect(usd(0.0004)).toBe("<$0.01");
    expect(usd(12.5)).toBe("$12.50");
  });
});

describe("durations", () => {
  it("picks the unit by length", () => {
    expect(took(310)).toBe("310 ms");
    expect(took(2100)).toBe("2.1 s");
    expect(took(3000)).toBe("3 s");
    expect(took(14_000)).toBe("14 s");
    expect(took(252_000)).toBe("4 min 12 s");
    expect(took(570_000)).toBe("9 min 30 s");
    expect(took(120_000)).toBe("2 min");
  });
});

describe("times are written in the app's time zone, not the browser's", () => {
  const at = new Date("2026-12-06T21:05:00Z"); // 22:05 in Berlin

  it("clock, day and month", () => {
    expect(clock(at, BERLIN)).toBe("22:05");
    expect(clock(at, "America/New_York")).toBe("16:05");
    expect(clock(new Date("2026-12-06T23:30:00Z"), BERLIN)).toBe("00:30");
    expect(dayMonth(at, BERLIN)).toBe("6 Dec");
    expect(monthYear(at, BERLIN)).toBe("Dec 2026");
    expect(weekdayClock(at, BERLIN)).toBe("Sun, 6 Dec, 22:05");
  });

  it("the calendar day turns at midnight there", () => {
    expect(isoDay(new Date("2026-12-06T22:59:00Z"), BERLIN)).toBe("2026-12-06");
    expect(isoDay(new Date("2026-12-06T23:00:00Z"), BERLIN)).toBe("2026-12-07");
  });

  it("names today and yesterday", () => {
    const now = new Date("2026-12-06T21:06:00Z");
    expect(dayAndClock(new Date("2026-12-06T21:00:00Z"), now, BERLIN)).toBe("Today 22:00");
    expect(dayAndClock(new Date("2026-12-05T04:30:00Z"), now, BERLIN)).toBe("Yesterday 05:30");
    expect(dayAndClock(new Date("2026-12-03T00:10:00Z"), now, BERLIN)).toBe("3 Dec 01:10");
  });
});
