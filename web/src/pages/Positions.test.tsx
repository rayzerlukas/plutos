import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "../App";
import { META, NO_WATCHLIST, positions, renderAt, stubApi } from "../test/api";

const routes = () => ({
  "GET /api/meta": META,
  "GET /api/watchlist": NO_WATCHLIST,
  "GET /api/positions": (_: unknown, url: URL) => ({
    body: positions(url.searchParams.get("range") as "6M"),
  }),
});

/** The card under a heading. */
const card = (name: string) =>
  screen.getByRole("heading", { level: 2, name }).closest("section") as HTMLElement;

describe("Positions", () => {
  it('says "Not available" while nothing is held', async () => {
    stubApi({
      ...routes(),
      "GET /api/positions": { ...positions("6M"), available: false, positions: [] },
    });
    renderAt("/positions", <App />);
    expect(await screen.findByText("Not available")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Positions" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /Time range/ })).not.toBeInTheDocument();
    // only the watchlist is there: something can be watched before anything is held
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Watchlist",
    ]);
  });

  it("counts the positions and follows the chosen range", async () => {
    const sent = stubApi(routes());
    renderAt("/positions", <App />);
    expect(await screen.findByText("3 positions worth €10,000")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "6M" })).toHaveAttribute("aria-pressed", "true");
    expect(
      within(card("What moved your net worth")).getByText("Last 6 months"),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "1M" }));
    expect(
      await within(card("What moved your net worth")).findByText("Last month"),
    ).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toContain("/api/positions?range=1M");
  });

  it("draws a tile for every priced position, sized by value", async () => {
    stubApi(routes());
    renderAt("/positions", <App />);
    const where = within(await screen.findByRole("heading", { name: "Where the money sits" }));
    expect(where).toBeDefined();
    const section = card("Where the money sits");

    const alpha = within(section).getByRole("link", {
      name: "Alpha Chips: €6,000, 60.0% of your net worth, +20.0% in the last 6 months",
    });
    expect(alpha).toHaveAttribute("href", "/positions/US0000000001");
    expect(alpha).toHaveStyle({
      left: "0.000%",
      top: "0.000%",
      width: "60.000%",
      height: "100.000%",
    });
    expect(alpha).toHaveStyle({ background: "#2a7a34" }); // the largest rise on the map
    expect(within(alpha).getByText("60.0% · +20.0%")).toBeInTheDocument();

    const fund = within(section).getByRole("link", { name: /^World Fund: €4,000/ });
    expect(fund).toHaveStyle({ left: "60.000%", width: "40.000%", background: "#5c2a2a" });
    // a line without a price has no size, so no tile
    expect(within(section).queryByRole("link", { name: /Musterwerk/ })).not.toBeInTheDocument();

    expect(within(section).getByText("Largest position").parentElement).toHaveTextContent(
      "Largest position60.0%Alpha Chips",
    );
    expect(within(section).getByText("Three largest").parentElement).toHaveTextContent(
      "100.0%Alpha Chips, World Fund",
    );
    expect(within(section).getByText("1.9 equal positions")).toBeInTheDocument();
    expect(within(section).getByText("2 positions, weighted by size")).toBeInTheDocument();
    expect(within(section).getByText("Largest sector").parentElement).toHaveTextContent(
      "Largest sector60.0%Technology, 1 position",
    );
  });

  it("leaves the largest sector out while no company has one", async () => {
    stubApi({ ...routes(), "GET /api/positions": { ...positions("6M"), largest_sector: null } });
    renderAt("/positions", <App />);
    await screen.findByText("3 positions worth €10,000");
    expect(within(card("Where the money sits")).queryByText("Largest sector")).toBeNull();
  });

  it("shows the spread by sector, and by country, currency, kind or size when asked", async () => {
    stubApi(routes());
    renderAt("/positions", <App />);
    await screen.findByText("3 positions worth €10,000");
    const section = card("How it is spread");
    const group = within(section).getByRole("group", { name: "Spread by" });
    expect(
      within(group)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Sector", "Country", "Currency", "Kind", "Company size"]);

    expect(within(section).getByText("Technology")).toBeInTheDocument();
    expect(within(section).getByText("60.0%")).toBeInTheDocument();
    expect(within(section).getByText("Not a company")).toBeInTheDocument();

    await userEvent.click(within(group).getByRole("button", { name: "Country" }));
    expect(within(section).getByText("Taiwan")).toBeInTheDocument();
    expect(within(section).queryByText("Technology")).not.toBeInTheDocument();

    await userEvent.click(within(group).getByRole("button", { name: "Currency" }));
    expect(within(section).getByText("US dollar")).toBeInTheDocument();
    expect(within(section).getByText("75.0%")).toBeInTheDocument();
    expect(within(section).getByText("Euro")).toBeInTheDocument();
    expect(within(section).getByText("Alpha Chips, World Fund")).toBeInTheDocument();

    await userEvent.click(within(group).getByRole("button", { name: "Kind" }));
    expect(within(section).getByText("Companies")).toBeInTheDocument();
    expect(within(section).getByText("Funds")).toBeInTheDocument();
    expect(within(section).queryByText("US dollar")).not.toBeInTheDocument();

    await userEvent.click(within(group).getByRole("button", { name: "Company size" }));
    expect(within(section).getByText("$200bn to $1tn")).toBeInTheDocument();
    expect(within(section).getByText("60.0%")).toBeInTheDocument();
    expect(within(section).getByText("Not a company")).toBeInTheDocument();
    expect(within(section).queryByText("Companies")).not.toBeInTheDocument();
  });

  it("lists what moved net worth, the largest gain first", async () => {
    stubApi(routes());
    renderAt("/positions", <App />);
    await screen.findByText("3 positions worth €10,000");
    const section = card("What moved your net worth");

    expect(within(section).getByText("+€690")).toHaveClass("up");
    const rows = [...section.querySelectorAll(".move-row")].map((row) => row.textContent);
    expect(rows).toEqual(["Alpha Chips+€900", "World Fund−€210", "MusterwerkNot available"]);
    const bars = section.querySelectorAll(".move-row .bar i");
    expect(bars[0]).toHaveClass("rise");
    expect(bars[0]).toHaveStyle({ left: "50%", width: "50.00%" });
    expect(bars[1]).toHaveClass("fall");
    expect(bars[1]).toHaveStyle({ left: "38.33%", width: "11.67%" });
  });

  it('compares paid and worth, with "Not available" and "no price" where a figure is missing', async () => {
    stubApi(routes());
    renderAt("/positions", <App />);
    await screen.findByText("3 positions worth €10,000");
    const section = card("Paid and worth now");
    const rowOf = (name: string) => within(section).getByText(name).closest(".row") as HTMLElement;

    const alpha = rowOf("Alpha Chips");
    expect(alpha).toHaveAttribute("href", "/positions/US0000000001");
    expect(alpha).toHaveTextContent("Alpha Chips ALPHTechnology€4,000€6,000+€2,000 (+50.0%)+20.0%");
    expect(within(alpha).getByText("+€2,000 (+50.0%)")).toHaveClass("up");
    expect(alpha.querySelector(".against i")).toHaveStyle({ width: "100%" });
    expect(alpha.querySelector(".against b")).toHaveStyle({
      left: "calc(66.66666666666666% - 1px)",
    });

    // bought before the first report: what was paid is not known
    const fund = rowOf("World Fund");
    expect(fund).toHaveTextContent("World Fund WRLDFundNot available€4,000Not available−5.0%");
    expect(fund.querySelector(".against b")).toBeNull();
    expect(within(fund).getByText("−5.0%")).toHaveClass("down");

    const unpriced = rowOf("Musterwerk");
    expect(unpriced).toHaveTextContent(
      "Musterwerk MWKNot available€500no priceNot availableNot available",
    );

    const total = rowOf("All positions");
    expect(total).toHaveTextContent("All positionsNot available€10,000Not available");
  });

  it("totals paid and gain when every position has them", async () => {
    const all = positions("6M");
    stubApi({
      ...routes(),
      "GET /api/positions": { ...all, paid: 8_000, gain: 2_000, gain_pct: 25 },
    });
    renderAt("/positions", <App />);
    await screen.findByText("3 positions worth €10,000");
    const total = within(card("Paid and worth now")).getByText("All positions").closest(".row");
    expect(total).toHaveTextContent("All positions€8,000€10,000+€2,000 (+25.0%)");
  });

  it("shows how the positions move together", async () => {
    stubApi(routes());
    renderAt("/positions", <App />);
    await screen.findByText("3 positions worth €10,000");
    const section = card("What moves together");

    expect(
      within(section).getByText(/Alpha Chips and World Fund move most alike \(0\.42\)\./),
    ).toBeInTheDocument();
    expect(within(section).getAllByText("0.42")).toHaveLength(2);
    expect(within(section).getAllByTitle("ALPH and WRLD: 0.42")).toHaveLength(1);
    // too few common days with the third: the cell stays empty
    expect(within(section).getByTitle("ALPH and MWK: Not available")).toHaveTextContent("");
    expect(within(section).getByText("1, moves as one")).toBeInTheDocument();
  });

  it('says "Not available" where nothing can be said about moving together', async () => {
    stubApi({ ...routes(), "GET /api/positions": { ...positions("6M"), together: null } });
    renderAt("/positions", <App />);
    await screen.findByText("3 positions worth €10,000");
    const section = card("What moves together");
    expect(within(section).getByText("Not available")).toBeInTheDocument();
    expect(within(section).queryByText("1, moves as one")).not.toBeInTheDocument();
  });

  it("shows why the positions could not be loaded", async () => {
    stubApi({
      "GET /api/meta": META,
      "GET /api/positions": () => ({ status: 500, body: { detail: "The database is not there." } }),
    });
    renderAt("/positions", <App />);
    expect(await screen.findByText("The database is not there.")).toHaveClass("error");
  });
});
