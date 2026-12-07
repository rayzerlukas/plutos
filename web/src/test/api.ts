// A stand-in for the Python API in tests: no network, fixed answers, every request kept.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createElement, type ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import type {
  AppSettings,
  Meta,
  NetWorth,
  Position,
  Positions,
  Secret,
  System,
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
    by_kind: [
      { label: "Companies", value: 6_000, share_pct: 60, members: ["Alpha Chips"] },
      { label: "Funds", value: 4_000, share_pct: 40, members: ["World Fund"] },
    ],
    by_currency: [
      { label: "US dollar", value: 7_500, share_pct: 75, members: ["Alpha Chips", "World Fund"] },
      { label: "Euro", value: 2_500, share_pct: 25, members: ["Alpha Chips"] },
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
      }))
      .reverse(),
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

export const SETTINGS: AppSettings = { price_refresh: "15min" };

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
