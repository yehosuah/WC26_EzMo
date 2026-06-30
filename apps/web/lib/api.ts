export type TargetWdl = "H" | "D" | "A" | null;

export type MatchRow = {
  match_id: string;
  kickoff_at: string;
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  stage: string | null;
  round: string | null;
  home_team: {
    id: string;
    slug: string;
    name: string;
  };
  away_team: {
    id: string;
    slug: string;
    name: string;
  };
  status: string;
  result: {
    home_score_ft: number | null;
    away_score_ft: number | null;
    target_wdl: TargetWdl;
  };
  neutral_site: {
    is_neutral_site: boolean;
    venue_type: string;
    venue_name: string | null;
    venue_city: string | null;
    venue_country_code: string | null;
  };
};

export type MatchListResponse = {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  items: MatchRow[];
};

export type MatchDetail = MatchRow & {
  season: string;
  lineup: MatchLineup;
  chemistry: MatchChemistry;
  matchups: Matchups;
};

export type DataQualityWarning = {
  severity: string;
  code: string;
  message: string;
  team_id?: string | null;
  player_id?: string | null;
};

export type HealthStatus = "healthy" | "warning" | "stale" | "broken";

export type LineupStarter = {
  player_id: string;
  player_name: string;
  team_id: string;
  primary_position: string | null;
  position_group: string;
  assigned_position: string;
  start_score: number;
  started_last_match: number;
  starts_last_5: number;
  minutes_last_5: number;
  season_minutes_share: number;
  recent_minutes_missing: boolean;
  market_value: number | null;
  market_value_currency: string | null;
  market_value_as_of: string | null;
  market_value_missing: boolean;
};

export type TeamLineup = {
  team_id: string;
  status: "unavailable" | "expected" | "confirmed";
  formation: string | null;
  lineup_certainty: number;
  expected_xi_value: number;
  expected_missing_value: number;
  position_values: Record<string, number>;
  warnings: DataQualityWarning[];
  starters: LineupStarter[];
};

export type PlayerImpact = {
  player_id: string;
  player_name: string;
  team_id: string;
  side: "home" | "away";
  position_group: string;
  market_value: number;
  market_value_currency: string | null;
  start_score: number;
  xi_value_share: number;
  impact_label: string;
};

export type MatchLineup = {
  status: "unavailable" | "expected" | "confirmed";
  home: TeamLineup;
  away: TeamLineup;
  features: Record<string, number>;
  warnings: DataQualityWarning[];
  player_impacts: PlayerImpact[];
};

export type PairChemistry = {
  player_ids: string[];
  edge: string[];
  score: number;
  certainty: number;
  minutes_together: number;
  co_starts: number;
  shared_matches: number;
  side: string;
};

export type TeamChemistry = {
  team_id: string;
  summary: Record<string, number>;
  pair_links: PairChemistry[];
  warnings: DataQualityWarning[];
};

export type MatchChemistry = {
  status: "available" | "unavailable";
  feature_version: string;
  home: TeamChemistry | null;
  away: TeamChemistry | null;
  features: Record<string, number>;
  warnings: DataQualityWarning[];
};

export type Matchups = {
  status: "available" | "unavailable";
  feature_version: string;
  features: Record<string, number>;
  explanations: Record<string, Record<string, number>>;
  warnings: DataQualityWarning[];
};

export type PredictionComponent = {
  id: string;
  component_name: string;
  p_home: number;
  p_draw: number;
  p_away: number;
  weight: number;
  impact_home: number;
  impact_draw: number;
  impact_away: number;
  summary: string;
  details: Record<string, unknown>;
};

export type MatchPredictionDetail = {
  id: string;
  match_id: string;
  prediction_run_id: string;
  model_version: string;
  feature_version: string;
  calibration_version: string;
  predicted_at: string;
  prediction_type: string;
  raw_p_home: number;
  raw_p_draw: number;
  raw_p_away: number;
  p_home: number;
  p_draw: number;
  p_away: number;
  predicted_class: "H" | "D" | "A";
  confidence: "low" | "medium" | "high";
  entropy: number;
  is_calibrated: boolean;
  status: string;
  components: PredictionComponent[];
  publication_readiness: "ready_to_publish" | "publish_with_caveats" | "screen_grade" | "blocked";
  warnings: DataQualityWarning[];
  why_uncertain: string[];
  what_would_change_this: string[];
};

export type PredictionSnapshotSummary = {
  prediction_id: string;
  prediction_run_id: string;
  predicted_at: string;
  model_version: string;
  feature_version: string;
  calibration_version: string;
  probabilities: ProbabilityTriplet;
  predicted_class: "H" | "D" | "A";
  confidence: "low" | "medium" | "high";
  status: string;
};

export type PredictionMovementSummary = {
  previous_prediction_id: string;
  current_prediction_id: string;
  delta_home: number;
  delta_draw: number;
  delta_away: number;
  largest_delta_class: "H" | "D" | "A";
  changed_predicted_class: boolean;
  review_label: string;
  review_reason: string;
  drivers: string[];
};

export type MatchPredictionHistoryResponse = {
  match_id: string;
  snapshots: PredictionSnapshotSummary[];
  movement: PredictionMovementSummary | null;
};

export type MetricComparisonRow = {
  model_key: string;
  label: string;
  model_version: string;
  calibration_version: string;
  sample_count: number;
  metrics: Record<string, number>;
};

export type RollingMetricRow = {
  model_key: string;
  metric_name: string;
  metric_value: number;
  sample_count: number;
  window_start: string;
  window_end: string;
};

export type PredictionCall = {
  prediction_id: string;
  match_id: string;
  home_team: string;
  away_team: string;
  kickoff_at: string;
  predicted_class: "H" | "D" | "A";
  result_wdl: "H" | "D" | "A";
  confidence: string;
  top_probability: number;
  log_loss: number;
  brier_score: number;
  ranked_probability_score: number;
};

export type ModelWarning = {
  severity: "info" | "warning" | "critical";
  code: string;
  message: string;
  metric_name?: string | null;
  metric_value?: number | null;
};

export type EvidenceStatus = "present" | "generated" | "missing" | "stale" | "blocking";

export type ModelPromotionGate = {
  code: string;
  status: "passed" | "warning" | "blocked";
  message: string;
  metric_name?: string | null;
  metric_value?: number | null;
  threshold?: number | null;
  decision_impact: string;
};

export type ModelPromotionGatesResponse = {
  generated_at: string;
  status: "passed" | "warning" | "blocked";
  summary: {
    gates_passed: number;
    gates_warning: number;
    gates_blocked: number;
    required_log_loss_lift_pct: number;
    best_model_key: string | null;
  };
  gates: ModelPromotionGate[];
  warnings: ModelWarning[];
};

export type EvidenceOpenItem = {
  code: string;
  description: string;
  owner?: string | null;
  deadline?: string | null;
  readiness_impact?: string | null;
  status: string;
  evidence_label?: string;
};

export type ModelPublicationMemoResponse = {
  memo_id: string;
  run_id: string;
  generated_at: string;
  evidence_status: EvidenceStatus;
  recommendation: "publish" | "publish_with_caveats" | "screen_grade_only" | "block";
  decision_hinge: string;
  source_scope: Record<string, unknown>;
  model_scope: Record<string, unknown>;
  material_outputs: Record<string, unknown>;
  open_items: EvidenceOpenItem[];
};

export type PredictionAuditPackResponse = {
  audit_pack_id: string;
  run_id: string;
  generated_at: string;
  evidence_status: EvidenceStatus;
  readiness_label: "ready_to_publish" | "publish_with_caveats" | "screen_grade" | "blocked";
  calculation_integrity: Record<string, unknown>;
  source_integrity: Record<string, unknown>;
  decision_readiness: Record<string, unknown>;
  issues: Array<{
    code: string;
    severity: "info" | "warning" | "critical";
    category: string;
    finding: string;
    decision_impact: string;
    status: string;
  }>;
  unresolved_critical_issue_count: number;
};

export type ModelThesisTrackerResponse = {
  generated_at: string;
  evidence_status: EvidenceStatus;
  summary: {
    required_components: string[];
    covered_components: string[];
    missing_components: string[];
    kill_criteria_breaches: number;
  };
};

export type ModelPerformanceResponse = {
  generated_at: string;
  summary: {
    scored_predictions: number;
    best_model_key: string | null;
    warnings_count: number;
  };
  model_comparison: MetricComparisonRow[];
  rolling_metrics: RollingMetricRow[];
  best_calls: PredictionCall[];
  worst_calls: PredictionCall[];
  warnings: ModelWarning[];
};

export type CalibrationBucket = {
  outcome_class: "H" | "D" | "A";
  bucket_index: number;
  label: string;
  lower_bound: number;
  upper_bound: number;
  count: number;
  avg_predicted: number | null;
  observed_rate: number | null;
  calibration_error: number | null;
};

export type ConfidenceBucket = {
  label: string;
  lower_bound: number;
  upper_bound: number;
  count: number;
  accuracy: number | null;
  avg_confidence: number | null;
  avg_log_loss: number | null;
  avg_brier_score: number | null;
};

export type ModelCalibrationResponse = {
  generated_at: string;
  sample_count: number;
  draw_calibration_error: number;
  classwise_buckets: CalibrationBucket[];
  confidence_buckets: ConfidenceBucket[];
  warnings: ModelWarning[];
};

export type ModelRunRow = {
  run_id: string;
  model_version: string;
  feature_version: string;
  calibration_version: string;
  started_at: string;
  completed_at: string | null;
  status: string;
  predictions_count: number;
  metadata: Record<string, unknown>;
};

export type ModelRunsResponse = {
  generated_at: string;
  runs: ModelRunRow[];
};

export type ModelRunPredictionRow = {
  prediction_id: string;
  match_id: string;
  home_team: string;
  away_team: string;
  kickoff_at: string;
  probabilities: ProbabilityTriplet;
  predicted_class: "H" | "D" | "A";
  confidence: string;
  status: string;
};

export type ModelRunDetailResponse = {
  generated_at: string;
  run: ModelRunRow;
  predictions: ModelRunPredictionRow[];
};

export type ProbabilityTriplet = {
  p_home: number;
  p_draw: number;
  p_away: number;
};

export type ModelDisagreementRow = {
  match_id: string;
  home_team: string;
  away_team: string;
  kickoff_at: string;
  disagreement_type: string;
  baseline: string;
  gap: number;
  largest_delta_class: "H" | "D" | "A";
  model_top_class: "H" | "D" | "A";
  baseline_top_class: "H" | "D" | "A";
  review_label: string;
  review_reason: string;
  model_probabilities: ProbabilityTriplet;
  baseline_probabilities: ProbabilityTriplet;
};

export type ModelPredictionCoverage = {
  total_scheduled: number;
  predicted_scheduled: number;
  missing_scheduled: number;
  coverage_rate: number;
};

export type ModelConfidenceCounts = {
  low: number;
  medium: number;
  high: number;
};

export type ModelPredictionDistribution = {
  scheduled_prediction_count: number;
  average_top_probability: number | null;
  confidence_counts: ModelConfidenceCounts;
  duplicate_current_prediction_count: number;
};

export type ModelCalibrationMismatch = {
  is_mismatch: boolean;
  latest_run_calibration: string | null;
  latest_trained_calibration: string | null;
  severity: "info" | "warning" | "critical";
  message: string;
};

export type ModelStaleInputRow = {
  match_id: string;
  home_team: string;
  away_team: string;
  kickoff_at: string;
  code: string;
  severity: "info" | "warning" | "critical";
  input_name: string;
  message: string;
};

export type ModelCommandCenterResponse = {
  generated_at: string;
  tournament: {
    id: string;
    slug: string;
    name: string;
  } | null;
  latest_run: ModelRunRow | null;
  prediction_coverage: ModelPredictionCoverage;
  prediction_distribution: ModelPredictionDistribution;
  calibration_mismatch: ModelCalibrationMismatch;
  disagreements: ModelDisagreementRow[];
  stale_inputs: ModelStaleInputRow[];
  warnings: ModelWarning[];
};

export type ModelArtifactRow = {
  artifact_id: string;
  model_key: string;
  model_version: string;
  artifact_type: string;
  status: string;
  checksum: string | null;
  feature_version: string | null;
  package_version: string | null;
  class_order: string[];
  required_columns: string[];
  created_at: string;
  promoted_at: string | null;
  superseded_at: string | null;
  metadata: Record<string, unknown>;
};

export type ModelArtifactsResponse = {
  generated_at: string;
  artifacts: ModelArtifactRow[];
};

export type ModelFeatureImportanceRow = {
  feature_name: string;
  feature_group: string;
  weight: number;
  included_in_active_model: boolean;
  source: string;
  artifact_version: string | null;
  model_key: string | null;
  feature_version: string | null;
  importance_type: string | null;
  rank: number | null;
  raw_value: number | null;
  normalized_importance: number | null;
  validation_lift?: Record<string, unknown> | null;
};

export type ModelFeatureImportanceResponse = {
  generated_at: string;
  features: ModelFeatureImportanceRow[];
  warnings: ModelWarning[];
};

export type ModelDriftMetric = {
  metric_name: string;
  latest_value: number | null;
  previous_value: number | null;
  delta: number | null;
  sample_count: number;
};

export type ModelDriftResponse = {
  generated_at: string;
  metrics: ModelDriftMetric[];
  warnings: ModelWarning[];
};

export type TournamentSummaryRow = {
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  season: string | null;
  competition_type: string;
  team_type: string;
  current_stage: string | null;
  next_kickoff_at: string | null;
  matches_total: number;
  upcoming_matches: number;
  completed_matches: number;
  matches_predicted: number;
  data_health_status: "healthy" | "warning" | "stale" | "broken";
  warnings: ModelWarning[];
};

export type TournamentListResponse = {
  generated_at: string;
  tournaments: TournamentSummaryRow[];
};

export type TournamentDetailResponse = {
  generated_at: string;
  summary: TournamentSummaryRow;
};

export type TournamentStageRound = {
  stage: string | null;
  round: string | null;
  scheduled: number;
  completed: number;
  predicted: number;
};

export type TournamentStageResponse = {
  generated_at: string;
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  current_stage: string | null;
  current_round: string | null;
  stage_type: "group" | "knockout" | "league" | "mixed" | "unknown";
  rounds: TournamentStageRound[];
  pressure_context: DataQualityWarning[];
};

export type TournamentMatchPrediction = {
  prediction_id: string;
  prediction_run_id: string;
  model_version: string;
  feature_version: string;
  calibration_version: string;
  predicted_at: string;
  probabilities: ProbabilityTriplet;
  predicted_class: "H" | "D" | "A";
  confidence: "low" | "medium" | "high";
  status: string;
  log_loss: number | null;
  brier_score: number | null;
};

export type TournamentMatchRow = {
  match_id: string;
  kickoff_at: string;
  stage: string | null;
  round: string | null;
  home_team: {
    id: string;
    slug: string;
    name: string;
  };
  away_team: {
    id: string;
    slug: string;
    name: string;
  };
  status: string;
  result: MatchRow["result"];
  neutral_site: MatchRow["neutral_site"];
  prediction: TournamentMatchPrediction | null;
  importance: string;
  lineup_certainty: number | null;
  data_warnings: DataQualityWarning[];
};

export type TournamentMatchesResponse = {
  generated_at: string;
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  matches: TournamentMatchRow[];
};

export type StandingRow = {
  rank: number;
  team: {
    id: string;
    slug: string;
    name: string;
  };
  played: number;
  won: number;
  drawn: number;
  lost: number;
  goals_for: number;
  goals_against: number;
  goal_difference: number;
  points: number;
  form: Array<"W" | "D" | "L">;
};

export type TournamentStandingsResponse = {
  generated_at: string;
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  stage_type: "group" | "knockout" | "league" | "mixed" | "unknown";
  standings: StandingRow[];
  bracket_rounds: TournamentStageRound[];
  warnings: DataQualityWarning[];
};

export type TournamentPredictionScoreRow = {
  prediction_id: string;
  match_id: string;
  home_team: string;
  away_team: string;
  predicted_class: "H" | "D" | "A";
  result_wdl: "H" | "D" | "A" | null;
  probabilities: ProbabilityTriplet;
  confidence: string;
  log_loss: number | null;
  brier_score: number | null;
};

export type TournamentCalibrationRow = {
  outcome_class: "H" | "D" | "A";
  average_predicted: number;
  observed_rate: number | null;
  calibration_error: number | null;
  sample_count: number;
};

export type TournamentModelSummaryResponse = {
  generated_at: string;
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  matches_predicted: number;
  upcoming_matches: number;
  completed_matches: number;
  log_loss: number | null;
  multiclass_brier: number | null;
  draw_calibration_error: number | null;
  home_calibration_error: number | null;
  away_calibration_error: number | null;
  average_confidence: number | null;
  average_goals: number | null;
  draw_rate: number | null;
  upset_rate: number | null;
  data_completeness: number;
  model_versions: string[];
  feature_versions: string[];
  calibration_versions: string[];
  calibration: TournamentCalibrationRow[];
  best_predictions: TournamentPredictionScoreRow[];
  worst_predictions: TournamentPredictionScoreRow[];
  warnings: ModelWarning[];
};

export type TournamentDataQualityResponse = {
  generated_at: string;
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  health_status: HealthStatus;
  fixture_coverage: number;
  result_coverage: number;
  prediction_coverage: number;
  scored_prediction_coverage: number;
  lineup_snapshot_coverage: number;
  feature_snapshot_coverage: number;
  data_completeness: number;
  warnings: DataQualityWarning[];
};

export type DataHealthSummary = {
  fixtures_total: number;
  scheduled_matches: number;
  completed_matches: number;
  predictions_total: number;
  missing_predictions: number;
  unscored_predictions: number;
  unmatched_teams: number;
  unmatched_players: number;
  open_issues: number;
};

export type DataHealthSourceStatus = {
  source_key: string;
  source_type: string;
  status: HealthStatus;
  last_success_at: string | null;
  last_attempt_at: string | null;
  records_seen: number;
  message: string;
};

export type DataHealthJobStatus = {
  job_key: string;
  status: HealthStatus;
  last_success_at: string | null;
  last_attempt_at: string | null;
  message: string;
};

export type DataHealthResponse = {
  generated_at: string;
  health_status: HealthStatus;
  summary: DataHealthSummary;
  source_statuses: DataHealthSourceStatus[];
  job_statuses: DataHealthJobStatus[];
  checks: DataQualityWarning[];
};

export type SourceHealthSummary = {
  total: number;
  healthy: number;
  warning: number;
  stale: number;
  broken: number;
  blocking_problem_count?: number;
  caveat_count?: number;
};

export type SourceHealthRow = DataHealthSourceStatus & {
  last_failure_at: string | null;
  readiness_required?: boolean;
  readiness_blocking?: boolean;
  readiness_impact?: "blocking" | "optional_caveat" | "none";
  readiness_reason?: string;
};

export type SourceHealthResponse = {
  generated_at: string;
  health_status: HealthStatus;
  summary: SourceHealthSummary;
  sources: SourceHealthRow[];
};

export type OpsReadinessCheck = {
  code: string;
  status: "passed" | "blocked";
  message: string;
  count?: number;
  cleaned_count?: number;
};

export type OpsReadinessResponse = {
  generated_at: string;
  status: "ready" | "blocked";
  checks: OpsReadinessCheck[];
  summary: {
    duplicate_current_predictions: number;
    duplicate_current_predictions_cleaned?: number;
    stale_started_jobs: number;
    calibration_mismatch: boolean;
    source_health_problems: number;
    source_health_caveats?: number;
    source_health_status: HealthStatus;
  };
};

export type TournamentTeamPathRow = {
  team: {
    id: string;
    slug: string;
    name: string;
  };
  expected_points: number;
  expected_goal_difference: number;
  group_rank: number;
  advance_group: number;
  finish_rank_distribution: Record<string, number>;
  stage_advancement: Record<string, number>;
  knockout_path: Record<string, number>;
};

export type TournamentSimulationResponse = {
  generated_at: string;
  competition: {
    id: string;
    slug: string;
    name: string;
  };
  simulations: number;
  assumptions: Record<string, unknown>;
  team_paths: TournamentTeamPathRow[];
  warnings: DataQualityWarning[];
};

export type ReportKpi = {
  label: string;
  value: string;
  status: "ok" | "watch" | "alert";
};

export type ReportsResponse = {
  generated_at: string;
  headline: string;
  kpis: ReportKpi[];
  model_comparison: MetricComparisonRow[];
  best_calls: PredictionCall[];
  worst_calls: PredictionCall[];
  warnings: ModelWarning[];
};

export type PlayerRow = {
  player_id: string;
  name: string;
  primary_position: string | null;
  position_group: string;
  country_code: string | null;
  current_team: {
    id: string;
    slug: string;
    name: string;
  } | null;
  latest_market_value: number | null;
  market_value_currency: string | null;
  market_value_as_of: string | null;
  market_value_missing: boolean;
  recent_minutes: number;
  recent_starts: number;
};

export type PlayerListResponse = {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  items: PlayerRow[];
};

export type PlayerDetailResponse = {
  player: PlayerRow;
  latest_market_value: number | null;
  memberships: Array<{
    team: {
      id: string;
      slug: string;
      name: string;
    };
    valid_from: string | null;
    valid_to: string | null;
    as_of_date: string;
    squad_status: string;
    shirt_number: number | null;
  }>;
  recent_stats: Array<{
    match_id: string;
    team_id: string;
    as_of_date: string;
    position: string | null;
    position_group: string;
    is_starter: boolean;
    minutes: number;
  }>;
  warnings: DataQualityWarning[];
};

export type TeamChemistryResponse = {
  team: {
    id: string;
    slug: string;
    name: string;
  };
  feature_version: string;
  prediction_time_utc: string;
  summary: Record<string, number>;
  pair_links: PairChemistry[];
  warnings: DataQualityWarning[];
};

export type TeamSquadResponse = {
  team: {
    id: string;
    slug: string;
    name: string;
  };
  players: PlayerRow[];
  warnings: DataQualityWarning[];
};

export type ApiHealthResponse = {
  status: string;
};

export type EndpointStatus = {
  path: string;
  ok: boolean;
  status: number;
  label: string;
  message?: string | null;
};

export type JobSummary = {
  total_tracked: number;
  running: number;
  failed_last_24h: number;
  last_success_at: string | null;
};

export type JobRerunAction = {
  action_key: string;
  label: string;
  task_name: string;
  description: string;
  enabled: boolean;
  local_only: boolean;
};

export type JobRunRow = {
  task_id: string;
  task_name: string;
  action_key: string | null;
  label: string;
  status: string;
  enqueued_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  args: unknown[];
  kwargs: Record<string, unknown>;
  result: Record<string, unknown>;
  error_message: string | null;
  triggered_by: string;
};

export type JobsResponse = {
  generated_at: string;
  summary: JobSummary;
  rerun_actions: JobRerunAction[];
  recent_jobs: JobRunRow[];
};

export type JobRerunResponse = {
  action_key: string;
  task_name: string;
  task_id: string;
  status: string;
  enqueued_at: string;
};

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

type ApiRequestErrorInit = {
  endpoint: string;
  status: number;
  statusText?: string;
  detail?: string | null;
};

export type ApiFailureDetails = {
  endpoint: string;
  status: number;
  statusLabel: string;
  message: string;
  dataHealthHref: string;
};

export class ApiRequestError extends Error {
  endpoint: string;
  status: number;
  statusText: string;
  detail: string | null;

  constructor({ endpoint, status, statusText = "", detail = null }: ApiRequestErrorInit) {
    const statusLabel = status > 0 ? `HTTP ${status}` : "Network request failed";
    super(detail ? `${statusLabel}: ${detail}` : statusLabel);
    this.name = "ApiRequestError";
    this.endpoint = endpoint;
    this.status = status;
    this.statusText = statusText;
    this.detail = detail;
  }
}

function dataHealthHref(endpoint: string): string {
  return `/data-health?endpoint=${encodeURIComponent(endpoint)}`;
}

function statusLabel(status: number): string {
  return status > 0 ? `HTTP ${status}` : "Network request failed";
}

function detailFromPayload(payload: unknown): string | null {
  if (!payload || typeof payload !== "object") {
    return null;
  }
  const detail = "detail" in payload ? (payload as { detail?: unknown }).detail : null;
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === "object" && "msg" in item) {
          return String((item as { msg: unknown }).msg);
        }
        return String(item);
      })
      .join("; ");
  }
  const message = "message" in payload ? (payload as { message?: unknown }).message : null;
  return typeof message === "string" ? message : null;
}

async function readErrorDetail(response: Response): Promise<string | null> {
  try {
    const payload = await response.json();
    return detailFromPayload(payload);
  } catch {
    try {
      const body = await response.text();
      return body.trim() || null;
    } catch {
      return null;
    }
  }
}

async function readJson<T>(response: Response, endpoint: string): Promise<T> {
  if (!response.ok) {
    throw new ApiRequestError({
      endpoint,
      status: response.status,
      statusText: response.statusText,
      detail: await readErrorDetail(response)
    });
  }
  return response.json() as Promise<T>;
}

async function apiGet<T>(endpoint: string): Promise<T> {
  try {
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      cache: "no-store"
    });
    return readJson<T>(response, endpoint);
  } catch (error) {
    if (error instanceof ApiRequestError) {
      throw error;
    }
    throw new ApiRequestError({
      endpoint,
      status: 0,
      statusText: "Network request failed",
      detail: error instanceof Error ? error.message : "The API request could not be completed."
    });
  }
}

async function apiPost<T>(endpoint: string): Promise<T> {
  try {
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      cache: "no-store",
      method: "POST"
    });
    return readJson<T>(response, endpoint);
  } catch (error) {
    if (error instanceof ApiRequestError) {
      throw error;
    }
    throw new ApiRequestError({
      endpoint,
      status: 0,
      statusText: "Network request failed",
      detail: error instanceof Error ? error.message : "The API request could not be completed."
    });
  }
}

export function apiFailureDetails(
  error: unknown,
  fallbackEndpoint = "/health"
): ApiFailureDetails {
  if (error instanceof ApiRequestError) {
    return {
      endpoint: error.endpoint,
      status: error.status,
      statusLabel: statusLabel(error.status),
      message: error.detail ?? error.message,
      dataHealthHref: dataHealthHref(error.endpoint)
    };
  }
  const message = error instanceof Error ? error.message : String(error);
  return {
    endpoint: fallbackEndpoint,
    status: 0,
    statusLabel: "Request failed",
    message,
    dataHealthHref: dataHealthHref(fallbackEndpoint)
  };
}

export async function fetchMatches(params: URLSearchParams): Promise<MatchListResponse> {
  return apiGet<MatchListResponse>(`/api/matches?${params.toString()}`);
}

export async function fetchMatchDetail(matchId: string): Promise<MatchDetail> {
  return apiGet<MatchDetail>(`/api/matches/${matchId}`);
}

export async function fetchMatchPrediction(
  matchId: string
): Promise<MatchPredictionDetail | null> {
  const endpoint = `/api/matches/${matchId}/prediction`;
  const response = await fetch(`${API_BASE_URL}/api/matches/${matchId}/prediction`, {
    cache: "no-store"
  });
  if (response.status === 404) {
    return null;
  }
  return readJson<MatchPredictionDetail>(response, endpoint);
}

export async function fetchMatchPredictionHistory(
  matchId: string
): Promise<MatchPredictionHistoryResponse | null> {
  const endpoint = `/api/matches/${matchId}/prediction-history`;
  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    cache: "no-store"
  });
  if (response.status === 404) {
    return null;
  }
  return readJson<MatchPredictionHistoryResponse>(response, endpoint);
}

export async function fetchModelPerformance(): Promise<ModelPerformanceResponse> {
  return apiGet<ModelPerformanceResponse>("/api/model/performance");
}

export async function fetchModelCalibration(): Promise<ModelCalibrationResponse> {
  return apiGet<ModelCalibrationResponse>("/api/model/calibration");
}

export async function fetchModelRuns(): Promise<ModelRunsResponse> {
  return apiGet<ModelRunsResponse>("/api/model/runs");
}

export async function fetchModelSummary(): Promise<ModelCommandCenterResponse> {
  return apiGet<ModelCommandCenterResponse>("/api/model/summary");
}

export async function fetchModelPromotionGates(): Promise<ModelPromotionGatesResponse> {
  return apiGet<ModelPromotionGatesResponse>("/api/model/promotion-gates");
}

export async function fetchModelArtifacts(): Promise<ModelArtifactsResponse> {
  return apiGet<ModelArtifactsResponse>("/api/model/artifacts");
}

export async function fetchModelFeatureImportance(): Promise<ModelFeatureImportanceResponse> {
  return apiGet<ModelFeatureImportanceResponse>("/api/model/feature-importance");
}

export async function fetchModelDrift(): Promise<ModelDriftResponse> {
  return apiGet<ModelDriftResponse>("/api/model/drift");
}

export async function fetchModelRunDetail(runId: string): Promise<ModelRunDetailResponse> {
  return apiGet<ModelRunDetailResponse>(`/api/model/runs/${runId}`);
}

export async function fetchPublicationMemo(runId: string): Promise<ModelPublicationMemoResponse> {
  return apiGet<ModelPublicationMemoResponse>(`/api/publications/${runId}/memo`);
}

export async function fetchPredictionAuditPack(runId: string): Promise<PredictionAuditPackResponse> {
  return apiGet<PredictionAuditPackResponse>(`/api/publications/${runId}/audit-pack`);
}

export async function fetchModelThesisTracker(): Promise<ModelThesisTrackerResponse> {
  return apiGet<ModelThesisTrackerResponse>("/api/model/thesis-tracker");
}

export async function fetchReports(): Promise<ReportsResponse> {
  return apiGet<ReportsResponse>("/api/reports");
}

export async function fetchPlayers(params: URLSearchParams): Promise<PlayerListResponse> {
  return apiGet<PlayerListResponse>(`/api/players?${params.toString()}`);
}

export async function fetchPlayerDetail(playerId: string): Promise<PlayerDetailResponse> {
  return apiGet<PlayerDetailResponse>(`/api/players/${playerId}`);
}

export async function fetchTeamChemistry(teamId: string): Promise<TeamChemistryResponse> {
  return apiGet<TeamChemistryResponse>(`/api/teams/${teamId}/chemistry`);
}

export async function fetchTeamSquad(teamId: string): Promise<TeamSquadResponse> {
  return apiGet<TeamSquadResponse>(`/api/teams/${teamId}/squad`);
}

export async function fetchApiHealth(): Promise<ApiHealthResponse> {
  return apiGet<ApiHealthResponse>("/health");
}

export async function fetchDataHealth(): Promise<DataHealthResponse> {
  return apiGet<DataHealthResponse>("/api/data-health");
}

export async function fetchSourceHealth(): Promise<SourceHealthResponse> {
  return apiGet<SourceHealthResponse>("/api/sources/health");
}

export async function fetchOpsReadiness(): Promise<OpsReadinessResponse> {
  return apiGet<OpsReadinessResponse>("/api/ops/readiness");
}

export async function fetchJobs(): Promise<JobsResponse> {
  return apiGet<JobsResponse>("/api/jobs");
}

export async function rerunJobAction(actionKey: string): Promise<JobRerunResponse> {
  return apiPost<JobRerunResponse>(`/api/jobs/actions/${actionKey}/run`);
}

export async function fetchEndpointStatus(path: string): Promise<EndpointStatus> {
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      cache: "no-store"
    });
    return {
      path,
      ok: response.ok,
      status: response.status,
      label: response.ok ? "Available" : "Endpoint unavailable",
      message: response.ok ? null : await readErrorDetail(response)
    };
  } catch {
    return {
      path,
      ok: false,
      status: 0,
      label: "Endpoint unavailable",
      message: "The API request could not be completed."
    };
  }
}

export async function fetchTournaments(): Promise<TournamentListResponse> {
  return apiGet<TournamentListResponse>("/api/tournaments");
}

export async function fetchTournamentDetail(
  competitionId: string
): Promise<TournamentDetailResponse> {
  return apiGet<TournamentDetailResponse>(`/api/tournaments/${competitionId}`);
}

export async function fetchTournamentStage(
  competitionId: string
): Promise<TournamentStageResponse> {
  return apiGet<TournamentStageResponse>(`/api/tournaments/${competitionId}/stage`);
}

export async function fetchTournamentMatches(
  competitionId: string
): Promise<TournamentMatchesResponse> {
  return apiGet<TournamentMatchesResponse>(`/api/tournaments/${competitionId}/matches`);
}

export async function fetchTournamentStandings(
  competitionId: string
): Promise<TournamentStandingsResponse> {
  return apiGet<TournamentStandingsResponse>(`/api/tournaments/${competitionId}/standings`);
}

export async function fetchTournamentModelSummary(
  competitionId: string
): Promise<TournamentModelSummaryResponse> {
  return apiGet<TournamentModelSummaryResponse>(
    `/api/tournaments/${competitionId}/model-summary`
  );
}

export async function fetchTournamentDataQuality(
  competitionId: string
): Promise<TournamentDataQualityResponse> {
  return apiGet<TournamentDataQualityResponse>(
    `/api/tournaments/${competitionId}/data-quality`
  );
}

export async function fetchTournamentSimulation(
  competitionId: string,
  simulations = 1000
): Promise<TournamentSimulationResponse> {
  return apiGet<TournamentSimulationResponse>(
    `/api/tournaments/${competitionId}/simulation?simulations=${simulations}`
  );
}
