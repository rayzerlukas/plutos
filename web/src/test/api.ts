// A stand-in for the Python API in tests: no network, fixed answers, every request kept.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createElement, type ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import type {
  AppSettings,
  Brief,
  Calendar,
  ComingUp,
  FigureRow,
  Figures,
  Lookup,
  Market,
  Meta,
  NetWorth,
  News,
  Position,
  Positions,
  Read,
  Reports,
  Secret,
  System,
  Watched,
  Watchlist,
} from "../api/client";

type Answer = { status?: number; body: unknown };
type Route = object | ((body: unknown, url: URL) => Answer);
export type Sent = { method: string; path: string; body: unknown };

/**
 * Replaces `fetch`. `routes` maps "GET /api/meta" to a JSON body, or to a function that
 * gets the request body and returns `{ status, body }`. Returns the list of requests sent.
 */
export function stubApi(routes: Record<string, Route>): Sent[] {
  const sent: Sent[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = input instanceof Request ? input : new Request(input, init);
      const url = new URL(request.url);
      const text = await request.text();
      const body: unknown = text ? JSON.parse(text) : undefined;
      // "{name}" in a route stands for one path part
      const key = Object.keys(routes).find((route) => {
        const [method, pattern = ""] = route.split(" ");
        const expression = new RegExp(`^${pattern.replace(/\{\w+\}/g, "[^/]+")}$`);
        return method === request.method && expression.test(url.pathname);
      });
      sent.push({ method: request.method, path: url.pathname + url.search, body });
      if (!key) return json(404, { detail: "Not Found" });
      const route = routes[key];
      const answer: Answer = typeof route === "function" ? route(body, url) : { body: route };
      return json(answer.status ?? 200, answer.body);
    }),
  );
  return sent;
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

/** Renders a part of the app at a path, with its own empty query cache. */
export function renderAt(path: string, ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    createElement(
      QueryClientProvider,
      { client },
      createElement(MemoryRouter, { initialEntries: [path] }, ui),
    ),
  );
}

// --- sample answers, shaped like the API's ---

export const META: Meta = {
  version: "0.0.0-test",
  demo: false,
  timezone: "Europe/Berlin",
  now: "2026-12-06T22:06:00+01:00",
};

export const DEMO_META: Meta = { ...META, demo: true };

export const NOT_AVAILABLE: NetWorth = {
  range: "6M",
  available: false,
  intraday: false,
  summary: null,
  points: [],
};

export function netWorth(range: NetWorth["range"]): NetWorth {
  const intraday = range === "1D";
  const values = [21_900, 22_400, 23_100, 23_600, 24_000];
  return {
    range,
    available: true,
    intraday,
    summary: {
      net_worth: 24_000,
      change: 2_100,
      performance_pct: 4,
      market_pct: 2,
      added: intraday ? null : 1_200,
    },
    points: values.map((value, i) => ({
      t: intraday
        ? `2026-12-06T${String(8 + i * 3).padStart(2, "0")}:00:00+01:00`
        : `2026-12-0${i + 2}T00:00:00+01:00`,
      value,
      performance_pct: i,
      market_pct: i / 2,
    })),
  };
}

// three positions worth €10,000: a company held on two exchanges, a fund, and a company
// whose line has no price
export function positions(range: Positions["range"]): Positions {
  return {
    range,
    available: true,
    net_worth: 10_000,
    positions: [
      {
        isin: "US0000000001",
        name: "Alpha Chips",
        ticker: "ALPH",
        kind: "company",
        sector: "Technology",
        value: 6_000,
        share_pct: 60,
        change_pct: 20,
        spark: [100, 104, 99, 112, 120],
        paid: 4_000,
        gain: 2_000,
        gain_pct: 50,
        moved: 900,
      },
      {
        isin: "IE0000000002",
        name: "World Fund",
        ticker: "WRLD",
        kind: "fund",
        sector: null,
        value: 4_000,
        share_pct: 40,
        change_pct: -5,
        spark: [80, 79, 78, 77, 76],
        paid: null,
        gain: null,
        gain_pct: null,
        moved: -210,
      },
      {
        isin: "DE000MADEUP1",
        name: "Musterwerk",
        ticker: "MWK",
        kind: "company",
        sector: null,
        value: null,
        share_pct: null,
        change_pct: null,
        spark: [],
        paid: 500,
        gain: null,
        gain_pct: null,
        moved: null,
      },
    ],
    by_sector: [
      { label: "Technology", value: 6_000, share_pct: 60, members: ["Alpha Chips"] },
      { label: "Not a company", value: 4_000, share_pct: 40, members: ["World Fund"] },
    ],
    by_country: [
      { label: "Taiwan", value: 6_000, share_pct: 60, members: ["Alpha Chips"] },
      { label: "Not a company", value: 4_000, share_pct: 40, members: ["World Fund"] },
    ],
    largest_sector: {
      label: "Technology",
      value: 6_000,
      share_pct: 60,
      members: ["Alpha Chips"],
    },
    by_kind: [
      { label: "Companies", value: 6_000, share_pct: 60, members: ["Alpha Chips"] },
      { label: "Funds", value: 4_000, share_pct: 40, members: ["World Fund"] },
    ],
    by_currency: [
      { label: "US dollar", value: 7_500, share_pct: 75, members: ["Alpha Chips", "World Fund"] },
      { label: "Euro", value: 2_500, share_pct: 25, members: ["Alpha Chips"] },
    ],
    by_size: [
      { label: "$200bn to $1tn", value: 6_000, share_pct: 60, members: ["Alpha Chips"] },
      { label: "Not a company", value: 4_000, share_pct: 40, members: ["World Fund"] },
    ],
    paid: null,
    gain: null,
    gain_pct: null,
    moved: 690,
    concentration: {
      largest: "Alpha Chips",
      largest_pct: 60,
      three_largest: ["Alpha Chips", "World Fund"],
      three_largest_pct: 100,
      equal_positions: 1.92,
    },
    together: {
      tickers: ["ALPH", "WRLD", "MWK"],
      names: ["Alpha Chips", "World Fund", "Musterwerk"],
      matrix: [
        [null, 0.42, null],
        [0.42, null, null],
        [null, null, null],
      ],
      most: ["Alpha Chips", "World Fund"],
      most_value: 0.42,
      least: null,
    },
    no_price: ["MWK on Xetra"],
  };
}

// 28 shares bought on seven days; the line runs over the five days from 2 Dec
export function position(range: Position["range"]): Position {
  const days = ["11-03", "11-10", "11-17", "11-24", "12-01", "12-03", "12-05"];
  return {
    range,
    isin: "US0000000001",
    name: "Alpha Chips",
    ticker: "ALPH",
    kind: "company",
    size: "$200bn to $1tn",
    sector: "Technology",
    country: "Taiwan",
    lines: [
      { symbol: "ALPH", where: "Nasdaq", currency: "USD", shares: 20, value: 4_500 },
      { symbol: "A1P", where: "Xetra", currency: "EUR", shares: 8, value: 1_500 },
    ],
    value: 6_000,
    share_pct: 60,
    net_worth: 10_000,
    shares: 28,
    price: 214.29,
    paid: 4_000,
    average_buy_price: 142.86,
    buys_count: 7,
    gain: 2_000,
    gain_pct: 50,
    priced_from: "ALPH.US",
    intraday: false,
    points: [130, 150, 140, 160, 214.29].map((value, i) => ({
      t: `2026-12-0${i + 2}T00:00:00+01:00`,
      value,
    })),
    change_pct: 64.8,
    buys: days
      .map((day, i) => ({
        day: `2026-${day}`,
        shares: 4,
        price: 100 + i * 10,
        cost: 400 + i * 40 + (i === 6 ? 0.5 : 0),
        worth: 857,
        gain_pct: 114.3 - i * 10,
        arrival: null,
        typed_in: false,
        arrival_cost: null,
      }))
      .reverse(),
    stack: [],
  };
}

// Seven arrivals in a made-up wallet, 0.002 BTC each; the owner typed in what the one of
// 24 November cost, the others are estimated from that day's price
export function coinPosition(
  range: Position["range"],
  typed: Record<number, number> = {},
): Position {
  const days = ["11-03", "11-10", "11-17", "11-24", "12-01", "12-03", "12-05"];
  const costs = days.map((_, i) => typed[i + 1] ?? (i === 3 ? 121.5 : 100 + i * 10));
  const paid = costs.reduce((sum, cost) => sum + cost, 0);
  return {
    ...position(range),
    isin: "BTC",
    name: "Bitcoin",
    ticker: "BTC",
    kind: "bitcoin",
    size: null,
    sector: null,
    country: null,
    lines: [{ symbol: "BTC", where: "Wallet", currency: "USD", shares: 0.014, value: 1_120 }],
    value: 1_120,
    share_pct: 11.2,
    shares: 0.014,
    price: 80_000,
    paid,
    average_buy_price: paid / 0.014,
    gain: 1_120 - paid,
    gain_pct: (1_120 / paid - 1) * 100,
    priced_from: "BTC-USD.CC",
    points: [60_000, 62_000, 61_000, 70_000, 80_000].map((value, i) => ({
      t: `2026-12-0${i + 2}T00:00:00+01:00`,
      value,
    })),
    change_pct: 33.3,
    buys: days
      .map((day, i) => ({
        day: `2026-${day}`,
        shares: 0.002,
        price: (costs[i] ?? 0) / 0.002,
        cost: costs[i] ?? 0,
        worth: 160,
        gain_pct: (160 / (costs[i] ?? 1) - 1) * 100,
        arrival: i + 1,
        typed_in: i === 3 || i + 1 in typed,
        arrival_cost: costs[i] ?? 0,
      }))
      .reverse(),
    stack: [
      {
        label: "Amount held",
        unit: "btc",
        value: 0.014,
        change: 0.006,
        trend: [0.002, 0.008, 0.014],
      },
      { label: "Money put in", unit: "eur", value: paid, change: 461.5, trend: [100, 451.5, paid] },
      {
        label: "Average buy price",
        unit: "eur",
        value: paid / 0.014,
        change: null,
        trend: [50_000, 56_437.5, paid / 0.014],
      },
    ],
  };
}

// The key figures of Alpha Chips for the quarter to 30 September 2026: two blocks with
// every way a row can read, among them a figure the company does not report
function row(
  id: string,
  label: string,
  unit: FigureRow["unit"],
  value: number | null,
  change: Partial<NonNullable<FigureRow["change"]>> | null,
  trend: number[] = [1, 2, 3, 4, 5, 6, 7, 8],
): FigureRow {
  return {
    id,
    label,
    unit,
    value,
    change: change ? { kind: "percent", value: null, note: null, tone: "flat", ...change } : null,
    trend: value === null ? [] : trend,
  };
}

export function figures(): Figures {
  return {
    isin: "US0000000001",
    available: true,
    quarter_end: "2026-09-30",
    filed: "2026-11-19",
    currency: "USD",
    quarters: 8,
    blocks: [
      {
        id: "growth",
        title: "Growth",
        column: "Year on year",
        rows: [
          row("revenue_quarter", "Revenue, quarter", "money", 39e9, { value: 58, tone: "up" }),
          row("revenue_12m", "Revenue, 12 months", "money", 1.2e12, { value: -3.21, tone: "down" }),
          row("operating_income", "Operating income", "money", null, null),
          row("net_income", "Net income", "money", 9e8, { kind: "was", value: -1.2e9, tone: "up" }),
          row("eps", "Earnings per share", "per_share", 2.456, null),
          row("gross_margin", "Gross margin", "percent", 72, {
            kind: "points",
            value: 2,
            tone: "up",
          }),
          row("operating_margin", "Operating margin", "percent", -8, { kind: "points", value: 0 }),
        ],
      },
      {
        id: "valuation",
        title: "Valuation",
        column: "5-year average",
        rows: [
          row("pe", "Price to earnings", "times", 47.23, { kind: "average", value: 131.4 }),
          row("p_fcf", "Price to free cash flow", "times", 0, null, []),
          row("fcf_yield", "Free cash flow yield", "percent", 1.96, {
            kind: "average",
            value: 1.75,
          }),
          row("shares", "Shares outstanding", "shares", 24.1e9, { value: -0.9 }),
          row("buybacks_12m", "Buybacks, 12 months", "money", 0, { kind: "none" }),
          row("dividend_yield", "Dividend yield", "percent2", 0.03, { kind: "points", value: 0 }),
          row(
            "your_dividends",
            "Your dividends, 12 months",
            "euros",
            1.26,
            {
              kind: "note",
              note: "before tax",
            },
            [],
          ),
        ],
      },
    ],
  };
}

export const NO_FIGURES: Figures = {
  isin: "US0000000001",
  available: false,
  quarter_end: null,
  filed: null,
  currency: null,
  quarters: 0,
  blocks: [],
};

// The Market page on the evening of Sunday, 6 December 2026: exchanges closed on Friday,
// Bitcoin trading, silver with a daily value only, and Brent delivered by no source.
const QUOTE = { as_of: "2026-12-04T22:00:00+01:00", daily: false, live: false };

function months<T>(value: (index: number, month: string) => T): T[] {
  return Array.from({ length: 36 }, (_, i) =>
    value(i, `${2024 + Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}-01`),
  );
}

export function market(range: Market["range"] = "1M"): Market {
  return {
    as_of: "2026-12-06T22:06:00+01:00",
    range,
    board: [
      {
        id: "sp500",
        name: "S&P 500",
        what: "The 500 largest US companies",
        prefix: "",
        decimals: 0,
        value: 6912.4,
        change_pct: range === "1D" ? 0.62 : 0.31,
        spark: [6890, 6850, 6912.4],
        ...QUOTE,
      },
      {
        id: "eurusd",
        name: "EUR / USD",
        what: "Dollars for one euro",
        prefix: "",
        decimals: 3,
        value: 1.1642,
        change_pct: -1,
        spark: [1.176, 1.17, 1.1642],
        ...QUOTE,
      },
      {
        id: "silver",
        name: "Silver",
        what: "Dollars per ounce",
        prefix: "$",
        decimals: 2,
        value: 36.4,
        change_pct: -2.5,
        spark: [37.3, 36.9, 36.4],
        as_of: "2026-12-04T00:00:00+01:00",
        daily: true,
        live: false,
      },
      {
        id: "brent",
        name: "Oil (Brent)",
        what: "Dollars per barrel",
        prefix: "$",
        decimals: 2,
        value: null,
        change_pct: null,
        spark: [],
        as_of: null,
        daily: false,
        live: false,
      },
      {
        id: "bitcoin",
        name: "Bitcoin",
        what: "Dollars per coin",
        prefix: "$",
        decimals: 0,
        value: 93196,
        change_pct: 3.5,
        spark: [90100, 91800, 93196],
        as_of: "2026-12-06T22:05:00+01:00",
        daily: false,
        live: true,
      },
    ],
    sectors: [
      { id: "technology", name: "Technology", change_pct: 2.9 },
      { id: "financials", name: "Financials", change_pct: 1.1 },
      { id: "energy", name: "Energy", change_pct: -3 },
      { id: "utilities", name: "Utilities", change_pct: null },
    ],
    sectors_as_of: QUOTE.as_of,
    sectors_daily: false,
    rates: [
      {
        id: "us",
        name: "United States",
        bank: "Federal Reserve · 8 meetings a year",
        // the target range fell in October 2024; inflation of the last three months is
        // not there
        months: months((i, month) => ({
          month,
          rate: i < 9 ? 5.5 : 4,
          rate_low: i < 9 ? 5.25 : 3.75,
          inflation: i < 33 ? 3 + i / 100 : null,
        })),
        rate: { value: 4, day: "2026-12-03" },
        rate_low: { value: 3.75, day: "2026-12-03" },
        inflation: { value: 3.32, day: "2026-09-01" },
      },
      {
        id: "euro",
        name: "Euro area",
        bank: "European Central Bank · 8 meetings a year",
        months: months((i, month) => ({
          month,
          rate: null,
          rate_low: null,
          inflation: i === 34 ? 3.7 : null,
        })),
        rate: null,
        rate_low: null,
        inflation: { value: 3.7, day: "2026-11-01" },
      },
    ],
    economy: [
      {
        name: "United States",
        rows: [
          {
            id: "unemployment",
            label: "Unemployment",
            what: "people looking for work",
            unit: "percent",
            latest: { value: 4, day: "2026-11-01" },
            change_on_year: -0.5,
            spark: [4.5, 4.3, 4.1, 4],
          },
          {
            id: "consumer_mood",
            label: "Consumer mood",
            what: "survey index",
            unit: "index",
            latest: { value: 51.5, day: "2026-11-01" },
            change_on_year: null,
            spark: [50, 48, 51.5],
          },
        ],
      },
    ],
  };
}

export const SECRETS: Secret[] = [
  {
    name: "eodhd_api_key",
    label: "API key",
    source: "eodhd",
    source_name: "EODHD",
    is_set: true,
    ending: "3f9a",
  },
  {
    name: "ibkr_flex_token",
    label: "Flex token",
    source: "ibkr_flex",
    source_name: "IBKR Flex query",
    is_set: false,
    ending: null,
  },
  {
    name: "ibkr_flex_query_id",
    label: "Flex query id",
    source: "ibkr_flex",
    source_name: "IBKR Flex query",
    is_set: true,
    ending: null,
  },
  {
    name: "anthropic_api_key",
    label: "API key",
    source: "claude",
    source_name: "Claude API",
    is_set: false,
    ending: null,
  },
];

export const SETTINGS: AppSettings = {
  price_refresh: "15min",
  dates_job: false,
  news_job: false,
  reads_job: false,
  claude_cap_usd: 150,
};

// 23 Nov to 6 Dec 2026
const DAYS = [
  ...Array.from({ length: 8 }, (_, i) => `2026-11-${23 + i}`),
  ...Array.from({ length: 6 }, (_, i) => `2026-12-0${i + 1}`),
];

function days(status: (index: number) => System["sources"][number]["days"][number]["status"]) {
  return DAYS.map((date, i) => ({ date, status: status(i) }));
}

export const SYSTEM: System = {
  as_of: "2026-12-06T22:06:00+01:00",
  claude_cost_month_usd: 1.87,
  claude_budget_usd: 200,
  claude_cap_usd: 150,
  claude_cost_days: DAYS.map((day, i) => ({
    day,
    usd: i === 10 ? 1.0 : i === 13 ? 0.17 : 0,
    parts:
      i === 10
        ? [
            { job: "report_reads", label: "Report reads", usd: 0.84 },
            { job: "news_link", label: "News linking", usd: 0.16 },
          ]
        : i === 13
          ? [{ job: "news_link", label: "News linking", usd: 0.17 }]
          : [],
  })),
  claude_test_available: true,
  claude_test_running: false,
  sources: [
    {
      id: "eodhd",
      name: "EODHD",
      use: "Prices, exchange rates, news",
      status: "warning",
      status_text: "Slow, answered after 2 retries",
      last_answer_at: "2026-12-06T22:00:03+01:00",
      took_ms: 24_000,
      used_today: "59 runs · 1,069 calls",
      days: days((i) => (i === 10 ? "failed" : i === 13 ? "warning" : "ok")),
    },
    {
      id: "claude",
      name: "Claude API",
      use: "Reads reports, links news, looks up dates",
      status: "ok",
      status_text: "Fine",
      last_answer_at: "2026-12-05T18:01:58+01:00",
      took_ms: 58_000,
      used_today: "3 runs · $0.17",
      days: days(() => "ok"),
    },
    {
      id: "bitcoin_node",
      name: "Bitcoin node",
      use: "Coins received by the wallet",
      status: "none",
      status_text: "No run yet",
      last_answer_at: null,
      took_ms: null,
      used_today: "Nothing",
      days: days(() => "none"),
    },
  ],
  runs: [
    {
      id: 4,
      job: "price_refresh",
      label: "Price refresh",
      source: "eodhd",
      status: "ok",
      at: "2026-12-06T22:00:00+01:00",
      duration_ms: 3_000,
      result: "19 symbols priced",
      model: null,
      cost_usd: null,
      repeats: 55,
    },
    {
      id: 3,
      job: "claude_connection_test",
      label: "Claude connection test",
      source: "claude",
      status: "failed",
      at: "2026-12-06T09:00:00+01:00",
      duration_ms: 400,
      result: "AuthenticationError: invalid x-api-key",
      model: null,
      cost_usd: null,
      repeats: 0,
    },
    {
      id: 2,
      job: "read_report",
      label: "Read a report, CrowdStrike",
      source: "claude",
      status: "ok",
      at: "2026-12-03T01:10:00+01:00",
      duration_ms: 570_000,
      result: "Read written",
      model: "claude-sonnet-5-5",
      cost_usd: 0.84,
      repeats: 0,
    },
  ],
};

// --- what the dates, news and reads jobs stored ---

const WEEK_STARTS = Array.from({ length: 12 }, (_, week) =>
  new Date(Date.UTC(2026, 11, 7 + week * 7)).toISOString().slice(0, 10),
);

export const COMING_UP: ComingUp = {
  available: true,
  weeks: WEEK_STARTS.map((start, week) => ({
    start,
    events:
      week === 0
        ? [
            {
              day: "2026-12-09",
              time: "20:00",
              name: "United States: rate decision",
              type: "Big picture" as const,
              isin: null,
              weight_pct: null,
              heavy: false,
              watched: false,
              source_url: "https://www.federalreserve.example/calendar",
            },
          ]
        : week === 7
          ? [
              {
                day: "2027-01-28",
                time: null,
                name: "Alpha Chips",
                type: "Earnings" as const,
                isin: "US0000000001",
                weight_pct: 60,
                heavy: true,
                watched: false,
                source_url: "https://investor.alpha.example/events",
              },
            ]
          : week === 8
            ? [
                {
                  day: "2027-02-02",
                  time: null,
                  name: "Gamma Software",
                  type: "Earnings" as const,
                  isin: "US0000000009",
                  weight_pct: null,
                  heavy: false,
                  watched: true,
                  source_url: "https://investor.gamma.example/events",
                },
              ]
            : [],
  })),
  not_announced: [
    { isin: "US0000000002", name: "Beta Search", watched: false },
    { isin: "US0000000004", name: "Delta Cars", watched: true },
  ],
};

export const NEWS: News = {
  available: true,
  items: [
    {
      id: 2,
      published_at: "2026-12-04T15:30:00+00:00",
      tag: "Company",
      big_picture: false,
      what: "Alpha Chips signed a supply deal with Beta Search.",
      why: "It ties two of your positions together.",
      positions: [
        { isin: "US0000000001", name: "Alpha Chips", watched: false },
        { isin: "US0000000002", name: "Beta Search", watched: false },
      ],
      title: "Alpha Chips, Beta Search in multi-year chip deal",
      link: "https://news.example.com/alpha-beta",
      source: "news.example.com",
    },
    {
      id: 1,
      published_at: "2026-12-03T09:00:00+00:00",
      tag: "Rates",
      big_picture: true,
      what: "US inflation came in lower than expected.",
      why: "Lower rates lift what future profits are worth today.",
      positions: [],
      title: "US CPI cools in November",
      link: "https://news.example.com/cpi",
      source: "news.example.com",
    },
  ],
};

export const NO_NEWS: News = { available: false, items: [] };

export const CALENDAR: Calendar = {
  available: true,
  rows: [
    {
      id: "us_rate",
      name: "Rate decision",
      region: "United States",
      organisation: "Federal Reserve",
      decision: true,
      day: "2026-12-09",
      time: "20:00",
      source_url: "https://www.federalreserve.example/calendar",
    },
    {
      id: "us_inflation",
      name: "Inflation",
      region: "United States",
      organisation: "Bureau of Labor Statistics",
      decision: false,
      day: "2026-12-10",
      time: "14:30",
      source_url: "https://www.bls.example/schedule",
    },
    {
      id: "us_unemployment",
      name: "Unemployment",
      region: "United States",
      organisation: "Bureau of Labor Statistics",
      decision: false,
      day: null,
      time: null,
      source_url: null,
    },
  ],
};

const WORDS = "the exact words of the document";

const figureRow = (id: string, label: string, value: number, change: number): FigureRow => ({
  id,
  label,
  unit: "money",
  value,
  change: { kind: "percent", value: change, note: null, tone: change >= 0 ? "up" : "down" },
  trend: [1, 2, 3, 4, 5, 6, 7, 8],
});

export const READ: Read = {
  isin: "US0000000001",
  name: "Alpha Chips",
  watched: false,
  available: true,
  currency: "USD",
  period_end: "2026-09-30",
  results_out: "2026-11-19",
  report_filed: "2026-11-20",
  written_at: "2026-11-21T06:00:00+01:00",
  results_url: "https://www.sec.gov/Archives/edgar/data/1/0001/release.htm",
  report_url: "https://www.sec.gov/Archives/edgar/data/1/0002/report.htm",
  verdict: { text: "A record quarter on data-centre demand.", quote: WORDS },
  word: "more",
  kept: [
    {
      label: "Revenue",
      unit: "money",
      low: 37e9,
      high: 38.5e9,
      did: 39e9,
      verdict: "above",
      quote: WORDS,
    },
    {
      label: "Gross margin",
      unit: "percent",
      low: 71.5,
      high: 72.5,
      did: 72,
      verdict: "as_said",
      quote: WORDS,
    },
  ],
  reaction: {
    day: "2026-11-20",
    next_day_pct: -2.5,
    position_eur: -105,
    since_pct: 3.1,
    prices: [
      { day: "2026-11-17", close: 98 },
      { day: "2026-11-18", close: 99 },
      { day: "2026-11-19", close: 100 },
      { day: "2026-11-20", close: 97.5 },
      { day: "2026-11-23", close: 103.1 },
    ],
    before: "2026-11-19",
  },
  numbers: [figureRow("revenue_quarter", "Revenue, quarter", 39e9, 58)],
  segments: [
    { name: "Data Center", revenue: 30e9, change_pct: 66, share_pct: 75, quote: WORDS },
    { name: "Gaming", revenue: 10e9, change_pct: null, share_pct: 25, quote: WORDS },
  ],
  customers: { largest_pct: 13, three_largest_pct: 36, quote: WORDS },
  money: [figureRow("cash", "Cash and investments", 60e9, 12)],
  one_offs: [{ label: "Closing a site", amount: -0.3e9, quote: WORDS }],
  orders: { row: figureRow("orders_signed", "Orders already signed", 62.4e9, 22), quarters: 1.6 },
  insider_filings: 3,
  guidance: [
    { label: "Next quarter revenue", unit: "money", low: 41e9, high: 43e9, quote: WORDS },
    { label: "Next quarter gross margin", unit: "percent", low: null, high: null, quote: null },
  ],
  outlook: [
    { label: "Full year", text: null, quote: null },
    { label: "Demand", text: "Demand stays ahead of supply.", quote: WORDS },
  ],
  reading: [
    { text: "Revenue rose on data-centre sales.", quote: WORDS },
    { text: "Supply was the limit, not demand.", quote: WORDS },
    { text: "The next quarter is guided higher.", quote: WORDS },
  ],
  connections: [{ isin: "US0000000002", name: "Beta Search", tie: "buys its chips", quote: WORDS }],
  changed: {
    revenue: 39e9,
    revenue_on_quarter_pct: 8.3,
    revenue_on_year_pct: 58,
    operating_margin: 61,
    operating_margin_points: 1.5,
    free_cash_flow: 20.7e9,
    free_cash_flow_margin: 53.1,
    guidance: [
      {
        label: "Next quarter revenue",
        unit: "money",
        low: 41e9,
        high: 43e9,
        was_low: 37e9,
        was_high: 38.5e9,
      },
    ],
  },
  revenue_bars: [
    ["2024-12-31", 22],
    ["2025-03-31", 24.5],
    ["2025-06-30", 26],
    ["2025-09-30", 28],
    ["2025-12-31", 30.5],
    ["2026-03-31", 33],
    ["2026-06-30", 36],
    ["2026-09-30", 39],
  ].map(([period_end, billions]) => ({
    period_end: String(period_end),
    revenue: Number(billions) * 1e9,
  })),
  history: [],
  history_kept: 0,
  history_judged: 0,
  next_report: {
    available: true,
    day: "2027-02-25",
    source_url: "https://investor.alpha.example/events",
  },
};

export const NO_READ: Read = {
  ...READ,
  isin: "US0000000002",
  name: "Beta Search",
  available: false,
  currency: null,
  period_end: null,
  results_out: null,
  report_filed: null,
  written_at: null,
  results_url: null,
  report_url: null,
  verdict: null,
  word: null,
  kept: [],
  reaction: null,
  numbers: [],
  segments: [],
  customers: null,
  money: [],
  one_offs: [],
  orders: null,
  insider_filings: null,
  guidance: [],
  outlook: [],
  reading: [],
  connections: [],
  changed: null,
  revenue_bars: [],
  next_report: { available: true, day: null, source_url: null },
};

export const BRIEF: Brief = {
  next_report: READ.next_report ?? { available: false, day: null, source_url: null },
  news: { available: true, items: NEWS.items.slice(0, 1) },
  read: READ,
};

export const REPORTS: Reports = {
  today: "2026-12-06",
  season: {
    companies: 2,
    read: 1,
    with_guidance: 1,
    kept: 1,
    next: { isin: "US0000000001", name: "Alpha Chips", watched: false },
    next_day: "2027-02-25",
  },
  lanes: [
    {
      isin: "US0000000001",
      name: "Alpha Chips",
      ticker: "ALPH",
      watched: false,
      share_pct: 60,
      has_read: true,
      last_report: "2026-11-19",
      word: "more",
      next_day_pct: -2.5,
      position_eur: -105,
      next_report: READ.next_report ?? { available: false, day: null, source_url: null },
    },
    {
      isin: "US0000000002",
      name: "Beta Search",
      ticker: "BETA",
      watched: false,
      share_pct: 40,
      has_read: false,
      last_report: null,
      word: null,
      next_day_pct: null,
      position_eur: null,
      next_report: { available: true, day: null, source_url: null },
    },
  ],
  quarters: ["Q4 24", "Q1 25", "Q2 25", "Q3 25", "Q4 25", "Q1 26", "Q2 26", "Q3 26"],
  record: [
    {
      isin: "US0000000001",
      name: "Alpha Chips",
      cells: [null, "none", "as_said", "short", "more", "more", "as_said", "more"],
      kept: 5,
      judged: 6,
      watched: false,
    },
    {
      isin: "US0000000002",
      name: "Beta Search",
      cells: [null, null, null, null, null, null, null, null],
      kept: 0,
      judged: 0,
      watched: false,
    },
  ],
};

// --- the watchlist ---

/** The read of the watched sample company: the same layout, marked as watched. */
export const WATCHED_READ: Read = {
  ...READ,
  isin: "US0000000009",
  name: "Gamma Software",
  watched: true,
  connections: [],
};

export const WATCHED_BRIEF: Brief = {
  next_report: { available: true, day: "2027-02-02", source_url: "https://gamma.example/ir" },
  news: NEWS,
  read: WATCHED_READ,
};

/** What a watched company has before the dates job and the reads job ran. */
export const WATCHED_BRIEF_EMPTY: Brief = {
  next_report: { available: false, day: null, source_url: null },
  news: NO_NEWS,
  read: { ...NO_READ, isin: "US0000000009", name: "Gamma Software", watched: true },
};

export const NO_WATCHLIST: Watchlist = { range: "6M", rows: [] };

export function watchlist(range: Watchlist["range"] = "6M"): Watchlist {
  return {
    range,
    rows: [
      {
        isin: "US0000000009",
        name: "Gamma Software",
        ticker: "GMS",
        exchange: "United States",
        kind: "company",
        change_pct: range === "1M" ? -2 : 12.5,
        spark: [100, 104, 103, 112.5],
      },
      {
        isin: "DE0000000008",
        name: "Delta Fund",
        ticker: "DLF",
        exchange: "Xetra",
        kind: "fund",
        change_pct: null,
        spark: [],
      },
    ],
  };
}

export function watched(range: Watched["range"] = "6M"): Watched {
  return {
    range,
    isin: "US0000000009",
    name: "Gamma Software",
    ticker: "GMS",
    exchange: "United States",
    kind: "company",
    added: "2026-11-15",
    price: 112.5,
    priced_from: "GMS.US",
    intraday: false,
    points: [
      { t: "2026-06-08T00:00:00+02:00", value: 100 },
      { t: "2026-09-08T00:00:00+02:00", value: 104 },
      { t: "2026-12-04T22:00:00+01:00", value: 112.5 },
    ],
    change_pct: 12.5,
  };
}

export const LOOKUP: Lookup = {
  words: "EPS",
  listings: [
    {
      symbol: "EPS.XETRA",
      ticker: "EPS",
      name: "Epsilon AG",
      exchange: "Xetra",
      currency: "EUR",
      isin: "DE0000000007",
      why_not: null,
    },
    {
      symbol: "GMS.US",
      ticker: "GMS",
      name: "Gamma Software",
      exchange: "United States",
      currency: "USD",
      isin: "US0000000009",
      why_not: "On the watchlist",
    },
    {
      symbol: "EPS.TO",
      ticker: "EPS",
      name: "Epsilon Mines",
      exchange: "TO",
      currency: "CAD",
      isin: "CA0000000006",
      why_not: "Exchange not covered",
    },
  ],
};
