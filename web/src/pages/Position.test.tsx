import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { figures, META, NO_FIGURES, position, renderAt, stubApi } from "../test/api";

const PATH = "/positions/US0000000001";

const routes = () => ({
  "GET /api/meta": META,
  "GET /api/positions/{isin}": (_: unknown, url: URL) => ({
    body: position(url.searchParams.get("range") as "6M"),
  }),
  "GET /api/positions/{isin}/figures": figures(),
});

const figureRow = (label: string) =>
  [...document.querySelectorAll(".figure-row")].find(
    (row) => row.firstElementChild?.textContent === label,
  ) as HTMLElement;

const tile = (label: string) => screen.getByText(label).closest(".tile") as HTMLElement;

beforeEach(() => {
  // jsdom lays nothing out: give the plot a width of 1000 px
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
    left: 0,
    top: 0,
    right: 1000,
    bottom: 220,
    width: 1000,
    height: 220,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  });
});

describe("a position", () => {
  it("is headed by its name, where it is held and the way back", async () => {
    stubApi(routes());
    renderAt(PATH, <App />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Alpha Chips" }),
    ).toBeInTheDocument();
    expect(screen.getByText("ALPH · Nasdaq, A1P · Xetra")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to all positions" })).toHaveAttribute(
      "href",
      "/positions",
    );
    // the Positions entry of the navigation stays marked
    const nav = screen.getByRole("navigation", { name: "Pages" });
    expect(within(nav).getByRole("link", { name: "Positions" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("sums it up in five tiles", async () => {
    stubApi(routes());
    renderAt(PATH, <App />);
    await screen.findByRole("heading", { level: 1, name: "Alpha Chips" });
    expect(tile("Your value")).toHaveTextContent("Your value€6,000");
    expect(tile("Share of total")).toHaveTextContent("Share of total60.0%of €10,000");
    expect(tile("Shares")).toHaveTextContent("Shares28at €214.29");
    expect(tile("Average buy price")).toHaveTextContent("Average buy price€142.867 buys");
    expect(tile("Gain since buying")).toHaveTextContent("Gain since buying+€2,000+50.0%");
    expect(within(tile("Gain since buying")).getByText("+€2,000")).toHaveClass("up");
    expect(screen.getAllByText(/./, { selector: ".tile .label" })).toHaveLength(5);
  });

  it("draws the price with the buys and the average buy price", async () => {
    const sent = stubApi(routes());
    renderAt(PATH, <App />);
    const plot = await screen.findByRole("button", { name: /^Share price over/ });
    const section = plot.closest("section") as HTMLElement;

    expect(
      within(section).getByRole("heading", { level: 2, name: "Share price" }),
    ).toBeInTheDocument();
    expect(within(section).getByText("+64.8%")).toHaveClass("up");
    expect(within(section).getByText("in the last 6 months")).toBeInTheDocument();
    expect(section.querySelector(".chart")).toHaveClass("blue");
    // the line runs from 2 to 6 Dec: of the seven buys, 3 and 5 Dec lie on it
    const dots = within(section).getAllByTestId("buy-dot");
    expect(dots.map((dot) => dot.style.left)).toEqual(["75%", "25%"]);
    expect(within(section).getByTestId("level")).toBeInTheDocument();
    expect(within(section).getByText("Your buys")).toBeInTheDocument();
    expect(within(section).getByText("Your average buy price")).toBeInTheDocument();
    expect(within(section).getByText("2 Dec")).toBeInTheDocument();
    expect(within(section).getByText("€150")).toBeInTheDocument(); // a grid value

    fireEvent.pointerMove(plot, { clientX: 500 });
    expect(screen.getByRole("tooltip")).toHaveTextContent("4 Dec · €140.00");
    fireEvent.click(plot, { clientX: 0, detail: 1 });
    fireEvent.click(plot, { clientX: 1000, detail: 1 });
    expect(screen.getByRole("status")).toHaveTextContent("+€84.29 (+64.8%)");

    await userEvent.click(within(section).getByRole("button", { name: "1Y" }));
    expect(await within(section).findByText("in the last year")).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toContain("/api/positions/US0000000001?range=1Y");
  });

  it("lists the latest five buys and says how many there are", async () => {
    stubApi(routes());
    renderAt(PATH, <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Your buys" });
    const section = heading.closest("section") as HTMLElement;

    expect(
      within(section).getByText("Latest 5 of 7 · from your IBKR Flex query"),
    ).toBeInTheDocument();
    const rows = [...section.querySelectorAll(".table.buys .row")];
    expect(rows).toHaveLength(5);
    expect(rows[0]).toHaveTextContent("5 Dec 20264 shares€160.00€640.50€857+54.3%");
    expect(rows[4]).toHaveTextContent("17 Nov 20264 shares€120.00€480€857+94.3%");
  });

  it('says "no price" and "Not available" where figures are missing', async () => {
    const held = position("6M");
    stubApi({
      ...routes(),
      "GET /api/positions/{isin}": {
        ...held,
        lines: [{ symbol: "MWK", where: "Xetra", currency: "EUR", shares: 5, value: null }],
        value: null,
        share_pct: null,
        price: null,
        paid: null,
        average_buy_price: null,
        gain: null,
        gain_pct: null,
        points: [],
        change_pct: null,
        buys: [],
        buys_count: 0,
      },
    });
    renderAt(PATH, <App />);
    expect(await screen.findByText("MWK · Xetra · no price")).toBeInTheDocument();
    expect(tile("Your value")).toHaveTextContent("Your valueno price");
    expect(tile("Share of total")).toHaveTextContent("Not available");
    expect(tile("Average buy price")).toHaveTextContent("Average buy priceNot available");
    expect(tile("Gain since buying")).toHaveTextContent("Gain since buyingNot available");
    expect(screen.queryByRole("button", { name: /^Share price over/ })).not.toBeInTheDocument();
    expect(screen.queryByTestId("buy-dot")).not.toBeInTheDocument();
    const buys = screen.getByRole("heading", { name: "Your buys" }).closest("section");
    expect(buys).toHaveTextContent("Your buysNot available");
  });

  it("says so when nothing is held under the address", async () => {
    stubApi({
      "GET /api/meta": META,
      "GET /api/positions/{isin}": () => ({
        status: 404,
        body: { detail: "Nothing is held under this ISIN." },
      }),
    });
    renderAt("/positions/XX0000000000", <App />);
    expect(await screen.findByRole("heading", { name: "Not available" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to all positions" })).toBeInTheDocument();
  });

  it("shows the reason when the position cannot be loaded", async () => {
    stubApi({
      "GET /api/meta": META,
      "GET /api/positions/{isin}": () => ({ status: 500, body: { detail: "No database." } }),
    });
    renderAt("/positions/US67066G1040", <App />);
    expect(await screen.findByRole("heading", { name: "Not available" })).toBeInTheDocument();
    expect(screen.getByText("No database.")).toHaveClass("error");
  });
});

describe("the key figures of a company", () => {
  it("come in blocks with the latest value, the change and a small line", async () => {
    const sent = stubApi(routes());
    renderAt(PATH, <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Key figures" });
    const section = heading.closest("section") as HTMLElement;
    expect(
      await within(section).findByText("Quarter to 30 Sep 2026 · reported 19 Nov 2026"),
    ).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toContain("/api/positions/US0000000001/figures");

    const growth = within(section).getByRole("region", { name: "Growth" });
    expect(growth.querySelector(".figure-head")).toHaveTextContent(
      "GrowthLatestYear on year8 quarters",
    );
    const valuation = within(section).getByRole("region", { name: "Valuation" });
    expect(valuation.querySelector(".figure-head")).toHaveTextContent(
      "ValuationLatest5-year average8 quarters",
    );

    expect(figureRow("Revenue, quarter")).toHaveTextContent("Revenue, quarter$39.0bn+58.0%");
    expect(within(figureRow("Revenue, quarter")).getByText("+58.0%")).toHaveClass("up");
    expect(figureRow("Revenue, quarter").querySelector(".spark path")).toHaveAttribute(
      "d",
      expect.stringMatching(/^M0\.0 26\.0 L14\.3 /),
    );
    expect(figureRow("Revenue, 12 months")).toHaveTextContent("$1.20tn−3.2%");
    expect(within(figureRow("Revenue, 12 months")).getByText("−3.2%")).toHaveClass("down");
    // a loss turned into a profit: the earlier value instead of a percentage
    expect(figureRow("Net income")).toHaveTextContent("Net income$900mwas −$1.2bn");
    expect(figureRow("Gross margin")).toHaveTextContent("Gross margin72.0%+2.0 pts");
    expect(figureRow("Operating margin")).toHaveTextContent("Operating margin−8.0%unchanged");
    expect(within(figureRow("Operating margin")).getByText("unchanged")).toHaveClass("flat");
    expect(figureRow("Price to earnings")).toHaveTextContent("Price to earnings47.2131");
    expect(figureRow("Free cash flow yield")).toHaveTextContent("2.0%1.8%");
    expect(figureRow("Shares outstanding")).toHaveTextContent("24.10bn−0.9%");
    expect(within(figureRow("Shares outstanding")).getByText("−0.9%")).toHaveClass("flat");
    expect(figureRow("Buybacks, 12 months")).toHaveTextContent("$0mnone");
    expect(figureRow("Dividend yield")).toHaveTextContent("0.03%unchanged");
    expect(figureRow("Your dividends, 12 months")).toHaveTextContent("€1.26before tax");
  });

  it('say "Not available" for a figure the company does not report', async () => {
    stubApi(routes());
    renderAt(PATH, <App />);
    await screen.findByText("Quarter to 30 Sep 2026 · reported 19 Nov 2026");
    // no value: nothing to compare and no line
    const missing = figureRow("Operating income");
    expect(missing).toHaveTextContent("Operating incomeNot available");
    expect(within(missing).getAllByText("Not available")).toHaveLength(1);
    expect(missing.querySelector(".spark path")).toHaveAttribute("d", "");
    // a value without a year before
    expect(figureRow("Earnings per share")).toHaveTextContent(
      "Earnings per share$2.46Not available",
    );
    // a price that cannot be set against a loss
    expect(figureRow("Price to free cash flow")).toHaveTextContent(
      "Price to free cash flownoneNot available",
    );
  });

  it("show as many quarters as there are", async () => {
    stubApi({ ...routes(), "GET /api/positions/{isin}/figures": { ...figures(), quarters: 4 } });
    renderAt(PATH, <App />);
    const growth = await screen.findByRole("region", { name: "Growth" });
    expect(growth.querySelector(".figure-head")).toHaveTextContent("4 quarters");
  });

  it('are "Not available" as a whole for a fund or a company without quarterly figures', async () => {
    stubApi({
      ...routes(),
      "GET /api/positions/{isin}": { ...position("6M"), kind: "fund", size: "Not a company" },
      "GET /api/positions/{isin}/figures": NO_FIGURES,
    });
    renderAt(PATH, <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Key figures" });
    const section = heading.closest("section") as HTMLElement;
    expect(await within(section).findByText("Not available")).toBeInTheDocument();
    expect(section.querySelector(".figure-block")).not.toBeInTheDocument();
    expect(within(section).queryByText(/^Quarter to/)).not.toBeInTheDocument();
    // a fund has no company size
    expect(screen.queryByText(/Company size/)).not.toBeInTheDocument();
  });

  it("carries the company size as a label under the name", async () => {
    stubApi(routes());
    renderAt(PATH, <App />);
    expect(await screen.findByText("Company size: $200bn to $1tn")).toHaveClass("pill");
  });

  it("carries sector and country as labels, from the codes SEC EDGAR names", async () => {
    stubApi(routes());
    renderAt(PATH, <App />);
    expect(await screen.findByText("Sector: Technology")).toHaveClass("pill");
    expect(screen.getByText("Country: Taiwan")).toHaveClass("pill");
  });

  it('says "Not available" for a sector or country the table does not know', async () => {
    stubApi({
      ...routes(),
      "GET /api/positions/{isin}": { ...position("6M"), sector: null, country: null },
    });
    renderAt(PATH, <App />);
    const sector = (await screen.findByText(/Sector:/)).closest(".pill") as HTMLElement;
    expect(sector).toHaveTextContent("Sector: Not available");
    const country = screen.getByText(/Country:/).closest(".pill") as HTMLElement;
    expect(country).toHaveTextContent("Country: Not available");
  });

  it('says "Not available" for the size of a company without a market value', async () => {
    stubApi({ ...routes(), "GET /api/positions/{isin}": { ...position("6M"), size: null } });
    renderAt(PATH, <App />);
    const pill = (await screen.findByText(/Company size:/)).closest(".pill") as HTMLElement;
    expect(pill).toHaveTextContent("Company size: Not available");
  });
});
