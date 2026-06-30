# WC26 Prediction Cockpit PRD v2

Date: 2026-06-22

Owner: WC26 project

Status: Current-state PRD and gap tracker

## 1. Executive Verdict

WC26 Prediction Cockpit has moved past the original PRD v2 critique. The project is now a real local prediction operations product with a FastAPI backend, Next.js operator UI, Dockerized API/web/Postgres/Redis/Celery stack, normalized World Cup 2026 data, prediction snapshots, calibration/performance surfaces, current-prediction guardrails, source-health/readiness APIs, player availability scaffolding, tournament views, and finance-grade publication evidence endpoints.

The new reality is better than the 2026-06-19 state, but it is still not publish-grade. The product can show a sophisticated internal command center. It still cannot honestly claim caveat-free trusted World Cup predictions until the live provider layer, official lineup/availability coverage, calibration publication path, model promotion evidence, and operational readiness gates are consistently green.

The v2 goal remains:

Build a professional World Cup 2026 prediction intelligence platform that gives analysts calibrated, explainable, and operationally trustworthy pre-match probabilities.

The platform must answer four questions for every match:

1. What do we think will happen?
2. Why do we think that?
3. How much should we trust this prediction right now?
4. What data or model condition would change the answer before kickoff?

## 2. Product Reality As Of 2026-06-22

### 2.1 Implemented

The project now has these major pieces in place:

- Dockerized local stack: API, web, Postgres, Redis, Celery worker, and Celery beat.
- FastAPI application with route modules for matches, teams, players, reports, jobs, model, tournaments, data health, availability, ops readiness, current predictions, model promotion, and publication evidence.
- Next.js web app with pages for overview, matches, match detail, teams, team detail, players, player detail, model command center, model runs, model performance, calibration, reports, data health, jobs, tournaments, and tournament detail.
- Alembic-backed SQLAlchemy schema covering competitions, seasons, teams, players, memberships, matches, predictions, prediction components, lineup features, match features, calibrations, model metrics, model alerts, tournament state, ratings, stats, standings, chemistry, consensus, source sync runs, job runs, data quality issues, model artifacts, and player availability snapshots.
- Deterministic World Cup 2026 seeding from checked-in Stage 7/OpenFootball-style data, including the current 104-match tournament schedule.
- Historical national-team and club/international Stage 7 data stored under `data/raw/stage7` and normalized interim parquet outputs under `data/interim/stage7`.
- Prediction service with Elo, Poisson, draw calibration helpers, calibrated probability publication behavior, components, uncertainty labels, and snapshot persistence.
- Rolling calibration and model evaluation support in `packages/wc26-model`.
- Training/evaluation/promotion scripts for candidate models and artifacts.
- Celery job wiring for ingestion, lineup refresh, prediction runs, scoring, recalibration, model monitoring, feature blending, backfills, and tournament state work.
- Job history persistence and jobs API/UI.
- Source sync tracking and source-health readiness metadata.
- `/api/ops/readiness` for operator readiness distinct from HTTP liveness.
- `/api/sources/health` and `/api/data-health` for data/source visibility.
- `/api/predictions/current` that returns one visible current row per match/type and reports hidden duplicates.
- Postgres partial unique index for current predictions by `(match_id, prediction_type)` excluding historical backtests.
- Duplicate current-prediction cleanup during readiness checks.
- `/api/matches/{match_id}/availability` for player availability/readiness, including official-starter evidence, proxy expected-XI evidence, and blocking missing-snapshot states.
- `player_availability_snapshots` schema and migration.
- `/api/model/promotion-gates` with gates for active-vs-Elo lift, catastrophic metric quarantine, calibration currency, segment regressions, promoted artifacts, audit pack, memo, source lineage, thesis, risk register, and catalysts.
- LightGBM quarantine helper for catastrophic model metric outliers.
- Publication evidence layer:
  - `/api/publications/{run_id}/memo`
  - `/api/publications/{run_id}/audit-pack`
  - `/api/matches/{match_id}/source-lineage`
  - `/api/model/thesis-tracker`
  - `/api/tournaments/{tournament_id}/catalysts`
  - `/api/risk/register`
  - `/api/publication-evidence/generate`
- Publication evidence generator that writes memo, audit pack, risk register, tournament catalysts, and artifact evidence metadata.
- Frontend model command center and data-health surfaces that expose readiness, caveats, calibration mismatch, model-vs-baseline concerns, and uncertainty messaging.
- Tournament UI components for header, detail, stage, standings, bracket, matches, model summary, and data quality.
- Broad backend and frontend test coverage for API routes, prediction logic, calibration, jobs, tournaments, player availability, publication evidence, model promotion gates, and UI components.

### 2.2 Partially Implemented

These pieces exist but are not complete enough to treat as publish-grade:

- Current prediction discipline exists, but publication scope is still hard-coded as `default` because storage does not yet model publication scope.
- Postgres current-prediction uniqueness exists, but SQLite/test behavior relies on service cleanup and endpoint selection rather than the same partial-index enforcement.
- Source health exists, but many providers are still metadata-only, disabled, missing API keys, or public/demo integrations.
- `/api/ops/readiness` exists, but it can still return blocked because live state depends on duplicates, stale jobs, calibration mismatch, and source health.
- Player availability schema and endpoint exist, but the project does not yet have a robust live injury/suspension/availability provider.
- Official lineup handling exists for covered bundled FIFA match-centre style rows, but `lineup_sync` is not a reliable live provider with a 45-minute pre-kickoff SLA.
- Publication memo, audit pack, thesis tracker, catalyst calendar, and risk register APIs exist, but the artifacts are generated from current metadata rather than a fully governed human-approved workflow.
- Model promotion gates are implemented, but they are expected to block until required evidence, segment metrics, artifact lineage, and baseline lift are actually present.
- Tournament state tables and UI exist, but live tournament reconciliation and source conflict resolution are still limited.
- Training and model artifact code exists, but the active product still needs stronger proof that advanced models beat simple baselines under walk-forward evaluation.
- Weather/venue context is represented only through limited venue/travel-style features, not live weather, WBGT, roof/pitch state, or recovery-base context.
- The UI has trust and readiness surfaces, but not every screen has inherited the full operator-first product language.

### 2.3 Still Missing

These are the remaining product blockers:

- Primary paid/live provider for fixtures, results, official lineups, formations, injuries, suspensions, events, and player/team statistics.
- Secondary provider for fallback and reconciliation.
- Immutable raw provider event lake with checksums, provider event IDs, parser versions, received timestamps, provider timestamps, normalized entity links, and reconciliation status.
- True provider retry/backoff/circuit-breaker layer with health windows and over-poll protection.
- Explicit publication scope in the prediction schema and uniqueness invariant.
- A fully automated, auditable path from latest eligible calibration to current prediction publication.
- Classwise and segment calibration reporting, including draw-specific reliability.
- Promotion-ready walk-forward evaluation proving the active model beats Elo, scoreline, and any available consensus benchmark.
- Real player identity resolution across providers.
- Live player availability feed and point-in-time injury/suspension snapshots.
- Measured expected-lineup model with starter-probability accuracy, not only inferred/proxy XIs.
- Official lineup SLA: available for covered matches by 45 minutes before kickoff.
- Market/external consensus layer where legally and product-wise appropriate.
- Weather/WBGT/venue-condition provider.
- Queue split by workload, task-level retry/backoff policy, dead-letter handling, beat singleton protection, and resource limits.
- Operator runbooks for stale jobs, provider degradation, calibration mismatch, model underperformance, and publication block/degrade decisions.
- Full UI coverage for memo, audit pack, thesis tracker, catalyst calendar, source lineage, and risk register.
- Human ownership model for blockers, caveats, due dates, and accepted risks.

## 3. Current Product Architecture

### 3.1 Backend

The backend is a FastAPI application in `apps/api/app`.

Implemented route groups:

- `/api/matches`
- `/api/teams`
- `/api/players`
- `/api/reports`
- `/api/jobs`
- `/api/model/*`
- `/api/tournaments/*`
- `/api/data-health`
- `/api/sources/health`
- `/api/matches/{match_id}/availability`
- `/api/ops/readiness`
- `/api/predictions/current`
- `/api/model/promotion-gates`
- `/api/publications/{run_id}/memo`
- `/api/publications/{run_id}/audit-pack`
- `/api/matches/{match_id}/source-lineage`
- `/api/model/thesis-tracker`
- `/api/tournaments/{tournament_id}/catalysts`
- `/api/risk/register`
- `/api/publication-evidence/generate`

The HTTP `/health` endpoint remains simple liveness only. Operational readiness is intentionally separate at `/api/ops/readiness`.

### 3.2 Data And State

Implemented data layers include:

- Canonical tournament, team, player, match, lineup, prediction, calibration, metric, source sync, job, data-quality, artifact, and tournament-state tables.
- Stage 7 raw/interim data for historical training and World Cup fixture seed data.
- Alembic migrations through player availability snapshots and prediction current guardrails.
- Source sync and job history tables for operator audit.

Important current limitation:

The project has many normalized tables, but not yet a true immutable raw provider observation lake. Checked-in and generated data can support internal demos and model development, but not live publish-grade truth management.

### 3.3 Model Stack

Implemented components include:

- Elo rating logic.
- Poisson scoreline logic.
- Probability normalization and calibration helpers.
- Draw calibration helper.
- Prediction component storage.
- Lineup, chemistry, matchup, and player-value feature modules.
- Rolling calibration support.
- Candidate training/evaluation/promotion scripts.
- Model artifact table.
- Promotion gates and LightGBM quarantine.

Current model stance:

Baselines must remain first-class competitors. Advanced model names do not matter unless walk-forward evidence shows lift versus Elo and other conservative baselines. The product should continue blocking or caveating promotion when active models underperform.

### 3.4 Frontend

The web app now presents more than a generic dashboard. It has operator surfaces for:

- Match slate and match details.
- Team and player detail.
- Model command center.
- Model runs, calibration, and performance.
- Reports.
- Jobs.
- Data health.
- Tournament overview and tournament detail.

Required frontend direction:

The command center should remain the anchor product surface. It should prioritize current World Cup 2026 prediction readiness, not generic historical analytics. Every user-facing probability should be accompanied by readiness, calibration/source/lineup caveats, and an explanation of what would change the prediction.

## 4. Product Principles

1. Baselines are competitors, not decorations.
2. No probability without lineage.
3. No confidence badge without calibration and data health.
4. Expected lineups are not confirmed lineups.
5. Freshness is a product feature.
6. Every model promotion must survive walk-forward evaluation.
7. Uncertainty should be explained, not hidden.
8. The operator should know when the system is not trustworthy.
9. Every material prediction change needs an evidence trail, owner, and falsifier.

## 5. Readiness Model

Prediction and model surfaces should use these readiness labels consistently:

- `ready_to_publish`: passes source, model, calibration, uniqueness, evidence, and publication gates.
- `publish_with_caveats`: usable, but caveats must be visible and owned.
- `screen_grade`: internal/demo monitoring only; no public confidence language.
- `blocked`: do not publish as an active trusted prediction.

No prediction may be called trusted when any of these are true:

- Current prediction duplicates exist for the relevant publication scope.
- Current run uses stale or mismatched calibration.
- Required source health is degraded.
- Official lineup/availability evidence is missing for a match where it is required.
- Active model fails promotion gates or underperforms the baseline without a visible caveat.
- Publication memo or audit pack is missing for the publication run.

## 6. Evidence Labels Required Everywhere

Every material claim in UI/API/reporting should carry one of these labels:

- `official_tournament_fact`
- `provider_fact`
- `derived_calculation`
- `model_output`
- `analyst_judgment`
- `assumption`
- `disputed_or_conflicting`

This is partially implemented in the publication evidence layer. The next step is to make these labels visible throughout match detail, current predictions, reports, and tournament operations.

## 7. Operating Artifacts

### 7.1 Implemented Artifacts

The following artifacts now have API support:

- `model_publication_memo`
- `prediction_audit_pack`
- `match_source_lineage`
- `model_thesis_tracker`
- `tournament_catalyst_calendar`
- `prediction_risk_register`

### 7.2 Remaining Artifact Work

The artifacts need:

- Durable first-class tables or persisted documents rather than only metadata payloads.
- UI pages or panels.
- Human review and approval workflow.
- Owner/due-date enforcement.
- Accepted-risk handling.
- Links from every current prediction and model promotion decision.
- Exportable audit pack/report format.

## 8. Success Metrics

### 8.1 Data Reliability

- Core provider fetch success rate: at least 99% over rolling 24 hours.
- Result feed freshness: completed match reflected within 2 minutes.
- Fixture changes reflected within 15 minutes of provider update.
- Official lineup coverage: at least 95% of covered World Cup matches by 45 minutes before kickoff.
- Injury/suspension freshness: less than 6 hours old on matchday.
- No source sync run remains `running` or `started` for more than 30 minutes.
- No queued/started/retry job remains stale beyond its TTL.

### 8.2 Prediction Quality

- Active model beats Elo-only on walk-forward log loss by at least 1.5% before promotion.
- Active model does not regress more than 1.0% log loss versus Elo in major segments.
- Multiclass Brier and ranked probability score improve or remain within tolerance.
- Classwise calibration ECE below 0.05, with target below 0.03.
- Draw calibration tracked separately.
- No model with catastrophic metric outliers can be promoted.

### 8.3 Operator Trust

- Exactly one current prediction per match, prediction type, and publication scope.
- Every prediction shows model version, feature version, calibration version, provider freshness, lineup status, warnings, and readiness.
- Calibration mismatch blocks healthy status.
- Source degradation creates visible degraded-state warnings.
- Dashboard best model cannot be a baseline while a worse active model is marketed as healthy.
- 100% of published prediction runs have a memo.
- 100% of model promotions have an audit pack.
- 100% of material caveats have owner, due date, readiness impact, and visible status.
- 100% of active model components have thesis pillars, kill criteria, and action triggers.

## 9. Prioritized Remaining Work

### Phase 0: Stop The Bleeding

Goal: make internal current state honest and non-misleading.

- Add publication scope to prediction storage and enforce uniqueness by `(match_id, prediction_type, publication_scope)`.
- Keep duplicate cleanup, but stop relying on cleanup as the main invariant.
- Ensure latest eligible calibration is used by publication runs or explicitly pinned with a reason.
- Keep `/api/ops/readiness` blocked until duplicate, stale-job, calibration, and source-health checks pass.
- Keep LightGBM/blender quarantine when catastrophic metrics appear.
- Make current prediction caveats visible in every prediction-consuming UI.

### Phase 1: Live Source Foundation

Goal: stop treating public/demo/static data as if it were live truth.

- Choose primary and fallback football data providers.
- Implement provider client base with retry, backoff, validation, request counters, and circuit breaker.
- Store immutable raw provider observations.
- Normalize fixtures, results, lineups, injuries/suspensions, players, teams, and events through source mappings.
- Add source reconciliation and conflict visibility.

### Phase 2: Lineup And Availability Truth

Goal: make lineup and player-impact claims trustworthy.

- Ingest official lineups, bench, formation, player positions, and publish timestamps.
- Ingest injury, suspension, availability, and expected-return snapshots.
- Keep expected lineups separate from official lineups.
- Measure expected-lineup starter accuracy.
- Surface lineup/availability uncertainty directly in match detail and current predictions.

### Phase 3: Model Promotion And Calibration

Goal: prove the model deserves to publish.

- Build walk-forward evaluation jobs with segment-stable metrics.
- Add classwise reliability diagrams and calibration summaries.
- Track draw calibration separately.
- Compare active model against Elo, scoreline, and consensus where available.
- Promote only when gates pass or a human accepts a clearly visible caveat.

### Phase 4: Operator Evidence UI

Goal: turn the new evidence APIs into a usable workflow.

- Add UI panels for publication memo, audit pack, source lineage, thesis tracker, catalysts, and risk register.
- Link evidence artifacts from model command center, match detail, and prediction current rows.
- Add owner/due-date/caveat status editing where appropriate.
- Add exportable publication/audit report.

### Phase 5: Matchday Hardening

Goal: operate reliably during the tournament.

- Split queues by workload.
- Add task-level retries with jitter and max attempts.
- Add dead-letter handling.
- Add beat singleton protection.
- Add resource limits and memory monitoring.
- Add runbooks for provider outage, stale jobs, duplicate predictions, calibration mismatch, and model underperformance.

## 10. Explicit Non-Goals

- Betting advice, staking, or wagering recommendations.
- In-play live win probability as the default v2 target.
- Requiring a deep neural network.
- Multi-tenant auth.
- Silent manual overrides.
- Treating expected lineups as official lineups.
- Treating demo/public-only data as publish-grade truth.

## 11. Current Bottom Line

WC26 Prediction Cockpit now has the shape of a serious prediction operations platform. The important change since the first PRD v2 draft is that many of the guardrails are no longer theoretical: readiness checks, current prediction dedupe, source health, availability, promotion gates, and publication evidence APIs are implemented.

The remaining work is not more dashboard decoration. It is operational trust: live provider truth, official lineup/availability coverage, immutable source lineage, calibration currency, baseline-beating model evidence, and a UI that makes every caveat impossible to miss.
