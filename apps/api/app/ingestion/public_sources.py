from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from app.domain.ids import stable_entity_id
from app.ingestion.adapters import SourcePayload


PUBLIC_SOURCE_REGISTRY_VERSION = "public_free_sources_v0"


@dataclass(frozen=True)
class PublicSourceProvider:
    source_key: str
    provider: str
    category: str
    requires_key: bool
    default_enabled: bool
    fragile: bool
    refresh_interval: str
    source_url: str
    coverage: dict[str, str]
    env_vars: tuple[str, ...] = ()

    @property
    def source_type(self) -> str:
        return self.category

    def to_metadata(self) -> dict[str, object]:
        data = asdict(self)
        data["registry_version"] = PUBLIC_SOURCE_REGISTRY_VERSION
        return data


class SourceSyncSkipped(RuntimeError):
    def __init__(
        self,
        *,
        status: str,
        message: str,
        metadata: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.metadata = dict(metadata or {})


def provider_registry() -> dict[str, PublicSourceProvider]:
    providers = [
        PublicSourceProvider(
            source_key="openfootball_worldcup",
            provider="OpenFootball",
            category="fixtures",
            requires_key=False,
            default_enabled=True,
            fragile=False,
            refresh_interval="6h",
            source_url="https://github.com/openfootball/worldcup.json",
            coverage={
                "fixtures": "world_cup_schedule",
                "results": "historical_world_cups",
                "venues": "host_city_context",
            },
        ),
        PublicSourceProvider(
            source_key="openfootball_internationals",
            provider="OpenFootball",
            category="results",
            requires_key=False,
            default_enabled=True,
            fragile=False,
            refresh_interval="24h",
            source_url="https://github.com/openfootball/internationals",
            coverage={"results": "international_competitions_and_friendlies"},
        ),
        PublicSourceProvider(
            source_key="openfootball_leagues",
            provider="OpenFootball",
            category="results",
            requires_key=False,
            default_enabled=True,
            fragile=False,
            refresh_interval="24h",
            source_url="https://github.com/openfootball/football.json",
            coverage={"results": "club_leagues", "fixtures": "club_leagues"},
        ),
        PublicSourceProvider(
            source_key="statsbomb_open",
            provider="StatsBomb Open Data",
            category="match_stats",
            requires_key=False,
            default_enabled=True,
            fragile=False,
            refresh_interval="7d",
            source_url="https://github.com/statsbomb/open-data",
            coverage={
                "xg": "event-derived",
                "lineups": "open-data-lineups",
                "shots": "event-derived",
            },
        ),
        PublicSourceProvider(
            source_key="martj42_international_results",
            provider="martj42 international_results",
            category="results",
            requires_key=False,
            default_enabled=True,
            fragile=False,
            refresh_interval="24h",
            source_url="https://github.com/martj42/international_results",
            coverage={"results": "senior_mens_internationals"},
        ),
        PublicSourceProvider(
            source_key="world_football_elo",
            provider="World Football Elo",
            category="ratings",
            requires_key=False,
            default_enabled=True,
            fragile=False,
            refresh_interval="24h",
            source_url="https://eloratings.net/",
            coverage={"ratings": "national_team_strength_prior"},
        ),
        PublicSourceProvider(
            source_key="soccerdata_fbref",
            provider="soccerdata/FBref",
            category="match_stats",
            requires_key=False,
            default_enabled=False,
            fragile=True,
            refresh_interval="7d",
            source_url="https://soccerdata.readthedocs.io/",
            coverage={"xg": "team_player_match_logs", "club_minutes": "player_logs"},
        ),
        PublicSourceProvider(
            source_key="soccerdata_understat",
            provider="soccerdata/Understat",
            category="match_stats",
            requires_key=False,
            default_enabled=False,
            fragile=True,
            refresh_interval="7d",
            source_url="https://soccerdata.readthedocs.io/",
            coverage={"xg": "shot_quality", "shots": "event_summary"},
        ),
        PublicSourceProvider(
            source_key="soccerdata_transfermarkt",
            provider="soccerdata/Transfermarkt",
            category="player_values",
            requires_key=False,
            default_enabled=False,
            fragile=True,
            refresh_interval="14d",
            source_url="https://soccerdata.readthedocs.io/",
            coverage={"player_values": "market_value", "availability": "squad_status_proxy"},
        ),
        PublicSourceProvider(
            source_key="soccerdata_clubelo",
            provider="soccerdata/ClubElo",
            category="ratings",
            requires_key=False,
            default_enabled=False,
            fragile=True,
            refresh_interval="24h",
            source_url="https://soccerdata.readthedocs.io/",
            coverage={"ratings": "club_strength_prior"},
        ),
        PublicSourceProvider(
            source_key="football_data_org",
            provider="football-data.org",
            category="fixtures",
            requires_key=True,
            default_enabled=False,
            fragile=False,
            refresh_interval="6h",
            source_url="https://www.football-data.org/documentation/api",
            coverage={"fixtures": "free_tier", "standings": "free_tier"},
            env_vars=("FOOTBALL_DATA_API_TOKEN",),
        ),
        PublicSourceProvider(
            source_key="api_football_free",
            provider="API-Football",
            category="fixtures",
            requires_key=True,
            default_enabled=False,
            fragile=False,
            refresh_interval="6h",
            source_url="https://www.api-football.com/",
            coverage={
                "fixtures": "free_plan",
                "lineups": "free_plan_if_available",
                "injuries": "free_plan_if_available",
            },
            env_vars=("API_FOOTBALL_KEY",),
        ),
        PublicSourceProvider(
            source_key="official_player_availability_provider",
            provider="Official player availability provider",
            category="availability",
            requires_key=True,
            default_enabled=False,
            fragile=False,
            refresh_interval="matchday_6h",
            source_url="provider://official-player-availability",
            coverage={
                "injuries": "official_or_contracted_provider_feed",
                "suspensions": "official_or_contracted_provider_feed",
                "doubtful": "official_or_contracted_provider_feed",
                "status": "availability_snapshot_import",
            },
            env_vars=("WC26_OFFICIAL_AVAILABILITY_PROVIDER",),
        ),
        PublicSourceProvider(
            source_key="official_lineup_provider",
            provider="Official lineup provider",
            category="lineups",
            requires_key=True,
            default_enabled=False,
            fragile=False,
            refresh_interval="matchday_1h",
            source_url="provider://official-lineups",
            coverage={
                "official_xi": "official_starting_xi",
                "bench": "official_bench",
                "formation": "official_formation",
                "publish_time": "official_publish_time",
                "update_time": "official_update_time",
            },
            env_vars=("WC26_OFFICIAL_LINEUP_PROVIDER",),
        ),
        PublicSourceProvider(
            source_key="kaggle_public",
            provider="Kaggle Public Datasets",
            category="imports",
            requires_key=True,
            default_enabled=False,
            fragile=False,
            refresh_interval="manual",
            source_url="https://www.kaggle.com/docs/api",
            coverage={"results": "public_datasets", "ratings": "public_datasets"},
            env_vars=("KAGGLE_USERNAME", "KAGGLE_KEY"),
        ),
        PublicSourceProvider(
            source_key="manual_public_import",
            provider="Manual Public Import",
            category="imports",
            requires_key=False,
            default_enabled=True,
            fragile=False,
            refresh_interval="manual",
            source_url="file://data/raw/sources/manual_public_import",
            coverage={
                "lineups": "csv_json_import",
                "injuries": "csv_json_import",
                "player_values": "csv_json_import",
                "consensus": "csv_json_import",
            },
        ),
    ]
    return {provider.source_key: provider for provider in providers}


def default_public_source_keys() -> list[str]:
    return [
        key
        for key, provider in sorted(provider_registry().items())
        if provider.default_enabled and not provider.requires_key
    ]


def optional_free_source_keys() -> list[str]:
    return [
        key
        for key, provider in sorted(provider_registry().items())
        if provider.requires_key
    ]


def fragile_source_keys() -> list[str]:
    return [
        key
        for key, provider in sorted(provider_registry().items())
        if provider.fragile
    ]


def source_cache_root() -> Path:
    configured = os.getenv("WC26_SOURCE_CACHE_ROOT")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[4] / "data" / "raw" / "sources"


def fragile_sources_enabled() -> bool:
    return os.getenv("WC26_ENABLE_FRAGILE_SOURCES", "").lower() in {"1", "true", "yes"}


def has_required_keys(provider: PublicSourceProvider) -> bool:
    return all(os.getenv(env_var) for env_var in provider.env_vars)


def write_raw_payload(
    source_key: str,
    *,
    provider: PublicSourceProvider,
    payload: Mapping[str, object],
    retrieved_at: datetime | None = None,
) -> Path:
    retrieved_at = ensure_utc(retrieved_at or datetime.now(timezone.utc))
    destination = source_cache_root() / source_key / retrieved_at.strftime("%Y%m%dT%H%M%SZ")
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "provider.json").write_text(
        json.dumps(provider.to_metadata(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (destination / "payload.json").write_text(
        json.dumps(dict(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return destination


def build_provider_payload(source_key: str) -> SourcePayload:
    registry = provider_registry()
    provider = registry[source_key]
    if provider.requires_key and not has_required_keys(provider):
        raise SourceSyncSkipped(
            status="skipped_missing_key",
            message=f"{source_key} requires one of: {', '.join(provider.env_vars)}",
            metadata=provider.to_metadata(),
        )
    if provider.fragile and not fragile_sources_enabled():
        raise SourceSyncSkipped(
            status="skipped_disabled_fragile",
            message=f"{source_key} is disabled until WC26_ENABLE_FRAGILE_SOURCES=true",
            metadata=provider.to_metadata(),
        )

    payload = _payload_for_provider(provider)
    write_raw_payload(
        source_key,
        provider=provider,
        payload={"category_counts": payload.category_counts},
    )
    return payload


def _payload_for_provider(provider: PublicSourceProvider) -> SourcePayload:
    if provider.source_key == "openfootball_worldcup":
        from app.ingestion.worldcup import build_worldcup_2026_payload

        return build_worldcup_2026_payload(include_training_data=False)
    if provider.source_key == "world_football_elo":
        return _world_football_elo_payload(provider)
    if provider.source_key == "manual_public_import":
        return _manual_public_import_payload(provider)
    raise SourceSyncSkipped(
        status="skipped_not_implemented",
        message=(
            f"{provider.source_key} provider client is not implemented; registry metadata "
            "does not provide live source rows."
        ),
        metadata=provider.to_metadata(),
    )


def _world_football_elo_payload(provider: PublicSourceProvider) -> SourcePayload:
    # Compact public seed for the no-key path. Live/full scraping belongs behind
    # the fragile wrapper or integration-test path; this keeps local Docker and CI
    # reproducible while preserving source attribution and shape.
    rows = [
        ("Spain", "ESP", 2157.0),
        ("Argentina", "ARG", 2115.0),
        ("France", "FRA", 2063.0),
        ("England", "ENG", 2024.0),
        ("Brazil", "BRA", 1991.0),
        ("Mexico", "MEX", 1795.0),
        ("United States", "USA", 1788.0),
        ("Canada", "CAN", 1730.0),
    ]
    as_of = datetime.now(timezone.utc).replace(microsecond=0)
    teams = [
        {
            "source": provider.source_key,
            "source_id": name,
            "canonical_name": name,
            "country_code": country_code,
            "team_type": "national",
        }
        for name, country_code, _rating in rows
    ]
    ratings = [
        {
            "id": stable_entity_id(
                "team_rating",
                name,
                "world_football_elo",
                as_of.isoformat(),
                readable=name,
            ),
            "source": provider.source_key,
            "team_source_id": name,
            "as_of_date": as_of.isoformat(),
            "rating_type": "world_football_elo",
            "rating_value": rating,
            "uncertainty": 50.0,
            "model_version": "world_football_elo_snapshot_v0",
            "metadata_json": {
                "source_url": provider.source_url,
                "registry_version": PUBLIC_SOURCE_REGISTRY_VERSION,
            },
        }
        for name, _country_code, rating in rows
    ]
    return SourcePayload(teams=teams, team_ratings=ratings)


def _manual_public_import_payload(provider: PublicSourceProvider) -> SourcePayload:
    import_path = source_cache_root() / provider.source_key / "import.json"
    if not import_path.exists():
        return SourcePayload()
    raw = json.loads(import_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return SourcePayload()
    fields = SourcePayload.__dataclass_fields__
    values = {key: raw.get(key, []) for key in fields}
    return SourcePayload(**values)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
