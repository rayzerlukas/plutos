// The blocks of the dates and news jobs on the Overview, Market and position pages.
import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import {
  BRIEF,
  CALENDAR,
  COMING_UP,
  figures,
  META,
  market,
  NEWS,
  NO_NEWS,
  NO_READ,
  netWorth,
  position,
  positions,
  READ,
  renderAt,
  stubApi,
} from "../test/api";

const section = async (name: string) =>
  (await screen.findByRole("heading", { name })).closest("section") as HTMLElement;

beforeEach(() => {
  // jsdom lays nothing out: give the plots a width of 1000 px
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

describe("the Overview", () => {
  const routes = () => ({
    "GET /api/meta": META,
    "GET /api/net-worth": netWorth("6M"),
    "GET /api/positions": positions("6M"),
    "GET /api/coming-up": COMING_UP,
    "GET /api/news": NEWS,
  });

  it("shows the next twelve weeks with the heavy positions marked", async () => {
    stubApi(routes());
    renderAt("/", <App />);
    const coming = await section("Coming up");

    expect(coming.querySelectorAll(".coming-week")).toHaveLength(12);
    const [rate, earnings, watched] = within(coming).getAllByRole("link");
    expect(rate).toHaveTextContent(
      "9 Dec, 20:00United States: rate decisionBig pictureall holdings",
    );
    expect(rate).toHaveAttribute("href", "https://www.federalreserve.example/calendar");
    expect(rate).not.toHaveClass("heavy");
    expect(earnings).toHaveTextContent("28 JanAlpha ChipsEarnings60.0% of net worth");
    expect(earnings).toHaveAttribute("href", "/positions/US0000000001");
    expect(earnings).toHaveClass("heavy");
    // a watched company's date has no weight and leads to its own page
    expect(watched).toHaveTextContent("2 FebGamma SoftwareEarningsWatchlist");
    expect(watched).toHaveAttribute("href", "/watchlist/US0000000009");
    expect(watched).not.toHaveClass("heavy");
    expect(within(coming).getByText(/Not announced:/)).toHaveTextContent(
      "Not announced: Beta Search, Delta Cars",
    );
    expect(within(coming).getByRole("link", { name: "Beta Search" })).toHaveAttribute(
      "href",
      "/positions/US0000000002",
    );
    expect(within(coming).getByRole("link", { name: "Delta Cars" })).toHaveAttribute(
      "href",
      "/watchlist/US0000000004",
    );
  });

  it("lists the news with what happened, why it matters and where it stands", async () => {
    stubApi(routes());
    renderAt("/", <App />);
    const news = await section("News and drivers");
    const [first, second] = within(news).getAllByRole("listitem");

    expect(first).toHaveTextContent(
      "Company4 DecAlpha Chips signed a supply deal with Beta Search.It ties two of your positions together.",
    );
    const links = within(first as HTMLElement).getAllByRole("link");
    expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Alpha Chips", "/positions/US0000000001"],
      ["Beta Search", "/positions/US0000000002"],
      ["news.example.com", "https://news.example.com/alpha-beta"],
    ]);
    expect(links[2]).toHaveAttribute("title", "Alpha Chips, Beta Search in multi-year chip deal");
    expect(second).toHaveTextContent("Rates3 DecUS inflation came in lower than expected.");
    expect(second?.querySelector(".news-tag i")).toHaveClass("big");
  });

  it('says "Not available" until the jobs have stored something', async () => {
    stubApi({
      ...routes(),
      "GET /api/coming-up": { ...COMING_UP, available: false, not_announced: [] },
      "GET /api/news": NO_NEWS,
    });
    renderAt("/", <App />);
    expect(within(await section("Coming up")).getByText("Not available")).toBeInTheDocument();
    expect(
      within(await section("News and drivers")).getByText("Not available"),
    ).toBeInTheDocument();
  });
});

describe("the Market page", () => {
  const routes = () => ({
    "GET /api/meta": META,
    "GET /api/market": market(),
    "GET /api/market/calendar": CALENDAR,
    "GET /api/market/news": { available: true, items: NEWS.items.slice(1) },
  });

  it("has the economy calendar with the rate decisions marked", async () => {
    stubApi(routes());
    renderAt("/market", <App />);
    const calendar = await section("Economy calendar");
    const rows = [...calendar.querySelectorAll(".calendar-row")];

    expect(rows.map((r) => r.textContent)).toEqual([
      "Wed 9 Dec20:00Rate decisionUnited StatesFederal Reserve",
      "Thu 10 Dec14:30InflationUnited StatesBureau of Labor Statistics",
      "Not announcedUnemploymentUnited StatesBureau of Labor Statistics",
    ]);
    expect(rows[0]?.querySelector("i")).toHaveClass("decision");
    expect(rows[1]?.querySelector("i")).not.toHaveClass("decision");
    expect(within(calendar).getByRole("link", { name: "Federal Reserve" })).toHaveAttribute(
      "href",
      "https://www.federalreserve.example/calendar",
    );
    expect(within(calendar).getAllByRole("link")).toHaveLength(2); // none without a date
  });

  it("lists the news that affects everything", async () => {
    stubApi(routes());
    renderAt("/market", <App />);
    const news = await section("News that affects everything");
    expect(within(news).getAllByRole("listitem")).toHaveLength(1);
    expect(within(news).getByText("Rates")).toBeInTheDocument();
    expect(
      within(news).getByText("Lower rates lift what future profits are worth today."),
    ).toBeInTheDocument();
  });
});

describe("a position page", () => {
  const PATH = "/positions/US0000000001";
  const routes = () => ({
    "GET /api/meta": META,
    "GET /api/positions/{isin}": position("6M"),
    "GET /api/positions/{isin}/figures": figures(),
    "GET /api/positions/{isin}/brief": BRIEF,
  });
  const tile = (label: string) => screen.getByText(label).closest(".tile") as HTMLElement;

  it("shows the next report date, the read, the outlook, the ties and the news", async () => {
    stubApi(routes());
    renderAt(PATH, <App />);

    const read = await section("Latest earnings read");
    expect(tile("Next earnings")).toHaveTextContent("Next earnings25 Feb 2027");
    expect(read).toHaveTextContent("Quarter to 30 Sep 2026 · reported 19 Nov 2026 · The full read");
    expect(within(read).getByRole("link", { name: "The full read" })).toHaveAttribute(
      "href",
      "/reports/US0000000001",
    );
    expect(within(read).getByText("A record quarter on data-centre demand.")).toBeInTheDocument();
    expect(read.querySelectorAll(".reading span[title]")).toHaveLength(3);

    // what changed, by rule from the stored figures and the two reads' ranges
    expect(
      within(read).getByRole("heading", { level: 3, name: "What changed since last quarter" }),
    ).toBeInTheDocument();
    expect([...read.querySelectorAll(".changed-list li")].map((li) => li.textContent)).toEqual([
      "Revenue: $39.0bn, +8.3% on the previous quarter and +58.0% on a year ago.",
      "Operating margin: 61.0%, +1.5 pts on a year ago.",
      "Free cash flow: $20.7bn in the quarter, 53.1% of revenue.",
      "Next quarter revenue: $41.0bn to $43.0bn, against $37.0bn to $38.5bn a quarter ago.",
    ]);
    // the revenue of eight quarters as bars, the latest full height and highlighted
    expect(
      within(read).getByRole("heading", { level: 3, name: "Revenue, last 8 quarters" }),
    ).toBeInTheDocument();
    const bars = [
      ...within(read)
        .getByRole("img", { name: "Revenue per quarter" })
        .querySelectorAll<HTMLElement>(".revenue-bar"),
    ];
    expect(bars).toHaveLength(8);
    expect(bars.map((bar) => bar.style.height).slice(-2)).toEqual(["92.3%", "100%"]);
    expect(bars.filter((bar) => bar.classList.contains("latest"))).toEqual([bars[7]]);
    expect(read.querySelector(".bar-notes")).toHaveTextContent(
      "$22.0bn, 7 quarters ago$39.0bn, latest",
    );

    const outlook = await section("Outlook");
    expect([...outlook.querySelectorAll(".said-list > div")].map((d) => d.textContent)).toEqual([
      "Next quarter revenue$41.0bn to $43.0bn",
      "Next quarter gross marginNot reported",
      "Full yearNot reported",
      "DemandDemand stays ahead of supply.",
    ]);
    const ties = await section("Connected positions");
    expect(within(ties).getByRole("listitem")).toHaveTextContent("Beta Search buys its chips");
    expect(within(ties).getByRole("link", { name: "Beta Search" })).toHaveAttribute(
      "href",
      "/positions/US0000000002",
    );
    const news = await section("News and drivers for Alpha Chips");
    expect(within(news).getAllByRole("listitem")).toHaveLength(1);
  });

  it("says what is missing in what changed, and draws no bars without revenue", async () => {
    stubApi({
      ...routes(),
      "GET /api/positions/{isin}/brief": {
        ...BRIEF,
        read: {
          ...READ,
          changed: {
            revenue: 39e9,
            revenue_on_quarter_pct: null,
            revenue_on_year_pct: null,
            operating_margin: null,
            operating_margin_points: null,
            free_cash_flow: null,
            free_cash_flow_margin: null,
            guidance: [],
          },
          revenue_bars: [],
        },
      },
    });
    renderAt(PATH, <App />);
    const read = await section("Latest earnings read");
    expect([...read.querySelectorAll(".changed-list li")].map((li) => li.textContent)).toEqual([
      "Revenue: $39.0bn.",
      "Operating margin: Not available",
      "Free cash flow: Not available",
      "Guidance for next quarter: Not reported",
    ]);
    expect(within(read).queryByRole("img", { name: "Revenue per quarter" })).toBeNull();
    expect(within(read).queryByText(/^Revenue, last/)).not.toBeInTheDocument();
  });

  it('says "Not available" and "Not announced" where nothing is stored', async () => {
    stubApi({
      ...routes(),
      "GET /api/positions/{isin}/brief": {
        next_report: { available: true, day: null, source_url: null },
        news: NO_NEWS,
        read: NO_READ,
      },
    });
    renderAt(PATH, <App />);
    const read = await section("Latest earnings read");
    expect(tile("Next earnings")).toHaveTextContent("Next earningsNot announced");
    expect(within(read).getByText("Not available")).toBeInTheDocument();
    expect(within(await section("Outlook")).getByText("Not available")).toBeInTheDocument();
    expect(
      within(await section("Connected positions")).getByText("Not available"),
    ).toBeInTheDocument();
    expect(
      within(await section("News and drivers for Alpha Chips")).getByText("Not available"),
    ).toBeInTheDocument();
  });

  it("leaves the read, the outlook and the report date out for a fund", async () => {
    stubApi({
      ...routes(),
      "GET /api/positions/{isin}": { ...position("6M"), kind: "fund" },
      "GET /api/positions/{isin}/brief": {
        next_report: { available: false, day: null, source_url: null },
        news: NO_NEWS,
        read: null,
      },
    });
    renderAt(PATH, <App />);
    await section("News and drivers for Alpha Chips");
    expect(screen.queryByText("Next earnings")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Latest earnings read" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Outlook" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Your buys" })).toBeInTheDocument();
  });
});
