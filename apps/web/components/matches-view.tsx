"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchMatchDetail,
  fetchMatches,
  fetchMatchPrediction,
  type MatchDetail,
  type MatchListResponse,
  type MatchPredictionDetail,
  type MatchRow,
  type PredictionComponent
} from "@/lib/api";
import { readParam, withMatchQueryDefaults } from "@/lib/query-state";

const SORT_OPTIONS = [
  ["kickoff_at", "Kickoff"],
  ["competition", "Competition"],
  ["stage", "Stage"],
  ["round", "Round"],
  ["home_team", "Home"],
  ["away_team", "Away"],
  ["status", "Status"],
  ["target_wdl", "Target"],
  ["neutral_site", "Neutral site"]
] as const;

function formatKickoff(value: string): string {
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  }).format(new Date(value));
}

function resultLabel(match: MatchRow): string {
  if (match.result.target_wdl === null) {
    return "Target pending";
  }
  return `${match.result.home_score_ft}-${match.result.away_score_ft} / ${match.result.target_wdl}`;
}

function neutralLabel(match: MatchRow): string {
  if (!match.neutral_site.is_neutral_site) {
    return "No";
  }
  return match.neutral_site.venue_name
    ? `${match.neutral_site.venue_type} · ${match.neutral_site.venue_name}`
    : match.neutral_site.venue_type;
}

type MatchEnrichment = {
  prediction: MatchPredictionDetail | null;
  detail: MatchDetail | null;
};

function formatPercent(value: number | null | undefined): string {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "n/a";
}

function formatDecimal(value: number | null | undefined): string {
  return typeof value === "number" ? value.toFixed(2) : "n/a";
}

function formatSignedDecimal(value: number | null | undefined): string {
  if (typeof value !== "number") {
    return "n/a";
  }
  const compact = Number.isInteger(value) ? value.toString() : value.toFixed(2);
  return `${value > 0 ? "+" : ""}${compact}`;
}

function formatSignedMoney(value: number | null | undefined): string {
  if (typeof value !== "number") {
    return "n/a";
  }
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  return `${sign}€${(Math.abs(value) / 1_000_000).toFixed(1)}M`;
}

function predictionLabel(value: MatchPredictionDetail["predicted_class"] | undefined): string {
  if (value === "H") {
    return "Home win";
  }
  if (value === "D") {
    return "Draw";
  }
  if (value === "A") {
    return "Away win";
  }
  return "n/a";
}

function averageLineupCertainty(detail: MatchDetail | null): number | null {
  if (!detail) {
    return null;
  }
  const home = detail.lineup.features.lineup_certainty_home ?? detail.lineup.home.lineup_certainty;
  const away = detail.lineup.features.lineup_certainty_away ?? detail.lineup.away.lineup_certainty;
  if (typeof home !== "number" || typeof away !== "number") {
    return null;
  }
  return (home + away) / 2;
}

function componentByName(
  prediction: MatchPredictionDetail | null,
  name: string
): PredictionComponent | null {
  if (!prediction || !Array.isArray(prediction.components)) {
    return null;
  }
  return prediction.components.find((component) => component.component_name === name) ?? null;
}

function numericDetail(component: PredictionComponent | null, key: string): number | null {
  const value = component?.details[key];
  return typeof value === "number" ? value : null;
}

function DriverBadges({
  prediction,
  detail
}: {
  prediction: MatchPredictionDetail | null;
  detail: MatchDetail | null;
}): ReactElement {
  const eloDiff = numericDetail(componentByName(prediction, "elo"), "elo_diff");
  const xiDiff = detail?.lineup.features.xi_value_diff;
  const chemistryDiff = detail?.chemistry.features.lineup_chemistry_diff;
  const matchupDiff = detail?.matchups.features.zone_matchup_diff;
  return (
    <div className="driver-badges">
      <span>Elo {formatSignedDecimal(eloDiff)}</span>
      <span>XI {formatSignedMoney(xiDiff)}</span>
      <span>Chem {formatSignedDecimal(chemistryDiff)}</span>
      <span>Matchup {formatSignedDecimal(matchupDiff)}</span>
    </div>
  );
}

export function MatchesView(): ReactElement {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const rawQueryString = searchParams.toString();
  const apiParams = useMemo(
    () => withMatchQueryDefaults(new URLSearchParams(rawQueryString)),
    [rawQueryString]
  );
  const [data, setData] = useState<MatchListResponse | null>(null);
  const [enrichment, setEnrichment] = useState<Record<string, MatchEnrichment>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);

    fetchMatches(apiParams)
      .then((payload) => {
        if (alive) {
          setData(payload);
        }
      })
      .catch((apiError: unknown) => {
        if (alive) {
          setError(apiError);
          setData(null);
        }
      })
      .finally(() => {
        if (alive) {
          setLoading(false);
        }
      });

    return () => {
      alive = false;
    };
  }, [apiParams]);

  useEffect(() => {
    let alive = true;
    const matches = data?.items ?? [];
    if (matches.length === 0) {
      setEnrichment({});
      return () => {
        alive = false;
      };
    }
    Promise.all(
      matches.map(async (match) => {
        const [predictionResult, detailResult] = await Promise.allSettled([
          fetchMatchPrediction(match.match_id),
          fetchMatchDetail(match.match_id)
        ]);
        const prediction =
          predictionResult.status === "fulfilled" &&
          typeof predictionResult.value?.p_home === "number"
            ? predictionResult.value
            : null;
        const detail =
          detailResult.status === "fulfilled" &&
          detailResult.value &&
          typeof detailResult.value.season === "string"
            ? detailResult.value
            : null;
        return [match.match_id, { prediction, detail }] as const;
      })
    ).then((rows) => {
      if (alive) {
        setEnrichment(Object.fromEntries(rows));
      }
    });
    return () => {
      alive = false;
    };
  }, [data]);

  function updateQuery(key: string, value: string): void {
    const next = new URLSearchParams(rawQueryString);
    if (value) {
      next.set(key, value);
    } else {
      next.delete(key);
    }
    next.set("page", "1");
    const query = next.toString();
    router.push(query ? `${pathname}?${query}` : pathname);
  }

  function goToPage(page: number): void {
    const next = new URLSearchParams(rawQueryString);
    next.set("page", String(page));
    router.push(`${pathname}?${next.toString()}`);
  }

  const currentPage = Number(readParam(apiParams, "page", "1"));
  const totalPages = data?.total_pages ?? 1;

  return (
    <main className="model-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Model</p>
          <h1>Matches</h1>
        </div>
      </header>

      <section className="tabs" aria-label="Model sections">
        <a href="/model">Command Center</a>
        <span className="tab-active">Matches</span>
        <a href="/model/performance">Performance</a>
        <a href="/model/calibration">Calibration</a>
        <a href="/model/runs">Runs</a>
      </section>

      <section className="filters" aria-label="Match filters">
        <label>
          Competition
          <input
            value={readParam(new URLSearchParams(rawQueryString), "competition")}
            onChange={(event) => updateQuery("competition", event.target.value)}
            placeholder="fifa_world_cup"
          />
        </label>
        <label>
          Team
          <input
            value={readParam(new URLSearchParams(rawQueryString), "team")}
            onChange={(event) => updateQuery("team", event.target.value)}
            placeholder="United States"
          />
        </label>
        <label>
          Status
          <select
            value={readParam(new URLSearchParams(rawQueryString), "status")}
            onChange={(event) => updateQuery("status", event.target.value)}
          >
            <option value="">Any</option>
            <option value="scheduled">Scheduled</option>
            <option value="final">Final</option>
            <option value="postponed">Postponed</option>
            <option value="in_progress">In progress</option>
          </select>
        </label>
        <label>
          Target
          <select
            value={readParam(new URLSearchParams(rawQueryString), "target_wdl")}
            onChange={(event) => updateQuery("target_wdl", event.target.value)}
          >
            <option value="">Any</option>
            <option value="H">H</option>
            <option value="D">D</option>
            <option value="A">A</option>
            <option value="null">Pending</option>
          </select>
        </label>
        <label>
          Sort
          <select
            value={readParam(apiParams, "sort", "kickoff_at")}
            onChange={(event) => updateQuery("sort", event.target.value)}
          >
            {SORT_OPTIONS.map(([value, label]) => (
              <option value={value} key={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Direction
          <select
            value={readParam(apiParams, "direction", "asc")}
            onChange={(event) => updateQuery("direction", event.target.value)}
          >
            <option value="asc">Asc</option>
            <option value="desc">Desc</option>
          </select>
        </label>
      </section>

      <section className="table-wrap" aria-live="polite">
        {loading ? <div className="state">Loading matches...</div> : null}
        {!loading && error ? (
          <ApiErrorNotice
            title="Could not load matches"
            error={error}
            fallbackEndpoint={`/api/matches?${apiParams.toString()}`}
          />
        ) : null}
        {!loading && !error && data?.items.length === 0 ? (
          <div className="state">No matches found</div>
        ) : null}
        {!loading && !error && data && data.items.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>Kickoff</th>
                <th>Competition</th>
                <th>Stage/Round</th>
                <th>Home</th>
                <th>Away</th>
                <th>P(Home)</th>
                <th>P(Draw)</th>
                <th>P(Away)</th>
                <th>Prediction</th>
                <th>Confidence</th>
                <th>Entropy</th>
                <th>Lineup certainty</th>
                <th>Drivers</th>
                <th>Model version</th>
                <th>Calibration version</th>
                <th>Status</th>
                <th>Result/Target</th>
                <th>Neutral site</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((match) => {
                const row = enrichment[match.match_id];
                const prediction = row?.prediction ?? null;
                const detail = row?.detail ?? null;
                return (
                  <tr
                    key={match.match_id}
                    role="button"
                    tabIndex={0}
                    onClick={() => router.push(`/matches/${match.match_id}`)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        router.push(`/matches/${match.match_id}`);
                      }
                    }}
                  >
                    <td>{formatKickoff(match.kickoff_at)}</td>
                    <td>{match.competition.name}</td>
                    <td>{[match.stage, match.round].filter(Boolean).join(" / ")}</td>
                    <td>{match.home_team.name}</td>
                    <td>{match.away_team.name}</td>
                    <td>{formatPercent(prediction?.p_home)}</td>
                    <td>{formatPercent(prediction?.p_draw)}</td>
                    <td>{formatPercent(prediction?.p_away)}</td>
                    <td>{predictionLabel(prediction?.predicted_class)}</td>
                    <td>{prediction?.confidence ?? "n/a"}</td>
                    <td>{formatDecimal(prediction?.entropy)}</td>
                    <td>{formatPercent(averageLineupCertainty(detail))}</td>
                    <td>
                      <DriverBadges prediction={prediction} detail={detail} />
                    </td>
                    <td>{prediction?.model_version ?? "n/a"}</td>
                    <td>{prediction?.calibration_version ?? "n/a"}</td>
                    <td>
                      <span className={`status status-${match.status}`}>{match.status}</span>
                    </td>
                    <td>{resultLabel(match)}</td>
                    <td>{neutralLabel(match)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : null}
      </section>

      <footer className="pagination">
        <span>
          Page {currentPage} of {totalPages}
          {data ? ` · ${data.total} matches` : ""}
        </span>
        <div>
          <button disabled={currentPage <= 1} onClick={() => goToPage(currentPage - 1)}>
            Previous
          </button>
          <button
            disabled={currentPage >= totalPages}
            onClick={() => goToPage(currentPage + 1)}
          >
            Next
          </button>
        </div>
      </footer>
    </main>
  );
}
