import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "../App";
import {
  DEMO_META,
  figures,
  LOOKUP,
  META,
  NO_WATCHLIST,
  positions,
  renderAt,
  stubApi,
  WATCHED_BRIEF,
  WATCHED_BRIEF_EMPTY,
  watched,
  watchlist,
} from "../test/api";

const routes = () => ({
  "GET /api/meta": META,
  "GET /api/positions": { ...positions("6M") },
  "GET /api/watchlist": (_: unknown, url: URL) => ({
    body: watchlist(url.searchParams.get("range") as "6M"),
  }),
});

const card = () =>
  screen.getByRole("heading", { level: 2, name: "Watchlist" }).closest("section") as HTMLElement;
const input = () => screen.getByLabelText("Add to the watchlist by ticker or name");

describe("Watchlist", () => {
  it("lists what is watched under the positions, with its change over the page's range", async () => {
    const sent = stubApi(routes());
    renderAt("/positions", <App />);
    const gamma = await screen.findByRole("link", { name: "Gamma Software" });
    expect(gamma).toHaveAttribute("href", "/watchlist/US0000000009");
    const row = gamma.closest(".row") as HTMLElement;
    expect(within(row).getByText("GMS · United States")).toBeInTheDocument();
    expect(within(row).getByText("Company")).toBeInTheDocument();
    expect(within(row).getByText("+12.5%")).toHaveClass("up");
    expect(within(card()).getByText("Last 6 months")).toBeInTheDocument();
    // one without a price says so and has no line
    const delta = screen.getByRole("link", { name: "Delta Fund" }).closest(".row") as HTMLElement;
    expect(within(delta).getByText("Not available")).toBeInTheDocument();
    expect(delta.querySelector(".spark")).not.toBeInTheDocument();
    // it is not among the positions
    expect(screen.getByText("3 positions worth €10,000")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "1M" }));
    expect(await within(card()).findByText("−2.0%")).toHaveClass("down");
    expect(sent.map((s) => s.path)).toContain("/api/watchlist?range=1M");
  });

  it("looks a ticker up when asked and adds the listing picked", async () => {
    let list = NO_WATCHLIST;
    const sent = stubApi({
      ...routes(),
      "GET /api/watchlist": () => ({ body: list }),
      "GET /api/watchlist/lookup": LOOKUP,
      "POST /api/watchlist": () => {
        list = watchlist();
        return { status: 201, body: list };
      },
    });
    renderAt("/positions", <App />);
    expect(await screen.findByText("Nothing on the watchlist")).toBeInTheDocument();
    const lookUp = screen.getByRole("button", { name: "Look up" });
    expect(lookUp).toBeDisabled();

    await userEvent.type(input(), " eps ");
    // typing asks nothing: the source is asked once, when the owner says so
    expect(sent.filter((s) => s.path.includes("lookup"))).toEqual([]);
    await userEvent.click(lookUp);

    const found = await screen.findByRole("list", { name: "Listings found for EPS" });
    const [first, second, third] = within(found).getAllByRole("listitem");
    expect(first).toHaveTextContent("EPS Epsilon AG · Xetra · EUR");
    expect(second).toHaveTextContent("On the watchlist");
    expect(third).toHaveTextContent("Exchange not covered");
    expect(within(found).getAllByRole("button")).toHaveLength(1);
    expect(sent.map((s) => s.path)).toContain("/api/watchlist/lookup?words=eps");

    await userEvent.click(within(found).getByRole("button", { name: "Add EPS on Xetra" }));
    expect(await screen.findByRole("link", { name: "Gamma Software" })).toBeInTheDocument();
    expect(sent.find((s) => s.method === "POST")).toEqual({
      method: "POST",
      path: "/api/watchlist",
      body: { isin: "DE0000000007", symbol: "EPS.XETRA" },
    });
    await waitFor(() => expect(screen.queryByRole("list", { name: /Listings/ })).toBeNull());
    expect(input()).toHaveValue("");
  });

  it("says when nothing is found and shows why a lookup failed", async () => {
    let answer: { status?: number; body: unknown } = { body: { words: "ZZZ", listings: [] } };
    stubApi({ ...routes(), "GET /api/watchlist/lookup": () => answer });
    renderAt("/positions", <App />);
    await userEvent.type(await screen.findByLabelText(/Add to the watchlist/), "ZZZ");
    await userEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(await screen.findByText("Nothing found for ZZZ")).toBeInTheDocument();

    answer = { status: 409, body: { detail: "No EODHD API key is set." } };
    await userEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(await screen.findByText("No EODHD API key is set.")).toHaveClass("error");
  });

  it("removes what is watched", async () => {
    let list = watchlist();
    const sent = stubApi({
      ...routes(),
      "GET /api/watchlist": () => ({ body: list }),
      "DELETE /api/watchlist/{isin}": () => {
        list = { ...list, rows: list.rows.slice(1) };
        return { body: list };
      },
    });
    renderAt("/positions", <App />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Gamma Software" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: "Gamma Software" })).toBeNull());
    expect(screen.getByRole("link", { name: "Delta Fund" })).toBeInTheDocument();
    expect(sent.find((s) => s.method === "DELETE")?.path).toBe("/api/watchlist/US0000000009");
  });

  it("can only be looked at with sample data", async () => {
    stubApi({ ...routes(), "GET /api/meta": DEMO_META });
    renderAt("/positions", <App />);
    expect(await screen.findByRole("button", { name: "Remove Gamma Software" })).toBeDisabled();
    expect(input()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Look up" })).toBeDisabled();
  });
});

describe("The page of something watched", () => {
  const pageRoutes = () => ({
    ...routes(),
    "GET /api/watchlist/{isin}": (_: unknown, url: URL) => ({
      body: watched(url.searchParams.get("range") as "6M"),
    }),
    "GET /api/watchlist/{isin}/brief": WATCHED_BRIEF,
    "GET /api/watchlist/{isin}/figures": figures(),
  });

  it("shows the price, the chart and the news, and none of the owner's own figures", async () => {
    const sent = stubApi(pageRoutes());
    renderAt("/watchlist/US0000000009", <App />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Gamma Software" }),
    ).toBeInTheDocument();
    expect(screen.getByText("GMS · United States")).toBeInTheDocument();
    expect(screen.getByText("Watchlist · Company")).toBeInTheDocument();
    const tiles = document.querySelector(".tiles") as HTMLElement;
    expect([...tiles.querySelectorAll(".label")].map((label) => label.textContent)).toEqual([
      "Price",
      "Change",
      "On the watchlist since",
      "Next earnings",
    ]);
    expect(within(tiles).getByText("€112.50")).toBeInTheDocument();
    expect(within(tiles).getByText("GMS.US")).toBeInTheDocument();
    expect(within(tiles).getByText("15 Nov 2026")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Share price" })).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 2, name: "News and drivers for Gamma Software" }),
    ).toBeInTheDocument();
    // nothing that needs a purchase
    for (const absent of ["Your value", "Shares", "Gain since buying", "Your buys"]) {
      expect(screen.queryByText(absent)).not.toBeInTheDocument();
    }

    await userEvent.click(screen.getByRole("button", { name: "1M" }));
    await waitFor(() =>
      expect(sent.map((s) => s.path)).toContain("/api/watchlist/US0000000009?range=1M"),
    );
  });

  it("shows a watched company's next report date and its read like a position's", async () => {
    stubApi(pageRoutes());
    renderAt("/watchlist/US0000000009", <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Latest earnings read" });
    const read = heading.closest("section") as HTMLElement;
    const tile = screen.getByText("Next earnings").closest(".tile") as HTMLElement;
    expect(tile).toHaveTextContent("Next earnings2 Feb 2027");
    expect(within(read).getByText("A record quarter on data-centre demand.")).toBeInTheDocument();
    expect(within(read).getByRole("link", { name: "The full read" })).toHaveAttribute(
      "href",
      "/reports/US0000000009",
    );
    expect(
      within(read).getByRole("heading", { level: 3, name: "What changed since last quarter" }),
    ).toBeInTheDocument();
    expect(read.querySelectorAll(".revenue-bar")).toHaveLength(8);
    expect(screen.getByRole("heading", { level: 2, name: "Outlook" })).toBeInTheDocument();
    const ties = screen
      .getByRole("heading", { level: 2, name: "Connected positions" })
      .closest("section") as HTMLElement;
    expect(ties).toHaveTextContent("No ties to your holdings in this report");
  });

  it('says "Not available" before the dates job and the reads job ran', async () => {
    stubApi({ ...pageRoutes(), "GET /api/watchlist/{isin}/brief": WATCHED_BRIEF_EMPTY });
    renderAt("/watchlist/US0000000009", <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Latest earnings read" });
    expect(heading.closest("section")).toHaveTextContent("Not available");
    const tile = screen.getByText("Next earnings").closest(".tile") as HTMLElement;
    expect(tile).toHaveTextContent("Next earningsNot available");
  });

  it("leaves the report date and the read out for a watched fund", async () => {
    stubApi({
      ...pageRoutes(),
      "GET /api/watchlist/{isin}": { ...watched("6M"), kind: "fund" },
      "GET /api/watchlist/{isin}/brief": { ...WATCHED_BRIEF_EMPTY, read: null },
    });
    renderAt("/watchlist/US0000000009", <App />);
    expect(
      await screen.findByRole("heading", { level: 2, name: "News and drivers for Gamma Software" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Next earnings")).not.toBeInTheDocument();
    expect(screen.queryByText("Latest earnings read")).not.toBeInTheDocument();
  });

  it("shows a watched company's key figures like a position's", async () => {
    const sent = stubApi(pageRoutes());
    renderAt("/watchlist/US0000000009", <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Key figures" });
    const section = heading.closest("section") as HTMLElement;
    expect(
      await within(section).findByText("Quarter to 30 Sep 2026 · reported 19 Nov 2026"),
    ).toBeInTheDocument();
    expect(within(section).getByRole("region", { name: "Growth" })).toBeInTheDocument();
    expect(within(section).getByText("Revenue, quarter")).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toContain("/api/watchlist/US0000000009/figures");
    expect(sent.map((s) => s.path)).not.toContain("/api/positions/US0000000009/figures");
  });

  it('says "Not available" where a watched company has no figures', async () => {
    stubApi({
      ...pageRoutes(),
      "GET /api/watchlist/{isin}/figures": { ...figures(), available: false, blocks: [] },
    });
    renderAt("/watchlist/US0000000009", <App />);
    const heading = await screen.findByRole("heading", { level: 2, name: "Key figures" });
    const section = heading.closest("section") as HTMLElement;
    expect(await within(section).findByText("Not available")).toBeInTheDocument();
  });

  it("goes back to the positions once it is removed", async () => {
    const sent = stubApi({
      ...pageRoutes(),
      "GET /api/watchlist/{isin}/brief": WATCHED_BRIEF_EMPTY,
      "DELETE /api/watchlist/{isin}": NO_WATCHLIST,
    });
    renderAt("/watchlist/US0000000009", <App />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove from the watchlist" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Positions" })).toBeInTheDocument();
    expect(sent.find((s) => s.method === "DELETE")?.path).toBe("/api/watchlist/US0000000009");
  });

  it('says "Not available" for something that is not watched', async () => {
    stubApi({
      ...routes(),
      "GET /api/watchlist/{isin}": () => ({
        status: 404,
        body: { detail: "This is not on the watchlist." },
      }),
    });
    renderAt("/watchlist/US0000000001", <App />);
    expect(await screen.findByRole("heading", { name: "Not available" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to all positions" })).toHaveAttribute(
      "href",
      "/positions",
    );
  });
});
