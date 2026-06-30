# WC26 PRD v2 Publication Evidence Layer

This layer makes PRD v2 publication governance explicit without pretending that first-class evidence tables already exist. Until dedicated tables are added, the API reads evidence from existing JSON metadata fields and returns `missing` or `blocking` when that evidence is absent.

## Evidence Sources

Prediction-run evidence lives on `prediction_runs.metadata_json`:

- `publication_memo`: supports `GET /api/publications/{run_id}/memo` and the `publication_memo_required` promotion gate.
- `audit_pack`: supports `GET /api/publications/{run_id}/audit-pack` and the `audit_pack_required` promotion gate.
- `risk_register.items`: supports `GET /api/risk/register` and the `risk_register_required` promotion gate.
- `tournament_catalysts.items`: supports `GET /api/tournaments/{id}/catalysts` and the `catalyst_calendar_required` promotion gate.

Promoted-artifact evidence lives on `model_artifacts.metadata_json` for promoted model artifacts:

- `source_lineage` or `training_data`: supports source-lineage review and the `source_lineage_required` promotion gate.
- `thesis_tracker.components`: supports `GET /api/model/thesis-tracker` and the `model_thesis_required` promotion gate.

Generated source lineage also uses current predictions, promoted artifacts, and `/api/sources/health`. Generated lineage is labeled as derived/provider evidence. It does not convert missing official data into official evidence.

## Generation

`POST /api/publication-evidence/generate` is idempotent for the requested run:

```json
{
  "run_id": "optional prediction_runs.id",
  "tournament_id": "optional competitions.id"
}
```

When `run_id` is omitted, the endpoint uses the latest live publication run. The generator writes:

- `publication_memo`, `audit_pack`, `risk_register`, and `tournament_catalysts` into the selected `prediction_runs.metadata_json`.
- `source_lineage`, `training_data`, and `thesis_tracker` into each promoted model artifact in `model_artifacts.metadata_json`.

The generator only uses existing database state: current prediction rows, run metadata, source sync health, calibration runs, model metrics, promoted artifacts, and scheduled fixtures. It does not fabricate official lineup, injury, suspension, or provider data. Missing official feeds remain caveats or blockers.

Generated evidence includes `generated_at`. Promotion gates treat missing or older-than-24-hour timestamps as stale, so stale JSON cannot satisfy a PRD evidence gate.

## Pass/Block Semantics

- Publication memo passes only when explicit memo evidence is present and recommends `publish` or `publish_with_caveats`.
- Audit pack passes only when explicit audit evidence is present, readiness is not `blocked`, and unresolved critical issue count is zero.
- Source lineage passes promotion only when promoted artifact metadata contains fresh source lineage or training-data lineage.
- Thesis tracker passes only when all required components are covered with fresh evidence: `elo_baseline`, `scoreline_model`, `lineup_features`, and `ensemble`.
- Risk register passes only when at least one risk item exists and every item has mitigation plus monitoring trigger, with no open critical blocker.
- Catalyst calendar passes only when catalyst evidence exists and every high-impact catalyst has an owner, window, prep action, and decision implication.

## Evidence Labels

All evidence responses use the PRD v2 label set:

- `official_tournament_fact`
- `provider_fact`
- `derived_calculation`
- `model_output`
- `analyst_judgment`
- `assumption`
- `disputed_or_conflicting`

Current demo/proxy data must not be labeled as official. When official lineup, availability, or provider audit evidence is missing, endpoints return `missing` or `blocking` with open items.

## Remaining Table Work

PRD v2 still calls for first-class tables including `model_publication_memos`, `prediction_audit_packs`, `prediction_audit_issues`, `prediction_decision_log`, `model_thesis_pillars`, `model_thesis_evidence`, `tournament_catalysts`, `prediction_risk_register_items`, and `model_promotion_gate_results`. The current metadata-backed layer is a truthful bridge, not the final persistence model.
