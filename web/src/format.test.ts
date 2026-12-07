import { describe, expect, it } from "vitest";
import {
  amount,
  calendarDay,
  calendarMonth,
  cents,
  clock,
  count,
  dayAndClock,
  dayMonth,
  eur,
  eurShort,
  indexValue,
  isoDay,
  level,
  monthYear,
  pct,
  pctShort,
  percent,
  perShare,
  points,
  pointsChange,
  price,
  priceShort,
  ratePct,
  rateRange,
  share,
  sharesOut,
  signedEur,
  signedPrice,
  times,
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

describe("shares, prices and counts", () => {
  it("writes a share of the whole with one decimal and no sign", () => {
    expect(share(21.98)).toBe("22.0%");
    expect(share(0.52)).toBe("0.5%");
  });

  it("writes a share price with cents below a thousand", () => {
    expect(price(149.816)).toBe("€149.82");
    expect(price(3.5)).toBe("€3.50");
    expect(price(1204.4)).toBe("€1,204");
    expect(signedPrice(12.345)).toBe("+€12.35");
    expect(signedPrice(-0.5)).toBe("−€0.50");
  });

  it("writes cents only where there are any", () => {
    expect(cents(574)).toBe("€574");
    expect(cents(573.826)).toBe("€573.83");
    expect(cents(1573.5)).toBe("€1,573.50");
  });

  it("writes a number of shares without needless decimals", () => {
    expect(count(28)).toBe("28");
    expect(count(0.5)).toBe("0.5");
    expect(count(1200)).toBe("1,200");
    expect(count(1.23456789)).toBe("1.2346");
  });

  it("shortens axis values in percent and for prices", () => {
    expect(pctShort(10)).toBe("+10%");
    expect(pctShort(-2.5)).toBe("−2.5%");
    expect(pctShort(0)).toBe("0%");
    expect(priceShort(150)).toBe("€150");
    expect(priceShort(2.5)).toBe("€2.5");
    expect(priceShort(1200)).toBe("€1.2K");
  });

  it("writes a calendar day the same in every time zone", () => {
    expect(calendarDay("2026-10-27")).toBe("27 Oct 2026");
    expect(calendarDay("2026-01-01")).toBe("1 Jan 2026");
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

describe("the Market page", () => {
  it("writes a level with its own digits, and whole from a thousand up", () => {
    expect(level(6912.4, "", 0)).toBe("6,912");
    expect(level(592.3, "", 0)).toBe("592");
    expect(level(1.1642, "", 3)).toBe("1.164");
    expect(level(36.4, "$", 2)).toBe("$36.40");
    expect(level(4318.2, "$", 2)).toBe("$4,318");
    expect(level(93196, "$", 0)).toBe("$93,196");
  });

  it("writes a policy rate with two digits where it has them", () => {
    expect(ratePct(3.89)).toBe("3.89%");
    expect(ratePct(2.5)).toBe("2.5%");
    expect(ratePct(4)).toBe("4.0%");
  });

  it("writes a policy rate that is a range with both ends", () => {
    expect(rateRange(3.75, 4)).toBe("3.75–4.00%");
    expect(rateRange(5.25, 5.5)).toBe("5.25–5.50%");
  });

  it("writes an index as published and a change in points", () => {
    expect(indexValue(71)).toBe("71");
    expect(indexValue(51.5)).toBe("51.5");
    expect(pointsChange(0.5, "pts")).toBe("+0.5 pts");
    expect(pointsChange(-5, "points")).toBe("−5 points");
    expect(pointsChange(0.02, "pts")).toBe("unchanged");
  });

  it("writes the month a figure is for", () => {
    expect(calendarMonth("2026-11-01")).toBe("Nov 2026");
    expect(calendarMonth("2026-12-01", true)).toBe("December 2026");
  });

  it("shortens every month to three letters, September too", () => {
    expect(calendarMonth("2026-09-01")).toBe("Sep 2026");
    expect(calendarMonth("2026-09-01", true)).toBe("September 2026");
    expect(calendarDay("2026-09-27")).toBe("27 Sep 2026");
    expect(dayMonth(new Date("2026-09-27T12:00:00Z"), BERLIN)).toBe("27 Sep");
  });
});

describe("a company's figures", () => {
  it("writes large amounts in millions, billions and trillions of the company's currency", () => {
    expect(amount(39e9, "USD")).toBe("$39.0bn");
    expect(amount(1.2e12, "USD")).toBe("$1.20tn");
    expect(amount(9e8, "USD")).toBe("$900m");
    expect(amount(-1.2e9, "USD")).toBe("−$1.2bn");
    expect(amount(0, "USD")).toBe("$0m");
    expect(amount(4.25e9, "EUR")).toBe("€4.3bn");
    // a currency without a sign of its own is written out
    expect(amount(2.5e11, "TWD")).toBe("TWD 250.0bn");
    expect(amount(2.5e11, null)).toBe("250.0bn");
  });

  it("writes an amount a share with two decimals", () => {
    expect(perShare(2.456, "USD")).toBe("$2.46");
    expect(perShare(-0.44, "USD")).toBe("−$0.44");
    expect(perShare(1.26, "EUR")).toBe("€1.26");
  });

  it("writes a percentage as it stands, without a plus sign", () => {
    expect(percent(61)).toBe("61.0%");
    expect(percent(-8)).toBe("−8.0%");
    expect(percent(0.03, 2)).toBe("0.03%");
  });

  it('writes a ratio short, and "none" where it says nothing', () => {
    expect(times(47.23)).toBe("47.2");
    expect(times(131.4)).toBe("131");
    expect(times(0)).toBe("none");
    expect(times(-12)).toBe("none");
    expect(times(2500)).toBe("none");
  });

  it("writes a share count in billions", () => {
    expect(sharesOut(24.1e9)).toBe("24.10bn");
    expect(sharesOut(2.5e8)).toBe("0.25bn");
  });

  it("writes a change of a percentage in points", () => {
    expect(points(2)).toBe("+2.0 pts");
    expect(points(-1.03)).toBe("−1.0 pts");
    expect(points(0.04)).toBe("unchanged");
    expect(points(-0.04)).toBe("unchanged");
  });
});
