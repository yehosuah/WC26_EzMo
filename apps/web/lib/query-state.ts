export const DEFAULT_QUERY = {
  page: "1",
  page_size: "25",
  sort: "kickoff_at",
  direction: "asc",
  competition: "fifa_world_cup",
  date_from: "2026-06-01T00:00:00Z",
  date_to: "2026-08-01T00:00:00Z"
};

export function withMatchQueryDefaults(searchParams: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(searchParams.toString());
  for (const [key, value] of Object.entries(DEFAULT_QUERY)) {
    if (!next.get(key)) {
      next.set(key, value);
    }
  }
  return next;
}

export function readParam(searchParams: URLSearchParams, key: string, fallback = ""): string {
  return searchParams.get(key) ?? fallback;
}
