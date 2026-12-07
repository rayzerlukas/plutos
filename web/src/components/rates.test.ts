import { describe, expect, it } from "vitest";
import { leftOf, linePath, monthAt, scaleOf, stepPath, topOf, xOf, yOf } from "./rates";

const SIX = { low: 0, high: 6, ticks: [0, 2, 4, 6] };

describe("the scale", () => {
  it("runs from 0 to 6 percent while every value fits", () => {
    expect(scaleOf([5.33, 3.89, null], [2.1, 4])).toEqual(SIX);
    expect(scaleOf([], [null])).toEqual(SIX);
  });

  it("widens in steps of two for a value outside", () => {
    expect(scaleOf([7.2], [-0.4])).toEqual({ low: -2, high: 8, ticks: [-2, 0, 2, 4, 6, 8] });
  });
});

describe("where a month and a value sit", () => {
  it("spreads the months over the width", () => {
    expect(xOf(0, 36)).toBe(0);
    expect(xOf(35, 36)).toBe(590);
    expect(xOf(0, 1)).toBe(0);
    expect(leftOf(0, 36)).toBe("0.00%");
    expect(leftOf(35, 36)).toBe("100.00%");
    expect(leftOf(7, 36)).toBe("20.00%");
  });

  it("puts the highest value at the top", () => {
    expect(yOf(6, SIX)).toBe(0);
    expect(yOf(0, SIX)).toBe(200);
    expect(yOf(3, SIX)).toBe(100);
    expect(topOf(2, SIX)).toBe("66.7%");
    expect(topOf(6, SIX)).toBe("0.0%");
  });
});

describe("the lines", () => {
  it("steps where the rate changes and breaks where a month is missing", () => {
    // five months: held, held, lowered, missing, there again
    expect(stepPath([5, 5, 4, null, 4], SIX)).toBe("M0.0 33.3 H147.5 H295.0 V66.7 M590.0 66.7");
    expect(stepPath([null, null], SIX)).toBe("");
  });

  it("draws inflation through the months that have a value", () => {
    expect(linePath([3, null, 6], SIX)).toBe("M0.0 100.0 L590.0 0.0");
    expect(linePath([], SIX)).toBe("");
  });
});

describe("the month under the pointer", () => {
  it("is the nearest one, and stays inside the plot", () => {
    expect(monthAt(0, 36)).toBe(0);
    expect(monthAt(0.5, 36)).toBe(18);
    expect(monthAt(1, 36)).toBe(35);
    expect(monthAt(-0.2, 36)).toBe(0);
    expect(monthAt(1.4, 36)).toBe(35);
  });
});
