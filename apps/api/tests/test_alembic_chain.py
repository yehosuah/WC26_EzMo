from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_alembic_revision_chain_resolves_to_single_head() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    config = Config(str(repo_root / "apps" / "api" / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "apps" / "api" / "alembic"))

    script = ScriptDirectory.from_config(config)

    assert script.get_current_head() == "0011_player_availability"
    assert {revision.revision for revision in script.walk_revisions()} >= {
        "0005_stage5",
        "0006_backend_db_gap_surfaces",
        "0007_job_history",
        "0008_public_source_expansion",
        "0009_model_lifecycle_hardening",
        "0010_current_guardrails",
        "0011_player_availability",
    }
