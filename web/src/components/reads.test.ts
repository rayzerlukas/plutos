import { describe, expect, it } from "vitest";
import { READ } from "../test/api";
import { addDays, bandOf, barHeights, dayShare, monthStarts, reactionPlot } from "./reads";

describe("the band of what a company said", () => {
  it("leaves three quarters of its width free on both sides", () => {
    // said 100 to 120, did 110: the line runs from 85 to 135
    expect(bandOf(100, 120, 110)).toEqual({ left: "30.0%", width: "40.0%", mark: "50.0%" });
  });

  it("makes room for a result outside the band", () => {
    // did 140: the line runs from 85 to 155
    const band = bandOf(100, 120, 140);
    expect(band).toEqual({ left: "21.4%", width: "28.6%", mark: "78.6%" });
    expect(bandOf(100, 120, 90).mark).toBe("25.0%"); // 75 to 135
  });

  it("still draws a single figure given instead of a range", () => {
    const band = bandOf(50, 50, 50);
    expect(band.left).toBe(band.mark);
    expect(band.width).toBe("0.0%");
  });
});

describe("the revenue bars", () => {
  it("stand against the largest quarter, and never lower than 4%", () => {
    expect(barHeights([10, 20, 40])).toEqual(["25.0%", "50.0%", "100.0%"]);
    expect(barHeights([0.5, 40])).toEqual(["4.0%", "100.0%"]);
    expect(barHeights([0, 0])).toEqual(["4.0%", "4.0%"]);
    expect(barHeights([])).toEqual([]);
  });
});

describe("the price around a report", () => {
  it("marks the close before and the first close after", () => {
    const reaction = READ.reaction;
    if (!reaction) throw new Error("the sample read has a reaction");
    const plot = reactionPlot(reaction);
    expect(plot.path.startsWith("M0.0 ")).toBe(true);
    expect(plot.path.split(" L")).toHaveLength(5);
    expect(plot.before?.left).toBe("50.0%"); // the third of five closes
    expect(plot.after?.left).toBe("75.0%");
    expect([plot.daysBefore, plot.daysAfter]).toEqual([2, 2]);
    // the lower close sits lower in the box
    expect(Number.parseFloat(plot.after?.top ?? "")).toBeGreaterThan(
      Number.parseFloat(plot.before?.top ?? ""),
    );
  });
});

describe("days on the time line of the Reports page", () => {
  it("places a day as a share of the span", () => {
    expect(dayShare("2026-12-06", "2026-10-12", 153)).toBeCloseTo(55 / 153);
    expect(dayShare("2026-10-12", "2026-10-12", 153)).toBe(0);
    expect(addDays("2026-12-06", -55)).toBe("2026-10-12");
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
  });

  it("finds the first days of the months inside the span", () => {
    expect(monthStarts("2026-10-12", 153)).toEqual([
      "2026-11-01",
      "2026-12-01",
      "2027-01-01",
      "2027-02-01",
      "2027-03-01",
    ]);
  });
});
