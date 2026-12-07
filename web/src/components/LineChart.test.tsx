import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { eur, eurShort, pct, signedEur } from "../format";
import { type ChartPoint, LineChart } from "./LineChart";

const RANGES = ["1M", "6M", "1Y"] as const;

// five days, €1,000 to €1,400; the owner added money, prices rose 1 % a day
const POINTS: ChartPoint[] = [1000, 1100, 1200, 1300, 1400].map((value, i) => ({
  t: `2026-12-0${i + 1}T00:00:00+01:00`,
  value,
  performance_pct: (1.01 ** i - 1) * 100,
}));

function renderChart(overrides: Partial<Parameters<typeof LineChart<string>>[0]> = {}) {
  const onRangeChange = vi.fn();
  const props = {
    points: POINTS,
    ranges: RANGES,
    range: "6M",
    onRangeChange,
    rangeLabel: "Time range",
    label: "Net worth",
    formatValue: eur,
    formatChange: signedEur,
    formatPct: pct,
    formatTick: eurShort,
    formatWhen: (_: ChartPoint, index: number) => `day ${index + 1}`,
    startLabel: "1 Dec",
    endLabel: "Today",
    ...overrides,
  };
  const view = render(<LineChart {...props} />);
  return { ...view, props, onRangeChange };
}

const plot = () => screen.getByRole("button", { name: /^Net worth over the selected time range/ });

/** A pointer position over the plot, as a fraction of its width. */
const at = (fraction: number) => ({ clientX: fraction * 1000, detail: 1 });

beforeEach(() => {
  // jsdom lays nothing out: give the plot a width of 1000 px
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
    left: 0,
    top: 0,
    right: 1000,
    bottom: 260,
    width: 1000,
    height: 260,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  });
});

describe("range buttons", () => {
  it("show every range, mark the chosen one and report a click", async () => {
    const { onRangeChange } = renderChart();
    const group = screen.getByRole("group", { name: "Time range" });
    expect(group).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "6M" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "1Y" })).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(screen.getByRole("button", { name: "1Y" }));
    expect(onRangeChange).toHaveBeenCalledExactlyOnceWith("1Y");
  });
});

describe("the line", () => {
  it("is drawn with grid values and the labels of both ends", () => {
    const { container } = renderChart({ headline: <strong>€1,400</strong> });
    expect(container.querySelector("path.line")?.getAttribute("d")).toMatch(/^M0\.0 .* L1000\.0 /);
    expect(container.querySelector("path.area")?.getAttribute("d")).toMatch(/Z$/);
    expect(screen.getByText("€1K")).toBeInTheDocument();
    expect(screen.getByText("€1.25K")).toBeInTheDocument();
    expect(screen.getByText("1 Dec")).toBeInTheDocument();
    expect(screen.getByText("Today")).toBeInTheDocument();
    expect(screen.getByText("€1,400")).toBeInTheDocument();
  });

  it('says "Not available" instead of drawing fewer than two points', () => {
    renderChart({ points: POINTS.slice(0, 1) });
    expect(screen.getByText("Not available")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Net worth over/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "6M" })).toBeInTheDocument(); // ranges stay
  });
});

describe("hover", () => {
  it("reads out the point under the pointer and goes away with it", () => {
    renderChart();
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();

    fireEvent.pointerMove(plot(), at(0.5));
    expect(screen.getByRole("tooltip")).toHaveTextContent("day 3 · €1,200");

    fireEvent.pointerMove(plot(), at(0.99));
    expect(screen.getByRole("tooltip")).toHaveTextContent("day 5 · €1,400");

    fireEvent.pointerLeave(plot());
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });
});

describe("two-point measuring", () => {
  it("asks for two points, then shows the change between them", () => {
    renderChart({ measureNote: "the euros include money you added, the % does not" });
    expect(
      screen.getByText("Click two points on the chart to measure the gain between them."),
    ).toBeInTheDocument();

    fireEvent.click(plot(), at(0.25));
    expect(screen.getByText("From day 2 at €1,100. Now click a second point.")).toBeInTheDocument();
    expect(screen.getAllByTestId("measure-mark")).toHaveLength(1);

    fireEvent.click(plot(), at(1));
    const result = screen.getByRole("status");
    expect(result).toHaveTextContent("day 2 · €1,100");
    expect(result).toHaveTextContent("day 5 · €1,400");
    // €300 more, but only 3.0 % of it from prices (1.01³ − 1)
    expect(result).toHaveTextContent("+€300 · +3.0% performance");
    expect(result).toHaveTextContent("the euros include money you added, the % does not");
    expect(screen.getAllByTestId("measure-mark")).toHaveLength(2);
    expect(screen.getByTestId("measure-band")).toHaveStyle({ left: "25.00%", width: "75.00%" });
  });

  it("works in either click order and marks a loss", () => {
    const falling = POINTS.map((p, i) => ({ ...p, value: 1400 - i * 100, performance_pct: -i }));
    renderChart({ points: falling });
    fireEvent.click(plot(), at(1));
    fireEvent.click(plot(), at(0));
    const result = screen.getByRole("status");
    expect(result).toHaveTextContent("day 1 · €1,400");
    expect(result).toHaveTextContent("−€400 · −4.0% performance");
    expect(screen.getByText(/performance$/)).toHaveClass("down");
  });

  it("starts again with a third click, and clears with the Clear button", async () => {
    renderChart();
    fireEvent.click(plot(), at(0));
    fireEvent.click(plot(), at(0.5));
    fireEvent.click(plot(), at(0.75));
    expect(screen.getByText("From day 4 at €1,300. Now click a second point.")).toBeInTheDocument();

    fireEvent.click(plot(), at(1));
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryAllByTestId("measure-mark")).toHaveLength(0);
    expect(screen.getByText(/^Click two points/)).toBeInTheDocument();
  });

  it("forgets the marks when another line is shown", () => {
    const { rerender, props } = renderChart({ seriesKey: "6M" });
    fireEvent.click(plot(), at(0));
    fireEvent.click(plot(), at(1));
    expect(screen.getAllByTestId("measure-mark")).toHaveLength(2);

    rerender(<LineChart {...props} seriesKey="1Y" />);
    expect(screen.queryAllByTestId("measure-mark")).toHaveLength(0);
  });

  it("can be done with the keyboard alone", async () => {
    const user = userEvent.setup();
    renderChart();
    plot().focus();

    await user.keyboard("{ArrowLeft}{ArrowLeft}"); // from the last point to day 3
    expect(screen.getByRole("tooltip")).toHaveTextContent("day 3 · €1,200");
    await user.keyboard("{Enter}");
    expect(screen.getByText("From day 3 at €1,200. Now click a second point.")).toBeInTheDocument();

    await user.keyboard("{End}{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("+€200 · +2.0% performance");

    await user.keyboard("{Home}");
    expect(screen.getByRole("tooltip")).toHaveTextContent("day 1 · €1,000");
    await user.keyboard("{Escape}");
    expect(screen.queryAllByTestId("measure-mark")).toHaveLength(0);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });
});

describe("a second line to compare against", () => {
  // both in percent since the first day: the owner ends at +8 %, the index at +4 %
  const you = [0, 2, 4, 6, 8].map((value, i) => ({ t: POINTS[i]?.t ?? "", value }));
  const compare = { values: [0, 1, 2, 3, 4], first: "You", second: "Index" };

  it("is drawn without the area, on one scale with the first", () => {
    const { container } = renderChart({ points: you, compare });
    expect(container.querySelectorAll("path.line")).toHaveLength(2);
    expect(container.querySelector("path.line.second")).not.toBeNull();
    expect(container.querySelector("path.area")).toBeNull();
  });

  it("reads out both lines under the pointer", () => {
    renderChart({ points: you, compare });
    fireEvent.pointerMove(plot(), at(0.5));
    expect(screen.getByRole("tooltip")).toHaveTextContent("day 3 · You +4.0% · Index +2.0%");
  });

  it("measures both between two points and says who was ahead", () => {
    renderChart({ points: you, compare, measureNote: "price performance only" });
    fireEvent.click(plot(), at(0.25));
    expect(screen.getByText("From day 2. Now click a second point.")).toBeInTheDocument();
    fireEvent.click(plot(), at(1));
    const result = screen.getByRole("status");
    // 1.08 / 1.02 = +5.9 %, 1.04 / 1.01 = +3.0 %
    expect(result).toHaveTextContent(/^day 2\s*to\s*day 5/);
    expect(result).toHaveTextContent("You +5.9% · Index +3.0%");
    expect(screen.getByText("You +5.9% · Index +3.0%")).toHaveClass("up");
    expect(result).toHaveTextContent("price performance only");
  });

  it("marks it when the other line did better", () => {
    renderChart({ points: you, compare: { ...compare, values: [0, 5, 10, 15, 20] } });
    fireEvent.click(plot(), at(0));
    fireEvent.click(plot(), at(1));
    expect(screen.getByText("You +8.0% · Index +20.0%")).toHaveClass("down");
  });
});

describe("what a page can add", () => {
  it("draws a dot on the line for each given point", () => {
    renderChart({ dots: [1, 3] });
    const dots = screen.getAllByTestId("buy-dot");
    expect(dots).toHaveLength(2);
    expect(dots[0]).toHaveStyle({ left: "25.00%" });
    expect(dots[1]).toHaveStyle({ left: "75.00%" });
  });

  it("draws a level across the plot only where it lies inside it", () => {
    // the plot runs from €960 to €1,440; €1,200 is the middle
    const { unmount } = renderChart({ level: 1200 });
    expect(screen.getByTestId("level")).toHaveStyle({ top: "50.00%" });
    unmount();
    renderChart({ level: 500 });
    expect(screen.queryByTestId("level")).not.toBeInTheDocument();
  });

  it("shows something beside the range buttons and under the head", () => {
    renderChart({ extra: <button type="button">Versus market</button>, legend: <p>Your buys</p> });
    expect(screen.getByRole("button", { name: "Versus market" })).toBeInTheDocument();
    expect(screen.getByText("Your buys")).toBeInTheDocument();
  });

  it("words the measured result as the page asks", () => {
    renderChart({ formatResult: (m) => `${m.change} more (${m.performancePct.toFixed(1)}%)` });
    fireEvent.click(plot(), at(0));
    fireEvent.click(plot(), at(1));
    expect(screen.getByRole("status")).toHaveTextContent("400 more (4.1%)");
  });

  it("can take the look of a single price", () => {
    const { container } = renderChart({ look: "blue" });
    expect(container.querySelector(".chart")).toHaveClass("blue");
  });
});
