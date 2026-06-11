"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchTournamentDataQuality,
  fetchTournamentDetail,
  fetchTournamentMatches,
  fetchTournamentModelSummary,
  fetchTournamentStage,
  fetchTournamentStandings,
  type TournamentDataQualityResponse,
  type TournamentDetailResponse,
  type TournamentMatchesResponse,
  type TournamentModelSummaryResponse,
  type TournamentStageResponse,
  type TournamentStandingsResponse
} from "@/lib/api";

import { StandingsTable } from "./StandingsTable";
import { TournamentBracket } from "./TournamentBracket";
import { TournamentDataQualityPanel } from "./TournamentDataQualityPanel";
import { TournamentHeader } from "./TournamentHeader";
import { TournamentMatchesTable } from "./TournamentMatchesTable";
import { TournamentModelSummary } from "./TournamentModelSummary";
import { TournamentStagePanel } from "./TournamentStagePanel";

type TournamentTab =
  | "Stage"
  | "Matches"
  | "Standings / Bracket"
  | "Teams"
  | "Model Summary"
  | "Data Quality";

type TournamentPayload = {
  detail: TournamentDetailResponse;
  stage: TournamentStageResponse;
  matches: TournamentMatchesResponse;
  standings: TournamentStandingsResponse;
  modelSummary: TournamentModelSummaryResponse;
  dataQuality: TournamentDataQualityResponse;
};

const TABS: TournamentTab[] = [
  "Stage",
  "Matches",
  "Standings / Bracket",
  "Teams",
  "Model Summary",
  "Data Quality"
];

export function TournamentDetail({
  competitionId,
  initialTab = "Stage"
}: {
  competitionId: string;
  initialTab?: TournamentTab;
}): ReactElement {
  const [activeTab, setActiveTab] = useState<TournamentTab>(initialTab);
  const [data, setData] = useState<TournamentPayload | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);

  useEffect(() => {
    let alive = true;
    setError(null);
    Promise.all([
      fetchTournamentDetail(competitionId),
      fetchTournamentStage(competitionId),
      fetchTournamentMatches(competitionId),
      fetchTournamentStandings(competitionId),
      fetchTournamentModelSummary(competitionId),
      fetchTournamentDataQuality(competitionId)
    ])
      .then(([detail, stage, matches, standings, modelSummary, dataQuality]) => {
        if (alive) {
          setData({ detail, stage, matches, standings, modelSummary, dataQuality });
        }
      })
      .catch((apiError: unknown) => {
        if (alive) {
          setError(apiError);
          setData(null);
        }
      });
    return () => {
      alive = false;
    };
  }, [competitionId]);

  const teams = useMemo(() => {
    if (!data) {
      return [];
    }
    const rows = new Map<string, { name: string; points: number; played: number }>();
    for (const row of data.standings.standings) {
      rows.set(row.team.id, {
        name: row.team.name,
        points: row.points,
        played: row.played
      });
    }
    for (const match of data.matches.matches) {
      for (const team of [match.home_team, match.away_team]) {
        if (!rows.has(team.id)) {
          rows.set(team.id, { name: team.name, points: 0, played: 0 });
        }
      }
    }
    return [...rows.entries()]
      .map(([id, row]) => ({ id, ...row }))
      .sort((a, b) => b.points - a.points || a.name.localeCompare(b.name));
  }, [data]);

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice
          title="Could not load tournament"
          error={error}
          fallbackEndpoint={`/api/tournaments/${competitionId}`}
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading tournament...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <TournamentHeader summary={data.detail.summary} />

      <section className="tabs tournament-tabs" aria-label="Tournament sections">
        {TABS.map((tab) => (
          <button
            className={activeTab === tab ? "tab-active" : ""}
            key={tab}
            onClick={() => setActiveTab(tab)}
            type="button"
          >
            {tab}
          </button>
        ))}
      </section>

      {activeTab === "Stage" ? (
        <TournamentStagePanel stage={data.stage} matches={data.matches} />
      ) : null}
      {activeTab === "Matches" ? <TournamentMatchesTable data={data.matches} /> : null}
      {activeTab === "Standings / Bracket" ? (
        <div className="tournament-tab-panel">
          <StandingsTable data={data.standings} />
          <section className="dashboard-panel tournament-bracket-panel">
            <h2>Bracket</h2>
            <TournamentBracket data={data.standings} />
          </section>
        </div>
      ) : null}
      {activeTab === "Teams" ? (
        <section className="quality-grid">
          {teams.map((team) => (
            <article key={team.id}>
              <span>{team.played} played</span>
              <strong>{team.name}</strong>
              <small>{team.points} points</small>
            </article>
          ))}
        </section>
      ) : null}
      {activeTab === "Model Summary" ? (
        <TournamentModelSummary data={data.modelSummary} />
      ) : null}
      {activeTab === "Data Quality" ? (
        <TournamentDataQualityPanel data={data.dataQuality} />
      ) : null}
    </main>
  );
}
