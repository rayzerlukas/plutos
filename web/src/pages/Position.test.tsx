import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  BRIEF,
  coinPosition,
  figures,
  META,
  NO_FIGURES,
  position,
  renderAt,
  stubApi,
} from "../test/api";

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

const tile = (label: string) =>
  screen.getByText(label, { selector: ".tile .label" }).closest(".tile") as HTMLElement;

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

describe("Bitcoin", () => {
  const COINS = "/positions/BTC";
  // the answers of a wallet whose costs can be typed in: what is saved is in the next answer
  const wallet = () => {
    const typed: Record<number, number> = {};
    return {
      "GET /api/meta": META,
      "GET /api/positions/{isin}": (_: unknown, url: URL) => ({
        body: coinPosition(url.searchParams.get("range") as "6M", typed),
      }),
      "GET /api/positions/{isin}/brief": { ...BRIEF, read: null, next_report: null },
      "PUT /api/bitcoin/arrivals/{arrival}": (body: unknown, url: URL) => {
        const arrival = Number(url.pathname.split("/").pop());
        const cost = (body as { cost: number | null }).cost;
        if (cost === null) delete typed[arrival];
        else typed[arrival] = cost;
        return { body: { arrival, cost } };
      },
    };
  };
  const buys = async () => {
    const heading = await screen.findByRole("heading", { level: 2, name: "Your buys" });
    return heading.closest("section") as HTMLElement;
  };
  const rowsOf = (section: HTMLElement) => [...section.querySelectorAll(".table.buys .row")];

  it("is a position like the others, counted in coins", async () => {
    const sent = stubApi(wallet());
    renderAt(COINS, <App />);
    expect(await screen.findByRole("heading", { level: 1, name: "Bitcoin" })).toBeInTheDocument();
    expect(screen.getByText("BTC · Wallet")).toBeInTheDocument();
    expect(tile("Your value")).toHaveTextContent("Your value€1,120");
    expect(tile("Amount held")).toHaveTextContent("Amount held0.0140 BTCat €80,000");
    expect(tile("Average buy price")).toHaveTextContent("Average buy price€64,3937 buys");
    expect(screen.queryByText("Shares")).not.toBeInTheDocument();
    expect(tile("Gain since buying")).toHaveTextContent("Gain since buying+€219+24.2%");
    // nothing a company has: no labels, no key figures, no read, no report date
    expect(screen.queryByText(/Company size:/)).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Key figures" })).not.toBeInTheDocument();
    expect(screen.queryByText("Next earnings")).not.toBeInTheDocument();
    expect(sent.map((s) => s.path)).not.toContain("/api/positions/BTC/figures");
    expect(
      await screen.findByRole("heading", { name: "News and drivers for Bitcoin" }),
    ).toBeInTheDocument();
  });

  it("draws the Bitcoin price with the days coins arrived", async () => {
    stubApi(wallet());
    renderAt(COINS, <App />);
    const plot = await screen.findByRole("button", { name: /^Bitcoin price over/ });
    const section = plot.closest("section") as HTMLElement;
    expect(
      within(section).getByRole("heading", { level: 2, name: "Bitcoin price" }),
    ).toBeInTheDocument();
    expect(within(section).getAllByTestId("buy-dot")).toHaveLength(2);
    expect(within(section).getByTestId("level")).toBeInTheDocument();
  });

  it("shows the stack: now, against three months ago and month by month", async () => {
    stubApi(wallet());
    renderAt(COINS, <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Your stack" });
    const section = heading.closest("section") as HTMLElement;
    expect(section.querySelector(".figure-head")).toHaveTextContent("LatestLast 3 months3 months");
    expect(figureRow("Amount held")).toHaveTextContent("Amount held0.0140 BTC+0.0060 BTC");
    expect(figureRow("Money put in")).toHaveTextContent("Money put in€901.50+€461.50");
    expect(figureRow("Average buy price")).toHaveTextContent(
      "Average buy price€64,393Not available",
    );
    expect(figureRow("Amount held").querySelector(".spark path")).toBeInTheDocument();
  });

  it("lists the arrivals with a cost that is estimated or typed in", async () => {
    stubApi(wallet());
    renderAt(COINS, <App />);
    const section = await buys();
    expect(section).toHaveTextContent(
      "Latest 5 of 7 · read from your wallet · cost estimated from the day’s price until you adjust it",
    );
    expect(rowsOf(section)).toHaveLength(5);
    expect(rowsOf(section)[0]).toHaveTextContent(
      "5 Dec 20260.0020 BTC€80,000€160estimated€1600.0%Adjust",
    );
    expect(rowsOf(section)[3]).toHaveTextContent(
      "24 Nov 20260.0020 BTC€60,750€121.50typed in€160+31.7%Adjust",
    );
    await userEvent.click(within(section).getByRole("button", { name: "Show all 7" }));
    expect(rowsOf(section)).toHaveLength(7);
    expect(section).toHaveTextContent("7 in total · read from your wallet");
    await userEvent.click(within(section).getByRole("button", { name: "Show the latest 5" }));
    expect(rowsOf(section)).toHaveLength(5);
  });

  it("takes the cost the owner types in and reads the figures again", async () => {
    const sent = stubApi(wallet());
    renderAt(COINS, <App />);
    const section = await buys();
    await userEvent.click(
      within(section).getByRole("button", { name: "Adjust the cost of the buy on 3 Dec 2026" }),
    );
    const field = within(section).getByRole("spinbutton", {
      name: "Cost in euros of the buy on 3 Dec 2026",
    });
    expect(field).toHaveValue(150);
    await userEvent.clear(field);
    await userEvent.type(field, "141.25");
    await userEvent.click(
      within(section).getByRole("button", { name: "Save the cost of the buy on 3 Dec 2026" }),
    );
    expect(await within(section).findByText("€141.25")).toBeInTheDocument();
    expect(sent).toContainEqual({
      method: "PUT",
      path: "/api/bitcoin/arrivals/6",
      body: { cost: 141.25 },
    });
    expect(rowsOf(section)[1]).toHaveTextContent("€141.25typed in");
    expect(within(section).queryByRole("spinbutton")).not.toBeInTheDocument();
    // what was paid in all follows
    expect(figureRow("Money put in")).toHaveTextContent("Money put in€892.75");

    // an empty field takes it back to the day's price
    await userEvent.click(
      within(section).getByRole("button", { name: "Adjust the cost of the buy on 3 Dec 2026" }),
    );
    await userEvent.clear(within(section).getByRole("spinbutton"));
    await userEvent.keyboard("{Enter}");
    expect(await within(section).findByText("€150")).toBeInTheDocument();
    expect(sent).toContainEqual({
      method: "PUT",
      path: "/api/bitcoin/arrivals/6",
      body: { cost: null },
    });
    expect(rowsOf(section)[1]).toHaveTextContent("€150estimated");
  });

  it("sends nothing when the cost is left as it was", async () => {
    const sent = stubApi(wallet());
    renderAt(COINS, <App />);
    const section = await buys();
    await userEvent.click(
      within(section).getByRole("button", { name: "Adjust the cost of the buy on 5 Dec 2026" }),
    );
    await userEvent.click(
      within(section).getByRole("button", { name: "Save the cost of the buy on 5 Dec 2026" }),
    );
    expect(within(section).queryByRole("spinbutton")).not.toBeInTheDocument();
    expect(rowsOf(section)[0]).toHaveTextContent("€160estimated");
    // nor for a figure that cannot be a cost
    await userEvent.click(
      within(section).getByRole("button", { name: "Adjust the cost of the buy on 5 Dec 2026" }),
    );
    await userEvent.clear(within(section).getByRole("spinbutton"));
    await userEvent.type(within(section).getByRole("spinbutton"), "0");
    expect(
      within(section).getByRole("button", { name: "Save the cost of the buy on 5 Dec 2026" }),
    ).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(within(section).queryByRole("spinbutton")).not.toBeInTheDocument();
    expect(sent.filter((s) => s.method === "PUT")).toEqual([]);
  });

  it("shows the reason when a cost cannot be saved", async () => {
    stubApi({
      ...wallet(),
      "PUT /api/bitcoin/arrivals/{arrival}": () => ({
        status: 409,
        body: { detail: "Demo mode shows sample data and cannot be changed." },
      }),
    });
    renderAt(COINS, <App />);
    const section = await buys();
    await userEvent.click(
      within(section).getByRole("button", { name: "Adjust the cost of the buy on 5 Dec 2026" }),
    );
    await userEvent.type(within(section).getByRole("spinbutton"), "5");
    await userEvent.keyboard("{Enter}");
    expect(
      await within(section).findByText("Demo mode shows sample data and cannot be changed."),
    ).toHaveClass("error");
    expect(within(section).getByRole("spinbutton")).toBeInTheDocument();
  });
});
