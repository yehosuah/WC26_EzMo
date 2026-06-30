from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class CompetitionRef(BaseModel):
    id: str
    slug: str
    name: str


class TeamRef(BaseModel):
    id: str
    slug: str
    name: str


class PlayerRef(BaseModel):
    player_id: str
    name: str
    primary_position: Optional[str]
    position_group: str
    country_code: Optional[str]


class DataQualityWarning(BaseModel):
    severity: str
    code: str
    message: str
    team_id: Optional[str] = None
    player_id: Optional[str] = None


class LineupStarterView(BaseModel):
    player_id: str
    player_name: str
    team_id: str
    primary_position: Optional[str]
    position_group: str
    assigned_position: str
    start_score: float
    started_last_match: float
    starts_last_5: int
    minutes_last_5: int
    season_minutes_share: float
    recent_minutes_missing: bool
    market_value: Optional[float]
    market_value_currency: Optional[str]
    market_value_as_of: Optional[str]
    market_value_missing: bool


class TeamLineupView(BaseModel):
    team_id: str
    status: Literal["unavailable", "expected", "confirmed"]
    formation: Optional[str]
    lineup_certainty: float
    expected_xi_value: float
    expected_missing_value: int
    position_values: dict[str, float]
    warnings: list[DataQualityWarning]
    starters: list[LineupStarterView]


class PlayerImpactView(BaseModel):
    player_id: str
    player_name: str
    team_id: str
    side: Literal["home", "away"]
    position_group: str
    market_value: float
    market_value_currency: Optional[str]
    start_score: float
    xi_value_share: float
    impact_label: str


class MatchLineupView(BaseModel):
    status: Literal["unavailable", "expected", "confirmed"]
    home: TeamLineupView
    away: TeamLineupView
    features: dict[str, float]
    warnings: list[DataQualityWarning]
    player_impacts: list[PlayerImpactView]


AvailabilitySourceStatus = Literal[
    "official",
    "provider",
    "manual",
    "expected",
    "proxy",
    "unavailable",
]
AvailabilitySnapshotSourceType = Literal["official", "provider", "manual"]
AvailabilitySnapshotStatus = Literal[
    "available",
    "doubtful",
    "injured",
    "suspended",
    "illness",
    "tactical_out",
    "unknown",
]


class PlayerAvailabilityRow(BaseModel):
    player_id: str
    player_name: str
    team_id: str
    position_group: str
    assigned_position: Optional[str]
    is_starter: bool
    availability_status: str
    availability_source: str
    source_status: AvailabilitySourceStatus
    projected_xi_probability: Optional[float] = None
    start_score: Optional[float] = None
    reason: Optional[str] = None
    severity: Optional[str] = None
    expected_return_at: Optional[datetime] = None
    as_of: Optional[datetime] = None
    confidence: Optional[float] = None
    source_record_id: Optional[str] = None
    caveats: list[str]


class TeamAvailabilityView(BaseModel):
    team_id: str
    lineup_status: Literal["unavailable", "expected", "confirmed"]
    source_status: AvailabilitySourceStatus
    formation: Optional[str]
    rows: list[PlayerAvailabilityRow]
    caveats: list[str]
    warnings: list[DataQualityWarning]


class MatchAvailabilitySourceView(BaseModel):
    status: AvailabilitySourceStatus
    source_key: str
    source_label: str
    is_official: bool
    last_updated_at: Optional[datetime]
    detail: str


class MatchAvailabilityResponse(BaseModel):
    match_id: str
    generated_at: datetime
    source: MatchAvailabilitySourceView
    home: TeamAvailabilityView
    away: TeamAvailabilityView
    caveats: list[str]
    warnings: list[DataQualityWarning]


class PlayerAvailabilitySnapshotImportRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_id: str
    team_id: str
    status: AvailabilitySnapshotStatus
    reason: Optional[str] = None
    severity: Optional[str] = None
    expected_return_at: Optional[datetime] = None
    source_record_id: Optional[str] = None
    confidence: float = Field(ge=0.0, le=1.0)
    caveats: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class PlayerAvailabilitySnapshotImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    source_type: AvailabilitySnapshotSourceType
    provider: Optional[str] = None
    as_of: datetime
    caveats: list[str] = Field(default_factory=list)
    rows: list[PlayerAvailabilitySnapshotImportRow]


class MatchAvailabilitySnapshotImportResponse(BaseModel):
    match_id: str
    source: str
    source_type: AvailabilitySnapshotSourceType
    as_of: datetime
    created_count: int
    updated_count: int
    snapshot_count: int
    freshness_status: Literal["missing", "fresh", "stale", "after_prediction"]
    completeness_status: Literal["missing", "complete", "incomplete"]
    warnings: list[DataQualityWarning]


class PairChemistryView(BaseModel):
    player_ids: list[str]
    edge: list[str]
    score: float
    certainty: float
    minutes_together: int
    co_starts: int
    shared_matches: int
    side: str


class TeamChemistryView(BaseModel):
    team_id: str
    summary: dict[str, float]
    pair_links: list[PairChemistryView]
    warnings: list[DataQualityWarning]


class MatchChemistryView(BaseModel):
    status: Literal["available", "unavailable"]
    feature_version: str
    home: Optional[TeamChemistryView]
    away: Optional[TeamChemistryView]
    features: dict[str, float]
    warnings: list[DataQualityWarning]


class MatchupView(BaseModel):
    status: Literal["available", "unavailable"]
    feature_version: str
    features: dict[str, float]
    explanations: dict[str, dict[str, float]]
    warnings: list[DataQualityWarning]


class MatchResult(BaseModel):
    home_score_ft: Optional[int]
    away_score_ft: Optional[int]
    target_wdl: Optional[Literal["H", "D", "A"]]


class NeutralSite(BaseModel):
    is_neutral_site: bool
    venue_type: str
    venue_name: Optional[str]
    venue_city: Optional[str]
    venue_country_code: Optional[str]


class MatchRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    match_id: str
    kickoff_at: datetime
    competition: CompetitionRef
    stage: Optional[str]
    round: Optional[str]
    home_team: TeamRef
    away_team: TeamRef
    status: str
    result: MatchResult
    neutral_site: NeutralSite


class MatchListResponse(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int
    items: list[MatchRow]


class MatchDetail(MatchRow):
    season: str
    lineup: MatchLineupView
    chemistry: MatchChemistryView
    matchups: MatchupView


class PredictionComponentDetail(BaseModel):
    id: str
    component_name: str
    p_home: float
    p_draw: float
    p_away: float
    weight: float
    impact_home: float
    impact_draw: float
    impact_away: float
    summary: str
    details: dict[str, Any]


class ScorelineProbability(BaseModel):
    home_goals: int
    away_goals: int
    scoreline: str
    probability: float


class ScorelineMatrixView(BaseModel):
    model_key: str
    max_goals: int
    lambda_home: float
    lambda_away: float
    rho: float
    top_scorelines: list[ScorelineProbability]
    score_matrix: list[list[float]]


class PublicationModelView(BaseModel):
    status: Literal[
        "active_model_publication",
        "baseline_publication_fallback",
        "untrusted_blocked",
    ]
    model_version: Optional[str]
    source_component: Optional[str]
    probabilities: Optional[ProbabilityTripletView]
    reason_codes: list[str]


class MatchPredictionDetail(BaseModel):
    id: str
    match_id: str
    prediction_run_id: str
    model_version: str
    feature_version: str
    calibration_version: str
    predicted_at: datetime
    prediction_type: str
    raw_p_home: float
    raw_p_draw: float
    raw_p_away: float
    p_home: float
    p_draw: float
    p_away: float
    predicted_class: Literal["H", "D", "A"]
    confidence: Literal["low", "medium", "high"]
    entropy: float
    is_calibrated: bool
    status: str
    components: list[PredictionComponentDetail]
    scorelines: Optional[ScorelineMatrixView] = None
    publication_model: PublicationModelView
    publication_readiness: Literal[
        "ready_to_publish",
        "publish_with_caveats",
        "screen_grade",
        "blocked",
    ]
    warnings: list[DataQualityWarning]
    why_uncertain: list[str]
    what_would_change_this: list[str]


class CurrentPredictionSummary(BaseModel):
    returned_predictions: int
    duplicate_current_prediction_count: int
    publication_scope_mode: str


class CurrentPredictionRow(BaseModel):
    prediction_id: str
    match_id: str
    prediction_type: str
    publication_scope: str
    duplicate_current_count: int
    home_team: str
    away_team: str
    kickoff_at: datetime
    predicted_at: datetime
    model_version: str
    feature_version: str
    calibration_version: str
    probabilities: ProbabilityTripletView
    predicted_class: Literal["H", "D", "A"]
    confidence: Literal["low", "medium", "high"]
    status: str
    publication_model: PublicationModelView
    publication_readiness: Literal[
        "ready_to_publish",
        "publish_with_caveats",
        "screen_grade",
        "blocked",
    ]
    warnings: list[DataQualityWarning]
    why_uncertain: list[str]
    what_would_change_this: list[str]


class CurrentPredictionsResponse(BaseModel):
    generated_at: datetime
    summary: CurrentPredictionSummary
    items: list[CurrentPredictionRow]


EvidenceStatus = Literal["present", "generated", "missing", "stale", "blocking"]
EvidenceLabel = Literal[
    "official_tournament_fact",
    "provider_fact",
    "derived_calculation",
    "model_output",
    "analyst_judgment",
    "assumption",
    "disputed_or_conflicting",
]
PublicationReadinessLabel = Literal[
    "ready_to_publish",
    "publish_with_caveats",
    "screen_grade",
    "blocked",
]


class EvidenceFieldLabel(BaseModel):
    name: str
    label: EvidenceLabel
    value: Optional[Any] = None


class EvidenceOpenItem(BaseModel):
    code: str
    description: str
    owner: Optional[str] = None
    deadline: Optional[datetime] = None
    readiness_impact: Optional[str] = None
    status: str = "open"
    evidence_label: EvidenceLabel = "analyst_judgment"


class ModelPublicationMemoResponse(BaseModel):
    memo_id: str
    run_id: str
    generated_at: datetime
    evidence_status: EvidenceStatus
    recommendation: Literal["publish", "publish_with_caveats", "screen_grade_only", "block"]
    decision_hinge: str
    source_scope: dict[str, Any]
    model_scope: dict[str, Any]
    material_outputs: dict[str, Any]
    open_items: list[EvidenceOpenItem]
    evidence_labels: list[EvidenceFieldLabel]


class PredictionAuditIssue(BaseModel):
    code: str
    severity: Literal["info", "warning", "critical"]
    category: str
    affected_entity: Optional[str] = None
    finding: str
    decision_impact: str
    fix: Optional[str] = None
    owner: Optional[str] = None
    due_date: Optional[datetime] = None
    status: str = "open"
    evidence_label: EvidenceLabel = "analyst_judgment"


class PredictionAuditPackResponse(BaseModel):
    audit_pack_id: str
    run_id: str
    generated_at: datetime
    evidence_status: EvidenceStatus
    readiness_label: PublicationReadinessLabel
    calculation_integrity: dict[str, Any]
    source_integrity: dict[str, Any]
    decision_readiness: dict[str, Any]
    issues: list[PredictionAuditIssue]
    unresolved_critical_issue_count: int
    evidence_labels: list[EvidenceFieldLabel]


class SourceLineageSource(BaseModel):
    source_key: str
    source_type: str
    status: str
    evidence_label: EvidenceLabel
    last_success_at: Optional[datetime] = None
    last_attempt_at: Optional[datetime] = None
    records_seen: int = 0
    readiness_required: bool = False
    readiness_blocking: bool = False
    message: str


class MatchSourceLineageResponse(BaseModel):
    match_id: str
    prediction_id: Optional[str]
    prediction_run_id: Optional[str]
    generated_at: datetime
    evidence_status: EvidenceStatus
    prediction_lineage: dict[str, Any]
    artifact_lineage: dict[str, Any]
    sources: list[SourceLineageSource]
    missing_lineage_fields: list[str]
    evidence_labels: list[EvidenceFieldLabel]


class ModelThesisComponent(BaseModel):
    component_key: str
    status: Literal["active", "watch", "breached", "missing"]
    thesis_statement: str
    pillars: list[str]
    confirming_evidence: list[str]
    disconfirming_evidence: list[str]
    kill_criteria: list[str]
    action_triggers: list[str]
    next_proof_point: str
    owner: Optional[str] = None
    evidence_label: EvidenceLabel = "analyst_judgment"


class ModelThesisTrackerSummary(BaseModel):
    required_components: list[str]
    covered_components: list[str]
    missing_components: list[str]
    kill_criteria_breaches: int


class ModelThesisTrackerResponse(BaseModel):
    generated_at: datetime
    evidence_status: EvidenceStatus
    summary: ModelThesisTrackerSummary
    components: list[ModelThesisComponent]
    evidence_labels: list[EvidenceFieldLabel]


class TournamentCatalyst(BaseModel):
    catalyst_id: str
    catalyst_type: str
    window_start: Optional[datetime] = None
    window_end: Optional[datetime] = None
    source: str
    confidence: Literal["low", "medium", "high"]
    linked_match_id: Optional[str] = None
    linked_team_id: Optional[str] = None
    linked_model_key: Optional[str] = None
    owner: Optional[str] = None
    prep_action: str
    decision_implication: str
    impact_score: float
    status: str
    evidence_label: EvidenceLabel = "analyst_judgment"


class TournamentCatalystsSummary(BaseModel):
    catalyst_count: int
    high_impact_count: int
    high_impact_without_owner_count: int
    blocking_count: int


class TournamentCatalystsResponse(BaseModel):
    tournament_id: str
    generated_at: datetime
    evidence_status: EvidenceStatus
    summary: TournamentCatalystsSummary
    catalysts: list[TournamentCatalyst]
    open_items: list[EvidenceOpenItem]
    evidence_labels: list[EvidenceFieldLabel]


class RiskRegisterItem(BaseModel):
    risk_id: str
    risk_type: str
    severity: Literal["info", "medium", "high", "critical"]
    intended_edge: str
    unwanted_risk: str
    retained_uncertainty: str
    binding_constraint: str
    downside_case: str
    mitigation: str
    monitoring_trigger: str
    owner: Optional[str] = None
    status: str
    decision_impact: str
    evidence_label: EvidenceLabel = "analyst_judgment"


class RiskRegisterSummary(BaseModel):
    item_count: int
    open_critical_count: int
    missing_mitigation_count: int
    blocking_count: int


class RiskRegisterResponse(BaseModel):
    generated_at: datetime
    evidence_status: EvidenceStatus
    summary: RiskRegisterSummary
    items: list[RiskRegisterItem]
    open_items: list[EvidenceOpenItem]
    evidence_labels: list[EvidenceFieldLabel]


class PublicationEvidenceGenerationRequest(BaseModel):
    run_id: Optional[str] = None
    tournament_id: Optional[str] = None


class PublicationEvidenceGenerationResponse(BaseModel):
    generated_at: datetime
    run_id: str
    tournament_id: Optional[str] = None
    memo_id: str
    audit_pack_id: str
    updated_artifact_ids: list[str]
    evidence_statuses: dict[str, EvidenceStatus]
    open_blockers: list[EvidenceOpenItem]


class PredictionSnapshotSummary(BaseModel):
    prediction_id: str
    prediction_run_id: str
    predicted_at: datetime
    model_version: str
    feature_version: str
    calibration_version: str
    probabilities: ProbabilityTripletView
    predicted_class: Literal["H", "D", "A"]
    confidence: Literal["low", "medium", "high"]
    status: str


class PredictionMovementSummary(BaseModel):
    previous_prediction_id: str
    current_prediction_id: str
    delta_home: float
    delta_draw: float
    delta_away: float
    largest_delta_class: Literal["H", "D", "A"]
    changed_predicted_class: bool
    review_label: str
    review_reason: str
    drivers: list[str]


class MatchPredictionHistoryResponse(BaseModel):
    match_id: str
    snapshots: list[PredictionSnapshotSummary]
    movement: Optional[PredictionMovementSummary]


class MatchFeatureResponse(BaseModel):
    match_id: str
    prediction_id: Optional[str]
    prediction_time_utc: Optional[datetime]
    feature_versions: dict[str, str]
    lineup_features: dict[str, float]
    chemistry_features: dict[str, float]
    matchup_features: dict[str, float]
    warnings: list[DataQualityWarning]


class PostMatchPredictionScore(BaseModel):
    prediction_id: str
    prediction_run_id: str
    model_version: str
    calibration_version: str
    predicted_at: datetime
    probabilities: ProbabilityTripletView
    predicted_class: Literal["H", "D", "A"]
    log_loss: Optional[float]
    brier_score: Optional[float]
    ranked_probability_score: Optional[float]
    probability_assigned_to_actual: Optional[float]


class MatchPostmortemResponse(BaseModel):
    match_id: str
    result_wdl: Optional[Literal["H", "D", "A"]]
    prediction: Optional[PostMatchPredictionScore]
    rating_update: dict[str, Any]
    calibration_update_status: str
    warnings: list[DataQualityWarning]


class MetricComparisonRow(BaseModel):
    model_key: str
    label: str
    model_version: str
    calibration_version: str
    sample_count: int
    metrics: dict[str, float]


class RollingMetricRow(BaseModel):
    model_key: str
    metric_name: str
    metric_value: float
    sample_count: int
    window_start: datetime
    window_end: datetime


class PredictionCall(BaseModel):
    prediction_id: str
    match_id: str
    home_team: str
    away_team: str
    kickoff_at: datetime
    predicted_class: Literal["H", "D", "A"]
    result_wdl: Literal["H", "D", "A"]
    confidence: str
    top_probability: float
    log_loss: float
    brier_score: float
    ranked_probability_score: float


class ModelWarning(BaseModel):
    severity: Literal["info", "warning", "critical"]
    code: str
    message: str
    metric_name: Optional[str] = None
    metric_value: Optional[float] = None


class ModelPerformanceSummary(BaseModel):
    scored_predictions: int
    best_model_key: Optional[str]
    warnings_count: int


class ModelPerformanceResponse(BaseModel):
    generated_at: datetime
    summary: ModelPerformanceSummary
    model_comparison: list[MetricComparisonRow]
    rolling_metrics: list[RollingMetricRow]
    best_calls: list[PredictionCall]
    worst_calls: list[PredictionCall]
    warnings: list[ModelWarning]


class CalibrationBucketView(BaseModel):
    outcome_class: Literal["H", "D", "A"]
    bucket_index: int
    label: str
    lower_bound: float
    upper_bound: float
    count: int
    avg_predicted: Optional[float]
    observed_rate: Optional[float]
    calibration_error: Optional[float]


class ConfidenceBucketView(BaseModel):
    label: str
    lower_bound: float
    upper_bound: float
    count: int
    accuracy: Optional[float]
    avg_confidence: Optional[float]
    avg_log_loss: Optional[float]
    avg_brier_score: Optional[float]


class ModelCalibrationResponse(BaseModel):
    generated_at: datetime
    sample_count: int
    draw_calibration_error: float
    classwise_buckets: list[CalibrationBucketView]
    confidence_buckets: list[ConfidenceBucketView]
    warnings: list[ModelWarning]


class ModelRunRow(BaseModel):
    run_id: str
    model_version: str
    feature_version: str
    calibration_version: str
    started_at: datetime
    completed_at: Optional[datetime]
    status: str
    predictions_count: int
    metadata: dict[str, Any]


class ModelRunsResponse(BaseModel):
    generated_at: datetime
    runs: list[ModelRunRow]


class ModelRunPredictionRow(BaseModel):
    prediction_id: str
    match_id: str
    home_team: str
    away_team: str
    kickoff_at: datetime
    probabilities: ProbabilityTripletView
    predicted_class: Literal["H", "D", "A"]
    confidence: str
    status: str


class ModelRunDetailResponse(BaseModel):
    generated_at: datetime
    run: ModelRunRow
    predictions: list[ModelRunPredictionRow]


class JobSummary(BaseModel):
    total_tracked: int
    running: int
    failed_last_24h: int
    last_success_at: Optional[datetime]


class JobRerunAction(BaseModel):
    action_key: str
    label: str
    task_name: str
    description: str
    enabled: bool
    local_only: bool


class JobRunRow(BaseModel):
    task_id: str
    task_name: str
    action_key: Optional[str]
    label: str
    status: str
    enqueued_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    duration_ms: Optional[int]
    args: list[Any]
    kwargs: dict[str, Any]
    result: dict[str, Any]
    error_message: Optional[str]
    triggered_by: str


class JobsResponse(BaseModel):
    generated_at: datetime
    summary: JobSummary
    rerun_actions: list[JobRerunAction]
    recent_jobs: list[JobRunRow]


class JobRerunResponse(BaseModel):
    action_key: str
    task_name: str
    task_id: str
    status: str
    enqueued_at: datetime


class ModelDriftMetric(BaseModel):
    metric_name: str
    latest_value: Optional[float]
    previous_value: Optional[float]
    delta: Optional[float]
    sample_count: int


class ModelDriftResponse(BaseModel):
    generated_at: datetime
    metrics: list[ModelDriftMetric]
    warnings: list[ModelWarning]


class ModelFeatureImportanceRow(BaseModel):
    feature_name: str
    feature_group: str
    weight: float
    included_in_active_model: bool
    source: str
    artifact_version: Optional[str] = None
    model_key: Optional[str] = None
    feature_version: Optional[str] = None
    importance_type: Optional[str] = None
    rank: Optional[int] = None
    raw_value: Optional[float] = None
    normalized_importance: Optional[float] = None
    validation_lift: Optional[dict[str, Any]] = None


class ModelFeatureImportanceResponse(BaseModel):
    generated_at: datetime
    features: list[ModelFeatureImportanceRow]
    warnings: list[ModelWarning]


class ModelArtifactRow(BaseModel):
    artifact_id: str
    model_key: str
    model_version: str
    artifact_type: str
    status: str
    checksum: Optional[str]
    feature_version: Optional[str]
    package_version: Optional[str]
    class_order: list[str]
    required_columns: list[str]
    created_at: datetime
    promoted_at: Optional[datetime]
    superseded_at: Optional[datetime]
    metadata: dict[str, Any]


class ModelArtifactsResponse(BaseModel):
    generated_at: datetime
    artifacts: list[ModelArtifactRow]


class ModelDisagreementRow(BaseModel):
    match_id: str
    home_team: str
    away_team: str
    kickoff_at: datetime
    disagreement_type: str
    baseline: str
    gap: float
    largest_delta_class: Literal["H", "D", "A"]
    model_top_class: Literal["H", "D", "A"]
    baseline_top_class: Literal["H", "D", "A"]
    review_label: str
    review_reason: str
    model_probabilities: ProbabilityTripletView
    baseline_probabilities: ProbabilityTripletView


class ModelDisagreementsResponse(BaseModel):
    generated_at: datetime
    items: list[ModelDisagreementRow]
    warnings: list[ModelWarning]


class ModelPredictionCoverage(BaseModel):
    total_scheduled: int
    predicted_scheduled: int
    missing_scheduled: int
    coverage_rate: float


class ModelConfidenceCounts(BaseModel):
    low: int
    medium: int
    high: int


class ModelPredictionDistribution(BaseModel):
    scheduled_prediction_count: int
    average_top_probability: Optional[float]
    confidence_counts: ModelConfidenceCounts
    duplicate_current_prediction_count: int


class ModelCalibrationMismatch(BaseModel):
    is_mismatch: bool
    latest_run_calibration: Optional[str]
    latest_trained_calibration: Optional[str]
    severity: Literal["info", "warning", "critical"]
    message: str


class ModelStaleInputRow(BaseModel):
    match_id: str
    home_team: str
    away_team: str
    kickoff_at: datetime
    code: str
    severity: Literal["info", "warning", "critical"]
    input_name: str
    message: str


class ModelCommandCenterResponse(BaseModel):
    generated_at: datetime
    tournament: Optional[CompetitionRef]
    latest_run: Optional[ModelRunRow]
    prediction_coverage: ModelPredictionCoverage
    prediction_distribution: ModelPredictionDistribution
    calibration_mismatch: ModelCalibrationMismatch
    disagreements: list[ModelDisagreementRow]
    stale_inputs: list[ModelStaleInputRow]
    warnings: list[ModelWarning]


class ModelPromotionGate(BaseModel):
    code: str
    status: Literal["passed", "warning", "blocked"]
    message: str
    metric_name: Optional[str] = None
    metric_value: Optional[float] = None
    threshold: Optional[float] = None
    decision_impact: str


class ModelPromotionGatesSummary(BaseModel):
    gates_passed: int
    gates_warning: int
    gates_blocked: int
    required_log_loss_lift_pct: float
    best_model_key: Optional[str]


class ModelPromotionGatesResponse(BaseModel):
    generated_at: datetime
    status: Literal["passed", "warning", "blocked"]
    summary: ModelPromotionGatesSummary
    gates: list[ModelPromotionGate]
    warnings: list[ModelWarning]


class ReportKpi(BaseModel):
    label: str
    value: str
    status: Literal["ok", "watch", "alert"]


class ReportsResponse(BaseModel):
    generated_at: datetime
    headline: str
    kpis: list[ReportKpi]
    model_comparison: list[MetricComparisonRow]
    best_calls: list[PredictionCall]
    worst_calls: list[PredictionCall]
    warnings: list[ModelWarning]


class PlayerRow(BaseModel):
    player_id: str
    name: str
    primary_position: Optional[str]
    position_group: str
    country_code: Optional[str]
    current_team: Optional[TeamRef]
    latest_market_value: Optional[float]
    market_value_currency: Optional[str]
    market_value_as_of: Optional[datetime]
    market_value_missing: bool
    recent_minutes: int
    recent_starts: int


class PlayerListResponse(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int
    items: list[PlayerRow]


class PlayerMembershipView(BaseModel):
    team: TeamRef
    valid_from: Optional[datetime]
    valid_to: Optional[datetime]
    as_of_date: datetime
    squad_status: str
    shirt_number: Optional[int]


class PlayerRecentStatView(BaseModel):
    match_id: str
    team_id: str
    as_of_date: datetime
    position: Optional[str]
    position_group: str
    is_starter: bool
    minutes: int


class PlayerDetailResponse(BaseModel):
    player: PlayerRow
    latest_market_value: Optional[float]
    memberships: list[PlayerMembershipView]
    recent_stats: list[PlayerRecentStatView]
    warnings: list[DataQualityWarning]


class TeamSquadResponse(BaseModel):
    team: TeamRef
    players: list[PlayerRow]
    warnings: list[DataQualityWarning]


class TeamChemistryResponse(BaseModel):
    team: TeamRef
    feature_version: str
    prediction_time_utc: datetime
    summary: dict[str, float]
    pair_links: list[PairChemistryView]
    warnings: list[DataQualityWarning]


class TeamListRow(BaseModel):
    team: TeamRef
    country_code: Optional[str]
    team_type: str
    matches_total: int
    upcoming_matches: int
    completed_matches: int
    predictions_count: int
    data_warnings: list[DataQualityWarning]


class TeamListResponse(BaseModel):
    generated_at: datetime
    teams: list[TeamListRow]


class TeamDetailResponse(BaseModel):
    generated_at: datetime
    team: TeamRef
    country_code: Optional[str]
    team_type: str
    summary: dict[str, Any]
    warnings: list[DataQualityWarning]


class TeamRatingRow(BaseModel):
    rating_type: str
    rating_value: float
    as_of_date: datetime
    source: str
    model_version: Optional[str]
    uncertainty: Optional[float]


class TeamRatingsResponse(BaseModel):
    generated_at: datetime
    team: TeamRef
    ratings: list[TeamRatingRow]
    warnings: list[DataQualityWarning]


class TeamMatchesResponse(BaseModel):
    generated_at: datetime
    team: TeamRef
    matches: list[TournamentMatchRow]


class TeamModelResultsResponse(BaseModel):
    generated_at: datetime
    team: TeamRef
    matches_predicted: int
    scored_predictions: int
    log_loss: Optional[float]
    brier_score: Optional[float]
    calibration_note: str
    warnings: list[ModelWarning]


class TeamSummaryResponse(BaseModel):
    generated_at: datetime
    team: TeamRef
    ratings: dict[str, Any]
    lineup: dict[str, Any]
    chemistry: dict[str, Any]
    model_results: dict[str, Any]
    warnings: list[DataQualityWarning]


class ProbabilityTripletView(BaseModel):
    p_home: float
    p_draw: float
    p_away: float


class TournamentSummaryRow(BaseModel):
    competition: CompetitionRef
    season: Optional[str]
    competition_type: str
    team_type: str
    current_stage: Optional[str]
    next_kickoff_at: Optional[datetime]
    matches_total: int
    upcoming_matches: int
    completed_matches: int
    matches_predicted: int
    data_health_status: Literal["healthy", "warning", "stale", "broken"]
    warnings: list[ModelWarning]


class TournamentListResponse(BaseModel):
    generated_at: datetime
    tournaments: list[TournamentSummaryRow]


class TournamentDetailResponse(BaseModel):
    generated_at: datetime
    summary: TournamentSummaryRow


class TournamentStageRound(BaseModel):
    stage: Optional[str]
    round: Optional[str]
    scheduled: int
    completed: int
    predicted: int


class TournamentStageResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    current_stage: Optional[str]
    current_round: Optional[str]
    stage_type: Literal["group", "knockout", "league", "mixed", "unknown"]
    rounds: list[TournamentStageRound]
    pressure_context: list[DataQualityWarning]


class TournamentMatchPredictionView(BaseModel):
    prediction_id: str
    prediction_run_id: str
    model_version: str
    feature_version: str
    calibration_version: str
    predicted_at: datetime
    probabilities: ProbabilityTripletView
    predicted_class: Literal["H", "D", "A"]
    confidence: Literal["low", "medium", "high"]
    status: str
    log_loss: Optional[float]
    brier_score: Optional[float]


class TournamentMatchRow(BaseModel):
    match_id: str
    kickoff_at: datetime
    stage: Optional[str]
    round: Optional[str]
    home_team: TeamRef
    away_team: TeamRef
    status: str
    result: MatchResult
    neutral_site: NeutralSite
    prediction: Optional[TournamentMatchPredictionView]
    importance: str
    lineup_certainty: Optional[float]
    data_warnings: list[DataQualityWarning]


class TournamentMatchesResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    matches: list[TournamentMatchRow]


class StandingRow(BaseModel):
    rank: int
    team: TeamRef
    played: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    goal_difference: int
    points: int
    form: list[Literal["W", "D", "L"]]


class TournamentStandingsResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    stage_type: Literal["group", "knockout", "league", "mixed", "unknown"]
    standings: list[StandingRow]
    bracket_rounds: list[TournamentStageRound]
    warnings: list[DataQualityWarning]


class TournamentPredictionScoreRow(BaseModel):
    prediction_id: str
    match_id: str
    home_team: str
    away_team: str
    predicted_class: Literal["H", "D", "A"]
    result_wdl: Optional[Literal["H", "D", "A"]]
    probabilities: ProbabilityTripletView
    confidence: str
    log_loss: Optional[float]
    brier_score: Optional[float]


class TournamentCalibrationRow(BaseModel):
    outcome_class: Literal["H", "D", "A"]
    average_predicted: float
    observed_rate: Optional[float]
    calibration_error: Optional[float]
    sample_count: int


class TournamentModelSummaryResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    matches_predicted: int
    upcoming_matches: int
    completed_matches: int
    log_loss: Optional[float]
    multiclass_brier: Optional[float]
    draw_calibration_error: Optional[float]
    home_calibration_error: Optional[float]
    away_calibration_error: Optional[float]
    average_confidence: Optional[float]
    average_goals: Optional[float]
    draw_rate: Optional[float]
    upset_rate: Optional[float]
    data_completeness: float
    model_versions: list[str]
    feature_versions: list[str]
    calibration_versions: list[str]
    calibration: list[TournamentCalibrationRow]
    best_predictions: list[TournamentPredictionScoreRow]
    worst_predictions: list[TournamentPredictionScoreRow]
    warnings: list[ModelWarning]


class TournamentTeamPathRow(BaseModel):
    team: TeamRef
    expected_points: float
    expected_goal_difference: float
    group_rank: int
    advance_group: float
    finish_rank_distribution: dict[str, float] = Field(default_factory=dict)
    stage_advancement: dict[str, float] = Field(default_factory=dict)
    knockout_path: dict[str, float]


class TournamentSimulationResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    simulations: int
    assumptions: dict[str, Any]
    team_paths: list[TournamentTeamPathRow]
    warnings: list[DataQualityWarning]


class TournamentDataQualityResponse(BaseModel):
    generated_at: datetime
    competition: CompetitionRef
    health_status: Literal["healthy", "warning", "stale", "broken"]
    fixture_coverage: float
    result_coverage: float
    prediction_coverage: float
    scored_prediction_coverage: float
    lineup_snapshot_coverage: float
    feature_snapshot_coverage: float
    data_completeness: float
    warnings: list[DataQualityWarning]


class DataHealthSummary(BaseModel):
    fixtures_total: int
    scheduled_matches: int
    completed_matches: int
    predictions_total: int
    missing_predictions: int
    unscored_predictions: int
    unmatched_teams: int
    unmatched_players: int
    open_issues: int


class DataHealthSourceStatus(BaseModel):
    source_key: str
    source_type: str
    status: Literal["healthy", "warning", "stale", "broken"]
    last_success_at: Optional[datetime]
    last_attempt_at: Optional[datetime]
    records_seen: int
    message: str


class DataHealthJobStatus(BaseModel):
    job_key: str
    status: Literal["healthy", "warning", "stale", "broken"]
    last_success_at: Optional[datetime]
    last_attempt_at: Optional[datetime]
    message: str


class DataHealthResponse(BaseModel):
    generated_at: datetime
    health_status: Literal["healthy", "warning", "stale", "broken"]
    summary: DataHealthSummary
    source_statuses: list[DataHealthSourceStatus]
    job_statuses: list[DataHealthJobStatus]
    checks: list[DataQualityWarning]
