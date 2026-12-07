// A stand-in for the Python API in tests: no network, fixed answers, every request kept.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createElement, type ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import type { AppSettings, Meta, NetWorth, Secret, System } from "../api/client";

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
      added: intraday ? null : 1_200,
    },
    points: values.map((value, i) => ({
      t: intraday
        ? `2026-12-06T${String(8 + i * 3).padStart(2, "0")}:00:00+01:00`
        : `2026-12-0${i + 2}T00:00:00+01:00`,
      value,
      performance_pct: i,
    })),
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
