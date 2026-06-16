# Real Model Feature Priors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add as-of team-strength priors, roster quality signals, team style, venue/travel context, tournament incentives, and external-consensus benchmark support without leaking future data into predictions.

**Architecture:** Keep the pure prediction model separate from benchmark/consensus features. Use existing SQLAlchemy tables where possible: `TeamRating`, `PlayerRating`, `TeamMatchStat`, `StandingSnapshot`, and `ExternalConsensusSnapshot`; store new derived features in feature JSON snapshots and training rows instead of widening core snapshot tables.

**Tech Stack:** FastAPI backend, SQLAlchemy models, pytest, existing WC26 feature modules.

---

### Task 1: Training Feature Contract

**Files:**
- Modify: `apps/api/tests/test_training_features.py`
- Modify: `apps/api/app/features/training_dataset.py`

- [ ] **Step 1: Write the failing test**

Add assertions that a historical training row includes:

```python
assert row.features["team_rating_prior_diff"] is not None
assert row.features["team_rating_uncertainty_diff"] is not None
assert row.features["recent_xg_diff"] is not None
assert row.features["recent_set_piece_xg_diff"] is not None
assert row.features["recent_pressing_proxy_diff"] is not None
assert "venue_altitude_m" in row.features
assert "travel_distance_km_diff" in row.features
assert "home_must_win_pressure" in row.features
assert row.sources["external_consensus"] in {"unavailable", "mixed", "benchmark_only"}
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_training_features.py -q
```

Expected: failure on the first missing feature key.

- [ ] **Step 3: Implement minimal code**

In `training_dataset.py`, add helpers to:
- select latest team priors as of prediction time and keep uncertainty fields;
- compute style deltas from existing xG, shots, set-piece, and pressing aggregates;
- compute venue/host/travel/rest context from match/team country and venue city;
- compute simple group pressure proxies from as-of standings;
- load latest external consensus snapshot as benchmark-only fields.

- [ ] **Step 4: Run test to verify it passes**

Run the same pytest command and expect `PASS`.

### Task 2: Roster Quality Contract

**Files:**
- Modify: `apps/api/tests/test_lineup_features.py`
- Modify: `apps/api/app/features/lineups.py`

- [ ] **Step 1: Write the failing test**

Create or extend a lineup test with a player `PlayerRating` that has metadata:

```python
metadata_json={
    "projected_xi_probability": 0.9,
    "availability_status": "available",
    "club_minutes_90d": 810,
}
```

Assert the selected starter JSON includes player rating, projection probability, availability, and club minutes fields.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_lineup_features.py -q
```

Expected: missing field assertion failure.

- [ ] **Step 3: Implement minimal code**

Extend `PlayerCandidate` and `LineupStarter` to carry latest as-of `PlayerRating` values and selected metadata, and fold projection/availability into `start_score`.

- [ ] **Step 4: Run test to verify it passes**

Run the same pytest command and expect `PASS`.

### Task 3: Consensus Benchmark Component

**Files:**
- Modify: `apps/api/tests/test_prediction_service.py`
- Modify: `apps/api/app/predictions/service.py`

- [ ] **Step 1: Write the failing test**

Insert a pre-match `ExternalConsensusSnapshot`, run predictions, and assert:

```python
assert "external_consensus" in component_names
assert consensus_component.weight == 0.0
assert consensus_component.details_json["mode"] == "benchmark_only"
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_prediction_service.py -q
```

Expected: no `external_consensus` component.

- [ ] **Step 3: Implement minimal code**

Load the latest consensus snapshot as of prediction time, append it as a zero-weight component, and record model-minus-consensus gaps without changing pure model probabilities.

- [ ] **Step 4: Run focused and smoke tests**

Run:

```bash
PYTHONPATH=apps/api:packages/wc26-model/src pytest apps/api/tests/test_training_features.py apps/api/tests/test_lineup_features.py apps/api/tests/test_prediction_service.py -q
```

Expected: all selected tests pass.
