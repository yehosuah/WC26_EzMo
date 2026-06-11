# Soccer W-D-L Predictor Product Requirements

> Purpose: implementation-facing PRD for the actual end product.
> Pair this file with `modelStack.md`: this PRD owns the product, frontend,
> API, operations, and release acceptance criteria; `modelStack.md` owns the
> model-package contracts, no-leakage rules, evaluation harness, and model
> phase details.

Build this as a prediction intelligence platform with three major layers:

Data + Model Backend
        ↓
Prediction API + Feature Store
        ↓
Frontend Analytics App

The service should feel less like “one model output” and more like an operational cockpit where every match, player, team, and tournament has a traceable model explanation.

The MVP should be:

Frontend: Next.js + TypeScript
Backend API: FastAPI + Python
Database: PostgreSQL
Worker Queue: Celery + Redis
Model Layer: scikit-learn / LightGBM optional / statsmodels / custom Python
Storage: local Parquet first, object storage later
Deployment: Docker Compose on one small VPS first

FastAPI is a good backend choice here because the model stack will be Python-native and FastAPI is built around Python type hints for API development.  ￼ Next.js is the right frontend default because its App Router supports React Server Components and a file-based routing model, which fits a dashboard product with many detail pages.  ￼ PostgreSQL should be the main database because it can handle relational football entities, JSONB feature blobs, and materialized views for fast dashboard reads; PostgreSQL materialized views persist query results in a table-like form, which is useful for precomputed leaderboard and model views.  ￼ Celery is useful for ingestion, scheduled model runs, and post-match updates because it is a Python task queue with real-time processing and scheduling support.  ￼

⸻

0. Implementation contract

Use this section as the build contract when implementation starts.

Product goal:

Build a full-stack soccer prediction cockpit that produces pre-match
90-minute regulation W-D-L probabilities, explains each probability with
traceable components, and lets an operator evaluate model quality over time.

Primary user:

A football analyst or model operator who wants to inspect upcoming matches,
understand why the model moved, identify data-quality problems, and review
post-match scoring without reading raw tables or notebooks.

Source-of-truth split:

- `PRDWCpredictor.md`: product scope, IA, UI routes, API surfaces, data-health
  behavior, deployment shape, and release acceptance gates.
- `modelStack.md`: model target, normalized data contracts, feature-building
  rules, no-leakage guarantees, baseline comparisons, walk-forward evaluation,
  and phase-level model acceptance tests.

V1 target:

Predict the 90-minute regulation result only:

- `H`: home/API home team wins in regulation time.
- `D`: regulation-time draw.
- `A`: away/API away team wins in regulation time.

Product/API probability fields should be `p_home`, `p_draw`, and `p_away`.
If the model package exposes more explicit internal names such as
`p_home_win`, map them into the product/API contract at the backend boundary.

For WC26-style neutral-site fixtures, do not apply standard home advantage just
because a team is listed as "home". Venue, host-country, rest, travel, and
tournament-state features may affect the prediction, but the API home label
must not be treated as normal home field advantage on its own.

V1 non-goals:

- No live in-play prediction.
- No extra-time or penalty-shootout target mixed into the W-D-L target.
- No betting, wagering, staking, or action-recommendation language.
- No deep neural model requirement.
- No scraper-heavy dependency in the core pipeline; source-specific fetching
  belongs behind adapters.
- No external-consensus feature in the core model until the pure model stack
  has a clean walk-forward evaluation.
- No real auth or multi-tenant permissions in the first local MVP; add auth
  after the core cockpit works end to end.

V1 end-product scope:

The first useful end product is not the whole screen inventory. It is a
working local Docker Compose application where:

1. Fixtures/results can be ingested or loaded from a seeded public/demo dataset.
2. The backend stores normalized teams, competitions, matches, features,
   prediction runs, prediction snapshots, components, and post-match scores.
3. The model package produces valid `p_home`, `p_draw`, and `p_away`
   probabilities that sum to 1.0 for upcoming matches.
4. `/model` shows the Matches tab with server-side sorting, filtering,
   pagination, probabilities, confidence, data-quality badges, and model
   version metadata.
5. `/matches/[matchId]` shows probability summary, component explanation,
   model audit, data warnings, and post-match review when a result exists.
6. `/model/performance` shows at least rolling log loss, multiclass Brier,
   draw calibration, and model-vs-baseline comparison.
7. `/data-health` shows source freshness, sync/job status, unmatched entities,
   missing predictions, and stale data warnings.

Canonical implementation enums:

```text
target_wdl: H | D | A | null
match_status: scheduled | postponed | in_progress | final | abandoned
prediction_status: draft | current | superseded | locked | scored
confidence: low | medium | high
data_health_status: healthy | warning | stale | broken
lineup_status: unavailable | expected | confirmed
venue_type: home_away | neutral | host_country_neutral
```

Snapshot rules:

- A prediction is immutable after kickoff.
- Re-running the model creates a new prediction snapshot, not an overwrite.
- Any frontend probability must be traceable to `prediction_run_id`,
  `model_version`, `feature_version`, and `calibration_version`.
- Components and summaries must be generated from structured component data,
  not from free-form model text.

Acceptance gates for V1:

- `docker compose up --build` starts web, API, Postgres, Redis, Celery worker,
  and Celery beat.
- The frontend reads match and prediction data through FastAPI view-model
  endpoints, not hard-coded page fixtures except for an explicitly marked demo
  seed mode.
- A prediction row always includes all three probabilities, confidence,
  entropy, model version, calibration version, prediction timestamp, and data
  warnings.
- Tests or executable checks cover target encoding, neutral-site home
  advantage, probability validity, prediction immutability, post-match scoring,
  and no-leakage feature snapshots.
- External consensus is disabled by default and, if later enabled, appears only
  as a benchmark/comparison layer with a distinct model version.

⸻

1. System architecture

Recommended MVP architecture

                 ┌──────────────────────────┐
                 │       Frontend App        │
                 │   Next.js / TypeScript    │
                 └─────────────┬────────────┘
                               │
                               ▼
                 ┌──────────────────────────┐
                 │      FastAPI Backend      │
                 │ Auth / API / View Models  │
                 └─────────────┬────────────┘
                               │
        ┌──────────────────────┼──────────────────────┐
        ▼                      ▼                      ▼
┌────────────────┐    ┌────────────────┐    ┌────────────────┐
│ PostgreSQL DB  │    │ Redis Queue    │    │ Model Artifacts │
│ Core + features│    │ Celery broker  │    │ .pkl/.json      │
└────────────────┘    └────────────────┘    └────────────────┘
        ▲                      │
        │                      ▼
        │             ┌────────────────┐
        │             │ Celery Workers │
        │             │ Ingest/Model   │
        │             └────────────────┘
        │                      │
        ▼                      ▼
┌──────────────────────────────────────────────────────┐
│ Public / permitted football data source adapters      │
│ fixtures, results, standings, Elo, player stats, etc. │
└──────────────────────────────────────────────────────┘

This keeps compute low. The backend should precompute predictions and summaries, then let the frontend read from database-backed view models instead of recomputing model logic during every page load.

⸻

2. Data-source strategy

Use adapters, not hard-coded scrapers. Every source should map into your canonical schema.

Core reliable sources

Need	Source type	Use
Fixtures, results, teams, standings	Football API	Core schedule/result truth
Team strength	Elo source	Pre-match strength baseline
Player stats, lineups, match logs	Public football-stat wrappers	Player and lineup features
Event-level research data	Open event dataset	xG/action-value prototyping
Player market value	Public market-value source, where terms allow	Player valuation layer
External consensus probability	Restricted research-only feed	Benchmark/prior, not product focus

football-data.org provides machine-readable football data such as live scores, fixtures, tables, squads, and lineups/substitutions, and its API exposes matches, teams, and standings under competitions.  ￼ ClubElo is useful as a baseline team-strength feed because it publishes club Elo ratings as estimates of club strength based on past results.  ￼ worldfootballR is useful for extracting football results, player statistics, and related data from public football-stat sources, including FBref, Transfermarkt, and Understat.  ￼ StatsBomb Open Data is useful for research and feature prototyping because StatsBomb makes selected leagues freely available for football analytics research.  ￼

For external consensus probabilities, store them only as:

external_consensus_probability_home
external_consensus_probability_draw
external_consensus_probability_away

Do not build the product around odds. In the UI, label this as external consensus or market consensus, not as a betting feature. Keep it hidden from the default public dashboard and use it mainly for benchmarking, calibration comparison, and model-disagreement analysis.

⸻

3. Backend services

Service modules

apps/api/backend/
  api/
    matches.py
    teams.py
    players.py
    tournaments.py
    predictions.py
    model_runs.py
    reports.py
    admin.py
  ingestion/
    fixtures_adapter.py
    results_adapter.py
    standings_adapter.py
    elo_adapter.py
    player_stats_adapter.py
    player_values_adapter.py
    consensus_adapter.py
  features/
    team_features.py
    player_features.py
    lineup_features.py
    chemistry_features.py
    matchup_features.py
    tournament_features.py
  models/
    elo_engine.py
    poisson_engine.py
    lineup_model.py
    chemistry_model.py
    blender.py
    calibrator.py
  jobs/
    sync_fixtures.py
    sync_results.py
    build_features.py
    run_predictions.py
    update_after_match.py
    recalibrate.py
    generate_reports.py
  schemas/
    db_models.py
    api_models.py
    view_models.py

The backend should separate raw data, features, predictions, and view models. That matters because the frontend needs fast, clean objects, while the model needs traceable feature history. Model-package internals should follow `modelStack.md`; the FastAPI backend should wrap them through jobs, services, and view-model endpoints rather than duplicating model logic inside route handlers.

⸻

4. Database design

Core football tables

competitions
seasons
tournament_stages
rounds
groups
teams
players
team_memberships
matches
lineups
lineup_players
team_match_stats
player_match_stats
standings_snapshots

Model-specific tables

team_ratings
player_ratings
player_values
chemistry_edges
lineup_chemistry_snapshots
match_features
prediction_runs
match_predictions
prediction_components
calibration_runs
model_metrics
model_alerts
external_consensus_snapshots

Important table concepts

matches

id
competition_id
season_id
stage_id
round_id
home_team_id
away_team_id
kickoff_at
status
home_goals
away_goals
result_wdl
neutral_venue
created_at
updated_at

match_features

Store both normalized columns and a JSONB blob.

id
match_id
feature_version
computed_at
elo_diff
home_advantage
attack_strength_diff
defense_strength_diff
xi_value_diff
goal_threat_diff
chemistry_diff
matchup_diff
lineup_certainty_diff
tournament_pressure_diff
external_consensus_gap
features_jsonb

Use normalized columns for common filters and sorting. Use features_jsonb for long-tail experimental features. PostgreSQL JSONB is better for queryable feature blobs than raw JSON because it is stored in decomposed binary form and avoids reparsing on every execution.  ￼

match_predictions

id
match_id
prediction_run_id
model_version
calibration_version
predicted_at
prediction_type
p_home
p_draw
p_away
predicted_class
confidence
entropy
is_calibrated
status
result_wdl
log_loss
brier_score
ranked_probability_score

prediction_components

This powers the frontend explanation layer.

id
match_prediction_id
component_name
p_home
p_draw
p_away
weight
impact_home
impact_draw
impact_away
summary
details_jsonb

Example components:

elo
poisson_score_model
lineup_value
player_goal_threat
chemistry
matchup
tournament_context
external_consensus
calibration_adjustment

⸻

5. Model execution backend

Prediction lifecycle

For every upcoming match:

1. Sync fixtures.
2. Resolve teams, competition, season, stage, round.
3. Pull latest team ratings.
4. Pull expected or confirmed lineups.
5. Compute player valuation and goal-threat features.
6. Compute chemistry and matchup features.
7. Compute tournament context.
8. Run base models.
9. Blend W-D-L probabilities.
10. Apply rolling pre-match calibration.
11. Store immutable prediction snapshot.
12. Serve snapshot to frontend.

Post-match lifecycle

After a match finishes:

1. Mark match final.
2. Store final W-D-L result.
3. Score stored prediction: log loss, Brier, RPS.
4. Update team Elo/rating.
5. Update attack/defense ratings.
6. Update player minutes and form.
7. Update co-start chemistry graph.
8. Update tournament standings/stage state.
9. Add result to calibration buffer.
10. Refit lightweight calibrator.
11. Rebuild affected tournament/team/player summaries.

The key rule: a prediction must remain immutable after kickoff. If the model is rerun later, it creates a new prediction version. This keeps evaluation honest.

⸻

6. Backend job schedule

Lightweight operational schedule

Fixture sync:
  Run several times per day.
Result sync:
  Run more often during active match windows.
Feature build:
  Run after fixture sync and after lineup updates.
Pre-match prediction:
  Run for all matches in the next 7 days.
  Re-run when lineup, injury/availability, Elo, or tournament state changes.
Confirmed lineup prediction:
  Run again when confirmed lineups appear.
Post-match update:
  Run after final result is available.
Calibration update:
  Run after completed match batches.
Report generation:
  Run after each matchday and competition round.

This avoids heavy live computation. Most pages read from stored snapshots.

⸻

7. API design

Use the backend to serve frontend-ready objects, not raw database dumps.

Match APIs

GET /api/matches
GET /api/matches/{match_id}
GET /api/matches/{match_id}/prediction
GET /api/matches/{match_id}/features
GET /api/matches/{match_id}/lineups
GET /api/matches/{match_id}/components
GET /api/matches/{match_id}/postmortem

Team APIs

GET /api/teams
GET /api/teams/{team_id}
GET /api/teams/{team_id}/summary
GET /api/teams/{team_id}/squad
GET /api/teams/{team_id}/ratings
GET /api/teams/{team_id}/chemistry
GET /api/teams/{team_id}/matches
GET /api/teams/{team_id}/model-results

Player APIs

GET /api/players
GET /api/players/{player_id}
GET /api/players/{player_id}/summary
GET /api/players/{player_id}/ratings
GET /api/players/{player_id}/chemistry
GET /api/players/{player_id}/match-impact
GET /api/players/{player_id}/patterns

Tournament APIs

GET /api/tournaments
GET /api/tournaments/{competition_id}/stage
GET /api/tournaments/{competition_id}/standings
GET /api/tournaments/{competition_id}/matches
GET /api/tournaments/{competition_id}/model-summary
GET /api/tournaments/{competition_id}/teams
GET /api/tournaments/{competition_id}/bracket

Model APIs

GET /api/model/runs
GET /api/model/runs/{run_id}
GET /api/model/performance
GET /api/model/calibration
GET /api/model/drift
GET /api/model/feature-importance
GET /api/model/disagreements

⸻

8. Frontend stack

Recommended frontend

Framework: Next.js
Language: TypeScript
UI: shadcn/ui
Tables: TanStack Table
Charts: Recharts
Data fetching: Server Components for first load, TanStack Query for interactive client state
Styling: Tailwind CSS
Auth: simple email/password or GitHub OAuth later

shadcn/ui is a good fit because it gives you accessible, customizable components instead of locking you into a rigid UI kit.  ￼ TanStack Table is the correct table engine for your model views because it supports controlled filtering, sorting, grouping, pagination, and server-side/manual filtering patterns.  ￼ Recharts is enough for the first version because it provides reusable React chart components and is built on SVG with lightweight D3 submodules.  ￼

⸻

9. Frontend information architecture

Use this navigation:

Overview
Matches
Tournaments
Teams
Players
Model
Reports
Data Health

The frontend should be built around four operational questions:

1. What does the model predict?
2. Why does it predict that?
3. How good has the model been?
4. What changed after the latest matches?

⸻

10. Primary frontend views

View 1: Executive Overview

Route:

/

Purpose:

Give a fast operating summary of the entire prediction system.

Main cards:

Upcoming matches
Completed matches awaiting scoring
Model log loss
Model Brier score
Draw calibration
Average confidence
Data freshness
Active competitions
Biggest model-vs-baseline disagreements
Best recent predictions
Worst recent predictions

Main sections:

1. Today / Next Matchday
2. Model Health
3. Top Confidence Predictions
4. Largest Probability Shifts
5. Tournament Watchlist
6. Data Warnings

Important UI components:

Probability cards
Mini calibration chart
Prediction results table
Data freshness badges
Model version badge
Competition filters

Operational behavior:

Clicking a match opens Match Detail.
Clicking a competition opens Tournament Stage.
Clicking a model metric opens Model Performance.
Clicking a warning opens Data Health.

⸻

View 2: Model Explorer

Route:

/model

This is the most important analytical page.

It should have three tabs:

Matches
Players
Tournaments

Model Explorer: Matches tab

This should be a dense, sortable table.

Columns:

Kickoff
Competition
Stage/Round
Home
Away
P(Home)
P(Draw)
P(Away)
Prediction
Confidence
Entropy
Lineup certainty
Elo diff
XI value diff
Chemistry diff
Matchup diff
Tournament pressure
External consensus gap
Model version
Calibration version
Status

Filters:

Competition
Date range
Team
Stage
Prediction class
Confidence range
Lineup certainty range
Model version
Calibrated only
Upcoming / completed
Large disagreement only

Sort options:

Highest confidence
Lowest confidence
Highest draw probability
Largest home probability
Largest away probability
Largest model shift
Largest consensus gap
Lowest lineup certainty
Highest chemistry advantage
Highest XI value advantage
Closest match

Row click opens:

/matches/{match_id}

Model Explorer: Players tab

Purpose:

Show which players are driving model changes.

Columns:

Player
Team
Position
Expected starter probability
Player rating
Market-value score
Goal-threat score
Chemistry score
Recent pattern score
Opponent matchup score
Model impact
Matches affected
Availability status

Filters:

Team
Tournament
Position
Starter probability
Minimum model impact
Recent pattern detected
High-value absence

Row click opens:

/players/{player_id}

Model Explorer: Tournaments tab

Purpose:

Compare model behavior by competition.

Columns:

Competition
Season
Stage
Matches predicted
Upcoming matches
Completed matches
Log loss
Brier score
Draw calibration error
Home calibration error
Away calibration error
Average confidence
Average goals
Draw rate
Upset rate
Data completeness

Filters:

Country
Competition type
Stage
Season
Data quality
Model version

Row click opens:

/tournaments/{competition_id}

⸻

View 3: Match Detail

Route:

/matches/{match_id}

Purpose:

Explain one prediction completely.

Page structure:

Header
Probability Summary
Prediction Components
Lineup View
Player Impact
Chemistry + Matchup
Tournament Context
Model Audit
Post-match Review

Header

Show:

Home team vs Away team
Competition
Stage / round
Kickoff time
Venue
Match status
Model version
Calibration version
Data freshness

Probability Summary

Main display:

Home win: 46%
Draw: 27%
Away win: 27%
Predicted result: Home win
Confidence: Medium

Also show:

Raw model probabilities
Calibrated probabilities
Previous prediction snapshot
Probability movement

Prediction Components

Use component cards:

Elo baseline
Poisson score model
Lineup value
Player goal threat
Chemistry
Face-to-face matchup
Tournament context
External consensus comparison
Calibration adjustment

Each component should show:

Component probability
Direction of influence
Confidence level
Short explanation
Feature values

Example:

Lineup value:
Home +0.07 toward win
Reason: stronger attacking XI and higher midfield continuity.

Lineup View

Use a pitch-style layout, but keep it simple.

For each team:

Expected XI
Confirmed XI if available
Formation
Starter certainty
Bench strength
Missing value
Missing goal threat
Out-of-position flags

Player card fields:

Name
Position
Rating
Goal threat
Chemistry links
Starter probability
Recent pattern status

Chemistry + matchup section

Show:

Overall chemistry diff
Defensive chemistry diff
Midfield chemistry diff
Attacking chemistry diff
Central spine continuity
Left-side matchup
Right-side matchup
Central matchup
Set-piece matchup
Transition matchup

Best visualization:

Team A zone vs Team B zone comparison grid

Example:

Home left attack vs Away right defense
Home central attack vs Away central defense
Home midfield vs Away midfield
Home defense vs Away attack

Tournament Context

Show:

League position
Stage
Round
Points situation
Qualification/relegation/title pressure
Days since last match
Days until next match
Rotation risk

Model Audit

Show:

Feature version
Prediction run ID
Calibration run ID
Data sources used
Missing data warnings
Entity-mapping warnings

Post-match Review

Only appears after result.

Show:

Predicted probabilities
Actual result
Log loss
Brier contribution
Probability assigned to actual result
What changed after match
Rating update
Calibration update status

⸻

View 4: Tournament Stage View

Route:

/tournaments/{competition_id}

Purpose:

Show tournament state and model behavior together.

Tabs:

Stage
Matches
Standings / Bracket
Teams
Model Summary
Data Quality

Stage tab

For league/group formats:

Standings table
Recent movement
Upcoming fixtures
Match importance
Projected difficulty
Model confidence by match

For knockout formats:

Bracket
Current round
Upcoming ties
First-leg/second-leg context
Aggregate score if relevant
Qualification pressure

Matches tab

Sortable table:

Date
Round
Home
Away
P(Home)
P(Draw)
P(Away)
Confidence
Importance
Lineup certainty
Prediction status
Result
Model score

Model Summary tab

Show:

Tournament-specific log loss
Tournament-specific Brier score
Draw calibration
Favorite calibration
Home/away calibration
Average prediction confidence
Best predictions
Worst predictions
Most volatile teams
Largest model disagreements

Data Quality tab

Show:

Fixture coverage
Result coverage
Lineup coverage
Player-stat coverage
Player-value coverage
External consensus coverage
Unmatched teams
Unmatched players
Stale data warnings

This view should make it obvious whether the model is trustworthy for a specific tournament.

⸻

View 5: Team Detail

Route:

/teams/{team_id}

Purpose:

Give a full team scouting and prediction profile.

Tabs:

Overview
Squad
Lineups
Chemistry
Matches
Model Results
Tournament Context

Overview tab

Show:

Team rating
Attack rating
Defense rating
Recent form adjustment
Home/away split
Current tournament position
Average model confidence
Recent model accuracy
Data freshness

Cards:

Team Strength
Attack Profile
Defense Profile
Lineup Stability
Chemistry
Upcoming Matches

Squad tab

Table columns:

Player
Position
Age
Squad status
Market-value score
Player rating
Goal-threat score
Minutes share
Start probability
Recent pattern score
Chemistry score
Model impact

Sort by:

Highest rating
Highest goal threat
Highest model impact
Most important absence
Lowest chemistry
Most minutes

Lineups tab

Show:

Most common XI
Expected next XI
Formation history
Formation stability
Rotation index
Bench strength
Missing-value estimate

Chemistry tab

Show:

Co-start matrix
Central spine score
Left-side chemistry
Right-side chemistry
Defensive unit chemistry
Midfield unit chemistry
Attacking unit chemistry
Best player links
Weakest player links

Matches tab

Show:

Upcoming matches
Previous matches
Prediction history
Result history
Probability movement over time

Model Results tab

Show:

Model performance when predicting this team
Home match calibration
Away match calibration
Favorite/underdog performance
Draw prediction quality
Common error patterns

Example summary:

The model has been overconfident on this team away from home.
The team’s draw probability has been underpredicted in low-total matches.
Lineup uncertainty caused the largest recent prediction shifts.

⸻

View 6: Player Detail

Route:

/players/{player_id}

Purpose:

Explain how an individual player changes team predictions.

Tabs:

Overview
Performance
Role
Chemistry
Match Impact
Pattern Detection

Overview

Show:

Player rating
Position
Team
Expected starter probability
Market-value score
Goal-threat score
Recent pattern score
Chemistry score
Model impact score

Performance

Show:

Minutes
Starts
Goals
Assists
Shots
xG if available
Position-adjusted performance
Recent trend

Role

Show:

Primary position
Secondary positions
Formation fit
Out-of-position risk
Replacement options

Chemistry

Show:

Best co-start partners
Weakest co-start links
Side/zone relationships
Central spine participation

Match Impact

For upcoming matches:

Expected impact if starting
Expected impact if absent
Opponent matchup rating
Team probability change with/without player

Pattern Detection

This is where your “only use past performance when it relates to a pattern” requirement lives.

Show:

Pattern detected?
Pattern type
Confidence
Matches supporting pattern
Model effect
Excluded noise events

Example pattern types:

Consistent high minutes
Repeated goal involvement
Strong home/away split
Position change
Role change under current coach
Chemistry with specific teammate
Weakness against pressing teams
Strong effect in specific formation

Avoid treating one-off events as a trend. The UI should clearly mark:

Pattern: confirmed
Pattern: weak
Pattern: ignored as isolated event

⸻

View 7: Reports and Summaries

Route:

/reports

Purpose:

Summarize model performance and football results in plain language.

Reports:

Daily Prediction Summary
Matchday Review
Tournament Review
Team Model Report
Calibration Report
Data Quality Report
Model Version Comparison

Daily Prediction Summary

Include:

Upcoming matches
Highest confidence predictions
Closest matches
Highest draw probabilities
Largest probability shifts
Lineup-sensitive matches
Data warnings

Matchday Review

After results:

Predictions scored
Best calls
Worst calls
Calibration movement
Draw performance
Favorite performance
Team rating changes
Player impact changes

Calibration Report

Show:

Overall calibration
Home-win calibration
Draw calibration
Away-win calibration
Confidence bucket performance
Probability assigned to actual outcomes
Rolling log loss
Rolling Brier score

⸻

View 8: Data Health / Admin

Route:

/data-health

Purpose:

Make the service operationally reliable.

Sections:

Source status
Last successful sync
Failed syncs
Missing fixtures
Missing results
Missing lineups
Unmatched teams
Unmatched players
Duplicate matches
Stale ratings
Prediction jobs
Calibration jobs

This page is important because sports models often fail because of data problems, not because of the algorithm.

⸻

11. Frontend design system

Use a clean analytics layout.

Core components

ProbabilityBar
PredictionCard
ConfidenceBadge
CalibrationBadge
ModelVersionBadge
DataFreshnessBadge
FeatureImpactCard
ComponentBreakdown
SortableModelTable
MatchupGrid
LineupPitch
ChemistryMatrix
TournamentBracket
StandingsTable
ModelMetricCard
PostMatchScoreCard

Probability display rules

Always show all three probabilities:

Home 44%
Draw 29%
Away 27%

Never show only the top prediction. Soccer draws matter too much.

Confidence display

Confidence should not mean “probability of being right.” Use:

High confidence = low entropy + calibrated + enough data
Medium confidence = moderate entropy or some lineup uncertainty
Low confidence = high entropy, missing data, or unstable lineups

Explanation display

Each match should have a concise explanation:

Prediction: Home win, medium confidence.
Main drivers:
1. Home Elo advantage.
2. Stronger expected attacking XI.
3. Away team has low central-spine continuity.
4. Draw probability remains high because projected goal total is low.

Then provide detailed cards for users who want depth.

⸻

12. Frontend page routes

Recommended route map:

/
  Executive Overview
/matches
  Match prediction table
/matches/[matchId]
  Match detail
/tournaments
  Tournament list
/tournaments/[competitionId]
  Tournament stage view
/tournaments/[competitionId]/matches
  Tournament match table
/tournaments/[competitionId]/teams
  Tournament team comparison
/teams
  Team list
/teams/[teamId]
  Team detail
/players
  Player model-impact table
/players/[playerId]
  Player detail
/model
  Model explorer
/model/runs
  Model run history
/model/performance
  Model performance dashboard
/model/calibration
  Calibration dashboard
/reports
  Summary reports
/data-health
  Data operations dashboard

⸻

13. Frontend sorting and filtering requirements

Global filters

Put these in the top bar:

Competition
Season
Stage
Date range
Team
Model version
Prediction status

Match table filters

Upcoming / completed
Home team
Away team
Tournament
Stage
Predicted class
Confidence
Lineup certainty
Probability range
External consensus gap
Data quality

Player table filters

Team
Position
Tournament
Starter probability
Minimum player rating
Minimum model impact
Pattern detected
High chemistry
Low chemistry

Tournament table filters

Country
Competition type
Season
Stage
Model version
Data completeness

The frontend should preserve filters in the URL query string:

/model?competition=PL&stage=matchday-12&sort=confidence_desc

That makes views shareable and reproducible.

⸻

14. View-model contracts

The backend should not make the frontend assemble complex prediction data manually. Create dedicated response shapes.

Match row view model

{
  "match_id": "m_123",
  "kickoff_at": "2026-08-15T19:00:00Z",
  "competition": "Premier League",
  "stage": "Matchday 1",
  "home_team": {
    "id": "t_home",
    "name": "Home FC"
  },
  "away_team": {
    "id": "t_away",
    "name": "Away FC"
  },
  "prediction": {
    "p_home": 0.46,
    "p_draw": 0.27,
    "p_away": 0.27,
    "predicted_class": "H",
    "confidence": "medium",
    "entropy": 1.06,
    "is_calibrated": true
  },
  "model_context": {
    "model_version": "wdl_v0.4.2",
    "calibration_version": "cal_2026_08_10",
    "predicted_at": "2026-08-14T21:00:00Z"
  },
  "drivers": {
    "elo_diff": 72,
    "xi_value_diff": 0.18,
    "chemistry_diff": 0.07,
    "matchup_diff": 0.04,
    "lineup_certainty": 0.81,
    "external_consensus_gap": 0.05
  },
  "status": "scheduled"
}

Match detail view model

{
  "match": {},
  "prediction_summary": {},
  "probability_history": [],
  "components": [],
  "lineups": {},
  "player_impacts": [],
  "chemistry": {},
  "matchups": {},
  "tournament_context": {},
  "model_audit": {},
  "post_match_review": null
}

Team summary view model

{
  "team": {},
  "ratings": {
    "overall": 1720,
    "attack": 1.24,
    "defense": 0.91,
    "recent_form": 0.04
  },
  "lineup": {
    "stability": 0.76,
    "expected_xi_value": 0.68,
    "rotation_risk": 0.22
  },
  "chemistry": {
    "overall": 0.73,
    "defense": 0.79,
    "midfield": 0.71,
    "attack": 0.69,
    "central_spine": 0.81
  },
  "model_results": {
    "matches_predicted": 38,
    "log_loss": 0.94,
    "brier": 0.58,
    "calibration_note": "Slightly overconfident away"
  }
}

⸻

15. Operational frontend priorities

Priority 1: Fast model table

The first frontend deliverable should be:

/model → Matches tab

It must support:

Server-side sorting
Server-side filtering
Pagination
Clickable match rows
Probability columns
Confidence badges
Data-quality badges
Model version display

This becomes the central operating screen.

Priority 2: Match detail

Second deliverable:

/matches/[matchId]

It must explain the prediction with:

Probabilities
Components
Lineups
Chemistry
Matchup
Tournament context
Model audit

Priority 3: Tournament stage

Third deliverable:

/tournaments/[competitionId]

It must show:

Stage state
Standings/bracket
Upcoming predictions
Completed prediction results
Tournament-specific model performance

Priority 4: Team detail

Fourth deliverable:

/teams/[teamId]

It must show:

Ratings
Squad
Lineup stability
Chemistry
Upcoming predictions
Team-specific model performance

Priority 5: Reports

Fifth deliverable:

/reports

It turns raw model output into readable summaries.

⸻

16. Product behavior by user workflow

Workflow A: Analyze an upcoming match

1. User opens Model Explorer.
2. Filters by tournament and date.
3. Sorts by confidence, draw probability, or matchup gap.
4. Opens a match.
5. Reviews prediction components.
6. Checks lineups and player impacts.
7. Reads model explanation.
8. Saves or exports match summary.

Workflow B: Review a tournament round

1. User opens Tournament Stage.
2. Selects current round/matchday.
3. Sees all predictions.
4. Sorts by confidence or probability shift.
5. Checks standings/bracket implications.
6. Opens high-impact matches.

Workflow C: Inspect a team

1. User opens Team Detail.
2. Reviews rating, form, lineup stability.
3. Opens Squad tab.
4. Sorts players by model impact.
5. Opens Chemistry tab.
6. Checks upcoming match predictions.

Workflow D: Evaluate model quality

1. User opens Reports or Model Performance.
2. Checks rolling log loss and Brier score.
3. Reviews calibration by Home/Draw/Away.
4. Checks worst predictions.
5. Opens post-match detail to inspect failure reason.

⸻

17. Model result summaries

Every prediction should generate two summaries:

Technical summary

For advanced users:

Home probability increased by 5.2 percentage points after lineup adjustment.
The largest components were Elo baseline, attacking XI value, and central-spine chemistry.
Draw probability remained elevated because projected goal total was low.

Executive summary

For general users:

The model slightly favors Home FC. The main reasons are stronger team rating, better expected attacking lineup, and higher chemistry through midfield. The prediction is only medium confidence because the away team’s defensive matchup keeps draw probability high.

This summary should be generated from structured component data, not from a free-form model hallucination.

⸻

18. Model performance dashboard

Route:

/model/performance

Sections:

Overall Performance
By Tournament
By Team
By Prediction Class
By Confidence Bucket
By Model Version
Recent Drift
Worst Errors
Best Calls

Charts/tables:

Rolling log loss
Rolling Brier score
Calibration curve
Home/draw/away calibration
Accuracy by confidence bucket
Prediction distribution
Result distribution
Model-vs-baseline comparison

Important breakdowns:

Home predictions
Draw predictions
Away predictions
Favorites
Underdogs
High-confidence predictions
Low-confidence predictions
Matches with confirmed lineups
Matches with expected lineups
Matches with missing data

This is how you prevent the model from becoming a black box.

⸻

19. Data Health dashboard

Route:

/data-health

Minimum checks:

Source freshness
Fixture sync status
Result sync status
Lineup sync status
Player-value sync status
Elo sync status
Unmatched teams
Unmatched players
Duplicate matches
Missing predictions
Failed model runs
Failed calibration runs

Display status as:

Healthy
Warning
Broken
Stale

A model prediction should show a warning badge if:

lineup data is missing
player mapping is incomplete
competition has low historical coverage
team has too few recent matches
external consensus is unavailable while consensus benchmarking is enabled
calibration sample is small

⸻

20. Deployment plan

MVP deployment

Use one machine:

Docker Compose
  frontend
  backend
  postgres
  redis
  celery-worker
  celery-beat

Directory structure

soccer-predictor/
  apps/
    web/
      app/
      components/
      lib/
      hooks/
      types/
    api/
      backend/
      migrations/
      tests/
  packages/
    shared-types/
  data/
    raw/
    processed/
    artifacts/
  docker-compose.yml
  .env.example

Environment variables

DATABASE_URL
REDIS_URL
API_BASE_URL
FOOTBALL_DATA_API_KEY
CONSENSUS_FEED_ENABLED=false
MODEL_ARTIFACT_PATH
APP_ENV

Keep external consensus disabled by default.

⸻

21. Build sequence and acceptance gates

Build in thin, working slices. Each step should leave the app runnable and the
main data contracts testable.

Step 0: Scaffold and demo seed mode

Deliver:

Docker Compose services
Next.js app shell
FastAPI health endpoint
Postgres migrations
Redis/Celery wiring
Seed data loader for a small public/demo fixture set

Acceptance:

`docker compose up --build` starts the stack.
The web app can call the API health endpoint.
The seed loader creates competitions, teams, matches, and empty prediction slots.
No page depends on invisible hard-coded data unless it is explicitly marked as demo seed data.

Step 1: Normalized data + match table

Deliver:

Database schema
Fixture/result ingestion
Entity mapping
Basic match list API
/model Matches tab with rows, filters, sorting, and pagination

Acceptance:

Completed matches produce `target_wdl`.
Future fixtures have null target.
Team and competition IDs are stable across source adapters.
The frontend match table is populated through FastAPI view models.

Step 2: Prediction snapshots

Deliver:

Elo model wrapper
Poisson model wrapper
Basic W-D-L probabilities
`prediction_runs`, `match_predictions`, and `prediction_components`
/matches/[id] probability summary

Acceptance:

Every prediction emits `p_home`, `p_draw`, and `p_away`.
Probabilities sum to 1.0 within tolerance.
Neutral-site fixtures do not receive default home advantage.
Prediction snapshots are immutable after kickoff.
Match detail can explain at least Elo and score-model components; calibration
metadata can be marked uncalibrated until Step 3.

Step 3: Calibration + performance

Deliver:

Rolling calibrator
Post-match scoring
/model/performance page
/model/calibration page
/reports page v1

Acceptance:

Post-match jobs compute log loss, multiclass Brier, and ranked probability score.
Calibration reports separate home, draw, and away outcomes.
Performance pages compare the active model against at least Elo-only and Poisson-only baselines.
The app can identify best calls, worst calls, and calibration warnings.

Step 4: Player and lineup layer

Deliver:

Player table
Squad table
Expected XI
XI value features
Player impact view
Lineup section on match detail

Acceptance:

Expected XI generation returns legal lineups.
Missing player data produces explicit missingness flags.
Lineup status is visible as unavailable, expected, or confirmed.
Player impact appears in match detail only when the underlying feature data is available.

Step 5: Chemistry and matchup layer

Deliver:

Co-start graph
Chemistry scores
Zone matchup features
Team chemistry tab
Match chemistry/matchup section

Acceptance:

Chemistry and matchup features are versioned and stored with the prediction snapshot.
The Match Detail explanation can show which zones or relationships moved the probability.
Feature-group ablation is available before making this layer part of the default model.

Step 6: Tournament intelligence

Deliver:

Tournament stage view
Standings/bracket
Stage pressure
Tournament-specific model metrics

Acceptance:

Tournament pages show upcoming predictions, completed results, and stage context.
Tournament-specific performance metrics are computed from stored prediction snapshots.
Stage-pressure features are shown as explanatory context, not hidden magic inputs.

⸻

22. Final recommended product shape

The service should be built as:

Backend:
  FastAPI API
  PostgreSQL database
  Redis + Celery workers
  Python model package
  Scheduled ingestion and prediction jobs
  Immutable prediction snapshots
  Rolling calibration updates
Frontend:
  Next.js + TypeScript
  shadcn/ui components
  TanStack Table for sortable model tables
  Recharts for performance/probability charts
  Match, player, team, tournament, and model explorer views
Core product screens:
  1. Executive Overview
  2. Model Explorer
  3. Match Detail
  4. Tournament Stage
  5. Team Detail
  6. Player Detail
  7. Reports
  8. Data Health

The most important frontend principle is:

Every probability must be explainable by match, player, team, tournament, model version, and calibration version.

That gives you a product that is useful for research, model development, football analysis, and operational monitoring without needing heavy compute or proprietary data.
