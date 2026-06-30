# WC26 PRD v2 Operations Tracker

Updated: 2026-06-19

This tracker is the initial PRD v2 operating artifact for blockers that affect prediction publication readiness. Role owners below must be replaced with named humans before matchday operations; until then, the escalation owner is accountable for assigning a person and resolving blocked state.

## Readiness Policy

- `Blocked`: cannot present predictions as trusted or ready to publish.
- `Screen grade`: can be shown for internal/demo review only, with visible caveats.
- `Publish with caveats`: may be shown externally only with explicit caveats, owner, and deadline.
- `Ready`: passes source, model, calibration, uniqueness, and publication artifact gates.

## Phase 0 Blockers

| ID | Blocker | Current Evidence | Owner | Due Date | Readiness Impact | Status | Escalation |
| --- | --- | --- | --- | --- | --- | --- | --- |
| OPS-001 | Duplicate current predictions | 2026-06-19 worker audit observed `/api/ops/readiness` blocked with 124,548 duplicate current predictions; duplicate prevention is future-facing only. | Prediction Persistence Owner | 2026-06-20 | Blocks trusted current state and `/api/predictions/current` publication confidence. | Blocked | Escalate to Matchday Ops Lead if cleanup migration and uniqueness enforcement are not live by due date. |
| OPS-002 | Stale queued/started/retry jobs | 2026-06-19 worker audit observed 44 stale queued/started/retry jobs in live readiness. | Platform/Ops Owner | 2026-06-20 | Blocks operator readiness and hides failed automation. | Blocked | Escalate to Infrastructure Lead for worker/beat restart policy, queue split, and stale cleanup runbook. |
| OPS-003 | Calibration mismatch | PRD v2 says newer rolling calibration is trained but publication uses stale artifact/run calibration; `/api/ops/readiness` blocks on mismatch. | ML Calibration Owner | 2026-06-21 | Blocks healthy publication and model promotion. | Blocked | Escalate to ML Lead if latest eligible calibration cannot be applied to live prediction runs. |
| OPS-004 | Source health degradation | 2026-06-19 worker audit observed 7 source-health problems; `/api/sources/health` exists but source health is not green. | Source Integration Owner | 2026-06-21 | Blocks publication readiness and caveat-free predictions. | Blocked | Escalate to Data Partnerships Owner for provider decision or fallback downgrade policy. |
| OPS-005 | Official lineup coverage incomplete | Bundled FIFA match-centre rows can support official starters for covered matches only; `lineup_sync` is still not a live provider with 45-minute SLA coverage. | Lineup Provider Owner | 2026-06-24 | Blocks caveat-free lineup readiness for uncovered/future matches. | Blocked | Escalate to Product Lead for provider buy/build decision and matchday SLA acceptance. |
| OPS-006 | Player availability snapshots missing | PRD v2 requires first-class `player_availability_snapshots`; current availability is official-starter evidence at best, otherwise inferred/proxy metadata. | Player Availability Owner | 2026-06-24 | Blocks trusted player-impact explanations and publication readiness. | Blocked | Escalate to Source Integration Owner and ML Feature Owner for schema plus provider feed plan. |
| OPS-007 | Prediction publication memos missing | PRD v2 requires 100% of published prediction runs to have a `model_publication_memo`. | Publication Product Owner | 2026-06-22 | Blocks any "trusted" prediction publication. | Blocked | Escalate to Product Lead if memo schema/generation is not implemented before next publication run. |
| OPS-008 | Prediction audit packs missing | PRD v2 requires audit packs and unresolved-critical-issue blockers for model promotions and publications. | ML Ops Owner | 2026-06-22 | Blocks model promotion and trusted publication. | Blocked | Escalate to ML Lead if audit pack generation is not implemented with critical issue gates. |
| OPS-009 | Model thesis tracker missing | PRD v2 requires thesis pillars, kill criteria, evidence, and action triggers for active components. | Model Governance Owner | 2026-06-25 | Blocks promotion approval and makes model health unauditable. | Blocked | Escalate to ML Lead if component owners are not assigned. |
| OPS-010 | Tournament catalyst calendar missing | PRD v2 requires lineup release, injury update, kickoff lock, result sync, and recalibration catalysts. | Matchday Ops Owner | 2026-06-25 | Leaves high-impact deadlines unowned; blocks matchday readiness review. | Not Started | Escalate to Operations Lead if high-impact catalysts lack owner/deadline. |
| OPS-011 | Prediction risk register missing | PRD v2 requires explicit mitigation for stale lineups, duplicate predictions, source failure, calibration drift, and overconfidence. | Risk Register Owner | 2026-06-25 | Blocks transparent caveat/degrade/baseline/suspend decisions. | Not Started | Escalate to Product Lead if user-facing risk states are not approved. |
| OPS-012 | Frontend verification incomplete | Targeted frontend tests/typecheck hung in prior worker audit. | Frontend Trust UI Owner | 2026-06-21 | Blocks confidence that readiness/caveat surfaces are visible and stable. | Needs Verification | Escalate to Frontend Lead if test runner remains hung after isolation. |

## Product Surface Tracker

| Surface | PRD v2 Requirement | Current State | Owner | Due Date | Readiness Impact | Escalation |
| --- | --- | --- | --- | --- | --- | --- |
| `/api/ops/readiness` | Operator readiness distinct from HTTP liveness. | Implemented; live state remains blocked. | Platform/Ops Owner | 2026-06-20 | Blocks until all checks pass. | Infrastructure Lead |
| `/api/sources/health` | Source freshness/conflict health visible. | Implemented; live source rows need cleanup/provider follow-through. | Source Integration Owner | 2026-06-21 | Blocks if any source row is non-healthy. | Data Partnerships Owner |
| `/api/predictions/current` | Deduped current state with readiness labels/caveats. | Scaffolded in API; returns one visible row per match/type and reports hidden duplicates. Publication scope is still default because schema lacks publication scope. | Prediction API Owner | 2026-06-21 | Screen-grade until storage uniqueness and publication scope exist. | Backend Lead |
| `/api/model/promotion-gates` | Active model must beat Elo and pass calibration, segment, audit, memo, lineage, thesis gates. | Scaffolded in API; intentionally blocks missing audit/memo/source-lineage/thesis and missing segment metrics. | ML Ops Owner | 2026-06-22 | Blocks promotion until evidence exists. | ML Lead |
| `/api/matches/{id}/availability` | Explicit player availability endpoint. | Implemented; labels confirmed FIFA match-centre starters as official starter evidence, proxy expected-XI rows as proxy, and missing player availability snapshots as blocking. | Player Availability Owner | 2026-06-24 | Blocks trusted player-impact surface until availability feed/snapshots exist. | Source Integration Owner |
| `/api/publications/{run_id}/memo` | Publication memo by run. | Missing. | Publication Product Owner | 2026-06-22 | Blocks trusted publication. | Product Lead |
| `/api/publications/{run_id}/audit-pack` | Prediction audit pack by run. | Missing. | ML Ops Owner | 2026-06-22 | Blocks trusted publication/promotion. | ML Lead |
| `/api/model/thesis-tracker` | Thesis pillars, kill criteria, evidence, action triggers. | Missing. | Model Governance Owner | 2026-06-25 | Blocks model governance. | ML Lead |
| `/api/tournaments/{id}/catalysts` | Catalyst calendar for lineup, injury, kickoff, result, recalibration windows. | Missing. | Matchday Ops Owner | 2026-06-25 | Blocks matchday readiness review. | Operations Lead |
| `/api/risk/register` | Prediction risk register and mitigations. | Missing. | Risk Register Owner | 2026-06-25 | Blocks transparent caveat/degrade decisions. | Product Lead |

## Escalation Rules

- Any `Blocked` item past due must be reviewed daily by the escalation owner until resolved or explicitly accepted as a launch blocker.
- No prediction may be labeled trusted if it depends on OPS-001, OPS-003, OPS-004, OPS-005, OPS-006, OPS-007, or OPS-008.
- No model may be promoted while `/api/model/promotion-gates` returns `blocked`.
- Any provider/demo/proxy data must be labeled as expected, proxy, or demo-derived in API and UI responses.
