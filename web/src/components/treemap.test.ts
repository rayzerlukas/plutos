import { describe, expect, it } from "vitest";
import { fillOf, shadeOf } from "./shades";
import { squarify } from "./treemap";

describe("the treemap", () => {
  const values = [4200, 3100, 2600, 2300, 2100, 1900, 1200, 900, 700, 100];
  const tiles = squarify(values, (v) => v, 1000, 450);
  const total = values.reduce((a, b) => a + b, 0);

  it("gives every value a tile whose area is its share of the box", () => {
    expect(tiles).toHaveLength(values.length);
    for (const tile of tiles) {
      expect(tile.w * tile.h).toBeCloseTo((tile.item / total) * 1000 * 450, 6);
    }
  });

  it("fills the box without leaving it", () => {
    for (const tile of tiles) {
      expect(tile.x).toBeGreaterThanOrEqual(-1e-9);
      expect(tile.y).toBeGreaterThanOrEqual(-1e-9);
      expect(tile.x + tile.w).toBeLessThanOrEqual(1000 + 1e-6);
      expect(tile.y + tile.h).toBeLessThanOrEqual(450 + 1e-6);
    }
    expect(tiles.reduce((sum, t) => sum + t.w * t.h, 0)).toBeCloseTo(1000 * 450, 6);
  });

  it("puts the largest first, in the top left corner", () => {
    expect(tiles[0]).toMatchObject({ item: 4200, x: 0, y: 0 });
  });

  it("splits two equal values down the middle", () => {
    const [a, b] = squarify(["a", "b"], () => 1, 100, 50);
    expect(a).toEqual({ item: "a", x: 0, y: 0, w: 50, h: 50 });
    expect(b).toEqual({ item: "b", x: 50, y: 0, w: 50, h: 50 });
  });

  it("leaves out what has no value", () => {
    expect(squarify([5, 0, -1], (v) => v, 10, 10).map((t) => t.item)).toEqual([5]);
    expect(squarify([0], (v) => v, 10, 10)).toEqual([]);
  });
});

describe("the colour of a change", () => {
  it("is measured against the largest change beside it", () => {
    expect(fillOf(30, 30)).toBe("#2a7a34");
    expect(fillOf(12, 30)).toBe("#1f5a2a");
    expect(fillOf(2, 30)).toBe("#383838");
    expect(fillOf(-6, 30)).toBe("#5c2a2a");
    expect(fillOf(-20, 30)).toBe("#8f2f30");
  });

  it("is neutral without a change", () => {
    expect(fillOf(null, 30)).toBe("#383838");
    expect(fillOf(0, 0)).toBe("#383838");
  });
});

describe("the shade of moving together", () => {
  it("runs from dark to light, with text that reads on it", () => {
    expect(shadeOf(0)).toEqual({ background: "rgb(26,36,51)", color: "#f2efe6" });
    expect(shadeOf(1)).toEqual({ background: "rgb(157,200,247)", color: "#0e0d0b" });
  });

  it("treats a negative value like none", () => {
    expect(shadeOf(-0.3).background).toBe("rgb(26,36,51)");
  });
});
