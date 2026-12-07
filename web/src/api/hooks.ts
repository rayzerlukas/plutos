import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type AppSettings, api, type Range, unwrap } from "./client";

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

export function useFigures(isin: string) {
  return useQuery({
    queryKey: ["figures", isin],
    queryFn: () => unwrap(api.GET("/api/positions/{isin}/figures", { params: { path: { isin } } })),
  });
}

export function useMarket(range: Range) {
  return useQuery({
    queryKey: ["market", range],
    queryFn: () => unwrap(api.GET("/api/market", { params: { query: { range } } })),
    placeholderData: (previous) => previous,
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
    mutationFn: (settings: AppSettings) => unwrap(api.PUT("/api/settings", { body: settings })),
    onSuccess: (saved) => client.setQueryData(["settings"], saved),
  });
}
