// The one place that talks to the Python API. Types come from `schema.d.ts`, which is
// generated from the backend (`npm run gen:api`), never written by hand.
import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type Meta = Schemas["MetaOut"];
export type NetWorth = Schemas["NetWorthOut"];
export type NetWorthPoint = Schemas["NetWorthPoint"];
export type System = Schemas["SystemOut"];
export type Run = Schemas["RunOut"];
export type Source = Schemas["SourceOut"];
export type Secret = Schemas["SecretOut"];
export type AppSettings = Schemas["AppSettings"];
export type PriceRefresh = AppSettings["price_refresh"];
export type Range = NetWorth["range"];
export type Positions = Schemas["PositionsOut"];
export type PositionRow = Schemas["PositionRow"];
export type SplitPart = Schemas["SplitPart"];
export type Together = Schemas["Together"];
export type Position = Schemas["PositionOut"];
export type Buy = Schemas["Buy"];
export type StackRow = Schemas["StackRow"];
export type Figures = Schemas["FiguresOut"];
export type FigureBlock = Schemas["FigureBlock"];
export type FigureRow = Schemas["FigureRow"];
export type Market = Schemas["MarketOut"];
export type MarketTile = Schemas["TileOut"];
export type Region = Schemas["RegionOut"];
export type EconomyRow = Schemas["EconomyRow"];
export type SettingsChange = Schemas["SettingsChange"];
export type ComingUp = Schemas["ComingUpOut"];
export type ComingEvent = Schemas["ComingEvent"];
export type Calendar = Schemas["CalendarOut"];
export type News = Schemas["NewsOut"];
export type NewsRow = Schemas["NewsRow"];
export type NextReport = Schemas["NextReportOut"];
export type Brief = Schemas["PositionBriefOut"];
export type Reports = Schemas["ReportsOut"];
export type Lane = Schemas["LaneOut"];
export type Read = Schemas["ReadOut"];
export type Kept = Schemas["KeptOut"];
export type Changed = Schemas["ChangedOut"];
export type Reaction = Schemas["ReactionOut"];
export type Verdict = NonNullable<Read["word"]>;
export type CostDay = Schemas["CostDay"];
export type Watchlist = Schemas["WatchlistOut"];
export type WatchRow = Schemas["WatchRow"];
export type Watched = Schemas["WatchedOut"];
export type Lookup = Schemas["LookupOut"];
export type Candidate = Schemas["Candidate"];

export const api = createClient<paths>({
  baseUrl: window.location.origin,
  // looked up at call time, so tests can put their own `fetch` in place
  fetch: (request) => globalThis.fetch(request),
});

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** The API's own words for a refused request, never the value that was sent. */
function messageOf(error: unknown, status: number): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: unknown } | undefined;
    if (typeof first?.msg === "string") return first.msg;
  }
  return `The request failed (${status}).`;
}

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Unwraps an openapi-fetch result: the data, or an `ApiError` with the API's reason. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok || data === undefined) {
    throw new ApiError(response.status, messageOf(error, response.status));
  }
  return data;
}
