# WC26 Lineup And Availability Readiness

PRD v2 requires official lineups, evaluated expected lineups, and first-class
player availability snapshots. The backend now has durable
`player_availability_snapshots` storage plus a match-specific import API, but
the current free/public data in this repo can still partially satisfy only the
official-starter portion for covered matches unless an operator imports fresh
provider, official, or approved manual availability rows.

## Current Evidence

- `data/support/worldcup/fifa_match_centre_2026_lineups.json` contains public
  FIFA match-centre starter/substitute rows for a limited set of matches.
- Rows ingested from that file are treated as `fifa_match_centre` official
  lineup evidence only when both teams have 11 confirmed starters.
- `data/support/worldcup/fifa_world_cup_2026_squads.json` contains FIFA public
  squad rows and active squad status, but not matchday injury, suspension,
  illness, expected-return, or sidelined-player facts.
- `POST /api/matches/{id}/availability/snapshots/import` can import
  user-supplied or provider-supplied rows into
  `player_availability_snapshots`. Manual rows are accepted as auditable
  evidence, but they remain labeled `manual`, not `official`.
- `api_football_free` advertises lineup/injury coverage in registry metadata,
  but it requires `API_FOOTBALL_KEY` and has no implemented payload client here.
- `football_data_org` requires `FOOTBALL_DATA_API_TOKEN` and the current
  registry coverage is fixtures/standings, not matchday availability.
- `soccerdata_transfermarkt` is fragile and proxy-level for squad status; it is
  not an official matchday availability provider.

### Live Audit: 2026-06-19

The live Docker stack should not import availability rows right now.

- Host `data/raw/sources` only contains an `api_football_free` cache whose
  latest `payload.json` reports `lineups=0`, `lineup_players=0`, and
  `players=0`.
- Docker volume `/app/data/raw/sources` contains public/import source caches,
  but the latest payload for every source reports `lineups=0` and
  `lineup_players=0`. `openfootball_worldcup` has fixture rows only.
- `manual_public_import` advertises CSV/JSON import coverage for injuries and
  lineups, but its latest payload has zero imported rows. Do not treat provider
  metadata as player availability evidence.
- Live DB check on 2026-06-19:

```sql
SELECT COUNT(*) AS availability_snapshot_rows
FROM player_availability_snapshots;
-- 0
```

- `/api/predictions/current` is correctly returning `publication_readiness:
  "blocked"` with `official_availability_feed_missing` for current matches.

## Endpoint Semantics

- `/api/matches/{id}/availability` returns durable availability snapshots
  first when any rows exist for the match. The response source status is
  `official`, `provider`, or `manual` based on the import payload.
- The endpoint returns `official` for lineup-only evidence only for confirmed
  FIFA match-centre lineup records with 11 starters per team.
- Official lineup rows prove starter participation only. They do not prove
  non-starter availability, injury/suspension state, illness, tactical absence,
  severity, expected return, or late-player status.
- Expected XI rows from Stage 4 lineup features remain `proxy`.
- Missing rows remain `unavailable`.
- Prediction publication readiness remains `blocked` while
  `player_availability_snapshots` rows are missing, stale, incomplete, unknown,
  or low-confidence for the required match players.
- A snapshot set is fresh when required rows are no older than 6 hours at the
  prediction timestamp. Rows collected after the prediction timestamp do not
  unblock readiness; rerun predictions after import.
- A snapshot set is complete when both match teams are represented and all
  expected or confirmed starters from the latest lineup evidence have rows. If
  no lineup evidence exists, the validator requires at least 11 rows per team.

## Import Payload

Use this endpoint after mapping source player/team IDs to canonical WC26 IDs:

```http
POST /api/matches/{match_id}/availability/snapshots/import
Content-Type: application/json
```

```json
{
  "source": "manual_matchday_availability",
  "source_type": "manual",
  "as_of": "2026-06-19T18:00:00Z",
  "rows": [
    {
      "player_id": "player_united_states_001",
      "team_id": "team_united_states",
      "status": "available",
      "reason": "Cleared by matchday availability review",
      "severity": null,
      "expected_return_at": null,
      "source_record_id": "usa-001-2026-06-19T18:00:00Z",
      "confidence": 0.93,
      "metadata": {
        "operator": "matchday_desk",
        "raw_status": "available"
      }
    }
  ]
}
```

Accepted `source_type` values are `official`, `provider`, and `manual`.
Accepted `status` values are `available`, `doubtful`, `injured`, `suspended`,
`illness`, `tactical_out`, and `unknown`. `confidence` must be between `0` and
`1`. The import is idempotent for the same match, team, player, source,
`source_record_id`, and `as_of` identity.

The importer rejects rows when the team is not in the match, the player is not
known, or the player is not mapped to that team through current team membership
or match lineup evidence.

Use [player-availability-import-template.json](/Users/yhimp/Desktop/WC26/docs/operations/player-availability-import-template.json)
as the repeatable request-body template. The template is intentionally not
pre-filled with real players; each row must come from an actual provider,
official release, or approved manual matchday review.

## Live Docker Verification

Before import, confirm there is real source evidence and that the normalized
snapshot table is empty or stale:

```bash
docker compose exec -T api python - <<'PY'
import json
from pathlib import Path

root = Path("/app/data/raw/sources")
for source_dir in sorted(root.iterdir()):
    if not source_dir.is_dir():
        continue
    runs = sorted(path for path in source_dir.iterdir() if path.is_dir())
    if not runs:
        continue
    payload = runs[-1] / "payload.json"
    if not payload.exists():
        continue
    counts = json.loads(payload.read_text()).get("category_counts", {})
    print(
        source_dir.name,
        runs[-1].name,
        {
            "lineups": counts.get("lineups"),
            "lineup_players": counts.get("lineup_players"),
            "players": counts.get("players"),
            "player_match_stats": counts.get("player_match_stats"),
        },
    )
PY

docker compose exec -T db psql -U wc26 -d wc26 -c "
SELECT COUNT(*) AS availability_snapshot_rows
FROM player_availability_snapshots;
SELECT source, source_type, status, COUNT(*)
FROM player_availability_snapshots
GROUP BY 1,2,3
ORDER BY 1,2,3;"
```

After a real availability file has been mapped to canonical IDs, import one
match at a time:

```bash
MATCH_ID="match_worldcup_2026_2026_06_20_brazil_haiti_557b315531"
curl -fsS -X POST \
  "http://localhost:8000/api/matches/${MATCH_ID}/availability/snapshots/import" \
  -H "Content-Type: application/json" \
  --data @docs/operations/player-availability-import-template.json
```

The immediate import response must show:

- `completeness_status: "complete"`
- `freshness_status: "fresh"` or `freshness_status: "after_prediction"`.
  `after_prediction` is legitimate when the imported `as_of` is newer than the
  existing current prediction timestamp.
- no critical warnings except `player_availability_snapshots_after_prediction`
- `created_count + updated_count` equal to the number of evidence-backed rows
  submitted for that match

Then rerun live predictions so the prediction timestamp is after the imported
`as_of`, and verify warnings:

```bash
curl -fsS -X POST "http://localhost:8000/api/jobs/actions/run-predictions/run"
curl -fsS "http://localhost:8000/api/matches/${MATCH_ID}/availability"
curl -fsS "http://localhost:8000/api/matches/${MATCH_ID}/prediction"
curl -fsS "http://localhost:8000/api/predictions/current"
```

The availability blocker is cleared for a match only when its current prediction
no longer contains `official_availability_feed_missing`,
`player_availability_snapshots_incomplete`,
`player_availability_snapshots_stale`, or
`player_availability_snapshots_after_prediction`.

After rerun, a match that has complete current evidence should report
`freshness_status: "fresh"` from `/api/matches/${MATCH_ID}/availability`.

## External Requirements To Complete PRD v2

To remove the availability blocker in live Docker, the project needs one of:

- A live provider with official World Cup lineups plus injury/suspension or
  sidelined-player coverage, request limits, retries, raw observation storage,
  provider freshness metadata, and source health reporting.
- A completed manual/public import for every currently publishable match that
  includes canonical player ID mapping, status, reason, severity, expected
  return, source, `as_of`, confidence, owner metadata, and freshness SLA. This is
  acceptable only if product signs off that manual operation meets the matchday
  trust bar.

The durable normalized target is implemented as
`player_availability_snapshots` with the fields listed in PRD v2 section 13.3.
