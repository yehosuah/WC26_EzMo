# Stage 4 Player And Lineup Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add no-leakage player, squad, expected XI, XI value, lineup certainty, player-impact, API, and frontend support for Stage 4.

**Architecture:** Persist normalized player/membership/value/stat/lineup contracts in SQLAlchemy and Alembic, then build immutable lineup feature snapshots alongside prediction snapshots. FastAPI serves frontend-ready view models from stored snapshots; the Next.js app renders lineup/player surfaces using the existing utilitarian dashboard design.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Pydantic, pytest, Next.js App Router, React, TypeScript, Vitest.

---

### Task 1: Add Player Persistence Contracts

**Files:**
- Modify: `apps/api/app/models.py`
- Create: `apps/api/alembic/versions/0004_stage4_player_lineups.py`
- Modify: `apps/api/app/ingestion/normalizer.py`
- Modify: `apps/api/app/ingestion/demo_data.py`
- Modify: `apps/api/app/ingestion/seed_demo.py`

- [ ] **Step 1: Add database models**

Add `Player`, `TeamMembership`, `PlayerValue`, `PlayerMatchStat`, `Lineup`, `LineupPlayer`, and `LineupFeatureSnapshot`. Use explicit `as_of_date` fields on values, stats, memberships, and lineups. Allow `Lineup.as_of_date` to be nullable so confirmed lineups without publish timestamps can be represented and rejected.

- [ ] **Step 2: Add Alembic migration**

Create the same tables and indexes in `0004_stage4_player_lineups.py`, with `down_revision = "0003_stage3"`.

- [ ] **Step 3: Add normalizer helpers**

Add deterministic upsert functions:

```python
def upsert_player(db: Session, payload: dict[str, object]) -> Player: ...
def upsert_team_membership(db: Session, payload: dict[str, object]) -> TeamMembership: ...
def upsert_player_value(db: Session, payload: dict[str, object]) -> PlayerValue: ...
def upsert_player_match_stat(db: Session, payload: dict[str, object]) -> PlayerMatchStat: ...
def upsert_lineup(db: Session, payload: dict[str, object]) -> Lineup: ...
def upsert_lineup_player(db: Session, payload: dict[str, object]) -> LineupPlayer: ...
```

- [ ] **Step 4: Seed demo player data**

Add enough demo players, active memberships, market values, and historical player match stats for all demo national teams to generate expected XIs. Intentionally omit a few player values and recent-minute rows so warning paths are visible.

### Task 2: TDD The Leakage-Sensitive Lineup Builder

**Files:**
- Create: `apps/api/tests/test_lineup_features.py`
- Create: `apps/api/app/features/__init__.py`
- Create: `apps/api/app/features/lineups.py`

- [ ] **Step 1: Write failing tests**

Cover:
- Expected XI returns exactly 11 starters when enough eligible players exist.
- Expected XI is deterministic under player ordering changes.
- Confirmed lineups after prediction time are rejected.
- Player values use the latest `as_of_date <= prediction_time_utc`.
- Missing player values emit explicit missingness flags.
- Lineup features do not include future player-stat rows.

- [ ] **Step 2: Run red tests**

Run: `cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_lineup_features.py -q`

Expected: FAIL because `app.features.lineups` does not exist yet.

- [ ] **Step 3: Implement minimal feature builder**

Implement deterministic helpers:
- `position_group_for`
- `latest_player_values`
- `build_team_lineup`
- `build_match_lineup_snapshot`
- `select_expected_xi`

Use start score:

```text
0.45 * started_last_match
+ 0.25 * starts_last_5 / 5
+ 0.20 * minutes_last_5 / 450
+ 0.10 * season_minutes_share
```

Support formations `4-3-3`, `4-2-3-1`, `4-4-2`, `3-4-3`, `3-5-2`, and `5-3-2`.

- [ ] **Step 4: Run green tests**

Run the same pytest command and fix until it passes.

### Task 3: Persist Lineup Snapshots With Prediction Snapshots

**Files:**
- Modify: `apps/api/app/predictions/service.py`
- Modify: `apps/api/tests/test_prediction_service.py`
- Modify: `apps/api/tests/test_predictions_api.py`

- [ ] **Step 1: Write/update failing tests**

Assert each pre-match prediction has one `LineupFeatureSnapshot`, probabilities remain valid, existing Elo/Poisson/blend components still exist, and the snapshot includes all required Stage 4 feature names.

- [ ] **Step 2: Run red tests**

Run: `cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_prediction_service.py tests/test_predictions_api.py -q`

- [ ] **Step 3: Attach snapshots in prediction service**

Call `build_match_lineup_snapshot` from `store_match_prediction` after the immutable prediction id is known. Do not change `p_home`, `p_draw`, or `p_away`.

- [ ] **Step 4: Run green tests**

Run the same pytest command and fix until it passes.

### Task 4: Extend API View Models And Routes

**Files:**
- Modify: `apps/api/app/schemas.py`
- Modify: `apps/api/app/api/matches.py`
- Create: `apps/api/app/api/players.py`
- Modify: `apps/api/app/main.py`
- Modify: `apps/api/tests/test_matches_api.py`
- Create: `apps/api/tests/test_players_api.py`

- [ ] **Step 1: Write failing API tests**

Assert `/api/matches/{match_id}` returns `lineup.status`, team sections, features, warnings, and player impacts. Assert `/api/players`, `/api/players/{player_id}`, and `/api/teams/{team_id}/squad` return frontend-ready player/squad view models.

- [ ] **Step 2: Run red tests**

Run: `cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_matches_api.py tests/test_players_api.py -q`

- [ ] **Step 3: Implement schemas and routes**

Use stored lineup snapshot JSON for match detail. Keep unavailable snapshots explicit with `status: "unavailable"` and a `lineup_snapshot_missing` warning. Add paginated players and team squad endpoints.

- [ ] **Step 4: Run green tests**

Run the same pytest command and fix until it passes.

### Task 5: Build Match Detail And Player Frontend

**Files:**
- Modify: `apps/web/lib/api.ts`
- Modify: `apps/web/components/match-detail-view.tsx`
- Create: `apps/web/components/players-view.tsx`
- Create: `apps/web/components/player-detail-view.tsx`
- Create: `apps/web/app/players/page.tsx`
- Create: `apps/web/app/players/[playerId]/page.tsx`
- Modify: `apps/web/app/layout.tsx`
- Modify: `apps/web/app/globals.css`
- Modify: `apps/web/test/match-detail-view.test.tsx`
- Create: `apps/web/test/players-view.test.tsx`

- [ ] **Step 1: Write failing Vitest coverage**

Assert match detail renders lineup status, XI value features, warnings, starters, and player impact rows. Assert `/players` data renders in the player table.

- [ ] **Step 2: Run red tests**

Run: `cd apps/web && npm test -- --run test/match-detail-view.test.tsx test/players-view.test.tsx`

- [ ] **Step 3: Implement TypeScript API types and components**

Render required statuses `unavailable`, `expected`, and `confirmed`. Keep the UI table-based and dense, matching the existing model cockpit style. Do not add betting/action language or chemistry/matchup scoring.

- [ ] **Step 4: Run green tests**

Run the same Vitest command and fix until it passes.

### Task 6: Verification And Smoke Checks

**Files:**
- No committed QA artifacts.

- [ ] **Step 1: Run backend tests**

Run: `cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest -q`

- [ ] **Step 2: Run frontend tests and typecheck**

Run:
- `cd apps/web && npm test -- --run`
- `cd apps/web && npm run typecheck`

- [ ] **Step 3: Run Docker build smoke**

Run: `docker compose up --build` and confirm API/web start, seed data loads, and predictions still include valid `p_home`, `p_draw`, and `p_away`.

- [ ] **Step 4: Browser verification**

Use the Browser plugin to inspect:
- `http://localhost:3000/matches/{scheduled_match_id}`
- `http://localhost:3000/players`
- `http://localhost:3000/players/{player_id}`

Check page identity, non-blank rendering, console health, screenshots, and one interaction path.

### Self-Review Checklist

- [ ] Player/value/stat/lineup rows use `as_of_date <= prediction_time_utc`.
- [ ] Confirmed lineups after prediction time or without publish timestamps are rejected unless a future retrospective mode is explicitly added.
- [ ] Missing player values and recent minutes emit warning/missingness flags.
- [ ] Prediction snapshots remain immutable after kickoff.
- [ ] No chemistry, matchup, betting, odds, staking, or action recommendation language is added.
