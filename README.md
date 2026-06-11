# WC26 Prediction Cockpit

WC26 Prediction Cockpit is an API-backed World Cup 2026 tournament surface.
The Docker stack seeds the current 104-match FIFA World Cup 2026 schedule from
the checked-in Stage 7/OpenFootball source file and renders those fixtures in
the web app.

## Run The Stack

```bash
docker compose up --build
```

The API starts at `http://localhost:8000` and the web app starts at
`http://localhost:3000`. The API container runs Alembic migrations, loads the
Stage 7 World Cup schedule plus historical national-team training data, stores
the run as `fixture_sync`, backfills scored historical predictions for
calibration, fits the rolling calibrator, and then creates calibrated pre-match
prediction snapshots for upcoming fixtures.

## Useful Commands

```bash
docker compose run --rm api pytest
docker compose run --rm web npm test -- --run
docker compose run --rm web npm run typecheck
```

For local backend tests after installing `apps/api/requirements.txt`:

```bash
cd apps/api
PYTHONPATH=app:../../packages/wc26-model/src ../../.venv/bin/python -m pytest tests -q
```

Stage 3 adds a small root-level model package under `packages/wc26-model`; keep
that path on `PYTHONPATH` for local API jobs and tests.

## Data Source

- Official schedule basis: FIFA World Cup 2026 match schedule.
- Machine-readable fixture file: `data/raw/stage7/worldcup/worldcup_2026.json`.
- Startup loader: `python -m app.ingestion.seed_worldcup`.
- Model feedstock: deterministic Stage 7 player squads, active memberships,
  projected market values, recent appearance rows, formation history, and seed
  team ratings are generated from the checked-in public results.
- Competition filter slug: `fifa_world_cup`.

## Stage 1 Scope

- FastAPI backend with PostgreSQL-compatible SQLAlchemy models and Alembic migration.
- Deterministic competitions, seasons, teams, matches, and source mappings.
- Production fixture seed mode for the 104-match World Cup 2026 schedule,
  including group-stage teams, knockout placeholders, venues, local kickoff
  offsets, and neutral/host-country venue classification.
- Canonical `target_wdl` encoding: `H`, `D`, `A`, or `null`.
- `GET /api/matches` with server-side filtering, sorting, and pagination.
- `GET /api/matches/{match_id}` minimal detail endpoint.
- Next.js `/model` Matches tab populated only through FastAPI.

Player value, chemistry, matchup, consensus, Redis, and Celery are intentionally
out of scope for this stage.

## Stage 3 Scope

- Rolling calibration helpers in `packages/wc26-model`.
- Post-match scoring jobs for immutable prediction snapshots.
- Aggregate `model_metrics`, `calibration_runs`, and `model_alerts` persistence.
- `GET /api/model/performance`, `GET /api/model/calibration`, and `GET /api/reports`.
- Next.js `/model/performance`, `/model/calibration`, and `/reports` pages.
