import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "./App";
import {
  DEMO_META,
  META,
  market,
  NOT_AVAILABLE,
  netWorth,
  positions,
  READ,
  REPORTS,
  renderAt,
  SECRETS,
  SETTINGS,
  SYSTEM,
  stubApi,
} from "./test/api";

const KEY = "made-up-key-ABCDEFGH-0123456789-wxyz";

describe("the shell", () => {
  it("has the six pages of the mockup in its navigation", async () => {
    stubApi({ "GET /api/meta": META, "GET /api/net-worth": NOT_AVAILABLE });
    renderAt("/", <App />);

    const nav = screen.getByRole("navigation", { name: "Pages" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((a) => a.textContent)).toEqual([
      "Overview",
      "Positions",
      "Reports",
      "Market",
      "System",
      "Settings",
    ]);
    expect(within(nav).getByRole("link", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByText("plutos")).toBeInTheDocument();
    // real mode says nothing about sample data
    await screen.findByText("Not available");
    expect(screen.queryByText("Sample data")).not.toBeInTheDocument();
  });

  it("opens every page", async () => {
    stubApi({
      "GET /api/meta": META,
      "GET /api/net-worth": NOT_AVAILABLE,
      "GET /api/positions": positions("6M"),
      "GET /api/market": market(),
      "GET /api/system": SYSTEM,
      "GET /api/secrets": SECRETS,
      "GET /api/settings": SETTINGS,
      "GET /api/reports": REPORTS,
      "GET /api/reports/{isin}": READ,
    });
    renderAt("/", <App />);
    const nav = screen.getByRole("navigation", { name: "Pages" });

    await userEvent.click(within(nav).getByRole("link", { name: "Positions" }));
    expect(screen.getByRole("heading", { level: 1, name: "Positions" })).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { name: "Where the money sits" }),
    ).toBeInTheDocument();
    await userEvent.click(within(nav).getByRole("link", { name: "Reports" }));
    expect(screen.getByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "This season" })).toBeInTheDocument();
    const reports = within(nav).getByRole("link", { name: "Reports" });
    expect(reports).toHaveAttribute("aria-current", "page");
    await userEvent.click(within(nav).getByRole("link", { name: "Market" }));
    expect(screen.getByRole("heading", { level: 1, name: "Market" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Sectors" })).toBeInTheDocument();
    await userEvent.click(within(nav).getByRole("link", { name: "System" }));
    expect(screen.getByRole("heading", { level: 1, name: "System" })).toBeInTheDocument();
    await userEvent.click(within(nav).getByRole("link", { name: "Settings" }));
    expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
  });

  it("says so when a page does not exist", () => {
    stubApi({ "GET /api/meta": META });
    renderAt("/nowhere", <App />);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});

describe("Overview", () => {
  it('shows "Not available" while there is no net worth yet', async () => {
    stubApi({ "GET /api/meta": META, "GET /api/net-worth": NOT_AVAILABLE });
    renderAt("/", <App />);
    expect(await screen.findByText("Not available")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Net worth" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /Time range/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 2 })).not.toBeInTheDocument();
  });

  it("lists the positions and how the money splits, for the chosen range", async () => {
    const sent = stubApi({
      "GET /api/meta": META,
      "GET /api/net-worth": (_, url) => ({
        body: netWorth(url.searchParams.get("range") as "6M"),
      }),
      "GET /api/positions": (_, url) => ({
        body: positions(url.searchParams.get("range") as "6M"),
      }),
    });
    renderAt("/", <App />);

    const heading = await screen.findByRole("heading", { level: 2, name: "Positions" });
    const list = heading.closest("section") as HTMLElement;
    expect(within(list).getByText("Last 6 months")).toBeInTheDocument();
    const rows = within(list)
      .getAllByRole("link")
      .filter((a) => a.classList.contains("row"));
    expect(rows.map((a) => a.getAttribute("href"))).toEqual([
      "/positions/US0000000001",
      "/positions/IE0000000002",
      "/positions/DE000MADEUP1",
    ]);
    expect(rows[0]).toHaveTextContent("Alpha Chips ALPH€6,00060.0%+20.0%");
    expect(rows[0]?.querySelector(".share-bar i")).toHaveStyle({ width: "100%" });
    expect(rows[0]?.querySelector(".spark")).toHaveClass("up");
    expect(rows[1]).toHaveTextContent("World Fund WRLD€4,00040.0%−5.0%");
    expect(rows[1]?.querySelector(".share-bar i")).toHaveStyle({ width: "66.66666666666666%" });
    expect(rows[1]?.querySelector(".spark")).toHaveClass("down");
    // a line without a price says so; it is no empty row and no made-up figure
    expect(rows[2]).toHaveTextContent("Musterwerk MWKno priceNot available");
    expect(within(list).getByRole("link", { name: "All plots" })).toHaveAttribute(
      "href",
      "/positions",
    );

    const splits = screen.getByRole("heading", { name: "How it splits" }).closest("section");
    expect(splits).toHaveTextContent("By kindCompanies €6,000 60%Funds €4,000 40%");
    expect(splits).toHaveTextContent("By currencyUS dollar €7,500 75%Euro €2,500 25%");
    expect(
      screen.getByRole("img", { name: "Companies 60 percent, Funds 40 percent" }),
    ).toBeInTheDocument();

    // the range buttons of the chart hold for the list too
    await userEvent.click(screen.getByRole("button", { name: "1M" }));
    expect(await within(list).findByText("Last month")).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toContain("/api/positions?range=1M");
  });

  it("compares the holdings with the market when asked", async () => {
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
    stubApi({ "GET /api/meta": META, "GET /api/net-worth": netWorth("6M") });
    renderAt("/", <App />);
    const toggle = await screen.findByRole("button", { name: "Versus market" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByText("Your holdings")).not.toBeInTheDocument();

    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    // both lines end where the fixture ends: +4 % and +2 %
    expect(screen.getByText("Your holdings").parentElement).toHaveTextContent(
      "Your holdings +4.0%",
    );
    expect(screen.getByText("S&P 500").parentElement).toHaveTextContent("S&P 500 +2.0%");
    expect(screen.getByText("+2%")).toBeInTheDocument(); // the grid is in percent now
    const plot = screen.getByRole("button", {
      name: /^Performance of your holdings and of the S&P 500 over/,
    });
    fireEvent.pointerMove(plot, { clientX: 500 });
    expect(screen.getByRole("tooltip")).toHaveTextContent("4 Dec · You +2.0% · S&P 500 +1.0%");

    fireEvent.click(plot, { clientX: 0, detail: 1 });
    fireEvent.click(plot, { clientX: 1000, detail: 1 });
    expect(screen.getByRole("status")).toHaveTextContent("You +4.0% · S&P 500 +2.0%");
    expect(screen.getByRole("status")).toHaveTextContent("price performance only");
    // the headline stays the net worth in euros
    expect(screen.getByText("€24,000")).toBeInTheDocument();

    await userEvent.click(toggle);
    expect(screen.queryByText("Your holdings")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Net worth over/ })).toBeInTheDocument();
  });

  it("offers no comparison where the market is not known", async () => {
    const worth = netWorth("6M");
    stubApi({
      "GET /api/meta": META,
      "GET /api/net-worth": {
        ...worth,
        points: worth.points.map((point) => ({ ...point, market_pct: null })),
      },
    });
    renderAt("/", <App />);
    expect(await screen.findByRole("button", { name: "Versus market" })).toBeDisabled();
  });

  it("shows the sample net worth with its chart in demo mode", async () => {
    const sent = stubApi({
      "GET /api/meta": DEMO_META,
      "GET /api/net-worth": (_, url) => ({
        body: netWorth(url.searchParams.get("range") as "6M"),
      }),
    });
    renderAt("/", <App />);

    expect(await screen.findByText("€24,000")).toBeInTheDocument();
    expect(await screen.findByText("Sample data")).toBeInTheDocument();
    expect(screen.getByText("+€2,100")).toHaveClass("up");
    expect(screen.getByText("+4.0%")).toBeInTheDocument();
    expect(screen.getByText("performance in the last 6 months")).toBeInTheDocument();
    expect(
      screen.getByText("€1,200 added by you, not counted in the % · +€900 from prices"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "6M" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("2 Dec")).toBeInTheDocument(); // where the line starts
    expect(screen.getByText("Today")).toBeInTheDocument();

    // another range asks the API again and changes the wording
    await userEvent.click(screen.getByRole("button", { name: "1D" }));
    expect(await screen.findByText("performance today")).toBeInTheDocument();
    expect(sent.map((s) => s.path)).toContain("/api/net-worth?range=1D");
    expect(screen.getByText("08:00")).toBeInTheDocument();
    expect(screen.getByText("Now")).toBeInTheDocument();
    expect(screen.queryByText(/added by you/)).not.toBeInTheDocument();
  });

  it("measures between two clicked points of the sample line", async () => {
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
    stubApi({ "GET /api/meta": DEMO_META, "GET /api/net-worth": netWorth("6M") });
    renderAt("/", <App />);
    const plot = await screen.findByRole("button", { name: /^Net worth over/ });

    fireEvent.pointerMove(plot, { clientX: 500 });
    expect(screen.getByRole("tooltip")).toHaveTextContent("4 Dec · €23,100");

    fireEvent.click(plot, { clientX: 0, detail: 1 });
    fireEvent.click(plot, { clientX: 1000, detail: 1 });
    const result = screen.getByRole("status");
    expect(result).toHaveTextContent("2 Dec · €21,900");
    expect(result).toHaveTextContent("6 Dec · €24,000");
    expect(result).toHaveTextContent("+€2,100 · +4.0% performance");
  });
});

describe("Settings", () => {
  const routes = () => ({
    "GET /api/meta": META,
    "GET /api/secrets": SECRETS,
    "GET /api/settings": SETTINGS,
  });

  it("lists every key with its state and at most its ending", async () => {
    stubApi(routes());
    renderAt("/settings", <App />);

    expect(await screen.findByText("•••• 3f9a")).toBeInTheDocument();
    expect(screen.getAllByText("Not set")).toHaveLength(2);
    expect(screen.getByText("••••")).toBeInTheDocument(); // set, too short to show an ending
    expect(screen.getAllByText("Saved")).toHaveLength(2);
    expect(screen.getAllByText("Missing")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Remove EODHD · API key" })).toBeEnabled();
    expect(
      screen.queryByRole("button", { name: "Remove Claude API · API key" }),
    ).not.toBeInTheDocument();
  });

  it("sends a typed key once and never shows it again", async () => {
    const sent = stubApi({
      ...routes(),
      "PUT /api/secrets/{name}": () => ({
        body: { ...SECRETS[3], is_set: true, ending: "wxyz" },
      }),
    });
    const { container } = renderAt("/settings", <App />);
    await screen.findByText("•••• 3f9a");

    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled(); // nothing typed yet
    await userEvent.selectOptions(screen.getByLabelText("Key for"), "Claude API · API key");
    const input = screen.getByLabelText("Paste the key");
    expect(input).toHaveAttribute("type", "password");
    await userEvent.type(input, KEY);
    await userEvent.click(save);

    expect(
      await screen.findByText("Saved: Claude API · API key, ends in wxyz."),
    ).toBeInTheDocument();
    expect(sent.filter((s) => s.method === "PUT")).toEqual([
      { method: "PUT", path: "/api/secrets/anthropic_api_key", body: { value: KEY } },
    ]);
    expect(input).toHaveValue("");
    expect(container.innerHTML).not.toContain(KEY);
    // the key travels in the request body only, never in an address
    expect(sent.some((s) => s.path.includes(KEY))).toBe(false);
  });

  it("shows why a key was refused, without the key", async () => {
    stubApi({
      ...routes(),
      "PUT /api/secrets/{name}": () => ({
        status: 422,
        body: { detail: "The value has characters that cannot be part of a key." },
      }),
    });
    renderAt("/settings", <App />);
    await screen.findByText("•••• 3f9a");
    await userEvent.type(screen.getByLabelText("Paste the key"), KEY);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    const note = await screen.findByText("The value has characters that cannot be part of a key.");
    expect(note).toHaveClass("error");
    expect(note.textContent).not.toContain(KEY);
  });

  it("removes a key only after asking", async () => {
    const sent = stubApi({
      ...routes(),
      "DELETE /api/secrets/{name}": () => ({
        body: { ...SECRETS[0], is_set: false, ending: null },
      }),
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/settings", <App />);
    const remove = await screen.findByRole("button", { name: "Remove EODHD · API key" });

    await userEvent.click(remove);
    expect(confirm).toHaveBeenCalledWith("Remove EODHD · API key?");
    expect(sent.some((s) => s.method === "DELETE")).toBe(false);

    confirm.mockReturnValue(true);
    await userEvent.click(remove);
    expect(await screen.findByText("Removed: EODHD · API key.")).toBeInTheDocument();
    expect(sent.filter((s) => s.method === "DELETE").map((s) => s.path)).toEqual([
      "/api/secrets/eodhd_api_key",
    ]);
  });

  it("puts a key to replace into the form", async () => {
    stubApi(routes());
    renderAt("/settings", <App />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Replace IBKR Flex query · Flex query id" }),
    );
    expect(screen.getByLabelText("Key for")).toHaveValue("ibkr_flex_query_id");
    expect(screen.getByLabelText("Paste the key")).toHaveFocus();
  });

  it("saves the price refresh interval", async () => {
    const sent = stubApi({
      ...routes(),
      "PUT /api/settings": (body) => ({ body }),
    });
    renderAt("/settings", <App />);
    const group = await screen.findByRole("group", { name: "Price refresh interval" });
    await waitFor(() =>
      expect(within(group).getByRole("button", { name: "15 min" })).toHaveAttribute(
        "aria-pressed",
        "true",
      ),
    );

    await userEvent.click(within(group).getByRole("button", { name: "Once a day" }));
    await waitFor(() =>
      expect(within(group).getByRole("button", { name: "Once a day" })).toHaveAttribute(
        "aria-pressed",
        "true",
      ),
    );
    expect(sent.find((s) => s.method === "PUT")?.body).toEqual({ price_refresh: "daily" });
  });

  it("has a switch for each Claude job, off until it is switched on", async () => {
    let saved = SETTINGS;
    const sent = stubApi({
      ...routes(),
      "PUT /api/settings": (body) => {
        saved = { ...saved, ...(body as object) };
        return { body: saved };
      },
    });
    renderAt("/settings", <App />);
    expect(await screen.findByRole("heading", { name: "Pipeline and budget" })).toBeInTheDocument();
    const switches = screen.getAllByRole("switch");
    expect(switches.map((s) => s.getAttribute("aria-label"))).toEqual([
      "Look up dates",
      "Collect and link news",
      "Write a read after each report",
    ]);
    await waitFor(() => expect(switches[0]).toBeEnabled());
    for (const one of switches) expect(one).toHaveAttribute("aria-checked", "false");

    await userEvent.click(screen.getByRole("switch", { name: "Write a read after each report" }));
    await waitFor(() =>
      expect(
        screen.getByRole("switch", { name: "Write a read after each report" }),
      ).toHaveAttribute("aria-checked", "true"),
    );
    expect(screen.getByRole("switch", { name: "Look up dates" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    expect(sent.find((s) => s.method === "PUT")?.body).toEqual({ reads_job: true });
  });

  it("saves the cap of the Claude jobs, never above the monthly budget", async () => {
    const sent = stubApi({
      ...routes(),
      "PUT /api/settings": (body) => ({ body: { ...SETTINGS, ...(body as object) } }),
    });
    renderAt("/settings", <App />);
    const cap = await screen.findByLabelText("Stop the Claude jobs at, US dollars a month");
    await waitFor(() => expect(cap).toHaveValue(150));
    const card = cap.closest("section") as HTMLElement;
    const save = within(card).getByRole("button", { name: "Save the cap" });
    expect(save).toBeDisabled(); // nothing changed yet
    expect(within(card).getByText("of $200 a month")).toBeInTheDocument();

    await userEvent.clear(cap);
    await userEvent.type(cap, "250");
    expect(save).toBeDisabled();
    await userEvent.clear(cap);
    await userEvent.type(cap, "80");
    await userEvent.click(save);
    await waitFor(() => expect(cap).toHaveValue(80));
    expect(sent.filter((s) => s.method === "PUT").map((s) => s.body)).toEqual([
      { claude_cap_usd: 80 },
    ]);
  });

  it("is read only with sample data", async () => {
    const sent = stubApi({ ...routes(), "GET /api/meta": DEMO_META });
    renderAt("/settings", <App />);
    await screen.findByText("Sample data");
    await screen.findByText("•••• 3f9a");
    for (const one of screen.getAllByRole("switch")) expect(one).toBeDisabled();
    expect(screen.getByLabelText("Stop the Claude jobs at, US dollars a month")).toBeDisabled();

    expect(screen.getByLabelText("Paste the key")).toBeDisabled();
    expect(screen.getByLabelText("Key for")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save the cap" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Remove EODHD · API key" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Once a day" })).toBeDisabled();
    expect(sent.every((s) => s.method === "GET")).toBe(true);
  });
});

describe("System", () => {
  const routes = () => ({ "GET /api/meta": META, "GET /api/system": SYSTEM });

  it("lists the sources with status, use and their last 14 days", async () => {
    stubApi(routes());
    renderAt("/system", <App />);

    expect(await screen.findByText("Prices, exchange rates, news")).toBeInTheDocument();
    expect(screen.getByText("1 of 3 sources fine")).toBeInTheDocument();
    expect(screen.getByText("1 without a run yet")).toBeInTheDocument();
    expect(screen.getByText("EODHD: Slow, answered after 2 retries")).toBeInTheDocument();
    expect(screen.getByText("59 runs · 1,069 calls")).toBeInTheDocument();
    expect(screen.getByText("22:00")).toBeInTheDocument(); // answered today
    expect(screen.getByText("5 Dec 18:01")).toBeInTheDocument(); // answered yesterday
    expect(screen.getByText("No run yet")).toBeInTheDocument();

    const strip = screen.getByRole("img", {
      name: "Last 14 days: 12 fine, 1 slow or retried, 1 failed, 0 without a run",
    });
    expect(strip.querySelectorAll("i")).toHaveLength(14);
    expect(strip.querySelectorAll("i.day-failed")).toHaveLength(1);
  });

  it("shows what Claude cost per day and job, against the budget and the cap", async () => {
    stubApi(routes());
    renderAt("/system", <App />);
    const heading = await screen.findByRole("heading", { name: "What it costs" });
    const card = heading.closest("section") as HTMLElement;

    expect(within(card).getByText("$1.17")).toBeInTheDocument();
    expect(within(card).getByText("in the last 14 days")).toBeInTheDocument();
    expect(
      within(card).getByText(
        "$1.87 so far in Dec 2026 · budget $200.00 a month · jobs stop at $150.00",
      ),
    ).toBeInTheDocument();
    expect(
      within(card).getByRole("img", {
        name: "$1.87 of $200.00 spent this month; the jobs stop at $150.00",
      }),
    ).toBeInTheDocument();
    // the jobs, dearest first, with what each cost over the 14 days
    const legend = [...card.querySelectorAll(".cost-legend > span")].map((e) => e.textContent);
    expect(legend).toEqual(["Report reads $0.84", "News linking $0.33"]);
    const bars = within(card).getByRole("img", {
      name: "Claude cost per day for the last 14 days, stacked by job",
    });
    expect(bars.children).toHaveLength(14);
    expect(bars.children[10]).toHaveAttribute(
      "title",
      "3 Dec 2026: $1.00, Report reads $0.84, News linking $0.16",
    );
    expect(bars.children[10]?.querySelectorAll("i")).toHaveLength(2);
    expect(bars.children[0]?.querySelectorAll("i")).toHaveLength(0);
    expect(screen.getByText("of $200.00 budget, in US dollars")).toBeInTheDocument();
  });

  it("lists the runs with time, duration, outcome and cost", async () => {
    stubApi(routes());
    renderAt("/system", <App />);

    const refresh = (await screen.findByText("Price refresh", { selector: ".job" })).closest(
      ".row",
    ) as HTMLElement;
    expect(within(refresh).getByText("Today 22:00")).toBeInTheDocument();
    expect(within(refresh).getByText("×56")).toBeInTheDocument();
    expect(within(refresh).getByText("3 s")).toBeInTheDocument();
    expect(within(refresh).getByText("19 symbols priced")).toBeInTheDocument();

    const read = screen.getByText("Read a report, CrowdStrike").closest(".row") as HTMLElement;
    expect(within(read).getByText("3 Dec 01:10")).toBeInTheDocument();
    expect(within(read).getByText("9 min 30 s")).toBeInTheDocument();
    expect(within(read).getByText("$0.84")).toBeInTheDocument();

    const failed = screen.getByText("AuthenticationError: invalid x-api-key").closest(".row");
    expect(failed?.querySelector(".dot.failed")).not.toBeNull();
    expect(screen.getByText("$1.87")).toBeInTheDocument(); // Claude cost of the month
    expect(screen.getByText("Claude cost, Dec 2026")).toBeInTheDocument();
  });

  it("shows the newest twelve runs until asked for all", async () => {
    const many = Array.from({ length: 30 }, (_, i) => ({
      ...SYSTEM.runs[0],
      id: 100 - i,
      label: `Job ${i + 1}`,
      repeats: 0,
    }));
    stubApi({ ...routes(), "GET /api/system": { ...SYSTEM, runs: many } });
    renderAt("/system", <App />);

    expect(await screen.findByText("Job 12")).toBeInTheDocument();
    expect(screen.queryByText("Job 13")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show all 30" }));
    expect(screen.getByText("Job 30")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(screen.queryByText("Job 13")).not.toBeInTheDocument();
  });

  it("starts the Claude connection test", async () => {
    const sent = stubApi({
      ...routes(),
      "POST /api/jobs/claude-connection-test": () => ({ status: 202, body: { run_id: 5 } }),
    });
    renderAt("/system", <App />);
    await userEvent.click(await screen.findByRole("button", { name: "Test Claude connection" }));
    await waitFor(() =>
      expect(sent.filter((s) => s.method === "POST").map((s) => s.path)).toEqual([
        "/api/jobs/claude-connection-test",
      ]),
    );
  });

  it("offers no test without a key, and shows a running one", async () => {
    stubApi({
      ...routes(),
      "GET /api/system": { ...SYSTEM, claude_test_available: false, runs: [] },
    });
    const first = renderAt("/system", <App />);
    expect(await screen.findByRole("button", { name: "Test Claude connection" })).toBeDisabled();
    expect(screen.getByText("No runs yet")).toHaveClass("empty-row");
    expect(screen.getAllByText("Not available").length).toBeGreaterThan(0);
    first.unmount();

    stubApi({ ...routes(), "GET /api/system": { ...SYSTEM, claude_test_running: true } });
    renderAt("/system", <App />);
    expect(
      await screen.findByRole("button", { name: "Testing the Claude connection" }),
    ).toBeDisabled();
  });

  it("says why the test could not start", async () => {
    stubApi({
      ...routes(),
      "POST /api/jobs/claude-connection-test": () => ({
        status: 409,
        body: { detail: "No Claude API key is set." },
      }),
    });
    renderAt("/system", <App />);
    await userEvent.click(await screen.findByRole("button", { name: "Test Claude connection" }));
    expect(await screen.findByText("No Claude API key is set.")).toHaveClass("error");
  });
});
