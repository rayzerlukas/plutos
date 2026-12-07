import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { CALENDAR, META, market, NO_NEWS, renderAt, stubApi } from "../test/api";

const routes = () => ({
  "GET /api/meta": META,
  "GET /api/market": (_: unknown, url: URL) => ({
    body: market(url.searchParams.get("range") as "1M"),
  }),
});

/** The card under a heading. */
const card = (name: string) =>
  screen.getByRole("heading", { level: 2, name }).closest("section") as HTMLElement;

/** The tile of the board, or of the sectors, that carries a name. */
const tile = (inside: HTMLElement, name: string) =>
  within(inside).getByText(name).closest(".board-tile, .sector-tile") as HTMLElement;

/** The block of one region under "Rates and inflation". */
const region = (name: string) =>
  within(card("Rates and inflation"))
    .getByRole("heading", { level: 3, name })
    .closest(".region") as HTMLElement;

/** One read-out of a region: its label, its value and the date under it. */
const read = (inside: HTMLElement, label: string) =>
  within(inside).getByText(label, { selector: ".readout-label" }).parentElement as HTMLElement;

describe("Market", () => {
  it("shows every tile with its value, its change and when it is from", async () => {
    stubApi(routes());
    renderAt("/market", <App />);
    const board = await screen.findByRole("region", { name: "The board" });

    const index = tile(board, "S&P 500");
    expect(index).toHaveTextContent("The 500 largest US companies");
    expect(within(index).getByText("6,912")).toBeInTheDocument();
    expect(within(index).getByText("+0.3%")).toHaveClass("up");
    // a quote of Friday, read on Sunday evening
    expect(within(index).getByText("4 Dec 22:00")).toBeInTheDocument();
    expect(index.querySelector(".dot")).not.toHaveClass("ok");
    expect(index).toHaveAttribute("title", "S&P 500: 6,912, +0.3% in the last month");

    expect(within(tile(board, "EUR / USD")).getByText("1.164")).toBeInTheDocument();
    expect(within(tile(board, "EUR / USD")).getByText("−1.0%")).toHaveClass("down");

    // a value that comes once a day carries its day, without a time
    const silver = tile(board, "Silver");
    expect(within(silver).getByText("$36.40")).toBeInTheDocument();
    expect(silver.querySelector(".board-state")).toHaveTextContent(/^4 Dec$/);

    // a quote from a minute ago is marked as running
    const bitcoin = tile(board, "Bitcoin");
    expect(within(bitcoin).getByText("$93,196")).toBeInTheDocument();
    expect(within(bitcoin).getByText("Today 22:05")).toBeInTheDocument();
    expect(bitcoin.querySelector(".dot")).toHaveClass("ok");
  });

  it('says "Not available" on a tile no source delivered', async () => {
    stubApi(routes());
    renderAt("/market", <App />);
    const board = await screen.findByRole("region", { name: "The board" });
    const oil = tile(board, "Oil (Brent)");
    expect(oil).toHaveTextContent("Oil (Brent)Dollars per barrelNot available");
    expect(oil.querySelector(".board-spark")).not.toBeInTheDocument();
    expect(oil.querySelector(".board-state")).not.toBeInTheDocument();
  });

  it("starts with the last month and follows the chosen range", async () => {
    const sent = stubApi(routes());
    renderAt("/market", <App />);
    const board = await screen.findByRole("region", { name: "The board" });
    const ranges = screen.getByRole("group", {
      name: "Time range for the board and the sectors",
    });
    expect(within(ranges).getByRole("button", { name: "1M" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(sent.map((s) => s.path)).toContain("/api/market?range=1M");

    await userEvent.click(within(ranges).getByRole("button", { name: "1D" }));
    expect(await within(board).findByText("+0.6%")).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toContain("/api/market?range=1D");
    expect(tile(board, "S&P 500")).toHaveAttribute(
      "title",
      "S&P 500: 6,912, +0.6% on the last trading day",
    );
  });

  it("shows the sectors as equal tiles, coloured by how they moved", async () => {
    stubApi(routes());
    renderAt("/market", <App />);
    await screen.findByRole("heading", { level: 2, name: "Sectors" });
    const sectors = card("Sectors");
    expect(within(sectors).getByText("4 Dec 22:00")).toBeInTheDocument();

    const technology = tile(sectors, "Technology");
    expect(technology).toHaveTextContent("Technology+2.9%");
    expect(technology).toHaveStyle({ background: "#2a7a34" }); // the largest rise
    expect(technology).toHaveAttribute("title", "Technology: +2.9% in the last month");
    expect(tile(sectors, "Financials")).toHaveStyle({ background: "#1f5a2a" });
    expect(tile(sectors, "Energy")).toHaveStyle({ background: "#8f2f30" });

    const utilities = tile(sectors, "Utilities");
    expect(utilities).toHaveTextContent("UtilitiesNot available");
    expect(utilities).toHaveStyle({ background: "#383838" });

    // all the same size: no tile carries a size of its own
    for (const one of sectors.querySelectorAll<HTMLElement>(".sector-tile")) {
      expect(one.style.width).toBe("");
      expect(one.style.height).toBe("");
      expect(one.style.gridColumn).toBe("");
    }
    expect(sectors.querySelectorAll(".sector-tile")).toHaveLength(4);
  });

  it("reads rate and inflation of now, and of the month under the pointer", async () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
      left: 0,
      top: 0,
      right: 1000,
      bottom: 200,
      width: 1000,
      height: 200,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    });
    stubApi(routes());
    renderAt("/market", <App />);
    await screen.findByRole("heading", { level: 2, name: "Rates and inflation" });

    const us = region("United States");
    expect(us).toHaveTextContent("Federal Reserve · 8 meetings a year");
    expect(read(us, "Now")).toHaveTextContent("NowDecember 2026");
    expect(read(us, "Policy rate")).toHaveTextContent("Policy rate3.75–4.00%3 Dec 2026");
    // the newest inflation there is, with the month it is for
    expect(read(us, "Inflation")).toHaveTextContent("Inflation3.3%Sep 2026");

    const plot = within(us).getByRole("img", {
      name: "United States: policy rate 3.75–4.00% and inflation 3.3%, with 36 months of history.",
    });
    expect(within(us).getByText("2% target")).toBeInTheDocument();
    expect(
      within(us)
        .getAllByText(/^20\d\d$/)
        .map((y) => y.textContent),
    ).toEqual(["2024", "2025", "2026"]);
    expect(us.querySelector(".rates-axis")).toHaveTextContent("0%2%4%6%");
    expect(us.querySelector(".rates-hover")).not.toBeInTheDocument();

    fireEvent.pointerMove(plot, { clientX: 0 });
    expect(read(us, "In")).toHaveTextContent("InJan 2024");
    expect(read(us, "Policy rate")).toHaveTextContent(/^Policy rate5\.25–5\.50%$/);
    expect(read(us, "Inflation")).toHaveTextContent(/^Inflation3\.0%$/);
    expect(us.querySelector(".rates-hover")).toHaveStyle({ left: "0.00%" });

    fireEvent.pointerMove(plot, { clientX: 500 });
    expect(read(us, "In")).toHaveTextContent("InJul 2025");
    expect(read(us, "Policy rate")).toHaveTextContent(/^Policy rate3\.75–4\.00%$/);
    expect(read(us, "Inflation")).toHaveTextContent(/^Inflation3\.2%$/);

    // a month the office has not published yet
    fireEvent.pointerMove(plot, { clientX: 1000 });
    expect(read(us, "In")).toHaveTextContent("InDec 2026");
    expect(read(us, "Inflation")).toHaveTextContent(/^InflationNot available$/);

    fireEvent.pointerLeave(plot);
    expect(read(us, "Now")).toHaveTextContent("NowDecember 2026");
    expect(read(us, "Inflation")).toHaveTextContent("Inflation3.3%Sep 2026");
    expect(us.querySelector(".rates-hover")).not.toBeInTheDocument();
  });

  it('says "Not available" for a rate no source delivered', async () => {
    stubApi(routes());
    renderAt("/market", <App />);
    await screen.findByRole("heading", { level: 2, name: "Rates and inflation" });
    const euro = region("Euro area");
    expect(read(euro, "Policy rate")).toHaveTextContent(/^Policy rateNot available$/);
    expect(read(euro, "Inflation")).toHaveTextContent("Inflation3.7%Nov 2026");
    expect(
      within(euro).getByRole("img", {
        name: "Euro area: inflation 3.7%, with 36 months of history.",
      }),
    ).toBeInTheDocument();
  });

  it("lists the economy with the month of each figure and the change on a year ago", async () => {
    stubApi(routes());
    renderAt("/market", <App />);
    await screen.findByRole("heading", { level: 2, name: "The economy" });
    const economy = card("The economy");
    expect(within(economy).getByRole("heading", { level: 3, name: "United States" })).toBeTruthy();
    expect(economy.querySelector(".economy-head")).toHaveTextContent(
      "United StatesLatestOn a year ago3 years",
    );

    const row = (label: string) =>
      within(economy).getByText(label).closest(".economy-row") as HTMLElement;
    expect(row("Unemployment")).toHaveTextContent(
      "Unemploymentpeople looking for work4.0%Nov 2026−0.5 pts",
    );
    expect(row("Unemployment")).toHaveAttribute(
      "title",
      "United States, Unemployment: 4.0% for Nov 2026, −0.5 pts on a year ago",
    );
    // an index is written as published; no figure for a year ago
    expect(row("Consumer mood")).toHaveTextContent(
      "Consumer moodsurvey index51.5Nov 2026Not available",
    );
  });

  it("has the board and the five blocks of the plan, in the mockup's order", async () => {
    stubApi({
      ...routes(),
      "GET /api/market/calendar": CALENDAR,
      "GET /api/market/news": NO_NEWS,
    });
    renderAt("/market", <App />);
    await screen.findByRole("heading", { level: 2, name: "News that affects everything" });
    await screen.findByRole("heading", { level: 2, name: "Economy calendar" });
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Economy calendar",
      "News that affects everything",
      "Sectors",
      "Rates and inflation",
      "The economy",
    ]);
    expect(screen.queryByText(/rate path|borrowing|growth/i)).not.toBeInTheDocument();
  });

  it("says what went wrong when the answer does not come", async () => {
    stubApi({
      "GET /api/meta": META,
      "GET /api/market": () => ({
        status: 500,
        body: { detail: "The database is not reachable." },
      }),
    });
    renderAt("/market", <App />);
    expect(await screen.findByText("The database is not reachable.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Market" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2 })).not.toBeInTheDocument();
  });
});
