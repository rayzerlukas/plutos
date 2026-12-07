import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { META, position, renderAt, stubApi } from "../test/api";

const PATH = "/positions/US0000000001";

const routes = () => ({
  "GET /api/meta": META,
  "GET /api/positions/{isin}": (_: unknown, url: URL) => ({
    body: position(url.searchParams.get("range") as "6M"),
  }),
});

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
