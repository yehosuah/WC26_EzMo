from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.data_health import source_health_payload
from app.db import get_db
from app.domain.ids import stable_entity_id
from app.models import (
    CalibrationRun,
    Competition,
    Match,
    MatchPrediction,
    ModelArtifact,
    ModelMetric,
    PredictionRun,
)
from app.predictions.service import latest_eligible_calibration_run
from app.schemas import (
    EvidenceFieldLabel,
    EvidenceOpenItem,
    MatchSourceLineageResponse,
    ModelPublicationMemoResponse,
    ModelThesisComponent,
    ModelThesisTrackerResponse,
    ModelThesisTrackerSummary,
    PredictionAuditIssue,
    PredictionAuditPackResponse,
    PublicationEvidenceGenerationRequest,
    PublicationEvidenceGenerationResponse,
    RiskRegisterItem,
    RiskRegisterResponse,
    RiskRegisterSummary,
    SourceLineageSource,
    TournamentCatalyst,
    TournamentCatalystsResponse,
    TournamentCatalystsSummary,
)

router = APIRouter(tags=["publication-evidence"])

PROMOTABLE_MODEL_KEYS = {"blender_v2", "lightgbm_multiclass", "feature_blender_v1"}
REQUIRED_THESIS_COMPONENTS = [
    "elo_baseline",
    "scoreline_model",
    "lineup_features",
    "ensemble",
]
RESOLVED_ISSUE_STATUSES = {"resolved", "closed", "accepted_risk"}
VALID_EVIDENCE_LABELS = {
    "official_tournament_fact",
    "provider_fact",
    "derived_calculation",
    "model_output",
    "analyst_judgment",
    "assumption",
    "disputed_or_conflicting",
}
VALID_RISK_SEVERITIES = {"info", "medium", "high", "critical"}
VALID_RECOMMENDATIONS = {
    "publish",
    "publish_with_caveats",
    "screen_grade_only",
    "block",
}
VALID_READINESS_LABELS = {
    "ready_to_publish",
    "publish_with_caveats",
    "screen_grade",
    "blocked",
}
EVIDENCE_FRESHNESS_HOURS = 24.0
EVIDENCE_OPEN_ITEM_DUE_HOURS = 24.0
EVIDENCE_GENERATOR = "publication-evidence-generator"


@router.get(
    "/publications/{run_id}/memo",
    response_model=ModelPublicationMemoResponse,
)
def get_publication_memo(
    run_id: str,
    db: Session = Depends(get_db),
) -> ModelPublicationMemoResponse:
    run = db.get(PredictionRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Prediction run not found")
    return build_publication_memo(run, db)


@router.get(
    "/publications/{run_id}/audit-pack",
    response_model=PredictionAuditPackResponse,
)
def get_prediction_audit_pack(
    run_id: str,
    db: Session = Depends(get_db),
) -> PredictionAuditPackResponse:
    run = db.get(PredictionRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Prediction run not found")
    return build_audit_pack(run, db)


@router.get(
    "/matches/{match_id}/source-lineage",
    response_model=MatchSourceLineageResponse,
)
def get_match_source_lineage(
    match_id: str,
    db: Session = Depends(get_db),
) -> MatchSourceLineageResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")
    return build_match_source_lineage(match_id, db)


@router.get(
    "/model/thesis-tracker",
    response_model=ModelThesisTrackerResponse,
)
def get_model_thesis_tracker(
    db: Session = Depends(get_db),
) -> ModelThesisTrackerResponse:
    return build_model_thesis_tracker(db)


@router.get(
    "/tournaments/{tournament_id}/catalysts",
    response_model=TournamentCatalystsResponse,
)
def get_tournament_catalysts(
    tournament_id: str,
    db: Session = Depends(get_db),
) -> TournamentCatalystsResponse:
    competition = db.get(Competition, tournament_id)
    if competition is None:
        raise HTTPException(status_code=404, detail="Tournament not found")
    return build_tournament_catalysts(tournament_id, db)


@router.get(
    "/risk/register",
    response_model=RiskRegisterResponse,
)
def get_risk_register(
    db: Session = Depends(get_db),
) -> RiskRegisterResponse:
    return build_risk_register(db)


@router.post(
    "/publication-evidence/generate",
    response_model=PublicationEvidenceGenerationResponse,
)
def generate_publication_evidence(
    request: PublicationEvidenceGenerationRequest = Body(
        default_factory=PublicationEvidenceGenerationRequest
    ),
    db: Session = Depends(get_db),
) -> PublicationEvidenceGenerationResponse:
    run = (
        db.get(PredictionRun, request.run_id)
        if request.run_id
        else latest_publication_run(db)
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Prediction run not found")
    response = populate_publication_evidence(
        db,
        run=run,
        tournament_id=request.tournament_id,
    )
    db.commit()
    return response


def populate_publication_evidence(
    db: Session,
    *,
    run: PredictionRun,
    tournament_id: str | None = None,
    generated_at: datetime | None = None,
) -> PublicationEvidenceGenerationResponse:
    generated_at = ensure_utc(generated_at or datetime.now(timezone.utc))
    predictions = predictions_for_run(db, run.id)
    source_health = source_health_payload(db)
    sources = source_health_sources_from_payload(source_health)
    duplicate_count = duplicate_current_prediction_count(db)
    latest_calibration = latest_trained_calibration(db)
    calibration_current = (
        latest_calibration is not None
        and run.calibration_version == latest_calibration.calibration_version
    )
    catastrophic_count = catastrophic_probability_count(predictions)
    source_blockers = [
        source for source in sources if source.get("readiness_blocking") is True
    ]
    source_caveats = [
        source
        for source in sources
        if source.get("status") in {"warning", "stale", "broken"}
        and source.get("readiness_blocking") is not True
    ]
    lineup_caveats = lineup_evidence_caveats(predictions)
    blockers = evidence_blockers(
        predictions=predictions,
        duplicate_count=duplicate_count,
        latest_calibration=latest_calibration,
        calibration_current=calibration_current,
        source_blockers=source_blockers,
        catastrophic_count=catastrophic_count,
    )
    caveats = source_caveat_items(source_caveats) + lineup_caveats
    recommendation = evidence_recommendation(blockers=blockers, caveats=caveats)
    readiness_label = audit_readiness_label(blockers=blockers, caveats=caveats)
    tournament_id = tournament_id or publication_tournament_id(run, db)

    run.metadata_json = json_safe_value({
        **(run.metadata_json or {}),
        "publication_memo": generated_publication_memo_payload(
            run=run,
            generated_at=generated_at,
            recommendation=recommendation,
            blockers=blockers,
            caveats=caveats,
            source_health=source_health,
            predictions=predictions,
            latest_calibration=latest_calibration,
        ),
        "audit_pack": generated_audit_pack_payload(
            db,
            run=run,
            generated_at=generated_at,
            readiness_label=readiness_label,
            blockers=blockers,
            caveats=caveats,
            source_health=source_health,
            predictions=predictions,
            duplicate_count=duplicate_count,
            calibration_current=calibration_current,
            catastrophic_count=catastrophic_count,
        ),
        "risk_register": generated_risk_register_payload(
            generated_at=generated_at,
            blockers=blockers,
            caveats=caveats,
        ),
        "tournament_catalysts": generated_tournament_catalysts_payload(
            db,
            tournament_id=tournament_id,
            generated_at=generated_at,
        ),
    })  # type: ignore[assignment]

    updated_artifact_ids = update_promoted_artifact_evidence(
        db,
        run=run,
        generated_at=generated_at,
        source_health=source_health,
        caveats=caveats,
    )
    db.flush()

    memo = build_publication_memo(run, db)
    audit_pack = build_audit_pack(run, db)
    thesis = build_model_thesis_tracker(db)
    risk_register = build_risk_register(db)
    catalysts = (
        build_tournament_catalysts(tournament_id, db)
        if tournament_id is not None
        else None
    )
    statuses = {
        "publication_memo": memo.evidence_status,
        "audit_pack": audit_pack.evidence_status,
        "risk_register": risk_register.evidence_status,
        "model_thesis_tracker": thesis.evidence_status,
        "tournament_catalysts": (
            catalysts.evidence_status if catalysts is not None else "missing"
        ),
    }
    open_blockers: list[EvidenceOpenItem] = [
        item for item in memo.open_items if item.status not in RESOLVED_ISSUE_STATUSES
    ]
    open_blockers.extend(
        EvidenceOpenItem(
            code=issue.code,
            description=issue.finding,
            owner=issue.owner,
            due_date=issue.due_date,
            status=issue.status,
        )
        for issue in audit_pack.issues
        if issue.severity == "critical" and issue.status not in RESOLVED_ISSUE_STATUSES
    )
    open_blockers.extend(risk_register.open_items)
    if catalysts is not None:
        open_blockers.extend(catalysts.open_items)

    return PublicationEvidenceGenerationResponse(
        generated_at=generated_at,
        run_id=run.id,
        tournament_id=tournament_id,
        memo_id=memo.memo_id,
        audit_pack_id=audit_pack.audit_pack_id,
        updated_artifact_ids=updated_artifact_ids,
        evidence_statuses=statuses,  # type: ignore[arg-type]
        open_blockers=open_blockers,
    )


def generated_publication_memo_payload(
    *,
    run: PredictionRun,
    generated_at: datetime,
    recommendation: str,
    blockers: list[EvidenceOpenItem],
    caveats: list[EvidenceOpenItem],
    source_health: dict[str, object],
    predictions: list[MatchPrediction],
    latest_calibration: CalibrationRun | None,
) -> dict[str, object]:
    open_items = [
        open_item_to_payload(
            item,
            generated_at=generated_at,
            readiness_impact="blocks_trusted_publication",
        )
        for item in blockers
    ]
    open_items.extend(
        open_item_to_payload(
            item,
            generated_at=generated_at,
            readiness_impact="publish_with_visible_caveat",
        )
        for item in caveats
    )
    return {
        "memo_id": f"memo_{run.id}",
        "generated_at": generated_at.isoformat(),
        "recommendation": recommendation,
        "decision_hinge": generated_decision_hinge(
            recommendation=recommendation,
            blockers=blockers,
            caveats=caveats,
        ),
        "source_scope": generated_source_scope_from_payload(source_health),
        "model_scope": {
            **generated_model_scope(run),
            "latest_trained_calibration": (
                latest_calibration.calibration_version if latest_calibration else None
            ),
            "publication_calibration_current": (
                latest_calibration is not None
                and run.calibration_version == latest_calibration.calibration_version
            ),
        },
        "material_outputs": generated_material_outputs_from_predictions(run, predictions),
        "open_items": open_items,
    }


def generated_audit_pack_payload(
    db: Session,
    *,
    run: PredictionRun,
    generated_at: datetime,
    readiness_label: str,
    blockers: list[EvidenceOpenItem],
    caveats: list[EvidenceOpenItem],
    source_health: dict[str, object],
    predictions: list[MatchPrediction],
    duplicate_count: int,
    calibration_current: bool,
    catastrophic_count: int,
) -> dict[str, object]:
    issues = [
        audit_issue_payload(
            code=item.code,
            severity="critical",
            category="publication_readiness",
            affected_entity=run.id,
            finding=item.description,
            decision_impact="Block promotion and trusted publication until resolved.",
            fix="Resolve the blocker, regenerate evidence, then re-run promotion gates.",
            owner=item.owner,
            due_date=evidence_due_at(generated_at),
            status=item.status,
        )
        for item in blockers
    ]
    issues.extend(
        audit_issue_payload(
            code=item.code,
            severity="warning",
            category="publication_caveat",
            affected_entity=run.id,
            finding=item.description,
            decision_impact="Allow caveated publication only while caveat remains visible.",
            fix="Replace proxy/optional evidence with official or readiness-required source evidence.",
            owner=item.owner,
            due_date=evidence_due_at(generated_at),
            status=item.status,
        )
        for item in caveats
    )
    source_summary = metadata_dict(source_health.get("summary")) or {}
    return {
        "audit_pack_id": f"audit_{run.id}",
        "generated_at": generated_at.isoformat(),
        "readiness_label": readiness_label,
        "calculation_integrity": {
            "feature_build_success": bool(predictions),
            "duplicate_current_rows": duplicate_count,
            "stale_calibration": not calibration_current,
            "catastrophic_values": catastrophic_count,
            "prediction_count": len(predictions),
        },
        "source_integrity": {
            "raw_payload_exists": bool(source_health.get("sources")),
            "normalized_rows_tie_out": bool(predictions),
            "provider_conflicts_visible": True,
            "provider_count": int(source_summary.get("total") or 0),
            "readiness_blocking_source_count": int(
                source_summary.get("blocking_problem_count") or 0
            ),
            "source_caveat_count": int(source_summary.get("caveat_count") or 0),
        },
        "decision_readiness": {
            "model_beats_baseline": active_model_beats_elo_baseline(db),
            "caveats_acceptable": not blockers,
            "confidence_calibrated": calibration_current,
            "readiness_label": readiness_label,
        },
        "issues": issues,
    }


def generated_risk_register_payload(
    *,
    generated_at: datetime,
    blockers: list[EvidenceOpenItem],
    caveats: list[EvidenceOpenItem],
) -> dict[str, object]:
    items = [
        risk_item_payload(
            risk_id="risk_calibration_currentness",
            risk_type="model",
            severity="high" if any(item.code == "calibration_not_current" for item in blockers) else "medium",
            intended_edge="Use the newest eligible rolling calibration for published probabilities.",
            unwanted_risk="A stale or missing calibration can make confidence look better than it is.",
            retained_uncertainty="Calibration remains tournament-sample dependent until more results complete.",
            binding_constraint="Latest trained calibration must match the publication run calibration.",
            downside_case="Published probabilities can become miscalibrated by class.",
            mitigation="Block when stale; otherwise publish with visible calibration caveats.",
            monitoring_trigger="latest_prediction_run.calibration_version != latest_completed_calibration",
            owner="model-ops",
            status="open",
            decision_impact="Calibration state controls publication readiness and promotion gates.",
        ),
        risk_item_payload(
            risk_id="risk_lineup_proxy_evidence",
            risk_type="source",
            severity="high",
            intended_edge="Lineup-aware features improve match-specific priors once official lineups arrive.",
            unwanted_risk="Expected-XI and rating metadata may be mistaken for official availability.",
            retained_uncertainty="Official lineup and injury/suspension feeds are not present in this dataset.",
            binding_constraint="Do not label proxy lineup features as official tournament facts.",
            downside_case="Late team news changes materially alter favorite/draw probabilities.",
            mitigation="Keep readiness caveated until official lineup or availability evidence exists.",
            monitoring_trigger="lineup_snapshot.status != official",
            owner="matchday-ops",
            status="open",
            decision_impact="Trusted publication remains caveated for lineup-driven matches.",
        ),
        risk_item_payload(
            risk_id="risk_source_optional_caveats",
            risk_type="source",
            severity="medium",
            intended_edge="Expose optional/public source breadth without blocking core readiness.",
            unwanted_risk="Optional provider failures can be over-read as core model failure.",
            retained_uncertainty="Some public providers require keys or are intentionally disabled.",
            binding_constraint="Only readiness-required source degradation can block publication readiness.",
            downside_case="Operators miss a degraded optional enrichment source.",
            mitigation="Show every optional caveat in source health and publication evidence.",
            monitoring_trigger="source_health.summary.caveat_count > 0",
            owner="data-ops",
            status="open",
            decision_impact="Allow caveated publication while optional caveats remain visible.",
        ),
        risk_item_payload(
            risk_id="risk_current_prediction_uniqueness",
            risk_type="publication_state",
            severity="medium",
            intended_edge="Every match has exactly one current prediction per publication scope.",
            unwanted_risk="Duplicate current rows make the UI and audit trail disagree.",
            retained_uncertainty="Concurrent writers can still require retry handling around the unique guard.",
            binding_constraint="Partial unique index and cleanup must keep duplicate current rows at zero.",
            downside_case="Operators see stale or conflicting prediction snapshots.",
            mitigation="Block readiness when duplicates exist and auto-clean legacy duplicates.",
            monitoring_trigger="duplicate_current_prediction_count > 0",
            owner="platform-ops",
            status="open",
            decision_impact="Current-state uniqueness remains a publication gate.",
        ),
    ]
    for blocker in blockers:
        if blocker.code in {
            "calibration_not_current",
            "prediction_run_empty",
            "catastrophic_probability_values",
        }:
            continue
        items.append(
            risk_item_payload(
                risk_id=stable_entity_id("risk", blocker.code, readable=blocker.code),
                risk_type="publication_blocker",
                severity="critical",
                intended_edge="Block publication instead of hiding a hard readiness failure.",
                unwanted_risk=blocker.description,
                retained_uncertainty="Resolution evidence has not been generated yet.",
                binding_constraint=blocker.code,
                downside_case="Trusted publication proceeds while a critical blocker is open.",
                mitigation="Resolve blocker and regenerate publication evidence.",
                monitoring_trigger=f"{blocker.code} remains open",
                owner=blocker.owner or "model-ops",
                status=blocker.status,
                decision_impact="Promotion remains blocked until this critical risk closes.",
            )
        )
    return {
        "generated_at": generated_at.isoformat(),
        "items": items,
        "caveat_codes": [item.code for item in caveats],
    }


def generated_tournament_catalysts_payload(
    db: Session,
    *,
    tournament_id: str | None,
    generated_at: datetime,
) -> dict[str, object]:
    match = next_upcoming_match(db, tournament_id=tournament_id, now=generated_at)
    if match is None:
        window_start = generated_at
        window_end = generated_at + timedelta(hours=6)
        linked_match_id = None
    else:
        kickoff = ensure_utc(match.kickoff_at)
        window_start = kickoff - timedelta(minutes=70)
        window_end = kickoff - timedelta(minutes=45)
        linked_match_id = match.id
    kickoff = ensure_utc(match.kickoff_at) if match is not None else generated_at
    items = [
        catalyst_payload(
            catalyst_id="cat_official_lineup_release",
            catalyst_type="official_lineup_release",
            window_start=window_start,
            window_end=window_end,
            source="fixture kickoff minus official lineup release window",
            confidence="medium",
            linked_match_id=linked_match_id,
            owner="matchday-ops",
            prep_action="Refresh source health and regenerate predictions after lineups publish.",
            decision_implication="Upgrade or keep lineup readiness caveated.",
            impact_score=0.9,
            status="planned",
        ),
        catalyst_payload(
            catalyst_id="cat_kickoff_lock",
            catalyst_type="kickoff_lock",
            window_start=kickoff - timedelta(minutes=15),
            window_end=kickoff,
            source="fixture kickoff schedule",
            confidence="high",
            linked_match_id=linked_match_id,
            owner="matchday-ops",
            prep_action="Freeze trusted publication or downgrade to screen-grade if blockers remain.",
            decision_implication="Last safe publication decision before match starts.",
            impact_score=0.85,
            status="planned",
        ),
        catalyst_payload(
            catalyst_id="cat_result_sync",
            catalyst_type="result_sync",
            window_start=kickoff + timedelta(minutes=100),
            window_end=kickoff + timedelta(hours=3),
            source="post-match result sync SLA",
            confidence="medium",
            linked_match_id=linked_match_id,
            owner="data-ops",
            prep_action="Sync result and score current predictions.",
            decision_implication="Feeds scoring metrics and recalibration window.",
            impact_score=0.75,
            status="planned",
        ),
        catalyst_payload(
            catalyst_id="cat_calibration_refresh",
            catalyst_type="calibration_refresh",
            window_start=kickoff + timedelta(hours=3),
            window_end=kickoff + timedelta(hours=8),
            source="post-result recalibration operating window",
            confidence="medium",
            linked_match_id=linked_match_id,
            linked_model_key="blender_v2",
            owner="model-ops",
            prep_action="Rebuild rolling calibration if new scored samples are available.",
            decision_implication="Controls next publication calibration currentness.",
            impact_score=0.8,
            status="planned",
        ),
    ]
    return {
        "generated_at": generated_at.isoformat(),
        "items": items,
    }


def update_promoted_artifact_evidence(
    db: Session,
    *,
    run: PredictionRun,
    generated_at: datetime,
    source_health: dict[str, object],
    caveats: list[EvidenceOpenItem],
) -> list[str]:
    updated: list[str] = []
    for artifact in promoted_model_artifacts(db):
        metadata = dict(artifact.metadata_json or {})
        metadata["source_lineage"] = generated_artifact_source_lineage(
            run=run,
            generated_at=generated_at,
            source_health=source_health,
            caveats=caveats,
        )
        metadata["training_data"] = generated_artifact_training_data(
            artifact=artifact,
            run=run,
            generated_at=generated_at,
            source_health=source_health,
        )
        metadata["thesis_tracker"] = generated_thesis_tracker_payload(
            generated_at=generated_at,
            caveats=caveats,
        )
        artifact.metadata_json = json_safe_value(metadata)  # type: ignore[assignment]
        updated.append(artifact.id)
    return updated


def build_publication_memo(
    run: PredictionRun | None,
    db: Session,
) -> ModelPublicationMemoResponse:
    now = datetime.now(timezone.utc)
    if run is None:
        return missing_publication_memo("missing-run", now)
    stored = metadata_dict(run.metadata_json.get("publication_memo"))
    if stored is None:
        return missing_publication_memo(run.id, now, run=run, db=db)

    generated_at = parsed_metadata_datetime(stored.get("generated_at")) or now
    open_items = [
        open_item_from_mapping(item)
        for item in list_of_dicts(stored.get("open_items"))
    ]
    recommendation = str(stored.get("recommendation") or "block")
    evidence_status = "present"
    if not evidence_metadata_is_fresh(stored, now=now):
        evidence_status = "stale"
        open_items.append(
            evidence_freshness_open_item(
                code="publication_memo_stale",
                description=(
                    "Publication memo is missing a fresh generated_at timestamp or is "
                    f"older than {EVIDENCE_FRESHNESS_HOURS:.0f} hours."
                ),
            )
        )
    if recommendation not in VALID_RECOMMENDATIONS:
        recommendation = "block"
        evidence_status = "blocking"
        open_items.append(
            EvidenceOpenItem(
                code="publication_memo_recommendation_invalid",
                description="Publication memo recommendation is missing or invalid.",
                owner=None,
                status="open",
            )
        )
    if not stored.get("decision_hinge"):
        evidence_status = "blocking"
        open_items.append(
            EvidenceOpenItem(
                code="publication_memo_decision_hinge_missing",
                description="Publication memo is missing its decision hinge.",
                owner=None,
                status="open",
            )
        )

    return ModelPublicationMemoResponse(
        memo_id=str(stored.get("memo_id") or f"memo_{run.id}"),
        run_id=run.id,
        generated_at=generated_at,
        evidence_status=evidence_status,  # type: ignore[arg-type]
        recommendation=recommendation,  # type: ignore[arg-type]
        decision_hinge=str(stored.get("decision_hinge") or "Missing decision hinge."),
        source_scope=metadata_dict(stored.get("source_scope")) or generated_source_scope(db),
        model_scope=metadata_dict(stored.get("model_scope")) or generated_model_scope(run),
        material_outputs=metadata_dict(stored.get("material_outputs"))
        or generated_material_outputs(run, db),
        open_items=open_items,
        evidence_labels=publication_evidence_labels(),
    )


def build_audit_pack(
    run: PredictionRun | None,
    db: Session,
) -> PredictionAuditPackResponse:
    now = datetime.now(timezone.utc)
    if run is None:
        return missing_audit_pack("missing-run", now)
    stored = metadata_dict(run.metadata_json.get("audit_pack"))
    if stored is None:
        return missing_audit_pack(run.id, now, run=run)

    generated_at = parsed_metadata_datetime(stored.get("generated_at")) or now
    issues = [
        audit_issue_from_mapping(item)
        for item in list_of_dicts(stored.get("issues"))
    ]
    unresolved_critical = unresolved_critical_issue_count(issues)
    readiness_label = str(stored.get("readiness_label") or "blocked")
    evidence_status = "present"
    if not evidence_metadata_is_fresh(stored, now=now):
        evidence_status = "stale"
        issues.append(
            PredictionAuditIssue(
                code="audit_pack_stale",
                severity="critical",
                category="publication_governance",
                affected_entity=run.id,
                finding=(
                    "Prediction audit pack is missing a fresh generated_at timestamp "
                    f"or is older than {EVIDENCE_FRESHNESS_HOURS:.0f} hours."
                ),
                decision_impact="Block promotion until audit evidence is regenerated.",
                fix="Regenerate publication evidence for the latest run.",
                owner="model-ops",
                status="open",
            )
        )
        unresolved_critical = unresolved_critical_issue_count(issues)
    if readiness_label not in VALID_READINESS_LABELS:
        readiness_label = "blocked"
        evidence_status = "blocking"
    if readiness_label == "blocked" or unresolved_critical > 0:
        evidence_status = "blocking"

    return PredictionAuditPackResponse(
        audit_pack_id=str(stored.get("audit_pack_id") or f"audit_{run.id}"),
        run_id=run.id,
        generated_at=generated_at,
        evidence_status=evidence_status,  # type: ignore[arg-type]
        readiness_label=readiness_label,  # type: ignore[arg-type]
        calculation_integrity=metadata_dict(stored.get("calculation_integrity"))
        or generated_calculation_integrity(run, db),
        source_integrity=metadata_dict(stored.get("source_integrity")) or {},
        decision_readiness=metadata_dict(stored.get("decision_readiness")) or {},
        issues=issues,
        unresolved_critical_issue_count=unresolved_critical,
        evidence_labels=[
            EvidenceFieldLabel(name="calculation_integrity", label="derived_calculation"),
            EvidenceFieldLabel(name="source_integrity", label="provider_fact"),
            EvidenceFieldLabel(name="decision_readiness", label="analyst_judgment"),
        ],
    )


def build_match_source_lineage(
    match_id: str,
    db: Session,
) -> MatchSourceLineageResponse:
    now = datetime.now(timezone.utc)
    prediction = latest_match_prediction(match_id, db)
    sources = [
        SourceLineageSource(
            source_key=str(source.get("source_key") or "unknown"),
            source_type=str(source.get("source_type") or "unknown"),
            status=str(source.get("status") or "unknown"),
            evidence_label="provider_fact",
            last_success_at=source.get("last_success_at"),  # type: ignore[arg-type]
            last_attempt_at=source.get("last_attempt_at"),  # type: ignore[arg-type]
            records_seen=int(source.get("records_seen") or 0),
            readiness_required=bool(source.get("readiness_required")),
            readiness_blocking=bool(source.get("readiness_blocking")),
            message=str(source.get("message") or ""),
        )
        for source in source_health_sources(db)
    ]
    artifacts = promoted_model_artifacts(db)
    artifact_lineage = {
        artifact.model_key: {
            "model_version": artifact.model_version,
            "artifact_type": artifact.artifact_type,
            "source_lineage": metadata_dict(artifact.metadata_json.get("source_lineage")),
            "training_data": metadata_dict(artifact.metadata_json.get("training_data")),
            "evidence_label": "derived_calculation",
        }
        for artifact in artifacts
    }
    missing_fields: list[str] = []
    if prediction is None:
        missing_fields.append("current_prediction")
    if not any(fresh_artifact_source_lineage_ready(artifact, now=now) for artifact in artifacts):
        missing_fields.append("promoted_artifact_source_lineage")
    if any(source.readiness_blocking for source in sources):
        missing_fields.append("readiness_blocking_source")
    evidence_status = "generated" if not missing_fields else "blocking"

    return MatchSourceLineageResponse(
        match_id=match_id,
        prediction_id=prediction.id if prediction else None,
        prediction_run_id=prediction.prediction_run_id if prediction else None,
        generated_at=now,
        evidence_status=evidence_status,  # type: ignore[arg-type]
        prediction_lineage=(
            {
                "model_version": prediction.model_version,
                "feature_version": prediction.feature_version,
                "calibration_version": prediction.calibration_version,
                "prediction_type": prediction.prediction_type,
                "status": prediction.status,
                "evidence_label": "model_output",
            }
            if prediction
            else {}
        ),
        artifact_lineage=artifact_lineage,
        sources=sources,
        missing_lineage_fields=missing_fields,
        evidence_labels=[
            EvidenceFieldLabel(name="prediction_lineage", label="model_output"),
            EvidenceFieldLabel(name="artifact_lineage", label="derived_calculation"),
            EvidenceFieldLabel(name="sources", label="provider_fact"),
        ],
    )


def build_model_thesis_tracker(db: Session) -> ModelThesisTrackerResponse:
    now = datetime.now(timezone.utc)
    stored_components: dict[str, dict[str, object]] = {}
    stale_tracker = False
    for artifact in promoted_model_artifacts(db):
        tracker = metadata_dict(artifact.metadata_json.get("thesis_tracker"))
        if tracker is not None and not evidence_metadata_is_fresh(tracker, now=now):
            stale_tracker = True
        for component in list_of_dicts((tracker or {}).get("components")):
            key = str(component.get("component_key") or "")
            if key:
                stored_components[key] = component

    components: list[ModelThesisComponent] = []
    missing_components: list[str] = []
    breaches = 0
    for component_key in REQUIRED_THESIS_COMPONENTS:
        stored = stored_components.get(component_key)
        if stored is None or not thesis_component_complete(stored):
            missing_components.append(component_key)
            components.append(missing_thesis_component(component_key))
            continue
        component = thesis_component_from_mapping(stored)
        if component.status == "breached":
            breaches += 1
        components.append(component)

    covered_components = [
        component.component_key
        for component in components
        if component.status != "missing"
    ]
    if not covered_components:
        evidence_status = "missing"
    elif stale_tracker:
        evidence_status = "stale"
    elif missing_components or breaches:
        evidence_status = "blocking"
    else:
        evidence_status = "present"

    return ModelThesisTrackerResponse(
        generated_at=now,
        evidence_status=evidence_status,  # type: ignore[arg-type]
        summary=ModelThesisTrackerSummary(
            required_components=REQUIRED_THESIS_COMPONENTS,
            covered_components=covered_components,
            missing_components=missing_components,
            kill_criteria_breaches=breaches,
        ),
        components=components,
        evidence_labels=[
            EvidenceFieldLabel(name="thesis_statement", label="analyst_judgment"),
            EvidenceFieldLabel(name="confirming_evidence", label="derived_calculation"),
            EvidenceFieldLabel(name="kill_criteria", label="analyst_judgment"),
        ],
    )


def build_tournament_catalysts(
    tournament_id: str,
    db: Session,
) -> TournamentCatalystsResponse:
    now = datetime.now(timezone.utc)
    run = latest_publication_run(db)
    stored = metadata_dict((run.metadata_json if run else {}).get("tournament_catalysts"))
    if stored is None:
        open_items = [
            EvidenceOpenItem(
                code="catalyst_calendar_missing",
                description=(
                    "Tournament catalyst calendar is missing lineup-release, injury, "
                    "kickoff-lock, result-sync, and calibration windows."
                ),
                owner=None,
                status="open",
            )
        ]
        return TournamentCatalystsResponse(
            tournament_id=tournament_id,
            generated_at=now,
            evidence_status="missing",
            summary=TournamentCatalystsSummary(
                catalyst_count=0,
                high_impact_count=0,
                high_impact_without_owner_count=0,
                blocking_count=1,
            ),
            catalysts=[],
            open_items=open_items,
            evidence_labels=[
                EvidenceFieldLabel(name="catalysts", label="analyst_judgment"),
            ],
        )

    generated_at = parsed_metadata_datetime(stored.get("generated_at")) or now
    catalysts = [
        catalyst_from_mapping(item)
        for item in list_of_dicts(stored.get("items"))
    ]
    open_items = catalyst_open_items(catalysts)
    high_impact_count = sum(1 for item in catalysts if item.impact_score >= 0.7)
    high_impact_without_owner = sum(
        1 for item in catalysts if item.impact_score >= 0.7 and not item.owner
    )
    blocking_count = len(open_items)
    evidence_status = "present" if catalysts and blocking_count == 0 else "blocking"
    if not catalysts:
        evidence_status = "missing"
        blocking_count = 1
        open_items.append(
            EvidenceOpenItem(
                code="catalyst_calendar_empty",
                description="Catalyst calendar metadata exists but contains no catalyst items.",
                owner=None,
                status="open",
            )
        )
    elif not evidence_metadata_is_fresh(stored, now=now):
        evidence_status = "stale"
        blocking_count += 1
        open_items.append(
            evidence_freshness_open_item(
                code="catalyst_calendar_stale",
                description=(
                    "Tournament catalyst calendar is missing a fresh generated_at timestamp "
                    f"or is older than {EVIDENCE_FRESHNESS_HOURS:.0f} hours."
                ),
            )
        )

    return TournamentCatalystsResponse(
        tournament_id=tournament_id,
        generated_at=generated_at,
        evidence_status=evidence_status,  # type: ignore[arg-type]
        summary=TournamentCatalystsSummary(
            catalyst_count=len(catalysts),
            high_impact_count=high_impact_count,
            high_impact_without_owner_count=high_impact_without_owner,
            blocking_count=blocking_count,
        ),
        catalysts=catalysts,
        open_items=open_items,
        evidence_labels=[
            EvidenceFieldLabel(name="catalyst_source", label="provider_fact"),
            EvidenceFieldLabel(name="decision_implication", label="analyst_judgment"),
        ],
    )


def build_risk_register(db: Session) -> RiskRegisterResponse:
    now = datetime.now(timezone.utc)
    run = latest_publication_run(db)
    stored = metadata_dict((run.metadata_json if run else {}).get("risk_register"))
    if stored is None:
        open_items = [
            EvidenceOpenItem(
                code="risk_register_missing",
                description=(
                    "Prediction risk register is missing explicit mitigation, downside "
                    "case, binding constraint, and monitoring triggers."
                ),
                owner=None,
                status="open",
            )
        ]
        return RiskRegisterResponse(
            generated_at=now,
            evidence_status="missing",
            summary=RiskRegisterSummary(
                item_count=0,
                open_critical_count=0,
                missing_mitigation_count=0,
                blocking_count=1,
            ),
            items=[],
            open_items=open_items,
            evidence_labels=[
                EvidenceFieldLabel(name="risk_register", label="analyst_judgment"),
            ],
        )

    generated_at = parsed_metadata_datetime(stored.get("generated_at")) or now
    items = [risk_item_from_mapping(item) for item in list_of_dicts(stored.get("items"))]
    open_items = risk_open_items(items)
    open_critical_count = sum(
        1
        for item in items
        if item.severity == "critical" and item.status not in RESOLVED_ISSUE_STATUSES
    )
    missing_mitigation_count = sum(
        1 for item in items if not item.mitigation or not item.monitoring_trigger
    )
    blocking_count = open_critical_count + len(open_items)
    evidence_status = "present" if items and blocking_count == 0 else "blocking"
    if not items:
        evidence_status = "missing"
        blocking_count = 1
        open_items.append(
            EvidenceOpenItem(
                code="risk_register_empty",
                description="Risk register metadata exists but contains no risk items.",
                owner=None,
                status="open",
            )
        )
    elif not evidence_metadata_is_fresh(stored, now=now):
        evidence_status = "stale"
        blocking_count += 1
        open_items.append(
            evidence_freshness_open_item(
                code="risk_register_stale",
                description=(
                    "Prediction risk register is missing a fresh generated_at timestamp "
                    f"or is older than {EVIDENCE_FRESHNESS_HOURS:.0f} hours."
                ),
            )
        )

    return RiskRegisterResponse(
        generated_at=generated_at,
        evidence_status=evidence_status,  # type: ignore[arg-type]
        summary=RiskRegisterSummary(
            item_count=len(items),
            open_critical_count=open_critical_count,
            missing_mitigation_count=missing_mitigation_count,
            blocking_count=blocking_count,
        ),
        items=items,
        open_items=open_items,
        evidence_labels=[
            EvidenceFieldLabel(name="intended_edge", label="analyst_judgment"),
            EvidenceFieldLabel(name="monitoring_trigger", label="derived_calculation"),
            EvidenceFieldLabel(name="mitigation", label="analyst_judgment"),
        ],
    )


def latest_publication_run(db: Session) -> PredictionRun | None:
    return db.scalars(
        select(PredictionRun)
        .where(PredictionRun.run_kind == "live")
        .order_by(PredictionRun.started_at.desc(), PredictionRun.id.desc())
    ).first()


def latest_match_prediction(match_id: str, db: Session) -> MatchPrediction | None:
    return db.scalars(
        select(MatchPrediction)
        .where(
            MatchPrediction.match_id == match_id,
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .order_by(
            (MatchPrediction.status == "current").desc(),
            MatchPrediction.predicted_at.desc(),
            MatchPrediction.id.desc(),
        )
    ).first()


def promoted_model_artifacts(db: Session) -> list[ModelArtifact]:
    return db.scalars(
        select(ModelArtifact)
        .where(
            ModelArtifact.status == "promoted",
            ModelArtifact.model_key.in_(PROMOTABLE_MODEL_KEYS),
        )
        .order_by(ModelArtifact.promoted_at.desc().nullslast(), ModelArtifact.created_at.desc())
    ).all()


def source_health_sources(db: Session) -> list[dict[str, object]]:
    payload = source_health_payload(db)
    raw_sources = payload.get("sources")
    if not isinstance(raw_sources, list):
        return []
    return [source for source in raw_sources if isinstance(source, dict)]


def missing_publication_memo(
    run_id: str,
    generated_at: datetime,
    *,
    run: PredictionRun | None = None,
    db: Session | None = None,
) -> ModelPublicationMemoResponse:
    return ModelPublicationMemoResponse(
        memo_id=f"missing_{run_id}_memo",
        run_id=run_id,
        generated_at=generated_at,
        evidence_status="missing",
        recommendation="block",
        decision_hinge="Publication memo is missing for this prediction run.",
        source_scope=generated_source_scope(db) if db is not None else {},
        model_scope=generated_model_scope(run) if run is not None else {},
        material_outputs=generated_material_outputs(run, db) if run is not None and db else {},
        open_items=[
            EvidenceOpenItem(
                code="publication_memo_missing",
                description=(
                    "No model_publication_memo evidence is attached to this prediction run."
                ),
                owner=None,
                status="open",
            )
        ],
        evidence_labels=publication_evidence_labels(),
    )


def missing_audit_pack(
    run_id: str,
    generated_at: datetime,
    *,
    run: PredictionRun | None = None,
) -> PredictionAuditPackResponse:
    return PredictionAuditPackResponse(
        audit_pack_id=f"missing_{run_id}_audit_pack",
        run_id=run_id,
        generated_at=generated_at,
        evidence_status="missing",
        readiness_label="blocked",
        calculation_integrity={
            "feature_build_success": None,
            "duplicate_current_rows": None,
            "stale_calibration": None,
            "catastrophic_values": None,
        },
        source_integrity={
            "raw_payload_exists": None,
            "normalized_rows_tie_out": None,
            "provider_conflicts_visible": None,
        },
        decision_readiness={
            "model_beats_baseline": None,
            "caveats_acceptable": None,
            "confidence_calibrated": None,
        },
        issues=[
            PredictionAuditIssue(
                code="audit_pack_missing",
                severity="critical",
                category="publication_governance",
                affected_entity=run.id if run is not None else run_id,
                finding="No prediction_audit_pack evidence is attached to this prediction run.",
                decision_impact=(
                    "Block model promotion and trusted prediction publication until the "
                    "audit pack exists and critical issues are resolved."
                ),
                fix="Generate an audit pack with calculation, source, and decision-readiness tie-outs.",
                owner=None,
                status="open",
            )
        ],
        unresolved_critical_issue_count=1,
        evidence_labels=[
            EvidenceFieldLabel(name="audit_pack", label="analyst_judgment"),
        ],
    )


def generated_source_scope(db: Session | None) -> dict[str, object]:
    if db is None:
        return {}
    sources = source_health_sources(db)
    return {
        "providers_used": [str(source.get("source_key")) for source in sources],
        "provider_freshness": [
            {
                "source_key": source.get("source_key"),
                "status": source.get("status"),
                "last_success_at": source.get("last_success_at"),
                "readiness_blocking": source.get("readiness_blocking"),
            }
            for source in sources
        ],
        "official_vs_derived_fields": {
            "fixtures": "provider_fact",
            "prediction_probabilities": "model_output",
            "lineups": "derived_calculation",
        },
        "missing_feeds": [
            str(source.get("source_key"))
            for source in sources
            if source.get("status") in {"warning", "stale", "broken"}
        ],
    }


def generated_model_scope(run: PredictionRun | None) -> dict[str, object]:
    if run is None:
        return {}
    return {
        "model_version": run.model_version,
        "feature_version": run.feature_version,
        "calibration_version": run.calibration_version,
        "baseline_comparison": "Not attached to publication memo evidence.",
        "segment_risks": ["Segment metrics must be checked in promotion gates."],
    }


def generated_material_outputs(run: PredictionRun, db: Session) -> dict[str, object]:
    predictions = db.scalars(
        select(MatchPrediction).where(MatchPrediction.prediction_run_id == run.id)
    ).all()
    confidence_counts = {"low": 0, "medium": 0, "high": 0}
    for prediction in predictions:
        if prediction.confidence in confidence_counts:
            confidence_counts[prediction.confidence] += 1
    return {
        "prediction_count": len(predictions),
        "confidence_tiers": confidence_counts,
        "model_version": run.model_version,
        "calibration_version": run.calibration_version,
    }


def generated_calculation_integrity(
    run: PredictionRun,
    db: Session,
) -> dict[str, object]:
    predictions = db.scalars(
        select(MatchPrediction).where(MatchPrediction.prediction_run_id == run.id)
    ).all()
    catastrophic = sum(
        1
        for prediction in predictions
        if min(prediction.p_home, prediction.p_draw, prediction.p_away) < 0
        or max(prediction.p_home, prediction.p_draw, prediction.p_away) > 1
        or round(prediction.p_home + prediction.p_draw + prediction.p_away, 6) != 1
    )
    return {
        "feature_build_success": bool(predictions),
        "duplicate_current_rows": None,
        "stale_calibration": None,
        "catastrophic_values": catastrophic,
    }


def predictions_for_run(db: Session, run_id: str) -> list[MatchPrediction]:
    return db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.prediction_run_id == run_id)
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.asc())
    ).all()


def publication_tournament_id(run: PredictionRun, db: Session) -> str | None:
    row = db.execute(
        select(Match.competition_id)
        .join(MatchPrediction, MatchPrediction.match_id == Match.id)
        .where(MatchPrediction.prediction_run_id == run.id)
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    return str(row[0]) if row else None


def source_health_sources_from_payload(payload: dict[str, object]) -> list[dict[str, object]]:
    raw_sources = payload.get("sources")
    if not isinstance(raw_sources, list):
        return []
    return [source for source in raw_sources if isinstance(source, dict)]


def latest_trained_calibration(db: Session) -> CalibrationRun | None:
    return latest_eligible_calibration_run(db)


def duplicate_current_prediction_count(db: Session) -> int:
    grouped = (
        select(
            MatchPrediction.match_id.label("match_id"),
            MatchPrediction.prediction_type.label("prediction_type"),
            func.count().label("current_count"),
        )
        .where(
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .group_by(MatchPrediction.match_id, MatchPrediction.prediction_type)
        .having(func.count() > 1)
        .subquery()
    )
    counts = db.scalars(select(grouped.c.current_count)).all()
    return sum(int(count) - 1 for count in counts)


def catastrophic_probability_count(predictions: list[MatchPrediction]) -> int:
    return sum(
        1
        for prediction in predictions
        if min(prediction.p_home, prediction.p_draw, prediction.p_away) < 0
        or max(prediction.p_home, prediction.p_draw, prediction.p_away) > 1
        or round(prediction.p_home + prediction.p_draw + prediction.p_away, 6) != 1
    )


def evidence_blockers(
    *,
    predictions: list[MatchPrediction],
    duplicate_count: int,
    latest_calibration: CalibrationRun | None,
    calibration_current: bool,
    source_blockers: list[dict[str, object]],
    catastrophic_count: int,
) -> list[EvidenceOpenItem]:
    blockers: list[EvidenceOpenItem] = []
    if not predictions:
        blockers.append(
            EvidenceOpenItem(
                code="prediction_run_empty",
                description="Prediction run has no prediction rows to publish or audit.",
                owner="model-ops",
                status="open",
            )
        )
    if duplicate_count:
        blockers.append(
            EvidenceOpenItem(
                code="duplicate_current_predictions",
                description=f"{duplicate_count} duplicate current prediction row(s) exist.",
                owner="platform-ops",
                status="open",
            )
        )
    if latest_calibration is None or not calibration_current:
        blockers.append(
            EvidenceOpenItem(
                code="calibration_not_current",
                description=(
                    "Publication run calibration is not tied to the latest eligible trained "
                    "calibration."
                ),
                owner="model-ops",
                status="open",
            )
        )
    if source_blockers:
        blockers.append(
            EvidenceOpenItem(
                code="readiness_required_source_degraded",
                description=(
                    f"{len(source_blockers)} readiness-required source(s) are degraded."
                ),
                owner="data-ops",
                status="open",
            )
        )
    if catastrophic_count:
        blockers.append(
            EvidenceOpenItem(
                code="catastrophic_probability_values",
                description=(
                    f"{catastrophic_count} prediction row(s) contain invalid probabilities."
                ),
                owner="model-ops",
                status="open",
            )
        )
    return blockers


def source_caveat_items(sources: list[dict[str, object]]) -> list[EvidenceOpenItem]:
    if not sources:
        return []
    keys = ", ".join(str(source.get("source_key") or "unknown") for source in sources)
    return [
        EvidenceOpenItem(
            code="optional_source_caveats",
            description=(
                f"Optional/non-readiness source caveats are visible for: {keys}."
            ),
            owner="data-ops",
            status="open",
            evidence_label="provider_fact",
        )
    ]


def lineup_evidence_caveats(predictions: list[MatchPrediction]) -> list[EvidenceOpenItem]:
    if not predictions:
        return []
    missing_snapshot_count = 0
    proxy_snapshot_count = 0
    for prediction in predictions:
        snapshot = prediction.lineup_snapshot
        if snapshot is None:
            missing_snapshot_count += 1
            continue
        statuses = {snapshot.home_status, snapshot.away_status}
        if statuses - {"official"}:
            proxy_snapshot_count += 1
    caveats: list[EvidenceOpenItem] = []
    if missing_snapshot_count:
        caveats.append(
            EvidenceOpenItem(
                code="lineup_snapshot_missing",
                description=(
                    f"{missing_snapshot_count} prediction row(s) have no lineup feature snapshot."
                ),
                owner="matchday-ops",
                status="open",
                evidence_label="derived_calculation",
            )
        )
    if proxy_snapshot_count:
        caveats.append(
            EvidenceOpenItem(
                code="lineup_proxy_evidence",
                description=(
                    f"{proxy_snapshot_count} prediction row(s) use expected/proxy lineup "
                    "evidence, not official lineups or availability."
                ),
                owner="matchday-ops",
                status="open",
                evidence_label="derived_calculation",
            )
        )
    return caveats


def evidence_recommendation(
    *,
    blockers: list[EvidenceOpenItem],
    caveats: list[EvidenceOpenItem],
) -> str:
    if blockers:
        return "block"
    if caveats:
        return "publish_with_caveats"
    return "publish"


def audit_readiness_label(
    *,
    blockers: list[EvidenceOpenItem],
    caveats: list[EvidenceOpenItem],
) -> str:
    if blockers:
        return "blocked"
    if caveats:
        return "publish_with_caveats"
    return "ready_to_publish"


def generated_decision_hinge(
    *,
    recommendation: str,
    blockers: list[EvidenceOpenItem],
    caveats: list[EvidenceOpenItem],
) -> str:
    if recommendation == "block":
        codes = ", ".join(item.code for item in blockers) or "unknown_blocker"
        return f"Block publication until these readiness blockers are resolved: {codes}."
    if recommendation == "publish_with_caveats":
        codes = ", ".join(item.code for item in caveats) or "visible_caveats"
        return f"Publish only with visible caveats for: {codes}."
    return "Publish: source, model, calibration, and publication gates are current."


def generated_source_scope_from_payload(payload: dict[str, object]) -> dict[str, object]:
    sources = source_health_sources_from_payload(payload)
    return {
        "providers_used": [str(source.get("source_key")) for source in sources],
        "provider_freshness": [
            {
                "source_key": source.get("source_key"),
                "status": source.get("status"),
                "last_success_at": source.get("last_success_at"),
                "last_attempt_at": source.get("last_attempt_at"),
                "readiness_required": source.get("readiness_required"),
                "readiness_blocking": source.get("readiness_blocking"),
                "readiness_impact": source.get("readiness_impact"),
            }
            for source in sources
        ],
        "official_vs_derived_fields": {
            "fixtures": "provider_fact",
            "results": "provider_fact",
            "prediction_probabilities": "model_output",
            "lineups": "derived_calculation",
            "player_availability": "derived_calculation",
        },
        "missing_feeds": [
            str(source.get("source_key"))
            for source in sources
            if source.get("status") in {"warning", "stale", "broken"}
        ],
        "health_status": payload.get("health_status"),
        "summary": payload.get("summary"),
    }


def generated_material_outputs_from_predictions(
    run: PredictionRun,
    predictions: list[MatchPrediction],
) -> dict[str, object]:
    confidence_counts = {"low": 0, "medium": 0, "high": 0}
    top_probabilities: list[float] = []
    for prediction in predictions:
        if prediction.confidence in confidence_counts:
            confidence_counts[prediction.confidence] += 1
        top_probabilities.append(max(prediction.p_home, prediction.p_draw, prediction.p_away))
    return {
        "prediction_count": len(predictions),
        "confidence_tiers": confidence_counts,
        "average_top_probability": (
            round(sum(top_probabilities) / len(top_probabilities), 6)
            if top_probabilities
            else None
        ),
        "model_version": run.model_version,
        "feature_version": run.feature_version,
        "calibration_version": run.calibration_version,
        "publication_scope": "current_scheduled_matches",
    }


def open_item_to_payload(
    item: EvidenceOpenItem,
    *,
    generated_at: datetime,
    readiness_impact: str,
) -> dict[str, object]:
    deadline = item.deadline or evidence_due_at(generated_at)
    return {
        "code": item.code,
        "description": item.description,
        "owner": item.owner,
        "deadline": deadline.isoformat(),
        "readiness_impact": item.readiness_impact or readiness_impact,
        "status": item.status,
        "evidence_label": item.evidence_label,
    }


def audit_issue_payload(
    *,
    code: str,
    severity: str,
    category: str,
    affected_entity: str | None,
    finding: str,
    decision_impact: str,
    fix: str,
    owner: str | None,
    status: str,
    due_date: datetime | None = None,
) -> dict[str, object]:
    return {
        "code": code,
        "severity": severity,
        "category": category,
        "affected_entity": affected_entity,
        "finding": finding,
        "decision_impact": decision_impact,
        "fix": fix,
        "owner": owner,
        "due_date": due_date.isoformat() if due_date else None,
        "status": status,
        "evidence_label": "analyst_judgment",
    }


def risk_item_payload(
    *,
    risk_id: str,
    risk_type: str,
    severity: str,
    intended_edge: str,
    unwanted_risk: str,
    retained_uncertainty: str,
    binding_constraint: str,
    downside_case: str,
    mitigation: str,
    monitoring_trigger: str,
    owner: str,
    status: str,
    decision_impact: str,
) -> dict[str, object]:
    return {
        "risk_id": risk_id,
        "risk_type": risk_type,
        "severity": severity,
        "intended_edge": intended_edge,
        "unwanted_risk": unwanted_risk,
        "retained_uncertainty": retained_uncertainty,
        "binding_constraint": binding_constraint,
        "downside_case": downside_case,
        "mitigation": mitigation,
        "monitoring_trigger": monitoring_trigger,
        "owner": owner,
        "status": status,
        "decision_impact": decision_impact,
        "evidence_label": "analyst_judgment",
    }


def catalyst_payload(
    *,
    catalyst_id: str,
    catalyst_type: str,
    window_start: datetime,
    window_end: datetime,
    source: str,
    confidence: str,
    linked_match_id: str | None,
    owner: str,
    prep_action: str,
    decision_implication: str,
    impact_score: float,
    status: str,
    linked_model_key: str | None = None,
) -> dict[str, object]:
    return {
        "catalyst_id": catalyst_id,
        "catalyst_type": catalyst_type,
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "source": source,
        "confidence": confidence,
        "linked_match_id": linked_match_id,
        "linked_model_key": linked_model_key,
        "owner": owner,
        "prep_action": prep_action,
        "decision_implication": decision_implication,
        "impact_score": impact_score,
        "status": status,
        "evidence_label": "analyst_judgment",
    }


def active_model_beats_elo_baseline(db: Session) -> bool | None:
    active = latest_metric_value(db, model_key="active_model", metric_name="log_loss")
    elo = latest_metric_value(db, model_key="elo_only", metric_name="log_loss")
    if active is None or elo is None:
        return None
    return active <= elo * 0.985


def latest_metric_value(
    db: Session,
    *,
    model_key: str,
    metric_name: str,
) -> float | None:
    metric = db.scalars(
        select(ModelMetric)
        .where(ModelMetric.model_key == model_key, ModelMetric.metric_name == metric_name)
        .order_by(ModelMetric.computed_at.desc(), ModelMetric.window_end.desc(), ModelMetric.id.desc())
    ).first()
    return metric.metric_value if metric is not None else None


def next_upcoming_match(
    db: Session,
    *,
    tournament_id: str | None,
    now: datetime,
) -> Match | None:
    query = select(Match).where(Match.status == "scheduled", Match.kickoff_at >= now)
    if tournament_id is not None:
        query = query.where(Match.competition_id == tournament_id)
    return db.scalars(query.order_by(Match.kickoff_at.asc(), Match.id.asc())).first()


def generated_artifact_source_lineage(
    *,
    run: PredictionRun,
    generated_at: datetime,
    source_health: dict[str, object],
    caveats: list[EvidenceOpenItem],
) -> dict[str, object]:
    sources = source_health_sources_from_payload(source_health)
    return {
        "generated_at": generated_at.isoformat(),
        "generated_from": "source_sync_runs",
        "prediction_run_id": run.id,
        "model_version": run.model_version,
        "feature_version": run.feature_version,
        "calibration_version": run.calibration_version,
        "providers": [
            {
                "source_key": source.get("source_key"),
                "source_type": source.get("source_type"),
                "status": source.get("status"),
                "last_success_at": source.get("last_success_at"),
                "records_seen": source.get("records_seen"),
                "readiness_required": source.get("readiness_required"),
                "readiness_blocking": source.get("readiness_blocking"),
                "evidence_label": "provider_fact",
            }
            for source in sources
        ],
        "caveat_codes": [item.code for item in caveats],
        "official_lineup_status": "not_available",
        "lineup_evidence_label": "derived_calculation",
    }


def generated_artifact_training_data(
    *,
    artifact: ModelArtifact,
    run: PredictionRun,
    generated_at: datetime,
    source_health: dict[str, object],
) -> dict[str, object]:
    summary = metadata_dict(source_health.get("summary")) or {}
    return {
        "generated_at": generated_at.isoformat(),
        "artifact_id": artifact.id,
        "artifact_type": artifact.artifact_type,
        "model_version": artifact.model_version,
        "feature_version": artifact.feature_version or run.feature_version,
        "publication_run_id": run.id,
        "source_health_status": source_health.get("health_status"),
        "source_count": int(summary.get("total") or 0),
        "readiness_blocking_source_count": int(summary.get("blocking_problem_count") or 0),
        "evidence_label": "derived_calculation",
    }


def generated_thesis_tracker_payload(
    *,
    generated_at: datetime,
    caveats: list[EvidenceOpenItem],
) -> dict[str, object]:
    return {
        "generated_at": generated_at.isoformat(),
        "components": [
            generated_thesis_component("elo_baseline", caveats),
            generated_thesis_component("scoreline_model", caveats),
            generated_thesis_component("lineup_features", caveats),
            generated_thesis_component("ensemble", caveats),
        ],
    }


def generated_thesis_component(
    component_key: str,
    caveats: list[EvidenceOpenItem],
) -> dict[str, object]:
    caveat_codes = [item.code for item in caveats]
    statements = {
        "elo_baseline": "Elo provides the minimum transparent team-strength prior.",
        "scoreline_model": "Scoreline rates convert team strength into calibrated WDL shape.",
        "lineup_features": "Lineup features add edge only when labeled as proxy or official evidence.",
        "ensemble": "The ensemble should improve resolution without hiding caveats.",
    }
    return {
        "component_key": component_key,
        "status": "watch" if caveat_codes and component_key == "lineup_features" else "active",
        "thesis_statement": statements[component_key],
        "pillars": [
            "walk_forward_log_loss",
            "calibration_currentness",
            "source_lineage",
        ],
        "confirming_evidence": [
            "Current publication run and promoted artifact evidence are stored.",
        ],
        "disconfirming_evidence": [
            f"Open caveat: {code}" for code in caveat_codes
        ],
        "kill_criteria": [
            "active_model_log_loss_fails_elo_lift_gate",
            "calibration_mismatch_blocks_publication",
            "readiness_required_source_degraded",
        ],
        "action_triggers": [
            "retrain",
            "recalibrate",
            "demote_model",
            "block_publication",
        ],
        "next_proof_point": "next completed matchday scoring and recalibration window",
        "owner": "model-ops",
        "evidence_label": "analyst_judgment",
    }


def fresh_artifact_source_lineage_ready(
    artifact: ModelArtifact,
    *,
    now: datetime | None = None,
) -> bool:
    now = ensure_utc(now or datetime.now(timezone.utc))
    lineage = metadata_dict(artifact.metadata_json.get("source_lineage"))
    training_data = metadata_dict(artifact.metadata_json.get("training_data"))
    return bool(
        (lineage is not None and evidence_metadata_is_fresh(lineage, now=now))
        or (training_data is not None and evidence_metadata_is_fresh(training_data, now=now))
    )


def evidence_metadata_is_fresh(
    stored: dict[str, object],
    *,
    now: datetime,
) -> bool:
    generated_at = parsed_metadata_datetime(stored.get("generated_at"))
    if generated_at is None:
        return False
    return now - generated_at <= timedelta(hours=EVIDENCE_FRESHNESS_HOURS)


def parsed_metadata_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return ensure_utc(value)
    if not isinstance(value, str):
        return None
    try:
        return ensure_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None


def json_safe_value(value: object) -> object:
    if isinstance(value, datetime):
        return ensure_utc(value).isoformat()
    if isinstance(value, dict):
        return {str(key): json_safe_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe_value(item) for item in value]
    if isinstance(value, tuple):
        return [json_safe_value(item) for item in value]
    return value


def evidence_freshness_open_item(
    *,
    code: str,
    description: str,
) -> EvidenceOpenItem:
    return EvidenceOpenItem(
        code=code,
        description=description,
        owner="model-ops",
        deadline=evidence_due_at(datetime.now(timezone.utc)),
        readiness_impact="blocks_trusted_publication",
        status="open",
    )


def evidence_due_at(generated_at: datetime) -> datetime:
    return ensure_utc(generated_at) + timedelta(hours=EVIDENCE_OPEN_ITEM_DUE_HOURS)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def publication_evidence_labels() -> list[EvidenceFieldLabel]:
    return [
        EvidenceFieldLabel(name="source_scope", label="provider_fact"),
        EvidenceFieldLabel(name="model_scope", label="model_output"),
        EvidenceFieldLabel(name="material_outputs", label="model_output"),
        EvidenceFieldLabel(name="open_items", label="analyst_judgment"),
    ]


def metadata_dict(value: object) -> dict[str, object] | None:
    return value if isinstance(value, dict) else None


def list_of_dicts(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def evidence_label(value: object, default: str = "analyst_judgment") -> str:
    label = str(value or default)
    return label if label in VALID_EVIDENCE_LABELS else default


def open_item_from_mapping(value: dict[str, object]) -> EvidenceOpenItem:
    return EvidenceOpenItem(
        code=str(value.get("code") or "open_item"),
        description=str(value.get("description") or value.get("finding") or "Open item."),
        owner=str(value["owner"]) if value.get("owner") else None,
        deadline=value.get("deadline") or value.get("due_date"),  # type: ignore[arg-type]
        readiness_impact=(
            str(value["readiness_impact"]) if value.get("readiness_impact") else None
        ),
        status=str(value.get("status") or "open"),
        evidence_label=evidence_label(value.get("evidence_label")),  # type: ignore[arg-type]
    )


def audit_issue_from_mapping(value: dict[str, object]) -> PredictionAuditIssue:
    severity = str(value.get("severity") or "warning")
    if severity not in {"info", "warning", "critical"}:
        severity = "warning"
    return PredictionAuditIssue(
        code=str(value.get("code") or "audit_issue"),
        severity=severity,  # type: ignore[arg-type]
        category=str(value.get("category") or "publication_governance"),
        affected_entity=str(value["affected_entity"]) if value.get("affected_entity") else None,
        finding=str(value.get("finding") or "Audit issue requires review."),
        decision_impact=str(value.get("decision_impact") or "Review before promotion."),
        fix=str(value["fix"]) if value.get("fix") else None,
        owner=str(value["owner"]) if value.get("owner") else None,
        due_date=value.get("due_date"),  # type: ignore[arg-type]
        status=str(value.get("status") or "open"),
        evidence_label=evidence_label(value.get("evidence_label")),  # type: ignore[arg-type]
    )


def unresolved_critical_issue_count(issues: list[PredictionAuditIssue]) -> int:
    return sum(
        1
        for issue in issues
        if issue.severity == "critical" and issue.status not in RESOLVED_ISSUE_STATUSES
    )


def thesis_component_complete(value: dict[str, object]) -> bool:
    return all(
        [
            value.get("thesis_statement"),
            list_of_strings(value.get("pillars")),
            list_of_strings(value.get("kill_criteria")),
            list_of_strings(value.get("action_triggers")),
            value.get("next_proof_point"),
        ]
    )


def missing_thesis_component(component_key: str) -> ModelThesisComponent:
    return ModelThesisComponent(
        component_key=component_key,
        status="missing",
        thesis_statement=(
            "Missing explicit thesis statement, pillars, kill criteria, action triggers, "
            "and next proof point."
        ),
        pillars=[],
        confirming_evidence=[],
        disconfirming_evidence=["No thesis tracker evidence is attached."],
        kill_criteria=[],
        action_triggers=[],
        next_proof_point="Missing.",
        owner=None,
    )


def thesis_component_from_mapping(value: dict[str, object]) -> ModelThesisComponent:
    status = str(value.get("status") or "active")
    if status not in {"active", "watch", "breached", "missing"}:
        status = "watch"
    return ModelThesisComponent(
        component_key=str(value.get("component_key") or "unknown"),
        status=status,  # type: ignore[arg-type]
        thesis_statement=str(value.get("thesis_statement") or ""),
        pillars=list_of_strings(value.get("pillars")),
        confirming_evidence=list_of_strings(value.get("confirming_evidence")),
        disconfirming_evidence=list_of_strings(value.get("disconfirming_evidence")),
        kill_criteria=list_of_strings(value.get("kill_criteria")),
        action_triggers=list_of_strings(value.get("action_triggers")),
        next_proof_point=str(value.get("next_proof_point") or ""),
        owner=str(value["owner"]) if value.get("owner") else None,
        evidence_label=evidence_label(value.get("evidence_label")),  # type: ignore[arg-type]
    )


def list_of_strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if item is not None]


def catalyst_from_mapping(value: dict[str, object]) -> TournamentCatalyst:
    confidence = str(value.get("confidence") or "low")
    if confidence not in {"low", "medium", "high"}:
        confidence = "low"
    return TournamentCatalyst(
        catalyst_id=str(value.get("catalyst_id") or value.get("id") or "catalyst"),
        catalyst_type=str(value.get("catalyst_type") or value.get("type") or "unknown"),
        window_start=value.get("window_start"),  # type: ignore[arg-type]
        window_end=value.get("window_end"),  # type: ignore[arg-type]
        source=str(value.get("source") or "missing source"),
        confidence=confidence,  # type: ignore[arg-type]
        linked_match_id=str(value["linked_match_id"]) if value.get("linked_match_id") else None,
        linked_team_id=str(value["linked_team_id"]) if value.get("linked_team_id") else None,
        linked_model_key=str(value["linked_model_key"]) if value.get("linked_model_key") else None,
        owner=str(value["owner"]) if value.get("owner") else None,
        prep_action=str(value.get("prep_action") or ""),
        decision_implication=str(value.get("decision_implication") or ""),
        impact_score=float(value.get("impact_score") or 0.0),
        status=str(value.get("status") or "open"),
        evidence_label=evidence_label(value.get("evidence_label")),  # type: ignore[arg-type]
    )


def catalyst_open_items(catalysts: list[TournamentCatalyst]) -> list[EvidenceOpenItem]:
    open_items: list[EvidenceOpenItem] = []
    for catalyst in catalysts:
        if catalyst.impact_score < 0.7:
            continue
        if not catalyst.owner:
            open_items.append(
                EvidenceOpenItem(
                    code="high_impact_catalyst_owner_missing",
                    description=f"High-impact catalyst {catalyst.catalyst_id} is missing an owner.",
                    owner=None,
                    status="open",
                )
            )
        if catalyst.window_start is None and catalyst.window_end is None:
            open_items.append(
                EvidenceOpenItem(
                    code="high_impact_catalyst_window_missing",
                    description=f"High-impact catalyst {catalyst.catalyst_id} is missing a window.",
                    owner=catalyst.owner,
                    status="open",
                )
            )
        if not catalyst.decision_implication:
            open_items.append(
                EvidenceOpenItem(
                    code="high_impact_catalyst_decision_missing",
                    description=(
                        f"High-impact catalyst {catalyst.catalyst_id} is missing a "
                        "decision implication."
                    ),
                    owner=catalyst.owner,
                    status="open",
                )
            )
    return open_items


def risk_item_from_mapping(value: dict[str, object]) -> RiskRegisterItem:
    severity = str(value.get("severity") or "medium")
    if severity not in VALID_RISK_SEVERITIES:
        severity = "medium"
    return RiskRegisterItem(
        risk_id=str(value.get("risk_id") or value.get("id") or "risk"),
        risk_type=str(value.get("risk_type") or "publication"),
        severity=severity,  # type: ignore[arg-type]
        intended_edge=str(value.get("intended_edge") or ""),
        unwanted_risk=str(value.get("unwanted_risk") or ""),
        retained_uncertainty=str(value.get("retained_uncertainty") or ""),
        binding_constraint=str(value.get("binding_constraint") or ""),
        downside_case=str(value.get("downside_case") or ""),
        mitigation=str(value.get("mitigation") or ""),
        monitoring_trigger=str(value.get("monitoring_trigger") or ""),
        owner=str(value["owner"]) if value.get("owner") else None,
        status=str(value.get("status") or "open"),
        decision_impact=str(value.get("decision_impact") or ""),
        evidence_label=evidence_label(value.get("evidence_label")),  # type: ignore[arg-type]
    )


def risk_open_items(items: list[RiskRegisterItem]) -> list[EvidenceOpenItem]:
    open_items: list[EvidenceOpenItem] = []
    for item in items:
        if not item.mitigation:
            open_items.append(
                EvidenceOpenItem(
                    code="risk_mitigation_missing",
                    description=f"Risk {item.risk_id} is missing explicit mitigation.",
                    owner=item.owner,
                    status="open",
                )
            )
        if not item.monitoring_trigger:
            open_items.append(
                EvidenceOpenItem(
                    code="risk_monitoring_trigger_missing",
                    description=f"Risk {item.risk_id} is missing a monitoring trigger.",
                    owner=item.owner,
                    status="open",
                )
            )
    return open_items
