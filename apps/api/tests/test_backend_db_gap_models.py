from app.db import Base


def test_backend_gap_tables_are_declared() -> None:
    expected_tables = {
        "tournament_stages",
        "tournament_rounds",
        "tournament_groups",
        "team_ratings",
        "player_ratings",
        "team_match_stats",
        "standings_snapshots",
        "chemistry_edges",
        "external_consensus_snapshots",
        "source_sync_runs",
        "data_quality_issues",
        "model_artifacts",
    }

    assert expected_tables <= set(Base.metadata.tables)


def test_match_predictions_store_raw_probability_audit_fields() -> None:
    columns = Base.metadata.tables["match_predictions"].columns

    assert {"raw_p_home", "raw_p_draw", "raw_p_away"} <= set(columns.keys())
