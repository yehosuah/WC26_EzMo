# Stage 6 Tournament Intelligence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add API-backed tournament intelligence pages that show tournament state, upcoming predictions, completed results, standings/bracket context, tournament-specific snapshot metrics, and data-quality warnings.

**Architecture:** Reuse existing normalized `competitions`, `seasons`, `matches`, `teams`, immutable `match_predictions`, lineup snapshots, and match feature snapshots. Add tournament response models and a focused FastAPI router that derives standings, stage context, data quality, and metrics from stored rows only; add typed Next.js fetchers and dashboard components that render the returned view models without recalculating probabilities.

**Tech Stack:** FastAPI, SQLAlchemy, Pydantic, pytest, Next.js App Router, React Server/Client Components, TypeScript, Vitest, existing CSS dashboard primitives.

---

## File Structure

- `apps/api/app/schemas.py`: add Pydantic response models for tournament summaries, stage state, tournament match rows, standings rows, model summary, and data quality.
- `apps/api/app/api/tournaments.py`: new router for all `/api/tournaments` endpoints and pure-ish helpers for tournament standings, metrics, stage context, and health status.
- `apps/api/app/main.py`: include the tournament router under `/api`.
- `apps/api/tests/test_tournaments_api.py`: API and behavior coverage for list/detail/stage/matches/standings/model-summary/data-quality endpoints.
- `apps/web/lib/api.ts`: add TypeScript API types and fetchers for tournament endpoints.
- `apps/web/components/tournaments/TournamentsOverview.tsx`: `/tournaments` client component that lists tournaments from FastAPI.
- `apps/web/components/tournaments/TournamentDetail.tsx`: `/tournaments/[competitionId]` client component with Stage, Matches, Standings / Bracket, Teams, Model Summary, and Data Quality tabs.
- `apps/web/components/tournaments/TournamentHeader.tsx`: compact summary header for detail route.
- `apps/web/components/tournaments/TournamentStagePanel.tsx`: stage context cards and upcoming/completed stage tables.
- `apps/web/components/tournaments/TournamentMatchesTable.tsx`: API-backed tournament match table showing all three W-D-L probabilities.
- `apps/web/components/tournaments/StandingsTable.tsx`: standings table derived from completed results.
- `apps/web/components/tournaments/TournamentBracket.tsx`: empty/knockout-aware panel when knockout data exists.
- `apps/web/components/tournaments/TournamentModelSummary.tsx`: metric cards plus calibration bars from stored prediction snapshots.
- `apps/web/components/tournaments/TournamentDataQualityPanel.tsx`: health summary and warning list.
- `apps/web/app/tournaments/page.tsx`: App Router page for tournament list.
- `apps/web/app/tournaments/[competitionId]/page.tsx`: App Router detail page.
- `apps/web/app/layout.tsx`: add `Tournaments` navigation link.
- `apps/web/app/globals.css`: add focused tournament layout, tab, table, card, chart, and mobile rules.
- `apps/web/test/tournaments-view.test.tsx`: Vitest coverage for API-backed route rendering and tab content.

No migration is planned for Stage 6 because existing models already store competitions, seasons, match stage/round, results, predictions, scores, lineup snapshots, and feature snapshots. Add a migration only if implementation discovers a required persistent entity that cannot be derived from current normalized rows.

---

### Task 1: Backend Tournament Response Models

**Files:**
- Modify: `apps/api/app/schemas.py`
- Test: `apps/api/tests/test_tournaments_api.py`

- [ ] **Step 1: Write failing schema/API tests**

Add tests that seed demo data, run prediction snapshots at `2026-06-10T12:00:00Z`, score at least one completed prediction, then assert response shape and metadata preservation.

```python
def test_tournament_model_summary_preserves_snapshot_versions(client, db_session):
    seed_tournament_predictions(db_session)

    response = client.get("/api/tournaments/comp_demo_wc26/model-summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["competition"]["id"] == "comp_demo_wc26"
    assert payload["matches_predicted"] == 3
    assert payload["upcoming_matches"] == 3
    assert payload["completed_matches"] == 3
    assert payload["model_versions"] == ["wdl_snapshot_v0"]
    assert payload["feature_versions"] == ["stage5_chemistry_matchup_v0"]
    assert payload["calibration_versions"] == ["uncalibrated_v0"]
    assert {"p_home", "p_draw", "p_away"} <= set(payload["best_predictions"][0]["probabilities"])
```

- [ ] **Step 2: Run test to verify red**

Run:

```bash
cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_tournaments_api.py::test_tournament_model_summary_preserves_snapshot_versions -q
```

Expected: FAIL with `404` or import/route missing because `/api/tournaments/{competition_id}/model-summary` does not exist.

- [ ] **Step 3: Add Pydantic models**

Append models with these field names to `apps/api/app/schemas.py`:

```python
class ProbabilityTripletView(BaseModel):
    p_home: float
    p_draw: float
    p_away: float


class TournamentSummaryRow(BaseModel):
    competition: CompetitionRef
    season: Optional[str]
    competition_type: str
    team_type: str
    current_stage: Optional[str]
    next_kickoff_at: Optional[datetime]
    matches_total: int
    upcoming_matches: int
    completed_matches: int
    matches_predicted: int
    data_health_status: Literal["healthy", "warning", "stale", "broken"]
    warnings: list[ModelWarning]


class TournamentListResponse(BaseModel):
    generated_at: datetime
    tournaments: list[TournamentSummaryRow]


class TournamentDetailResponse(BaseModel):
    generated_at: datetime
    summary: TournamentSummaryRow


class TournamentStageRound(BaseModel):
    stage: Optional[str]
    round: Optional[str]
    scheduled: int
    completed: int
    predicted: int


class TournamentStageResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    current_stage: Optional[str]
    current_round: Optional[str]
    stage_type: Literal["group", "knockout", "league", "mixed", "unknown"]
    rounds: list[TournamentStageRound]
    pressure_context: list[DataQualityWarning]


class TournamentMatchPredictionView(BaseModel):
    prediction_id: str
    prediction_run_id: str
    model_version: str
    feature_version: str
    calibration_version: str
    predicted_at: datetime
    probabilities: ProbabilityTripletView
    predicted_class: Literal["H", "D", "A"]
    confidence: Literal["low", "medium", "high"]
    status: str
    log_loss: Optional[float]
    brier_score: Optional[float]


class TournamentMatchRow(BaseModel):
    match_id: str
    kickoff_at: datetime
    stage: Optional[str]
    round: Optional[str]
    home_team: TeamRef
    away_team: TeamRef
    status: str
    result: MatchResult
    neutral_site: NeutralSite
    prediction: Optional[TournamentMatchPredictionView]
    importance: str
    lineup_certainty: Optional[float]
    data_warnings: list[DataQualityWarning]


class TournamentMatchesResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    matches: list[TournamentMatchRow]


class StandingRow(BaseModel):
    rank: int
    team: TeamRef
    played: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    goal_difference: int
    points: int
    form: list[Literal["W", "D", "L"]]


class TournamentStandingsResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    stage_type: Literal["group", "knockout", "league", "mixed", "unknown"]
    standings: list[StandingRow]
    bracket_rounds: list[TournamentStageRound]
    warnings: list[DataQualityWarning]


class TournamentPredictionScoreRow(BaseModel):
    prediction_id: str
    match_id: str
    home_team: str
    away_team: str
    predicted_class: Literal["H", "D", "A"]
    result_wdl: Optional[Literal["H", "D", "A"]]
    probabilities: ProbabilityTripletView
    confidence: str
    log_loss: Optional[float]
    brier_score: Optional[float]


class TournamentCalibrationRow(BaseModel):
    outcome_class: Literal["H", "D", "A"]
    average_predicted: float
    observed_rate: Optional[float]
    calibration_error: Optional[float]
    sample_count: int


class TournamentModelSummaryResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    matches_predicted: int
    upcoming_matches: int
    completed_matches: int
    log_loss: Optional[float]
    multiclass_brier: Optional[float]
    draw_calibration_error: Optional[float]
    home_calibration_error: Optional[float]
    away_calibration_error: Optional[float]
    average_confidence: Optional[float]
    average_goals: Optional[float]
    draw_rate: Optional[float]
    upset_rate: Optional[float]
    data_completeness: float
    model_versions: list[str]
    feature_versions: list[str]
    calibration_versions: list[str]
    calibration: list[TournamentCalibrationRow]
    best_predictions: list[TournamentPredictionScoreRow]
    worst_predictions: list[TournamentPredictionScoreRow]
    warnings: list[ModelWarning]


class TournamentDataQualityResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    health_status: Literal["healthy", "warning", "stale", "broken"]
    fixture_coverage: float
    result_coverage: float
    prediction_coverage: float
    scored_prediction_coverage: float
    lineup_snapshot_coverage: float
    feature_snapshot_coverage: float
    data_completeness: float
    warnings: list[DataQualityWarning]
```

- [ ] **Step 4: Run targeted red again**

Run the same pytest command. Expected: still FAIL because route code is not implemented.

### Task 2: Tournament Metrics And View-Model Helpers

**Files:**
- Create: `apps/api/app/api/tournaments.py`
- Modify: `apps/api/app/main.py`
- Test: `apps/api/tests/test_tournaments_api.py`

- [ ] **Step 1: Write failing metrics tests**

Add tests that prove metrics use stored snapshots and not recalculated frontend/model logic:

```python
def test_tournament_metrics_are_computed_from_stored_prediction_snapshots(client, db_session):
    seed_tournament_predictions(db_session)
    prediction = db_session.scalars(select(MatchPrediction).order_by(MatchPrediction.id)).first()
    assert prediction is not None
    prediction.p_home = 0.99
    prediction.p_draw = 0.005
    prediction.p_away = 0.005
    db_session.commit()

    response = client.get("/api/tournaments/comp_demo_wc26/model-summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["best_predictions"] or payload["worst_predictions"]
    serialized = payload["best_predictions"] + payload["worst_predictions"]
    assert any(row["probabilities"]["p_home"] == 0.99 for row in serialized)
```

- [ ] **Step 2: Write failing data-quality tests**

```python
def test_tournament_data_quality_warns_for_missing_predictions(client, db_session):
    seed_demo_data(db_session)

    response = client.get("/api/tournaments/comp_demo_wc26/data-quality")

    assert response.status_code == 200
    payload = response.json()
    assert payload["health_status"] in {"warning", "stale", "broken"}
    assert payload["prediction_coverage"] == 0
    assert any(warning["code"] == "missing_predictions" for warning in payload["warnings"])
```

- [ ] **Step 3: Run tests to verify red**

Run:

```bash
cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_tournaments_api.py -q
```

Expected: FAIL because `app.api.tournaments` and router registration do not exist.

- [ ] **Step 4: Implement router and helpers**

Create `apps/api/app/api/tournaments.py` with:

```python
router = APIRouter(tags=["tournaments"])


@router.get("/tournaments", response_model=TournamentListResponse)
def list_tournaments(db: Session = Depends(get_db)) -> TournamentListResponse: ...


@router.get("/tournaments/{competition_id}", response_model=TournamentDetailResponse)
def get_tournament(competition_id: str, db: Session = Depends(get_db)) -> TournamentDetailResponse: ...


@router.get("/tournaments/{competition_id}/stage", response_model=TournamentStageResponse)
def get_tournament_stage(competition_id: str, db: Session = Depends(get_db)) -> TournamentStageResponse: ...


@router.get("/tournaments/{competition_id}/matches", response_model=TournamentMatchesResponse)
def get_tournament_matches(competition_id: str, db: Session = Depends(get_db)) -> TournamentMatchesResponse: ...


@router.get("/tournaments/{competition_id}/standings", response_model=TournamentStandingsResponse)
def get_tournament_standings(competition_id: str, db: Session = Depends(get_db)) -> TournamentStandingsResponse: ...


@router.get("/tournaments/{competition_id}/model-summary", response_model=TournamentModelSummaryResponse)
def get_tournament_model_summary(competition_id: str, db: Session = Depends(get_db)) -> TournamentModelSummaryResponse: ...


@router.get("/tournaments/{competition_id}/data-quality", response_model=TournamentDataQualityResponse)
def get_tournament_data_quality(competition_id: str, db: Session = Depends(get_db)) -> TournamentDataQualityResponse: ...
```

Implementation details:
- Resolve `competition_id` by `Competition.id` or `Competition.slug`.
- Use latest prediction per match by `predicted_at desc, id desc`.
- Compute `matches_predicted` from stored `MatchPrediction` rows only.
- Compute log loss and Brier from stored `prediction.log_loss` and `prediction.brier_score` when present; fall back to metric helper calculation only when the snapshot has `result_wdl` but score fields are null.
- Compute calibration errors classwise from stored `p_home`, `p_draw`, `p_away` and stored/final result labels.
- Compute standings from final match scores only: win = 3 points, draw = 1 point, loss = 0 points; sort by points, goal difference, goals for, team name.
- Use `lineup_snapshot_coverage` and `feature_snapshot_coverage` from snapshot relationships; do not infer lineup quality in frontend.
- Emit warnings for no matches, missing predictions, missing scored predictions, small scored sample, low lineup coverage, low feature coverage, and neutral-site context.

- [ ] **Step 5: Register router**

In `apps/api/app/main.py`:

```python
from app.api.tournaments import router as tournaments_router

app.include_router(tournaments_router, prefix="/api")
```

- [ ] **Step 6: Run backend green tests**

Run:

```bash
cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_tournaments_api.py -q
```

Expected: PASS.

### Task 3: Tournament API Endpoint Coverage

**Files:**
- Modify: `apps/api/tests/test_tournaments_api.py`
- Modify: `apps/api/app/api/tournaments.py`

- [ ] **Step 1: Add endpoint tests**

Cover all required routes:

```python
def test_tournament_list_and_detail_return_health_summaries(client, db_session):
    seed_tournament_predictions(db_session)
    list_response = client.get("/api/tournaments")
    detail_response = client.get("/api/tournaments/comp_demo_wc26")
    assert list_response.status_code == 200
    assert detail_response.status_code == 200
    assert list_response.json()["tournaments"][0]["competition"]["slug"] == "demo_wc26"
    assert detail_response.json()["summary"]["matches_total"] == 6


def test_tournament_stage_matches_and_standings_include_context(client, db_session):
    seed_tournament_predictions(db_session)
    stage = client.get("/api/tournaments/comp_demo_wc26/stage").json()
    matches = client.get("/api/tournaments/comp_demo_wc26/matches").json()
    standings = client.get("/api/tournaments/comp_demo_wc26/standings").json()
    assert stage["current_stage"] == "Group Stage"
    assert {match["prediction"]["probabilities"]["p_draw"] for match in matches["matches"] if match["prediction"]}
    assert standings["standings"][0]["points"] >= standings["standings"][-1]["points"]
```

- [ ] **Step 2: Run red or partial green**

Run:

```bash
cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_tournaments_api.py -q
```

Expected before implementation completion: FAIL on missing fields or incorrect summaries.

- [ ] **Step 3: Complete helper behavior**

Fill helper functions until tests pass:
- `competition_ref`
- `load_competition_or_404`
- `load_tournament_match_rows`
- `latest_predictions_by_match`
- `build_tournament_summary`
- `build_stage_response`
- `build_standings_response`
- `build_model_summary_response`
- `build_data_quality_response`

- [ ] **Step 4: Run backend tournament tests**

Run:

```bash
cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests/test_tournaments_api.py -q
```

Expected: PASS.

### Task 4: Frontend Types And API Fetchers

**Files:**
- Modify: `apps/web/lib/api.ts`
- Test: `apps/web/test/tournaments-view.test.tsx`

- [ ] **Step 1: Write failing fetch/render test**

Add a test that imports the tournament overview/detail components after they are created and asserts FastAPI-backed data is rendered. The first red run should fail because the components and fetchers do not exist.

```tsx
it("/tournaments renders API-backed tournament summaries", async () => {
  vi.spyOn(global, "fetch").mockResolvedValue({
    ok: true,
    json: async () => tournamentListPayload
  } as Response);

  render(<TournamentsOverview />);

  expect(await screen.findByText("Demo WC26")).toBeInTheDocument();
  expect(screen.getByText("3 upcoming")).toBeInTheDocument();
  expect(global.fetch).toHaveBeenCalledWith(
    expect.stringContaining("/api/tournaments"),
    expect.objectContaining({ cache: "no-store" })
  );
});
```

- [ ] **Step 2: Run red test**

Run:

```bash
cd apps/web && npm test -- --run test/tournaments-view.test.tsx
```

Expected: FAIL because `TournamentsOverview` and tournament API types/fetchers are missing.

- [ ] **Step 3: Add TypeScript types and fetchers**

Add these exported types and functions to `apps/web/lib/api.ts`:

```ts
export type ProbabilityTriplet = { p_home: number; p_draw: number; p_away: number };
export type TournamentSummaryRow = { ... };
export type TournamentListResponse = { generated_at: string; tournaments: TournamentSummaryRow[] };
export type TournamentDetailResponse = { generated_at: string; summary: TournamentSummaryRow };
export type TournamentStageResponse = { ... };
export type TournamentMatchesResponse = { ... };
export type TournamentStandingsResponse = { ... };
export type TournamentModelSummaryResponse = { ... };
export type TournamentDataQualityResponse = { ... };

export async function fetchTournaments(): Promise<TournamentListResponse> {
  const response = await fetch(`${API_BASE_URL}/api/tournaments`, { cache: "no-store" });
  return readJson<TournamentListResponse>(response);
}

export async function fetchTournamentDetail(competitionId: string): Promise<TournamentDetailResponse> { ... }
export async function fetchTournamentStage(competitionId: string): Promise<TournamentStageResponse> { ... }
export async function fetchTournamentMatches(competitionId: string): Promise<TournamentMatchesResponse> { ... }
export async function fetchTournamentStandings(competitionId: string): Promise<TournamentStandingsResponse> { ... }
export async function fetchTournamentModelSummary(competitionId: string): Promise<TournamentModelSummaryResponse> { ... }
export async function fetchTournamentDataQuality(competitionId: string): Promise<TournamentDataQualityResponse> { ... }
```

- [ ] **Step 4: Run test again**

Run the same Vitest command. Expected: still FAIL until components exist.

### Task 5: Frontend Tournament Routes And Components

**Files:**
- Create: `apps/web/components/tournaments/TournamentsOverview.tsx`
- Create: `apps/web/components/tournaments/TournamentDetail.tsx`
- Create: `apps/web/components/tournaments/TournamentHeader.tsx`
- Create: `apps/web/components/tournaments/TournamentStagePanel.tsx`
- Create: `apps/web/components/tournaments/TournamentMatchesTable.tsx`
- Create: `apps/web/components/tournaments/StandingsTable.tsx`
- Create: `apps/web/components/tournaments/TournamentBracket.tsx`
- Create: `apps/web/components/tournaments/TournamentModelSummary.tsx`
- Create: `apps/web/components/tournaments/TournamentDataQualityPanel.tsx`
- Create: `apps/web/app/tournaments/page.tsx`
- Create: `apps/web/app/tournaments/[competitionId]/page.tsx`
- Modify: `apps/web/app/layout.tsx`
- Modify: `apps/web/app/globals.css`
- Test: `apps/web/test/tournaments-view.test.tsx`

- [ ] **Step 1: Add focused component tests**

Assert:
- Overview lists tournaments from API, links to `/tournaments/{competitionId}`.
- Detail route loads all tournament endpoints, defaults to Stage tab, and can switch to Model Summary and Data Quality.
- Matches table shows `p_home`, `p_draw`, and `p_away`.
- Missing warnings render visibly.

- [ ] **Step 2: Run red tests**

Run:

```bash
cd apps/web && npm test -- --run test/tournaments-view.test.tsx
```

Expected: FAIL because components/routes/styles are not implemented.

- [ ] **Step 3: Implement overview**

Use client-side fetch like existing `MatchesView`, render:
- header `Tournaments`
- KPI-style rows for current stage, upcoming/completed counts, predictions count, health status
- links to detail route
- loading, error, and empty states

- [ ] **Step 4: Implement detail**

Use a client component with `useEffect` and `Promise.all` to fetch detail, stage, matches, standings, model summary, and data quality in parallel. Keep tabs in local state so the route is `/tournaments/[competitionId]` with in-page tabs, matching Stage 6 scope.

- [ ] **Step 5: Implement charts and tables**

Chart contract:
- Analytical question: Is this tournament sample model-trustworthy and where is it weak?
- Takeaway: show exact KPI cards first; use compact bars for calibration only when scored sample exists.
- Forms: KPI cards for counts/quality, horizontal calibration bars for H/D/A predicted vs observed, table for match-level exact lookup.
- Data sufficiency: if fewer than three scored predictions, show the table and a small-sample warning instead of implying trend reliability.
- Palette: existing app tokens, single blue root for model probabilities, neutral/dark reference lines, warning colors only for health state.

Do not use pie charts, betting language, or frontend probability recalculation.

- [ ] **Step 6: Add CSS**

Extend existing dashboard CSS with `.tournament-list`, `.tournament-card`, `.tournament-tabs`, `.probability-triplet`, `.calibration-mini-chart`, `.quality-grid`, and mobile rules. Keep radius at `8px`, use semantic existing tokens, and avoid nested card structures.

- [ ] **Step 7: Run frontend green tests**

Run:

```bash
cd apps/web && npm test -- --run test/tournaments-view.test.tsx
```

Expected: PASS.

### Task 6: Regression And Verification

**Files:**
- Potentially modify only files touched by previous tasks.

- [ ] **Step 1: Run backend unit/API tests**

Run:

```bash
cd apps/api && PYTHONPATH=app:../../packages/wc26-model/src pytest tests -q
```

Expected: all API tests pass.

- [ ] **Step 2: Run model package tests**

Run:

```bash
cd packages/wc26-model && pytest -q
```

Expected: all package tests pass.

- [ ] **Step 3: Run frontend tests**

Run:

```bash
cd apps/web && npm test -- --run
```

Expected: all Vitest tests pass.

- [ ] **Step 4: Run frontend typecheck**

Run:

```bash
cd apps/web && npm run typecheck
```

Expected: TypeScript exits `0`.

- [ ] **Step 5: Check frontend lint availability**

Run:

```bash
cd apps/web && npm run lint
```

Expected: if script is missing, record that `apps/web/package.json` does not define `lint`; do not invent a lint command.

- [ ] **Step 6: Run Docker Compose smoke test if practical**

Run:

```bash
docker compose up --build
```

Expected: API on `http://localhost:8000`, web on `http://localhost:3000`, seed loader succeeds. If time or environment blocks a full Compose run, record the blocker and run local API/web smoke checks instead.

- [ ] **Step 7: Browser route smoke checks**

Use Browser/IAB:
- `http://localhost:3000/tournaments`
- `http://localhost:3000/tournaments/comp_demo_wc26`
- Click Stage, Matches, Standings / Bracket, Teams, Model Summary, Data Quality tabs.
- Confirm no blank page, no framework overlay, no relevant console errors, and all probability rows show `p_home`, `p_draw`, and `p_away`.

### Self-Review

Spec coverage:
- Tournament pages show upcoming predictions, completed results, and stage context: Tasks 2, 3, 5.
- Tournament-specific model performance from immutable snapshots: Tasks 2 and 3.
- Stage-pressure features visible as explanatory context: Tasks 2 and 5 via `pressure_context` and `importance`.
- Frontend consumes FastAPI view-model endpoints: Tasks 4 and 5.
- Probabilities always include `p_home`, `p_draw`, `p_away`: Tasks 1, 2, 5.
- Existing `/model`, `/matches/[matchId]`, and `/model/performance` remain intact: Task 6 regression.

Placeholder scan:
- No `TBD`, `TODO`, or unnamed edge-case placeholders remain.

Type consistency:
- Backend uses `competition_id` path parameter and `CompetitionRef` consistently.
- Probability fields are nested under `probabilities` with exact keys `p_home`, `p_draw`, `p_away`.
- Version metadata names stay `model_version`, `feature_version`, and `calibration_version`.

Execution note:
- The user already requested this stage be implemented in this thread and specified the next skill as test-driven development, so proceed inline after this plan rather than pausing for execution-choice confirmation.
