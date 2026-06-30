# WC26 v2 Phase 0 Stop The Bleeding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the current WC26 cockpit honest and operationally safer by deduping current predictions, blocking unhealthy readiness states, surfacing source/job/model caveats, and rendering those caveats in the operator UI.

**Architecture:** Tighten existing API surfaces instead of creating a parallel v2 stack. Current prediction state stays snapshot-based, but publication APIs select only the latest visible snapshot and generated readiness/caveat metadata. Operational readiness composes existing data-health, job-history, calibration, and model-performance signals.

**Tech Stack:** FastAPI, SQLAlchemy, Celery, pytest, Next.js, React, TypeScript, Vitest.

---

### Task 1: Current Prediction State And Warnings

**Files:**
- Modify: `apps/api/app/predictions/service.py`
- Modify: `apps/api/app/api/matches.py`
- Modify: `apps/api/app/schemas.py`
- Test: `apps/api/tests/test_prediction_service.py`
- Test: `apps/api/tests/test_predictions_api.py`

- [ ] **Step 1: Write the failing service test**

Add a test proving a second live prediction run supersedes prior current rows for the same match while preserving immutable historical snapshots:

```python
def test_prediction_service_supersedes_previous_current_snapshots(db_session: Session) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc))
    run_prediction_snapshots(db_session, predicted_at=datetime(2026, 6, 11, 12, tzinfo=timezone.utc))

    rows = db_session.scalars(select(MatchPrediction)).all()
    current_by_match: dict[str, list[MatchPrediction]] = {}
    for row in rows:
        if row.prediction_type == "pre_match" and row.status == "current":
            current_by_match.setdefault(row.match_id, []).append(row)

    assert rows
    assert all(len(values) == 1 for values in current_by_match.values())
    assert {row.status for row in rows} >= {"current", "superseded"}
```

- [ ] **Step 2: Verify red**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_prediction_service.py::test_prediction_service_supersedes_previous_current_snapshots -q`

Expected: fails because older live snapshots remain `current`.

- [ ] **Step 3: Implement supersession**

Add a helper in `apps/api/app/predictions/service.py`:

```python
def supersede_current_predictions(
    db: Session,
    *,
    match_id: str,
    prediction_type: str,
    keep_prediction_id: str | None = None,
) -> int:
    rows = db.scalars(
        select(MatchPrediction).where(
            MatchPrediction.match_id == match_id,
            MatchPrediction.prediction_type == prediction_type,
            MatchPrediction.status == "current",
        )
    ).all()
    changed = 0
    for row in rows:
        if keep_prediction_id is not None and row.id == keep_prediction_id:
            continue
        row.status = "superseded"
        changed += 1
    return changed
```

Call it in `store_match_prediction()` immediately before setting the saved prediction to `current` for non-backtest predictions.

- [ ] **Step 4: Write the failing API warning test**

Extend `MatchPredictionDetail` tests so `/api/matches/{id}/prediction` includes:

```python
assert payload["publication_readiness"] in {"publish_with_caveats", "screen_grade", "blocked"}
assert any(warning["code"] in {"calibration_not_trained", "lineup_expected"} for warning in payload["warnings"])
assert payload["why_uncertain"]
assert payload["what_would_change_this"]
```

- [ ] **Step 5: Verify red**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_predictions_api.py::test_api_match_prediction_returns_latest_snapshot_with_components -q`

Expected: fails because readiness/warnings fields are absent.

- [ ] **Step 6: Implement prediction readiness serialization**

Add schema fields:

```python
publication_readiness: Literal["ready_to_publish", "publish_with_caveats", "screen_grade", "blocked"]
warnings: list[DataQualityWarning]
why_uncertain: list[str]
what_would_change_this: list[str]
```

Add helper functions in `matches.py` to inspect calibration, lineup snapshot status/certainty, source/model caveats, and return conservative readiness. Keep the first implementation deterministic and based on existing data only.

- [ ] **Step 7: Verify green**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_prediction_service.py apps/api/tests/test_predictions_api.py -q`

Expected: all selected tests pass.

### Task 2: Jobs, Source Health, And Readiness API

**Files:**
- Modify: `apps/api/app/jobs/history.py`
- Modify: `apps/api/app/api/jobs.py`
- Create: `apps/api/app/api/ops.py`
- Modify: `apps/api/app/main.py`
- Modify: `apps/api/app/schemas.py`
- Test: `apps/api/tests/test_jobs_history.py`
- Test: `apps/api/tests/test_backend_gap_routes.py`

- [ ] **Step 1: Write stale-job cleanup tests**

Add tests for:

```python
cleanup_stale_started_jobs(db_session, now=..., ttl_minutes=30)
```

Expected behavior: `started`, `queued`, and `retry` jobs older than TTL become `failed`, receive `completed_at`, `duration_ms`, and an error message containing `stale`.

- [ ] **Step 2: Verify red**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_jobs_history.py -q`

Expected: fails because cleanup helper is absent.

- [ ] **Step 3: Implement cleanup helper and call from `/api/jobs`**

Add `cleanup_stale_started_jobs()` to `jobs/history.py`; call it from `get_jobs()` before summary and row queries.

- [ ] **Step 4: Write readiness endpoint tests**

Add a test proving `/api/ops/readiness` returns a blocking status when calibration mismatches, duplicate current predictions exist, stale jobs exist, or source health is broken.

Expected payload shape:

```json
{
  "status": "blocked",
  "checks": [{"code": "calibration_mismatch", "status": "blocked"}],
  "summary": {
    "duplicate_current_predictions": 0,
    "stale_started_jobs": 0
  }
}
```

- [ ] **Step 5: Verify red**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_backend_gap_routes.py::test_ops_readiness_blocks_unhealthy_publication_state -q`

Expected: 404 for `/api/ops/readiness`.

- [ ] **Step 6: Implement ops router**

Create `ops.py` that composes:
- duplicate current prediction count
- stale job cleanup/count
- latest prediction run recency
- calibration mismatch from model summary logic
- data-health source status
- model performance gate status

Register it in `main.py`.

- [ ] **Step 7: Verify green**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_jobs_history.py apps/api/tests/test_backend_gap_routes.py -q`

Expected: all selected tests pass.

### Task 3: Provider Retry/Backoff And Source Health Endpoint Alias

**Files:**
- Modify: `apps/api/app/ingestion/source_refresh.py`
- Modify: `apps/api/app/api/data_health.py`
- Test: `apps/api/tests/test_source_refresh.py`
- Test: `apps/api/tests/test_backend_gap_routes.py`

- [ ] **Step 1: Write fetch retry tests**

Test `fetch_json()` with a monkeypatched opener that raises twice, then succeeds, and assert three attempts. Test max-attempt failure raises the last error.

- [ ] **Step 2: Verify red**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_source_refresh.py -q`

Expected: fails because `fetch_json()` has no retry configuration.

- [ ] **Step 3: Implement retry/backoff with jitter hooks**

Add keyword-only parameters to `fetch_json(url, attempts=3, base_delay_seconds=0.5, sleep=time.sleep, opener=urlopen)`. Do not alter callers. Validate JSON remains a dict.

- [ ] **Step 4: Add `/api/sources/health` alias**

Expose existing data-health source rows through a source-health endpoint or alias with source health, last success, last failure/attempt, and message.

- [ ] **Step 5: Verify green**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_source_refresh.py apps/api/tests/test_backend_gap_routes.py -q`

Expected: all selected tests pass.

### Task 4: Model Gate And Latest Prediction Distribution

**Files:**
- Modify: `apps/api/app/api/model.py`
- Modify: `apps/api/app/schemas.py`
- Test: `apps/api/tests/test_model_api.py`

- [ ] **Step 1: Write model gate tests**

Add assertions that `/api/model/performance` emits a critical warning when `best_model_key` is `elo_only` and `active_model` has worse log loss.

- [ ] **Step 2: Verify red**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_model_api.py::test_model_performance_endpoint_returns_active_vs_baseline_comparison -q`

Expected: fails if no explicit active-underperforms-baseline warning exists.

- [ ] **Step 3: Implement gate warning and distribution summary**

Add a reusable helper that compares latest log-loss rows by model key. Add latest-only distribution metrics to the command-center summary: scheduled prediction count, average top probability, confidence counts, and duplicate current count.

- [ ] **Step 4: Verify green**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_model_api.py -q`

Expected: model API tests pass.

### Task 5: Frontend Trust Surfaces

**Files:**
- Modify: `apps/web/lib/api.ts`
- Modify: `apps/web/components/model/ModelCommandCenter.tsx`
- Modify: `apps/web/components/match-detail-view.tsx`
- Modify: `apps/web/components/data-health-view.tsx`
- Test: `apps/web/test/model-command-center.test.tsx`
- Test: `apps/web/test/match-detail-view.test.tsx`
- Test: `apps/web/test/frontend-gaps.test.tsx`

- [ ] **Step 1: Write failing frontend tests**

Cover:
- active advanced model underperforms Elo warning text
- source health summary panel
- match prediction readiness/caveat rendering

- [ ] **Step 2: Verify red**

Run: `npm test -- --run apps/web/test/model-command-center.test.tsx apps/web/test/match-detail-view.test.tsx apps/web/test/frontend-gaps.test.tsx`

Expected: fails until new payload fields/components render.

- [ ] **Step 3: Update API types and UI**

Extend TypeScript types for readiness and warning fields. Render caveats in compact warning strips using existing `warning-list`, `ops-note`, and command-center styles.

- [ ] **Step 4: Verify green**

Run: `npm test -- --run apps/web/test/model-command-center.test.tsx apps/web/test/match-detail-view.test.tsx apps/web/test/frontend-gaps.test.tsx`

Expected: selected frontend tests pass.

### Task 6: End-To-End Verification

**Files:**
- No planned edits.

- [ ] **Step 1: Run backend targeted test suite**

Run: `PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_prediction_service.py apps/api/tests/test_predictions_api.py apps/api/tests/test_jobs_history.py apps/api/tests/test_backend_gap_routes.py apps/api/tests/test_model_api.py apps/api/tests/test_source_refresh.py -q`

- [ ] **Step 2: Run frontend targeted tests and typecheck**

Run: `npm test -- --run apps/web/test/model-command-center.test.tsx apps/web/test/match-detail-view.test.tsx apps/web/test/frontend-gaps.test.tsx`

Run: `npm run typecheck`

- [ ] **Step 3: Exercise live Docker endpoints**

Run: `curl -s http://localhost:8000/api/ops/readiness`

Run: `curl -s http://localhost:8000/api/sources/health`

Run: `curl -s http://localhost:8000/api/model/performance`

- [ ] **Step 4: Final review**

Check `git diff`, confirm no unrelated files were reverted, and compare the implementation against PRD Phase 0 exit criteria.
