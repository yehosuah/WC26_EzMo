# Source Health Readiness Semantics

PRD v2 requires source health to be visible without treating every optional
integration caveat as a publication blocker. The current readiness split is:

- Blocking core sources: `fixture_sync`, `result_sync`, `lineup_sync`,
  `player_value_sync`, and `elo_sync`.
- Caveat-only integrations: public registry providers such as `soccerdata_*`,
  `football_data_org`, `api_football_free`, `kaggle_public`, and other source
  lake enrichment providers until one is promoted to the core source contract.

`/api/sources/health` reports every source row honestly, including warning,
stale, and broken states. Each row also includes:

- `readiness_required`: whether the source belongs to the core readiness
  contract.
- `readiness_blocking`: whether the current source status blocks publication
  readiness.
- `readiness_impact`: `blocking`, `optional_caveat`, or `none`.
- `readiness_reason`: a reader-facing explanation of the classification.

`/api/ops/readiness` blocks on `readiness_blocking` rows only. Missing optional
API keys and intentionally disabled fragile adapters remain visible as caveats
and should still appear in source-health UI, but they do not block publication
unless promoted to a core provider.

## Availability Source Interpretation

Source health is necessary but not sufficient for player availability readiness.
On 2026-06-19, live Docker reported `/api/ops/readiness` as `ready` for
source-health purposes because every readiness-required source was healthy and
the seven degraded sources were optional caveats. That does not mean player
availability is publishable.

Availability publication readiness is checked at the match/prediction layer
against `player_availability_snapshots`, not by source registry metadata alone.
A provider row that advertises lineup or injury coverage is not evidence until
its payload has actual mapped player rows imported into
`player_availability_snapshots`.

Use these checks together:

```bash
curl -fsS http://localhost:8000/api/sources/health
curl -fsS http://localhost:8000/api/ops/readiness
docker compose exec -T db psql -U wc26 -d wc26 -c "
SELECT COUNT(*) AS availability_snapshot_rows
FROM player_availability_snapshots;"
curl -fsS http://localhost:8000/api/predictions/current
```

If `/api/ops/readiness` is ready but current predictions still include
`official_availability_feed_missing`, publication remains legitimately blocked
for availability until fresh complete snapshots are imported and predictions
are rerun.
