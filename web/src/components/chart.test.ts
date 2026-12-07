import { describe, expect, it } from "vitest";
import {
  areaPath,
  type ChartPoint,
  indexAt,
  linePath,
  measure,
  positionOf,
  scaleOf,
  ticksOf,
  topOf,
  xOf,
  yOf,
} from "./chart";

const points = (values: number[], performance?: (number | null)[]): ChartPoint[] =>
  values.map((value, i) => ({
    t: `2026-12-0${i + 1}T00:00:00+01:00`,
    value,
    performance_pct: performance ? performance[i] : undefined,
  }));

describe("scale and paths", () => {
  it("leaves a tenth of headroom above and below", () => {
    expect(scaleOf([100, 200])).toEqual({ low: 90, high: 210 });
  });

  it("still has a height when every value is the same", () => {
    expect(scaleOf([500, 500])).toEqual({ low: 499, high: 501 });
  });

  it("spreads the points over the full width, top is high", () => {
    const scale = { low: 0, high: 100 };
    expect([xOf(0, 3), xOf(1, 3), xOf(2, 3)]).toEqual([0, 500, 1000]);
    expect(xOf(0, 1)).toBe(0);
    expect([yOf(0, scale), yOf(50, scale), yOf(100, scale)]).toEqual([260, 130, 0]);
    expect(linePath([0, 100, 50], scale)).toBe("M0.0 260.0 L500.0 0.0 L1000.0 130.0");
    expect(areaPath([0, 100], scale)).toBe("M0.0 260.0 L1000.0 0.0 L1000 260 L0 260 Z");
    expect(topOf(25, scale)).toBe("75.00%");
    expect(positionOf(points([0, 100, 50]), 1, scale)).toEqual({ left: "50.00%", top: "0.00%" });
  });
});

describe("grid lines", () => {
  it("uses the smallest round step that gives at most four lines", () => {
    expect(ticksOf({ low: 21_800, high: 24_300 })).toEqual([22_000, 23_000, 24_000]);
    expect(ticksOf({ low: 23_810, high: 24_120 })).toEqual([23_900, 24_000, 24_100]);
    expect(ticksOf({ low: 900, high: 26_000 })).toEqual([10_000, 20_000]);
  });

  it("falls back to the largest step for a huge span", () => {
    expect(ticksOf({ low: 0, high: 9_000_000 }).length).toBe(10);
  });
});

describe("the point under the pointer", () => {
  it("is the nearest one, and never outside the line", () => {
    expect(indexAt(0, 5)).toBe(0);
    expect(indexAt(0.49, 5)).toBe(2);
    expect(indexAt(0.9, 5)).toBe(4);
    expect(indexAt(-0.3, 5)).toBe(0);
    expect(indexAt(1.7, 5)).toBe(4);
  });
});

describe("measuring between two points", () => {
  it("gives the change of the value and its performance", () => {
    expect(measure(points([100, 110, 121]), 0, 2)).toEqual({
      from: 0,
      to: 2,
      change: 21,
      performancePct: expect.closeTo(21, 6),
    });
  });

  it("does not care which point was clicked first", () => {
    const series = points([100, 110, 121]);
    expect(measure(series, 2, 1)).toEqual(measure(series, 1, 2));
    expect(measure(series, 2, 1)?.change).toBeCloseTo(11);
  });

  it("chains the given performance, so added money does not count", () => {
    // the value doubled because money was added; prices only rose 10 % and then 5 %
    const series = points([1000, 1600, 2000], [0, 10, 15.5]);
    const result = measure(series, 1, 2);
    expect(result?.change).toBe(400);
    expect(result?.performancePct).toBeCloseTo(5, 6);
    expect(measure(series, 0, 2)?.performancePct).toBeCloseTo(15.5, 6);
  });

  it("falls back to the value where a performance is missing", () => {
    expect(measure(points([200, 100], [0, null]), 0, 1)?.performancePct).toBeCloseTo(-50);
  });

  it("is nothing for a point that does not exist", () => {
    expect(measure(points([1, 2]), 0, 7)).toBeNull();
  });
});
