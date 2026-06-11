# Stage 3 Calibration Performance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement rolling calibration, post-match scoring, performance reporting, calibration diagnostics, and first-pass reports for the WC26 W-D-L Predictor.

**Architecture:** Keep prediction probabilities immutable in `match_predictions`; post-match scoring updates only result and metric fields. Add a pure Python model package for calibration and metrics, then call it from FastAPI jobs and API view-model endpoints. Frontend pages are Next.js routes backed only by FastAPI view-model endpoints.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL, SQLite test fixtures, Next.js App Router, React, TypeScript, CSS/SVG chart primitives.

---

### Task 1: Pure Metrics Package

**Files:**
- Create: `packages/wc26-model/pyproject.toml`
- Create: `packages/wc26-model/src/wc26/evaluation/metrics.py`
- Test: `packages/wc26-model/tests/test_metrics.py`

- [ ] Write failing tests for probability validation, log loss, multiclass Brier score, ranked probability score, and classwise calibration buckets.
- [ ] Run `PYTHONPATH=packages/wc26-model/src python -m pytest packages/wc26-model/tests/test_metrics.py -q`; expected failure is missing `wc26`.
- [ ] Implement `ProbabilityTriplet`, `validate_probability_triplet`, metric functions, and bucket helpers.
- [ ] Re-run the metrics tests and confirm they pass.

### Task 2: Rolling Calibrator

**Files:**
- Create: `packages/wc26-model/src/wc26/models/calibrator.py`
- Test: `packages/wc26-model/tests/test_calibrator.py`

- [ ] Write failing tests for valid calibrated triplets, identity behavior with insufficient history, warning emission, and prior-history-only fitting.
- [ ] Run the calibrator tests; expected failure is missing `RollingCalibrator`.
- [ ] Implement a lightweight rolling log-bias calibrator with `min_samples`, `window_size`, and `epsilon`.
- [ ] Re-run all model-package tests.

### Task 3: Persistence

**Files:**
- Modify: `apps/api/app/models.py`
- Create: `apps/api/alembic/versions/0003_stage3_calibration_performance.py`

- [ ] Write failing API/job tests expecting `calibration_runs`, `model_metrics`, and `model_alerts`.
- [ ] Implement ORM models and Alembic migration.
- [ ] Re-run targeted API tests using SQLite metadata and verify tables are available.

### Task 4: Scoring And Recalibration Jobs

**Files:**
- Create: `apps/api/app/jobs/score_predictions.py`
- Create: `apps/api/app/jobs/recalibrate.py`
- Modify: `apps/api/app/predictions/service.py`

- [ ] Write failing tests proving scoring computes log loss, Brier, and RPS without mutating snapshot probabilities.
- [ ] Implement `score_completed_predictions`.
- [ ] Write failing tests proving recalibration trains on prior scored predictions only and warns on insufficient history.
- [ ] Implement `fit_rolling_calibrator` and apply it only to new prediction snapshots.

### Task 5: Backend APIs

**Files:**
- Modify: `apps/api/app/schemas.py`
- Create: `apps/api/app/api/model.py`
- Create: `apps/api/app/api/reports.py`
- Modify: `apps/api/app/main.py`

- [ ] Write failing endpoint tests for `/api/model/performance`, `/api/model/calibration`, and `/api/reports`.
- [ ] Implement active/Elo/Poisson performance comparison, H/D/A calibration buckets, draw calibration error, confidence buckets, best calls, worst calls, and warnings.
- [ ] Re-run API tests.

### Task 6: Frontend Pages

**Files:**
- Modify: `apps/web/lib/api.ts`
- Create: `apps/web/app/model/performance/page.tsx`
- Create: `apps/web/app/model/calibration/page.tsx`
- Create: `apps/web/app/reports/page.tsx`
- Create: `apps/web/components/model/PerformanceDashboard.tsx`
- Create: `apps/web/components/model/CalibrationDashboard.tsx`
- Create: `apps/web/components/reports/ReportsOverview.tsx`
- Modify: `apps/web/app/globals.css`

- [ ] Write failing Vitest tests for the three dashboards.
- [ ] Implement API-backed dashboards with rolling metrics, model-vs-baseline comparison, calibration buckets, confidence buckets, best/worst calls, and warnings.
- [ ] Re-run Vitest, typecheck, and build.

### Task 7: Stack And Browser Verification

**Files:**
- Modify: `apps/api/requirements.txt`
- Modify: `apps/api/Dockerfile`
- Modify: `docker-compose.yml`
- Modify: `README.md`

- [ ] Ensure API can import `wc26-model` locally and in Docker.
- [ ] Run model-package tests, API tests, frontend tests, typecheck, and build.
- [ ] Run `docker compose up --build`.
- [ ] Use Browser to verify `/model/performance`, `/model/calibration`, and `/reports` visually at desktop and mobile sizes.
