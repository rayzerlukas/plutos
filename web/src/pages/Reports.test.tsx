import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "../App";
import { META, NO_READ, READ, REPORTS, renderAt, stubApi, WATCHED_READ } from "../test/api";

const routes = () => ({
  "GET /api/meta": META,
  "GET /api/reports": REPORTS,
  "GET /api/reports/{isin}": (_: unknown, url: URL) => ({
    body: url.pathname.endsWith("US0000000002") ? NO_READ : READ,
  }),
});

const section = async (name: string) =>
  (await screen.findByRole("heading", { name })).closest("section") as HTMLElement;

describe("the Reports page", () => {
  it("counts the season and lists every company with its last and next report", async () => {
    stubApi(routes());
    renderAt("/reports", <App />);
    const season = await section("This season");

    const tiles = [...season.querySelectorAll(".season-tiles > div")].map((t) => t.textContent);
    expect(tiles).toEqual([
      "Reports read1 of 2",
      "Kept or beat their own guidance1 of 1",
      "Next reportAlpha Chips25 Feb 2027",
    ]);
    const [alpha, beta] = within(season).getAllByRole("link");
    expect(alpha).toHaveTextContent(
      "Alpha ChipsALPH · 60.0% of net worth19 Nov▲Did more−2.5%−€10525 Feb 2027",
    );
    expect(alpha).toHaveAttribute("href", "/reports/US0000000001");
    expect(alpha).toHaveAttribute("aria-current", "true"); // the first with a read is open
    expect(within(alpha as HTMLElement).getByText("−2.5%")).toHaveClass("down");
    expect(alpha?.querySelectorAll(".lane-line .read")).toHaveLength(1);
    expect(alpha?.querySelectorAll(".lane-line .next")).toHaveLength(1);
    // a company without results at SEC EDGAR and without an announced date
    expect(beta).toHaveTextContent(
      "Beta SearchBETA · 40.0% of net worthNot availableNot announced",
    );
    expect(beta?.querySelectorAll(".lane-line .read, .lane-line .next")).toHaveLength(0);
    expect(beta).not.toHaveAttribute("aria-current");
  });

  it("shows the read in its fixed layout, each statement with the words it rests on", async () => {
    stubApi(routes());
    renderAt("/reports", <App />);
    const read = await screen.findByRole("region", { name: "The read of Alpha Chips" });
    const inside = within(read);

    expect(inside.getByText("The read · quarter to 30 Sep 2026")).toBeInTheDocument();
    expect(inside.getByText("Did more than it said")).toBeInTheDocument();
    expect(inside.getByRole("link", { name: "Open the position page" })).toHaveAttribute(
      "href",
      "/positions/US0000000001",
    );
    // the two documents at SEC EDGAR, and when the read was written
    expect(inside.getByRole("link", { name: "Results out" })).toHaveAttribute(
      "href",
      READ.results_url,
    );
    expect(inside.getByRole("link", { name: "Full report filed" })).toHaveAttribute(
      "href",
      READ.report_url,
    );
    expect(read.querySelector(".trail")).toHaveTextContent(
      "Results out 19 NovFull report filed 20 NovRead written 21 Nov, 06:00",
    );
    expect(inside.queryByText("Full report not filed yet")).not.toBeInTheDocument();
    const verdict = inside.getByText("A record quarter on data-centre demand.");
    expect(verdict).toHaveAttribute("title", "the exact words of the document");

    // held against its own guidance
    const checks = [...read.querySelectorAll(".check")];
    expect(checks.map((c) => c.textContent)).toEqual([
      "RevenueSaid $37.0bn to $38.5bn · did $39.0bn▲Above",
      "Gross marginSaid 71.5% to 72.5% · did 72.0%●As said",
    ]);
    expect(
      inside.getByRole("img", { name: "Revenue: said $37.0bn to $38.5bn, did $39.0bn" }),
    ).toBeInTheDocument();
    expect(checks[0]?.querySelector(".mark")).toHaveClass("up");

    // the price and the position
    expect(read.querySelector(".reacted")).toHaveTextContent(
      "Next day−2.5%Your position−€105Since the report+3.1%",
    );
    expect(
      inside.getByRole("img", {
        name: "Alpha Chips share price around the report. Next day −2.5%, since the report +3.1%.",
      }),
    ).toBeInTheDocument();

    // figures, businesses, customers
    expect(inside.getByText("Revenue, quarter").closest(".figure-row")).toHaveTextContent(
      "Revenue, quarter$39.0bn+58.0%",
    );
    const segments = [...read.querySelectorAll(".segment:not(.segment-head)")];
    expect(segments.map((s) => s.textContent)).toEqual([
      "Data Center$30.0bn+66.0%",
      "Gaming$10.0bnNot reported",
    ]);
    expect(
      inside.getByRole("img", {
        name: "Largest customer 13.0% of revenue, the next two 23.0%, everyone else 64.0%",
      }),
    ).toBeInTheDocument();
    expect(inside.getByText("Closing a site").parentElement).toHaveTextContent(
      "Closing a site−$300m",
    );
    expect(read.querySelector(".orders")).toHaveTextContent("$62.4bn +22.0%");
    expect(inside.getByText("1.6 quarters of revenue")).toBeInTheDocument();
    expect(inside.getByText("Filings at SEC EDGAR").parentElement).toHaveTextContent("3");

    // the forecast: what is absent says "Not reported"
    const forecast = [...read.querySelectorAll(".forecast > div")].map((d) => d.textContent);
    expect(forecast).toEqual([
      "Next quarter revenue$41.0bn to $43.0bn",
      "Next quarter gross marginNot reported",
      "Full yearNot reported",
      "DemandDemand stays ahead of supply.",
    ]);
    expect(read.querySelector(".reading")).toHaveTextContent(
      "Revenue rose on data-centre sales. Supply was the limit, not demand. The next quarter is guided higher.",
    );
    expect(read.querySelectorAll(".reading span[title]")).toHaveLength(3);
  });

  it("says that the full report is not filed yet for a read from the announcement", async () => {
    stubApi({
      ...routes(),
      "GET /api/reports/{isin}": { ...READ, report_filed: null, report_url: null },
    });
    renderAt("/reports", <App />);
    const read = await screen.findByRole("region", { name: "The read of Alpha Chips" });
    expect(read.querySelector(".trail")).toHaveTextContent(
      "Results out 19 NovRead written 21 Nov, 06:00Full report not filed yet",
    );
    expect(within(read).queryByText("Full report filed")).not.toBeInTheDocument();
    expect(within(read).getByText("Full report not filed yet").closest("li")).toHaveClass("open");
  });

  it("lists a watched company after the ones held, without a share of net worth", async () => {
    const [alpha] = REPORTS.lanes;
    if (!alpha) throw new Error("the fixture has no lane");
    stubApi({
      ...routes(),
      "GET /api/reports": {
        ...REPORTS,
        lanes: [
          ...REPORTS.lanes,
          {
            ...alpha,
            isin: "US0000000009",
            name: "Gamma Software",
            ticker: "GMS",
            watched: true,
            share_pct: null,
            position_eur: null,
          },
        ],
      },
      "GET /api/reports/{isin}": WATCHED_READ,
    });
    renderAt("/reports/US0000000009", <App />);
    const season = await section("This season");
    const lane = within(season).getByRole("link", { name: /Gamma Software/ });
    expect(lane).toHaveTextContent("Gamma SoftwareGMS · Watchlist19 Nov▲Did more−2.5%25 Feb 2027");
    expect(lane).not.toHaveTextContent("€");

    const read = await screen.findByRole("region", { name: "The read of Gamma Software" });
    expect(within(read).getByRole("link", { name: "Open the watchlist page" })).toHaveAttribute(
      "href",
      "/watchlist/US0000000009",
    );
  });

  it('says "Not available" for a company without a read', async () => {
    stubApi(routes());
    renderAt("/reports", <App />);
    const season = await section("This season");
    await userEvent.click(within(season).getByRole("link", { name: /Beta Search/ }));

    const read = await screen.findByRole("region", { name: "The read of Beta Search" });
    expect(within(read).getByText("Not available")).toBeInTheDocument();
    expect(within(read).getByText("Next report: Not announced")).toBeInTheDocument();
    expect(read.querySelector(".trail")).toBeNull();
    expect(within(season).getByRole("link", { name: /Beta Search/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
  });

  it("lays the last eight quarters of every company side by side", async () => {
    stubApi(routes());
    renderAt("/reports", <App />);
    const record = await section("Do they keep their word?");

    expect([...record.querySelectorAll(".record-quarter")].map((q) => q.textContent)).toEqual(
      REPORTS.quarters,
    );
    const [, alpha, beta] = [...record.querySelectorAll(".record-row")];
    expect(alpha).toHaveTextContent("Alpha Chips●▼▲▲●▲5 of 6");
    expect(alpha?.querySelectorAll(".record-cell.short")).toHaveLength(1);
    expect(
      within(alpha as HTMLElement).getByTitle("Alpha Chips, Q3 26: Did more than it said"),
    ).toBeInTheDocument();
    expect(
      within(alpha as HTMLElement).getByTitle("Alpha Chips, Q4 24: No read"),
    ).toBeEmptyDOMElement();
    expect(beta).toHaveTextContent("Beta Searchnone");
  });

  it('says "Not available" before anything is held', async () => {
    stubApi({
      "GET /api/meta": META,
      "GET /api/reports": { ...REPORTS, lanes: [], quarters: [], record: [] },
    });
    renderAt("/reports", <App />);
    expect(await screen.findByText("Not available")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "This season" })).not.toBeInTheDocument();
  });
});
