from __future__ import annotations

from wc26.cli import build_parser
from wc26.data.sources import build_stage7_source_registry


def test_stage7_source_registry_enables_only_public_free_sources_by_default() -> None:
    registry = build_stage7_source_registry()

    assert registry.resolve_names("all") == ["worldcup", "internationals", "leagues"]
    assert registry.get("football_data").enabled_by_default is False
    assert registry.get("statsbomb").enabled_by_default is False


def test_stage7_cli_accepts_required_commands() -> None:
    parser = build_parser()

    ingest = parser.parse_args(["ingest", "--stage", "stage7", "--source", "worldcup"])
    normalize = parser.parse_args(["normalize", "--stage", "stage7"])
    audit = parser.parse_args(["data-audit", "--stage", "stage7"])

    assert ingest.command == "ingest"
    assert ingest.stage == "stage7"
    assert ingest.source == "worldcup"
    assert normalize.command == "normalize"
    assert audit.command == "data-audit"
