from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.bootstrap import bootstrap_model_data
from app.models import PredictionRun


def test_bootstrap_model_data_populates_visible_worldcup_values_and_chemistry(
    db_session: Session,
) -> None:
    summary = bootstrap_model_data(
        db_session,
        as_of=datetime(2026, 6, 7, 12, tzinfo=timezone.utc),
        min_samples=500,
    )

    assert summary.worldcup_matches == 104
    assert summary.lineup_snapshots == 104
    assert summary.match_feature_snapshots == 104
    assert summary.matches_with_lineup_valuation == 104
    assert summary.matches_with_chemistry_values == 104
    assert summary.calibration_sample_count >= 500

    run = db_session.get(PredictionRun, summary.prediction_run_id)
    assert run is not None
    assert {"publication_memo", "audit_pack", "risk_register", "tournament_catalysts"} <= set(
        run.metadata_json
    )
    assert run.metadata_json["publication_memo"]["memo_id"] == f"memo_{run.id}"
    assert run.metadata_json["audit_pack"]["audit_pack_id"] == f"audit_{run.id}"
    assert not any(
        item["code"] == "publication_memo_missing"
        for item in run.metadata_json["publication_memo"]["open_items"]
    )
    assert not any(
        issue["code"] == "audit_pack_missing"
        for issue in run.metadata_json["audit_pack"]["issues"]
    )
