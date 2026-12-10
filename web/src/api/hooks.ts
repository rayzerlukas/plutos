import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Range, type SettingsChange, unwrap } from "./client";

export function useMeta() {
  return useQuery({
    queryKey: ["meta"],
    queryFn: () => unwrap(api.GET("/api/meta")),
    staleTime: 60_000,
  });
}

export function useNetWorth(range: Range) {
  return useQuery({
    queryKey: ["net-worth", range],
    queryFn: () => unwrap(api.GET("/api/net-worth", { params: { query: { range } } })),
    placeholderData: (previous) => previous,
  });
}

export function usePositions(range: Range) {
  return useQuery({
    queryKey: ["positions", range],
    queryFn: () => unwrap(api.GET("/api/positions", { params: { query: { range } } })),
    placeholderData: (previous) => previous,
  });
}

export function usePosition(isin: string, range: Range) {
  return useQuery({
    queryKey: ["position", isin, range],
    queryFn: () =>
      unwrap(api.GET("/api/positions/{isin}", { params: { path: { isin }, query: { range } } })),
    // another range keeps the page; another position starts empty
    placeholderData: (previous) => (previous?.isin === isin ? previous : undefined),
  });
}

/** What the owner paid for coins that arrived in the wallet; null takes it back to the
 * estimate from that day's price. Every figure built on "paid" is read again. */
export function useArrivalCost() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ arrival, cost }: { arrival: number; cost: number | null }) =>
      unwrap(
        api.PUT("/api/bitcoin/arrivals/{arrival}", {
          params: { path: { arrival } },
          body: { cost },
        }),
      ),
    onSuccess: () =>
      Promise.all(
        ["position", "positions", "net-worth"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      ),
  });
}

/** The key figures of a company: of a position, or of something watched. */
export function useFigures(isin: string, watched = false) {
  return useQuery({
    queryKey: ["figures", isin, watched],
    queryFn: () =>
      watched
        ? unwrap(api.GET("/api/watchlist/{isin}/figures", { params: { path: { isin } } }))
        : unwrap(api.GET("/api/positions/{isin}/figures", { params: { path: { isin } } })),
  });
}

export function useMarket(range: Range) {
  return useQuery({
    queryKey: ["market", range],
    queryFn: () => unwrap(api.GET("/api/market", { params: { query: { range } } })),
    placeholderData: (previous) => previous,
  });
}

// --- what the dates, news and reads jobs stored ---

export function useComingUp() {
  return useQuery({ queryKey: ["coming-up"], queryFn: () => unwrap(api.GET("/api/coming-up")) });
}

export function useNews() {
  return useQuery({ queryKey: ["news"], queryFn: () => unwrap(api.GET("/api/news")) });
}

export function useCalendar() {
  return useQuery({
    queryKey: ["market-calendar"],
    queryFn: () => unwrap(api.GET("/api/market/calendar")),
  });
}

export function useMarketNews() {
  return useQuery({
    queryKey: ["market-news"],
    queryFn: () => unwrap(api.GET("/api/market/news")),
  });
}

export function useBrief(isin: string) {
  return useQuery({
    queryKey: ["brief", isin],
    queryFn: () => unwrap(api.GET("/api/positions/{isin}/brief", { params: { path: { isin } } })),
  });
}

export function useReports() {
  return useQuery({ queryKey: ["reports"], queryFn: () => unwrap(api.GET("/api/reports")) });
}

export function useRead(isin: string | undefined) {
  return useQuery({
    queryKey: ["read", isin],
    queryFn: () =>
      unwrap(api.GET("/api/reports/{isin}", { params: { path: { isin: isin ?? "" } } })),
    enabled: Boolean(isin),
  });
}

// --- the watchlist ---

export function useWatchlist(range: Range) {
  return useQuery({
    queryKey: ["watchlist", range],
    queryFn: () => unwrap(api.GET("/api/watchlist", { params: { query: { range } } })),
    placeholderData: (previous) => previous,
  });
}

export function useWatched(isin: string, range: Range) {
  return useQuery({
    queryKey: ["watched", isin, range],
    queryFn: () =>
      unwrap(api.GET("/api/watchlist/{isin}", { params: { path: { isin }, query: { range } } })),
    placeholderData: (previous) => (previous?.isin === isin ? previous : undefined),
  });
}

export function useWatchedBrief(isin: string) {
  return useQuery({
    queryKey: ["watched-brief", isin],
    queryFn: () => unwrap(api.GET("/api/watchlist/{isin}/brief", { params: { path: { isin } } })),
  });
}

/** Asks EODHD for the listings of a ticker or a name; started by the owner, never by typing. */
export function useLookup() {
  return useMutation({
    mutationFn: (words: string) =>
      unwrap(api.GET("/api/watchlist/lookup", { params: { query: { words } } })),
  });
}

export function useWatch() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (picked: { isin: string; symbol: string }) =>
      unwrap(api.POST("/api/watchlist", { body: picked })),
    onSuccess: () => client.invalidateQueries({ queryKey: ["watchlist"] }),
  });
}

export function useUnwatch() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (isin: string) =>
      unwrap(api.DELETE("/api/watchlist/{isin}", { params: { path: { isin } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: ["watchlist"] }),
  });
}

export function useSystem() {
  return useQuery({
    queryKey: ["system"],
    queryFn: () => unwrap(api.GET("/api/system")),
    // while the connection test is queued or running, look again soon
    refetchInterval: (query) => (query.state.data?.claude_test_running ? 2_000 : 30_000),
  });
}

export function useStartClaudeTest() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/jobs/claude-connection-test")),
    onSettled: () => client.invalidateQueries({ queryKey: ["system"] }),
  });
}

export function useSecrets() {
  return useQuery({ queryKey: ["secrets"], queryFn: () => unwrap(api.GET("/api/secrets")) });
}

export function useSaveSecret() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ name, value }: { name: string; value: string }) =>
      unwrap(api.PUT("/api/secrets/{name}", { params: { path: { name } }, body: { value } })),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["secrets"] });
      client.invalidateQueries({ queryKey: ["system"] });
    },
  });
}

export function useRemoveSecret() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) =>
      unwrap(api.DELETE("/api/secrets/{name}", { params: { path: { name } } })),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["secrets"] });
      client.invalidateQueries({ queryKey: ["system"] });
    },
  });
}

export function useSettings() {
  return useQuery({ queryKey: ["settings"], queryFn: () => unwrap(api.GET("/api/settings")) });
}

export function useSaveSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (change: SettingsChange) => unwrap(api.PUT("/api/settings", { body: change })),
    onSuccess: (saved) => {
      client.setQueryData(["settings"], saved);
      client.invalidateQueries({ queryKey: ["system"] });
    },
  });
}
