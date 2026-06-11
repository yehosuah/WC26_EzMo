# Model Stack Implementation Blueprint

> Purpose: this file is the implementation handoff for the actual model stack.
> Build from the contracts, modules, and phase order below. Keep the first
> version low-compute, public-data only, and easy to validate.

## Goal

Build a pre-match soccer predictor that returns calibrated probabilities for
the 90-minute regulation result:

- `p_home_win`
- `p_draw`
- `p_away_win`

The model should work for club or international competitions as long as the
same data contracts are populated. For WC26-style neutral-site fixtures, do not
treat the API "home" team as having normal home advantage unless the venue and
host-country features justify it.

## Non-Goals For V1

- No deep neural model.
- No live in-play prediction.
- No extra-time or penalty shootout target mixed into the 90-minute target.
- No betting/action recommendation logic.
- No scraper-heavy dependency in the core pipeline. Scrapers or unofficial
  sources belong behind adapters.
- No external consensus probabilities in the core model until the pure model is
  validated.

## Chosen Stack

Use a hybrid probabilistic stack:

1. Dynamic team rating engine.
2. Time-decayed Poisson/Dixon-Coles goal model.
3. Player value and expected lineup layer.
4. Chemistry and opponent-specific matchup layer.
5. Multiclass W-D-L blender.
6. Rolling pre-match calibrator.

The design principle:

Let the score model handle draw structure, the rating model handle broad team
strength, the lineup layer handle match-specific deviations, and calibration
correct systematic probability bias.

## Recommended Project Layout

Create this structure when implementation starts:

```text
pyproject.toml
README.md
modelStack.md
data/
  raw/
  interim/
  features/
  models/
src/
  wc26/
    __init__.py
    cli.py
    config.py
    data/
      __init__.py
      contracts.py
      entity_map.py
      ingest.py
      normalize.py
      snapshot.py
    ratings/
      __init__.py
      elo.py
    score_models/
      __init__.py
      poisson.py
      dixon_coles.py
    features/
      __init__.py
      base.py
      team_form.py
      lineup.py
      player_value.py
      goal_threat.py
      chemistry.py
      matchup.py
      tournament.py
    models/
      __init__.py
      blender.py
      calibrator.py
      registry.py
    evaluation/
      __init__.py
      metrics.py
      walk_forward.py
      reports.py
    predict.py
tests/
  test_contracts.py
  test_entity_map.py
  test_targets.py
  test_elo.py
  test_poisson.py
  test_features_no_leakage.py
  test_blender.py
  test_calibrator.py
  test_walk_forward.py
```

Preferred Python stack:

- Python 3.12.
- `pandas`, `numpy`, `scipy`, `scikit-learn`.
- `pyarrow` for Parquet files.
- `pydantic` or dataclasses for contracts.
- `typer` for CLI commands.
- `matplotlib` for calibration plots.

Use DuckDB only if data volume or joins become annoying. Start simple.

## Core Data Contracts

All feature builders must consume normalized tables, not source-specific raw
payloads. Every row that can affect prediction needs an `as_of_date` or must be
provably known before kickoff.

### `matches`

Required columns:

```text
match_id
source
competition_id
season
match_date_utc
matchday_or_round
stage
home_team_id
away_team_id
venue_id
country_id
is_neutral_site
home_score_ft
away_score_ft
status
target_wdl
```

Target encoding:

```text
H = home_score_ft > away_score_ft
D = home_score_ft == away_score_ft
A = home_score_ft < away_score_ft
```

Only compute `target_wdl` for completed matches with regulation/full-time
scores.

### `teams`

```text
team_id
canonical_name
country_id
team_type              # club or national
source_ids             # serialized mapping by source
valid_from
valid_to
```

### `competitions`

```text
competition_id
name
country_id
competition_type       # league, cup, continental, international
team_type              # club or national
season
league_tier
has_neutral_sites
```

### `players`

```text
player_id
canonical_name
birth_date
primary_position
country_id
source_ids
```

### `lineups`

```text
match_id
team_id
player_id
is_starter
position
role
minutes
formation
as_of_date
```

For confirmed lineups, `as_of_date` should be the publish timestamp when
available. For historical public data without timestamps, treat confirmed
lineups as post-match data and only use them in retrospective analysis unless
the prediction scenario explicitly assumes lineups are known.

### `player_values`

```text
player_id
team_id
as_of_date
market_value
currency
source
```

Use the latest value with `as_of_date <= match_date_utc`.

### `team_match_stats`

```text
match_id
team_id
as_of_date
shots
shots_on_target
xg
possession
crosses
long_balls
set_piece_xg
pressing_proxy
fouls
```

Missing public stats are allowed. Feature builders must emit missingness flags
instead of silently imputing everything.

### `predictions`

```text
match_id
model_version
feature_set_version
prediction_time_utc
p_home_win
p_draw
p_away_win
raw_p_home_win
raw_p_draw
raw_p_away_win
calibration_version
```

Probabilities must be finite and sum to 1 within `1e-6`.

## Source Adapter Priority

Implement source adapters in this order:

1. Fixture/results adapter with match dates, teams, competition, and scores.
2. Team rating adapter or seed-rating import.
3. Public team/player stat adapter.
4. Player value adapter.
5. Optional event-data adapter for research features.
6. Optional consensus-probability adapter for benchmarking only.

For club football, ClubElo-style ratings are useful as a seed or benchmark. For
international competitions, use a national-team rating source or derive ratings
from historical international results. The rating engine must not assume clubs
only.

## Pipeline

Use this chronological pipeline:

```text
raw data
  -> normalize entities
  -> build historical snapshots
  -> update team ratings through time
  -> build base score-model probabilities
  -> build player, lineup, chemistry, matchup, and tournament features
  -> train blender on past matches only
  -> fit calibrator on past predictions only
  -> predict future fixtures
  -> evaluate completed fixtures
```

Preferred CLI commands once implemented:

```bash
python -m wc26.cli ingest --source fixtures
python -m wc26.cli normalize
python -m wc26.cli train --as-of 2026-06-01
python -m wc26.cli evaluate --start 2025-08-01 --end 2026-06-01
python -m wc26.cli predict --fixtures data/interim/upcoming_fixtures.parquet
```

## Leakage Rules

These are implementation blockers, not suggestions:

- Every feature for match `m` must be computed from data with
  `as_of_date <= prediction_time_utc`.
- Ratings must be updated after a match, never before predicting that match.
- Calibrators train on stored out-of-sample or strictly prior predictions.
- Confirmed lineups are allowed only when the prediction timestamp is after the
  lineup publish timestamp.
- Market values, standings, injuries, and player stats must be selected by
  as-of date.
- Team and player mappings should be versioned. Do not let a future rename or
  transfer rewrite historical identity.
- Walk-forward validation must reproduce the same update order used in
  production prediction.

## Model Interfaces

Use small model components with explicit inputs and outputs.

### Probability Triplet

Every model that returns W-D-L probabilities should use the same shape:

```text
{
  "p_home_win": float,
  "p_draw": float,
  "p_away_win": float
}
```

Validation:

```text
all probabilities are finite
all probabilities are >= 0
sum probabilities == 1 within tolerance
```

### Base Model Output

Each base model should emit:

```text
match_id
as_of_date
model_name
p_home_win
p_draw
p_away_win
diagnostics
```

Diagnostics should include enough context to debug one bad prediction, such as
`elo_diff`, `lambda_home`, `lambda_away`, lineup certainty, or missing feature
counts.

## Base Model 1: Dynamic Team Rating

Start with Elo. Add Glicko-style uncertainty later only if validation says it
helps.

Expected home result:

```text
expected_home = sigmoid((rating_home - rating_away + home_advantage) / scale)
```

Update after a completed match:

```text
rating_home += k_factor * match_weight * (actual_home - expected_home)
rating_away -= k_factor * match_weight * (actual_home - expected_home)
```

Where:

```text
actual_home = 1.0 for home win
actual_home = 0.5 for draw
actual_home = 0.0 for away win
```

Implementation notes:

- Store pre-match and post-match ratings.
- Make home advantage competition-specific.
- Set home advantage near zero for neutral-site matches.
- Use separate K values for league, cup, continental, international, friendly,
  and knockout matches.
- Emit uncertainty proxies before implementing real Glicko:
  `days_since_last_match`, `recent_match_count`, `new_team_flag`,
  `cross_competition_flag`, `squad_turnover_index`.

Minimum rating features:

```text
elo_home
elo_away
elo_diff
elo_diff_with_home_advantage
recent_elo_change_home
recent_elo_change_away
rating_uncertainty_home
rating_uncertainty_away
```

Test cases:

- A win increases the winner rating and decreases the loser rating.
- A draw between mismatched teams moves ratings toward each other.
- Neutral-site matches do not apply standard home advantage.
- Replaying matches chronologically produces deterministic ratings.

## Base Model 2: Goal-Generation Model

Use a time-decayed Poisson score model first. Add Dixon-Coles low-score
correction after the basic score model passes validation.

Model:

```text
G_home ~ Poisson(lambda_home)
G_away ~ Poisson(lambda_away)

log(lambda_home) = alpha + home_advantage + attack_home - defense_away + X_home_away * beta
log(lambda_away) = alpha + attack_away - defense_home + X_away_home * beta
```

Convert score probabilities into W-D-L:

```text
p_home_win = sum(P(i, j) for i > j)
p_draw     = sum(P(i, j) for i == j)
p_away_win = sum(P(i, j) for i < j)
```

Implementation notes:

- Use `max_goals = 10` for the first version.
- Compute the capped score grid and renormalize the capped probability mass.
- Clamp lambdas to a reasonable range before scoring, for example `[0.05, 6.0]`.
- Fit with time-decayed sample weights.
- Use half-lives:
  - 180 to 365 days for team strength.
  - 90 to 180 days for recent attack/defense form.
  - 30 to 90 days for player and lineup form.

Test cases:

- Score-grid W-D-L probabilities sum to 1.
- Equal lambdas produce symmetric home/away probabilities when home advantage is
  zero.
- Higher `lambda_home` increases `p_home_win`.
- Time-decay weights decrease as match age increases.

## Player Value And Expected Lineup Layer

This layer should improve matches where team-level strength is misleading.

Player quality:

```text
player_quality =
  z(log1p(market_value))
  + a1 * z(minutes_share)
  + a2 * z(recent_form)
  + a3 * z(position_adjusted_output)
```

Use position groups:

```text
GK
CB
FB
DM
CM
AM
Winger
ST
```

Aggregate expected XI strength:

```text
xi_attack
xi_midfield
xi_defense
xi_keeper
xi_total
```

Expected lineup modes:

- Confirmed lineup mode: use actual starting XI only when available before
  prediction time.
- Expected lineup mode: estimate starters from recent starts, minutes, rest
  days, position depth, and formation history.

Initial start score:

```text
start_score =
  0.45 * started_last_match
  + 0.25 * starts_last_5 / 5
  + 0.20 * minutes_last_5 / 450
  + 0.10 * season_minutes_share
```

Choose a legal XI from candidate formations:

```text
4-3-3
4-2-3-1
4-4-2
3-4-3
3-5-2
5-3-2
```

Minimum lineup features:

```text
expected_xi_value_home
expected_xi_value_away
xi_value_diff
attack_value_vs_defense_diff
midfield_value_diff
gk_value_diff
expected_missing_value_home
expected_missing_value_away
lineup_certainty_home
lineup_certainty_away
lineup_certainty_diff
```

Test cases:

- Missing player values produce explicit missingness features.
- Expected XI contains exactly 11 starters when enough eligible players exist.
- Confirmed lineups are rejected if their publish/as-of timestamp is after the
  prediction timestamp.
- Position-group sums are stable under player ordering.

## Individual Goal-Threat Layer

Even though the target is W-D-L, goal threat helps estimate whether the lineup
has enough scoring power.

```text
goal_threat =
  b1 * recent_goals_per_90
  + b2 * recent_xg_per_90
  + b3 * shots_per_90
  + b4 * minutes_probability
```

Fallback features when xG is unavailable:

```text
non_penalty_goals_per_90
shots_per_90
shots_on_target_per_90
attacking_third_touches
team_attacking_strength
```

Distribute team expected goals across likely starters:

```text
share_player = exp(goal_threat_player) / sum(exp(goal_threat_starter))
expected_player_xg = share_player * lambda_team
```

Minimum goal-threat features:

```text
home_top1_goal_threat
home_top3_goal_threat
away_top1_goal_threat
away_top3_goal_threat
goal_threat_diff
home_goal_threat_concentration
away_goal_threat_concentration
home_missing_goal_threat
away_missing_goal_threat
```

## Chemistry Layer

Build a football-grounded chemistry metric from continuity and role
relationships.

Pair chemistry:

```text
chem_i_j =
  a * minutes_together
  + b * co_start_rate
  + c * recentness
  + d * role_compatibility
```

Use only tactically meaningful edges:

```text
GK-CB
CB-CB
CB-FB
CB-DM
DM-CM
CM-AM
FB-Winger
Winger-ST
AM-ST
```

Lineup chemistry:

```text
lineup_chemistry = mean(chem_i_j for tactical edges in expected XI)
```

Minimum chemistry features:

```text
lineup_chemistry_home
lineup_chemistry_away
lineup_chemistry_diff
defensive_chemistry_diff
midfield_chemistry_diff
attacking_chemistry_diff
left_side_chemistry_diff
right_side_chemistry_diff
central_spine_continuity_diff
formation_stability_diff
```

Implementation notes:

- Formation stability should use formation entropy over recent matches.
- Central spine is GK, CBs, DM/CM, AM/ST.
- New signings and out-of-position players should reduce certainty before they
  become strong negative features.

## Opponent-Specific Matchup Layer

Create interaction features between the expected home XI and expected away XI.

Zone matchups:

```text
home_left_attack_vs_away_right_defense
home_right_attack_vs_away_left_defense
home_central_attack_vs_away_central_defense
home_midfield_control_vs_away_midfield_control
home_aerial_threat_vs_away_aerial_defense
home_press_resistance_vs_away_pressing
home_transition_attack_vs_away_transition_defense
```

Example:

```text
home_left_matchup =
  quality(home_LW) + quality(home_LB)
  - quality(away_RB) - quality(away_RCB)
```

Start with hand-built style interactions:

```text
home_crossing_rate * away_aerial_weakness
home_pressing_rate * away_turnover_rate
home_transition_rate * away_high_line_proxy
home_set_piece_threat * away_set_piece_weakness
```

Minimum matchup features:

```text
zone_matchup_diff
style_matchup_diff
chemistry_matchup_diff
attack_vs_defense_value_diff
midfield_control_diff
gk_shot_stopping_diff
```

## Tournament And Context Layer

Every match should include competition context:

```text
competition_id
country_id
league_tier
competition_type
group_or_knockout
round
stage_importance
days_until_next_match
days_since_last_match
travel_proxy
rotation_risk
table_pressure
is_neutral_site
host_country_match_flag
```

Competition-level rates:

```text
home_advantage_by_competition
draw_rate_by_competition
goal_rate_by_competition
upset_rate_by_competition
rotation_rate_by_competition
```

For league matches:

```text
points_to_title
points_to_top4
points_to_relegation
points_to_promotion
matches_remaining
must_win_pressure
```

For group stages:

```text
qualification_probability_proxy
needs_win_flag
already_qualified_flag
already_eliminated_flag
```

Keep pressure features standings-based. Do not over-model psychology.

## Final W-D-L Blender

Start with multinomial logistic regression with L2 regularization.

Second choice, after the logistic baseline is stable:

```text
shallow gradient boosted trees
```

Blender inputs:

```text
elo_p_home
elo_p_draw_approx
elo_p_away
poisson_p_home
poisson_p_draw
poisson_p_away
elo_diff
attack_strength_diff
defense_strength_diff
recent_form_diff
rest_diff
home_advantage
xi_value_diff
attack_value_vs_defense_diff
midfield_value_diff
gk_value_diff
missing_value_diff
missing_goal_threat_diff
lineup_certainty_diff
lineup_chemistry_diff
central_spine_continuity_diff
formation_stability_diff
left_side_matchup
right_side_matchup
central_matchup
aerial_matchup
set_piece_matchup
transition_matchup
competition_id
league_tier
knockout_flag
group_stage_flag
match_importance
table_pressure_diff
rotation_risk_diff
```

Output:

```text
raw_p = softmax(X * beta)
final_p = calibrator(raw_p)
```

Implementation notes:

- Use one-hot or target-safe encodings for competition/category features.
- Fit the blender only on rows with base model probabilities generated from
  past-only data.
- Keep the pure model and consensus-augmented model as separate model versions.

## Calibration Layer

Calibration is mandatory.

Start with multiclass temperature scaling or vector scaling. Add Dirichlet
calibration when the stored prediction history is large enough.

Dirichlet-style form:

```text
p_calibrated = softmax(A * log(p_raw) + b)
```

Implementation notes:

- Clamp raw probabilities before `log`, for example `epsilon = 1e-6`.
- Train the calibrator on recent prior predictions only.
- Use a rolling calibration window of 500 to 3000 matches when enough history
  exists.
- If there is not enough history, use uncalibrated probabilities plus a warning
  in diagnostics.

Rolling update order:

```text
for match in chronological_order:
    predict with current model state
    store raw prediction
    store calibrated prediction
    observe result when completed
    update ratings
    update player and lineup history
    update calibration buffer
    refit lightweight calibrator on prior stored predictions
```

## Optional Consensus Probabilities

Do not use consensus probabilities in the first pure model. Add them only as:

1. Benchmark.
2. Optional feature in a separate consensus-augmented model.
3. Disagreement diagnostic.

Consensus features:

```text
consensus_p_home
consensus_p_draw
consensus_p_away
model_minus_consensus_home
model_minus_consensus_draw
model_minus_consensus_away
consensus_entropy
```

Disagreement gap:

```text
gap = 0.5 * sum(abs(p_model_c - p_consensus_c) for c in [H, D, A])
```

Interpretation:

```text
small gap + high confidence = model agrees with public consensus
large gap + high model uncertainty = probably noise
large gap + low model uncertainty = inspect features manually
large gap + poor calibration = model is probably wrong
```

## Validation Protocol

Use walk-forward validation. Never use a random split for the primary score.

Example:

```text
train:      2018-2022
calibrate: 2022-2023
test:      2023-2024

train:      2019-2023
calibrate: 2023-2024
test:      2024-2025
```

Metrics:

```text
log_loss
multiclass_brier
ranked_probability_score
expected_calibration_error_by_class
draw_calibration_error
favorite_calibration_error
accuracy
top_probability_hit_rate
```

Baselines:

```text
global_historical_prior
competition_specific_prior
elo_only
poisson_only
lineup_value_only
full_pure_stack
optional_consensus_benchmark
optional_consensus_augmented_stack
```

Acceptance gates:

- Full pure stack should improve log loss or Brier over Elo-only and
  Poisson-only on walk-forward tests.
- Calibration should improve classwise calibration without materially worsening
  log loss.
- Draw calibration must be inspected separately.
- If a feature group improves accuracy but worsens log loss, keep it out until
  recalibrated or redesigned.

## Implementation Phases

### Phase 0: Scaffold

Create project structure, package metadata, config, and test runner.

Acceptance:

```text
python -m pytest
```

passes with smoke tests.

### Phase 1: Normalized Match Data

Implement `data/contracts.py`, `data/entity_map.py`, `data/ingest.py`, and
`data/normalize.py`.

Acceptance:

- Completed matches produce `target_wdl`.
- Future fixtures have null target.
- Team IDs are stable across sources.
- Tests cover duplicate team names and neutral-site matches.

### Phase 2: Chronological Snapshots

Implement `data/snapshot.py`.

Acceptance:

- Given a prediction timestamp, feature builders receive only eligible rows.
- Leakage tests fail if a future row is included.

### Phase 3: Elo Rating Engine

Implement `ratings/elo.py`.

Acceptance:

- Pre-match ratings are available for every match after initialization.
- Ratings update deterministically in chronological order.
- Neutral-site home advantage behaves correctly.

### Phase 4: Poisson Score Model

Implement `score_models/poisson.py`.

Acceptance:

- Emits valid W-D-L probabilities.
- Beats global historical prior on walk-forward log loss before adding lineup
  features.

### Phase 5: Evaluation Harness

Implement `evaluation/metrics.py`, `evaluation/walk_forward.py`, and
`evaluation/reports.py`.

Acceptance:

- Walk-forward evaluation stores predictions, metrics, and calibration plots.
- Baseline comparison is reproducible from one command.

### Phase 6: Blender And Calibration

Implement `models/blender.py`, `models/calibrator.py`, and `models/registry.py`.

Acceptance:

- Blender trains on base model outputs and engineered features.
- Calibrator trains only on prior predictions.
- Final probabilities are valid and improve calibration diagnostics.

### Phase 7: Player Value And Expected Lineups

Implement `features/player_value.py`, `features/lineup.py`, and
`features/goal_threat.py`.

Acceptance:

- Expected XI generation returns legal lineups.
- Missing player data emits missingness indicators.
- Feature group is evaluated as an ablation before being included by default.

### Phase 8: Chemistry And Matchups

Implement `features/chemistry.py` and `features/matchup.py`.

Acceptance:

- Chemistry graph uses tactical edges only.
- Matchup features are symmetric enough to debug from either team perspective.
- Feature group is evaluated as an ablation before being included by default.

### Phase 9: Optional Consensus Benchmark

Implement a consensus adapter only after the pure stack has a clean
walk-forward report.

Acceptance:

- Consensus benchmark is reported separately.
- Consensus-augmented model has a distinct model version.
- Pure model predictions remain available.

## Update Cadence

After every completed match:

```text
update match result database
update Elo ratings
update recent form features
update player minutes and starts when available
update chemistry graph when lineup data is available
```

After each matchday or batch:

```text
refit calibrator
refresh evaluation report
```

Weekly or monthly:

```text
refit Poisson parameters
refit blender
run ablation comparison
```

## First Implementation Target

The first useful version should be:

```text
fixture/results data
team entity map
target builder
Elo engine
Poisson W-D-L model
walk-forward evaluator
multinomial logistic blender
simple calibrator
prediction CLI
```

Only after that version produces trustworthy walk-forward metrics should player
value, lineup, chemistry, matchup, and consensus layers be added.

## Thesis Framing

A low-compute, public-data soccer W-D-L model can improve over simple
team-strength predictors by combining dynamic ratings, score-generation
probabilities, lineup valuation, player goal threat, chemistry, and
opponent-specific matchup features, then using rolling pre-match calibration to
stay probabilistically honest over time.
