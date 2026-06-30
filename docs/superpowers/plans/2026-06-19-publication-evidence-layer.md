# Publication Evidence Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add honest backend evidence surfaces for PRD v2 publication governance and wire them into model promotion gates.

**Architecture:** Use existing database state as the source of truth and store explicit evidence in existing JSON metadata fields until first-class tables are added. Routes must return structured `missing` or `blocking` evidence instead of pretending official data exists. Promotion gates consume the same evidence builders used by the API endpoints.

**Tech Stack:** FastAPI, SQLAlchemy ORM, Pydantic response schemas, pytest with FastAPI TestClient.

---

### Task 1: Failing Evidence API Tests

**Files:**
- Create: `apps/api/tests/test_publication_evidence_api.py`
- Modify: `apps/api/tests/test_model_promotion_gates_api.py`

- [ ] **Step 1: Write missing-evidence endpoint tests**

Test that seeded predictions expose:
- `/api/publications/{run_id}/memo`
- `/api/publications/{run_id}/audit-pack`
- `/api/matches/{match_id}/source-lineage`
- `/api/model/thesis-tracker`
- `/api/tournaments/{competition_id}/catalysts`
- `/api/risk/register`

Each response must include evidence status, evidence labels, required PRD fields, and explicit blocking/missing caveats.

- [ ] **Step 2: Write promotion gate evidence tests**

Add a test that starts with missing memo/audit/thesis/risk/catalyst evidence and sees blocked promotion gates, then adds explicit evidence into `PredictionRun.metadata_json` and `ModelArtifact.metadata_json` and sees those evidence gates pass.

- [ ] **Step 3: Run red tests**

Run:

```bash
PYTHONPATH=apps/api:packages/wc26-model/src ./.venv/bin/pytest apps/api/tests/test_publication_evidence_api.py apps/api/tests/test_model_promotion_gates_api.py -q
```

Expected: failures from missing endpoints and/or gate support.

### Task 2: Evidence Schemas And Route

**Files:**
- Modify: `apps/api/app/schemas.py`
- Create: `apps/api/app/api/publication_evidence.py`
- Modify: `apps/api/app/main.py`

- [ ] **Step 1: Add response schemas**

Add Pydantic models for publication memo, audit pack, source lineage, thesis tracker, catalyst calendar, and risk register responses. Use evidence labels from PRD v2 section 8.3 and statuses `present`, `generated`, `missing`, `stale`, `blocking`.

- [ ] **Step 2: Add route builders**

Create helper functions that:
- Use `PredictionRun.metadata_json["publication_memo"]`, `["audit_pack"]`, `["risk_register"]`, and `["tournament_catalysts"]` when present.
- Use promoted `ModelArtifact.metadata_json["source_lineage"]` and `["thesis_tracker"]` when present.
- Return structured missing/blocking evidence with open items when data is absent.
- Use existing `SourceSyncRun`, latest current `MatchPrediction`, and artifact metadata to build generated lineage summaries without claiming official data.

- [ ] **Step 3: Wire the router**

Register the new router in `apps/api/app/main.py` under `/api`.

### Task 3: Promotion Gates Consume Evidence

**Files:**
- Modify: `apps/api/app/api/model_promotion.py`

- [ ] **Step 1: Replace hard-coded gates**

Make audit pack, publication memo, source lineage, and model thesis gates call evidence builders.

- [ ] **Step 2: Add risk and catalyst gates**

Add promotion gates for PRD v2 risk register and high-impact catalyst ownership. Missing evidence blocks; complete evidence passes; stale/incomplete evidence blocks or warns according to issue severity.

- [ ] **Step 3: Run green tests**

Run:

```bash
PYTHONPATH=apps/api:packages/wc26-model/src ./.venv/bin/pytest apps/api/tests/test_publication_evidence_api.py apps/api/tests/test_model_promotion_gates_api.py -q
```

Expected: all selected tests pass.

### Task 4: Documentation And Verification

**Files:**
- Create: `docs/operations/publication-evidence-layer.md`

- [ ] **Step 1: Document metadata contract**

Document exact metadata keys, pass/block semantics, and which endpoints/gates read each evidence source.

- [ ] **Step 2: Run focused verification**

Run:

```bash
PYTHONPATH=apps/api:packages/wc26-model/src ./.venv/bin/pytest apps/api/tests/test_publication_evidence_api.py apps/api/tests/test_model_promotion_gates_api.py apps/api/tests/test_backend_gap_routes.py apps/api/tests/test_predictions_api.py -q
git diff --check apps/api/app/api/publication_evidence.py apps/api/app/api/model_promotion.py apps/api/app/main.py apps/api/app/schemas.py apps/api/tests/test_publication_evidence_api.py apps/api/tests/test_model_promotion_gates_api.py docs/operations/publication-evidence-layer.md
```

Expected: pytest and whitespace checks pass.
