from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import (
    CalibrationRun,
    MatchPrediction,
    ModelArtifact,
    PredictionRun,
    SourceSyncRun,
)
from app.predictions.service import run_prediction_snapshots


PREDICTED_AT = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def test_publication_evidence_endpoints_expose_missing_evidence_without_faking_it(
    client: TestClient,
    db_session: Session,
) -> None:
    run = _seed_prediction_run(db_session)
    prediction = _first_current_prediction(db_session)

    memo_response = client.get(f"/api/publications/{run.id}/memo")
    audit_response = client.get(f"/api/publications/{run.id}/audit-pack")
    lineage_response = client.get(f"/api/matches/{prediction.match_id}/source-lineage")
    thesis_response = client.get("/api/model/thesis-tracker")
    catalysts_response = client.get("/api/tournaments/comp_demo_wc26/catalysts")
    risk_response = client.get("/api/risk/register")

    for response in (
        memo_response,
        audit_response,
        lineage_response,
        thesis_response,
        catalysts_response,
        risk_response,
    ):
        assert response.status_code == 200

    memo = memo_response.json()
    assert memo["run_id"] == run.id
    assert memo["evidence_status"] == "missing"
    assert memo["recommendation"] == "block"
    assert {"source_scope", "model_scope", "material_outputs", "open_items"} <= memo.keys()
    assert any(item["code"] == "publication_memo_missing" for item in memo["open_items"])
    assert any(label["label"] == "model_output" for label in memo["evidence_labels"])

    audit = audit_response.json()
    assert audit["run_id"] == run.id
    assert audit["evidence_status"] == "missing"
    assert audit["readiness_label"] == "blocked"
    assert audit["unresolved_critical_issue_count"] >= 1
    assert any(issue["code"] == "audit_pack_missing" for issue in audit["issues"])

    lineage = lineage_response.json()
    assert lineage["match_id"] == prediction.match_id
    assert lineage["prediction_id"] == prediction.id
    assert lineage["evidence_status"] in {"generated", "blocking"}
    assert lineage["prediction_lineage"]["model_version"] == prediction.model_version
    assert lineage["sources"]
    assert any(source["evidence_label"] == "provider_fact" for source in lineage["sources"])

    thesis = thesis_response.json()
    assert thesis["evidence_status"] == "missing"
    assert {"elo_baseline", "scoreline_model", "lineup_features", "ensemble"} <= set(
        thesis["summary"]["missing_components"]
    )
    assert any(component["status"] == "missing" for component in thesis["components"])

    catalysts = catalysts_response.json()
    assert catalysts["tournament_id"] == "comp_demo_wc26"
    assert catalysts["evidence_status"] == "missing"
    assert catalysts["summary"]["blocking_count"] >= 1
    assert any(item["code"] == "catalyst_calendar_missing" for item in catalysts["open_items"])

    risk = risk_response.json()
    assert risk["evidence_status"] == "missing"
    assert risk["summary"]["blocking_count"] >= 1
    assert any(item["code"] == "risk_register_missing" for item in risk["open_items"])


def test_generate_publication_evidence_populates_current_run_and_artifact(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    _seed_required_source_success(db_session)
    _add_publication_calibration(db_session)
    run = run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    artifact = _add_promoted_artifact(db_session, run)
    db_session.commit()
    prediction = _first_current_prediction(db_session)

    response = client.post("/api/publication-evidence/generate", json={"run_id": run.id})

    assert response.status_code == 200
    generated = response.json()
    assert generated["run_id"] == run.id
    assert generated["memo_id"] == f"memo_{run.id}"
    assert generated["audit_pack_id"] == f"audit_{run.id}"
    assert generated["updated_artifact_ids"] == [artifact.id]
    assert generated["evidence_statuses"]["publication_memo"] == "present"
    assert generated["evidence_statuses"]["audit_pack"] == "present"
    assert generated["evidence_statuses"]["risk_register"] == "present"
    assert generated["evidence_statuses"]["tournament_catalysts"] == "present"
    assert generated["evidence_statuses"]["model_thesis_tracker"] == "present"

    memo = client.get(f"/api/publications/{run.id}/memo").json()
    assert memo["evidence_status"] == "present"
    assert memo["recommendation"] == "publish_with_caveats"
    assert memo["source_scope"]["official_vs_derived_fields"]["lineups"] == "derived_calculation"
    assert memo["material_outputs"]["prediction_count"] > 0
    assert not any(item["code"] == "publication_memo_missing" for item in memo["open_items"])

    audit = client.get(f"/api/publications/{run.id}/audit-pack").json()
    assert audit["evidence_status"] == "present"
    assert audit["readiness_label"] == "publish_with_caveats"
    assert audit["unresolved_critical_issue_count"] == 0
    assert audit["calculation_integrity"]["duplicate_current_rows"] == 0
    assert audit["source_integrity"]["provider_count"] > 0
    assert not any(issue["code"] == "audit_pack_missing" for issue in audit["issues"])

    lineage = client.get(f"/api/matches/{prediction.match_id}/source-lineage").json()
    assert lineage["evidence_status"] == "generated"
    assert "promoted_artifact_source_lineage" not in lineage["missing_lineage_fields"]
    assert lineage["artifact_lineage"][artifact.model_key]["source_lineage"]["generated_from"] == (
        "source_sync_runs"
    )

    thesis = client.get("/api/model/thesis-tracker").json()
    assert thesis["evidence_status"] == "present"
    assert thesis["summary"]["covered_components"] == [
        "elo_baseline",
        "scoreline_model",
        "lineup_features",
        "ensemble",
    ]

    catalysts = client.get("/api/tournaments/comp_demo_wc26/catalysts").json()
    assert catalysts["evidence_status"] == "present"
    assert catalysts["summary"]["high_impact_without_owner_count"] == 0
    assert {item["catalyst_type"] for item in catalysts["catalysts"]} >= {
        "official_lineup_release",
        "kickoff_lock",
        "result_sync",
        "calibration_refresh",
    }

    risk = client.get("/api/risk/register").json()
    assert risk["evidence_status"] == "present"
    assert risk["summary"]["item_count"] >= 4
    assert all(item["mitigation"] and item["monitoring_trigger"] for item in risk["items"])


def test_generate_publication_evidence_ignores_newer_ineligible_calibration(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    _seed_required_source_success(db_session)
    _add_publication_calibration(db_session)
    run = run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    db_session.add(
        CalibrationRun(
            id="publication-evidence-newer-ineligible-calibration",
            calibration_version="cal_20260610_130000",
            started_at=PREDICTED_AT + timedelta(hours=1),
            completed_at=PREDICTED_AT + timedelta(hours=1, minutes=5),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"selection_policy": "missing_applicable_parameters"},
        )
    )
    db_session.commit()

    response = client.post("/api/publication-evidence/generate", json={"run_id": run.id})

    assert response.status_code == 200
    payload = response.json()
    assert not any(item["code"] == "calibration_not_current" for item in payload["open_blockers"])
    memo = client.get(f"/api/publications/{run.id}/memo").json()
    assert memo["model_scope"]["latest_trained_calibration"] == "cal_20260610_110000"
    assert memo["model_scope"]["publication_calibration_current"] is True
    audit = client.get(f"/api/publications/{run.id}/audit-pack").json()
    assert audit["calculation_integrity"]["stale_calibration"] is False
    assert audit["decision_readiness"]["confidence_calibrated"] is True
    assert not any(issue["code"] == "calibration_not_current" for issue in audit["issues"])


def _seed_prediction_run(db_session: Session) -> PredictionRun:
    seed_demo_data(db_session)
    run = run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    db_session.commit()
    return run


def _first_current_prediction(db_session: Session) -> MatchPrediction:
    prediction = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.status == "current")
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.asc())
    ).first()
    assert prediction is not None
    return prediction


def _add_publication_calibration(db_session: Session) -> None:
    db_session.add(
        CalibrationRun(
            id="publication-evidence-current-calibration",
            calibration_version="cal_20260610_110000",
            started_at=datetime(2026, 6, 10, 11, tzinfo=timezone.utc),
            completed_at=datetime(2026, 6, 10, 11, 5, tzinfo=timezone.utc),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"biases": [0.0, 0.0, 0.0]},
        )
    )
    db_session.commit()


def _seed_required_source_success(db_session: Session) -> None:
    completed_at = datetime.now(timezone.utc)
    for source_key, source_type in (
        ("fixture_sync", "fixtures"),
        ("result_sync", "results"),
        ("lineup_sync", "lineups"),
        ("player_value_sync", "player_values"),
        ("elo_sync", "ratings"),
    ):
        db_session.add(
            SourceSyncRun(
                id=f"publication-evidence-{source_key}",
                source_key=source_key,
                source_type=source_type,
                status="success",
                started_at=completed_at,
                completed_at=completed_at,
                records_seen=12,
                records_created=0,
                records_updated=12,
                error_message=None,
                metadata_json={"basis": "test readiness source success"},
            )
        )
    db_session.commit()


def _add_promoted_artifact(db_session: Session, run: PredictionRun) -> ModelArtifact:
    artifact = ModelArtifact(
        id="artifact_publication_evidence_blender",
        model_key="blender_v2",
        model_version=run.model_version,
        artifact_type="blender_v2_model",
        path="/tmp/blender-v2-publication-evidence.json",
        created_at=PREDICTED_AT,
        status="promoted",
        checksum="sha256:publication-evidence",
        feature_version=run.feature_version,
        package_version="wc26-api-0.1.0",
        class_order_json=["H", "D", "A"],
        required_columns_json=["elo_diff"],
        promoted_at=PREDICTED_AT,
        metadata_json={},
    )
    db_session.add(artifact)
    return artifact
