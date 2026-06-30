from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    Lineup,
    LineupFeatureSnapshot,
    LineupPlayer,
    Match,
    MatchPrediction,
    Player,
    PlayerAvailabilitySnapshot,
    Team,
    TeamMembership,
)
from app.schemas import (
    DataQualityWarning,
    MatchAvailabilityResponse,
    MatchAvailabilitySnapshotImportResponse,
    MatchAvailabilitySourceView,
    PlayerAvailabilitySnapshotImportRequest,
    PlayerAvailabilityRow,
    TeamAvailabilityView,
)

router = APIRouter(tags=["availability"])

OFFICIAL_FEED_MISSING_CAVEAT = (
    "No complete fresh player_availability_snapshots rows or injury/suspension/sidelined "
    "availability import is present; availability status is limited to official starter "
    "evidence or proxy data."
)
OFFICIAL_PROVIDER_MISSING_CAVEAT = (
    "Official player availability provider is missing or not synced; import approved "
    "provider/manual snapshots or integrate the official provider. No availability rows "
    "are fabricated."
)
OFFICIAL_LINEUP_LIMITATION_CAVEAT = (
    "Official lineup rows identify starters only; they do not include injury/suspension "
    "status, sidelined players, expected return dates, or full availability snapshots."
)
PROXY_LINEUP_CAVEAT = (
    "Stage 4 expected XI rows are generated model inputs, not an official player availability feed."
)
UNKNOWN_AVAILABILITY_CAVEAT = (
    "This player row has no explicit availability status; treat availability as unknown."
)
OFFICIAL_LINEUP_STARTER_SOURCE = "official_lineup_starter"
OFFICIAL_LINEUP_STARTER_CAVEAT = (
    "Official lineup starter snapshots cover listed starters only; non-starters and "
    "injury/suspension/expected-return statuses may remain incomplete."
)
SNAPSHOT_FRESHNESS_HOURS = 6
SNAPSHOT_FUTURE_TOLERANCE_SECONDS = 900
LOW_CONFIDENCE_THRESHOLD = 0.5
SOURCE_KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")
PROVIDER_NAME_MAX_LENGTH = 160
SOURCE_RECORD_ID_MAX_LENGTH = 160
MAX_IMPORT_CAVEATS = 12
IMPORT_CAVEAT_MAX_LENGTH = 300
LEAKY_METADATA_KEY_PARTS = (
    "api_key",
    "apikey",
    "api_token",
    "authorization",
    "cookie",
    "password",
    "secret",
    "token",
)
LEAKY_METADATA_KEYS = {
    "access_token",
    "auth_header",
    "raw_html",
    "raw_payload",
    "refresh_token",
    "response_body",
}
LEAKY_VALUE_MARKERS = (
    "api_key=",
    "apikey=",
    "authorization:",
    "basic ",
    "bearer ",
    "password=",
    "secret=",
    "token=",
)


@dataclass(frozen=True)
class AvailabilityReadinessState:
    match_id: str
    reference_at: datetime
    snapshots: list[PlayerAvailabilitySnapshot]
    freshness_status: str
    completeness_status: str
    source_key: str | None
    source_type: str | None
    latest_as_of: datetime | None
    missing_team_ids: list[str]
    missing_player_ids: list[str]
    warnings: list[DataQualityWarning]

    @property
    def is_ready(self) -> bool:
        return self.freshness_status == "fresh" and self.completeness_status == "complete"


@dataclass(frozen=True)
class OfficialLineupAvailabilityUpsertResult:
    created_count: int
    updated_count: int
    snapshot_count: int


@router.get("/matches/{match_id}/availability", response_model=MatchAvailabilityResponse)
def get_match_availability(
    match_id: str,
    db: Session = Depends(get_db),
) -> MatchAvailabilityResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")

    generated_at = datetime.now(timezone.utc)
    confirmed_lineups = official_confirmed_lineups(db, match=match)
    if confirmed_lineups is not None:
        result = upsert_official_lineup_starter_availability_snapshots(
            db,
            match=match,
            confirmed_lineups=confirmed_lineups,
            imported_at=generated_at,
        )
        if result.created_count or result.updated_count:
            db.commit()

    snapshot_state = availability_readiness_for_match(
        db,
        match=match,
        reference_at=availability_reference_at(db, match_id=match.id, fallback=generated_at),
    )
    if snapshot_state.snapshots:
        return availability_response_from_snapshots(
            match,
            state=snapshot_state,
            generated_at=generated_at,
        )

    if confirmed_lineups is not None:
        warnings = [official_availability_feed_missing_warning()]
        home_lineup = confirmed_lineups[match.home_team_id]
        away_lineup = confirmed_lineups[match.away_team_id]
        last_updated_at = max(
            lineups_as_of(home_lineup),
            lineups_as_of(away_lineup),
        )
        return MatchAvailabilityResponse(
            match_id=match.id,
            generated_at=generated_at,
            source=MatchAvailabilitySourceView(
                status="official",
                source_key="fifa_match_centre",
                source_label="FIFA public match centre lineups",
                is_official=True,
                last_updated_at=last_updated_at,
                detail=(
                    "Confirmed starter rows are sourced from FIFA public match-centre "
                    "lineup records. Availability beyond starter evidence is not present."
                ),
            ),
            home=official_team_availability(home_lineup, warnings=warnings),
            away=official_team_availability(away_lineup, warnings=warnings),
            caveats=[
                OFFICIAL_LINEUP_LIMITATION_CAVEAT,
                OFFICIAL_FEED_MISSING_CAVEAT,
                OFFICIAL_PROVIDER_MISSING_CAVEAT,
            ],
            warnings=warnings,
        )

    snapshot = latest_lineup_snapshot(db, match_id=match.id)
    if snapshot is None:
        warnings = [
            official_availability_feed_missing_warning(),
            DataQualityWarning(
                severity="warning",
                code="availability_snapshot_missing",
                message=(
                    "No lineup feature snapshot or official player availability snapshot exists "
                    "for this match."
                ),
            )
        ]
        caveats = [
            OFFICIAL_FEED_MISSING_CAVEAT,
            OFFICIAL_PROVIDER_MISSING_CAVEAT,
            "No player_availability_snapshots records or proxy lineup rows are available for this match.",
        ]
        return MatchAvailabilityResponse(
            match_id=match.id,
            generated_at=generated_at,
            source=MatchAvailabilitySourceView(
                status="unavailable",
                source_key="unavailable",
                source_label="No availability source",
                is_official=False,
                last_updated_at=None,
                detail="No official or proxy availability rows are available.",
            ),
            home=unavailable_team(match.home_team_id, warnings=warnings),
            away=unavailable_team(match.away_team_id, warnings=warnings),
            caveats=caveats,
            warnings=warnings,
        )

    warnings = [
        official_availability_feed_missing_warning(),
        DataQualityWarning(
            severity="warning",
            code="availability_proxy_source",
            message=(
                "Availability rows are derived from Stage 4 lineup feature snapshots and player "
                "rating metadata, not an official lineup or injury feed."
            ),
        ),
    ]
    caveats = [
        OFFICIAL_FEED_MISSING_CAVEAT,
        OFFICIAL_PROVIDER_MISSING_CAVEAT,
        PROXY_LINEUP_CAVEAT,
        "Player availability statuses are present only when rating metadata supplied them.",
    ]
    payload = snapshot.features_json if isinstance(snapshot.features_json, dict) else {}
    home = team_availability(
        payload.get("home"),
        fallback_team_id=match.home_team_id,
        aggregate_warnings=warnings,
    )
    away = team_availability(
        payload.get("away"),
        fallback_team_id=match.away_team_id,
        aggregate_warnings=warnings,
    )
    return MatchAvailabilityResponse(
        match_id=match.id,
        generated_at=generated_at,
        source=MatchAvailabilitySourceView(
            status="proxy",
            source_key="lineup_feature_snapshot",
            source_label="Stage 4 lineup feature snapshot",
            is_official=False,
            last_updated_at=snapshot.prediction_time_utc,
            detail=(
                "Expected XI and availability rows are derived from prediction-time feature "
                "generation and rating metadata."
            ),
        ),
        home=home,
        away=away,
        caveats=caveats,
        warnings=warnings,
    )


@router.post(
    "/matches/{match_id}/availability/snapshots/import",
    response_model=MatchAvailabilitySnapshotImportResponse,
)
def import_match_availability_snapshots(
    match_id: str,
    request: PlayerAvailabilitySnapshotImportRequest,
    db: Session = Depends(get_db),
) -> MatchAvailabilitySnapshotImportResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")
    source = request.source.strip()
    if not source:
        raise HTTPException(status_code=422, detail="source is required")
    if not request.rows:
        raise HTTPException(status_code=422, detail="at least one availability row is required")

    as_of = ensure_utc(request.as_of)
    now = datetime.now(timezone.utc)
    if (as_of - now).total_seconds() > SNAPSHOT_FUTURE_TOLERANCE_SECONDS:
        raise HTTPException(
            status_code=422,
            detail="as_of cannot be more than 15 minutes in the future",
        )

    validate_import_request(request, source=source)
    validate_import_rows(db, match=match, rows=request.rows)
    imported_at = datetime.now(timezone.utc)
    created_count = 0
    updated_count = 0
    for row in request.rows:
        source_record_id = normalized_source_record_id(row.source_record_id)
        snapshot = existing_availability_snapshot(
            db,
            match_id=match.id,
            team_id=row.team_id,
            player_id=row.player_id,
            source=source,
            source_record_id=source_record_id,
            as_of=as_of,
        )
        if snapshot is None:
            snapshot_id = availability_snapshot_id(
                match_id=match.id,
                team_id=row.team_id,
                player_id=row.player_id,
                source=source,
                source_record_id=source_record_id,
                as_of=as_of,
            )
            snapshot = PlayerAvailabilitySnapshot(id=snapshot_id)
            db.add(snapshot)
            created_count += 1
        else:
            updated_count += 1
        snapshot.player_id = row.player_id
        snapshot.team_id = row.team_id
        snapshot.match_id = match.id
        snapshot.status = row.status
        snapshot.reason = row.reason
        snapshot.severity = row.severity
        snapshot.expected_return_at = (
            ensure_utc(row.expected_return_at) if row.expected_return_at is not None else None
        )
        snapshot.source = source
        snapshot.source_type = request.source_type
        snapshot.source_record_id = source_record_id
        snapshot.as_of = as_of
        snapshot.confidence = row.confidence
        snapshot.metadata_json = normalized_snapshot_metadata(request, row)
        snapshot.imported_at = imported_at
    db.commit()

    state = availability_readiness_for_match(
        db,
        match=match,
        reference_at=availability_reference_at(db, match_id=match.id, fallback=imported_at),
    )
    return MatchAvailabilitySnapshotImportResponse(
        match_id=match.id,
        source=source,
        source_type=request.source_type,
        as_of=as_of,
        created_count=created_count,
        updated_count=updated_count,
        snapshot_count=len(state.snapshots),
        freshness_status=state.freshness_status,  # type: ignore[arg-type]
        completeness_status=state.completeness_status,  # type: ignore[arg-type]
        warnings=state.warnings,
    )


def latest_lineup_snapshot(db: Session, *, match_id: str) -> LineupFeatureSnapshot | None:
    return db.scalars(
        select(LineupFeatureSnapshot)
        .where(LineupFeatureSnapshot.match_id == match_id)
        .order_by(
            LineupFeatureSnapshot.prediction_time_utc.desc(),
            LineupFeatureSnapshot.id.desc(),
        )
    ).first()


OFFICIAL_LINEUP_SOURCES = {"fifa_match_centre"}


def official_confirmed_lineups(
    db: Session,
    *,
    match: Match,
) -> dict[str, Lineup] | None:
    candidates = db.scalars(
        select(Lineup)
        .where(
            Lineup.match_id == match.id,
            Lineup.team_id.in_([match.home_team_id, match.away_team_id]),
            Lineup.status.in_(["confirmed", "official"]),
            Lineup.source.in_(sorted(OFFICIAL_LINEUP_SOURCES)),
        )
        .order_by(Lineup.as_of_date.desc(), Lineup.id.desc())
    ).all()
    selected: dict[str, Lineup] = {}
    for lineup in candidates:
        if lineup.team_id in selected:
            continue
        if len(official_starters(lineup)) != 11:
            continue
        selected[lineup.team_id] = lineup
    if {match.home_team_id, match.away_team_id} <= set(selected):
        return selected
    return None


def official_starters(lineup: Lineup) -> list[LineupPlayer]:
    return sorted(
        [lineup_player for lineup_player in lineup.players if lineup_player.is_starter],
        key=lambda lineup_player: (lineup_player.sort_order, lineup_player.id),
    )


def upsert_official_lineup_starter_availability_snapshots(
    db: Session,
    *,
    match: Match,
    confirmed_lineups: dict[str, Lineup] | None = None,
    imported_at: datetime | None = None,
) -> OfficialLineupAvailabilityUpsertResult:
    lineups = confirmed_lineups or official_confirmed_lineups(db, match=match)
    if lineups is None:
        return OfficialLineupAvailabilityUpsertResult(
            created_count=0,
            updated_count=0,
            snapshot_count=0,
        )

    imported = ensure_utc(imported_at or datetime.now(timezone.utc))
    created_count = 0
    updated_count = 0
    snapshot_count = 0
    for lineup in lineups.values():
        as_of = lineups_as_of(lineup)
        for lineup_player in official_starters(lineup):
            snapshot_count += 1
            source_record_id = official_lineup_starter_source_record_id(lineup_player)
            snapshot = existing_availability_snapshot(
                db,
                match_id=match.id,
                team_id=lineup_player.team_id,
                player_id=lineup_player.player_id,
                source=OFFICIAL_LINEUP_STARTER_SOURCE,
                source_record_id=source_record_id,
                as_of=as_of,
            )
            metadata = official_lineup_starter_metadata(lineup, lineup_player)
            if snapshot is None:
                snapshot = PlayerAvailabilitySnapshot(
                    id=availability_snapshot_id(
                        match_id=match.id,
                        team_id=lineup_player.team_id,
                        player_id=lineup_player.player_id,
                        source=OFFICIAL_LINEUP_STARTER_SOURCE,
                        source_record_id=source_record_id,
                        as_of=as_of,
                    )
                )
                db.add(snapshot)
                created_count += 1
            elif official_lineup_snapshot_matches(
                snapshot,
                as_of=as_of,
                source_record_id=source_record_id,
                metadata=metadata,
            ):
                continue
            else:
                updated_count += 1

            snapshot.player_id = lineup_player.player_id
            snapshot.team_id = lineup_player.team_id
            snapshot.match_id = match.id
            snapshot.status = "available"
            snapshot.reason = "Listed as starter in official confirmed lineup."
            snapshot.severity = None
            snapshot.expected_return_at = None
            snapshot.source = OFFICIAL_LINEUP_STARTER_SOURCE
            snapshot.source_type = "official"
            snapshot.source_record_id = source_record_id
            snapshot.as_of = as_of
            snapshot.confidence = 1.0
            snapshot.metadata_json = metadata
            snapshot.imported_at = imported
    db.flush()
    return OfficialLineupAvailabilityUpsertResult(
        created_count=created_count,
        updated_count=updated_count,
        snapshot_count=snapshot_count,
    )


def official_lineup_starter_source_record_id(lineup_player: LineupPlayer) -> str:
    source_record_id = (
        f"{lineup_player.lineup_id}:{lineup_player.player_id}:{lineup_player.sort_order}"
    )
    if len(source_record_id) <= SOURCE_RECORD_ID_MAX_LENGTH:
        return source_record_id
    digest = hashlib.sha256(source_record_id.encode("utf-8")).hexdigest()[:32]
    return f"lineup_starter_{digest}"


def official_lineup_starter_metadata(
    lineup: Lineup,
    lineup_player: LineupPlayer,
) -> dict[str, object]:
    return {
        "lineup_id": lineup.id,
        "lineup_status": lineup.status,
        "lineup_source": lineup.source,
        "lineup_player_id": lineup_player.id,
        "formation": lineup.formation,
        "is_starter": True,
        "position": lineup_player.position,
        "position_group": lineup_player.position_group,
        "sort_order": lineup_player.sort_order,
        "caveats": [OFFICIAL_LINEUP_STARTER_CAVEAT, OFFICIAL_LINEUP_LIMITATION_CAVEAT],
    }


def official_lineup_snapshot_matches(
    snapshot: PlayerAvailabilitySnapshot,
    *,
    as_of: datetime,
    source_record_id: str,
    metadata: dict[str, object],
) -> bool:
    return (
        snapshot.status == "available"
        and snapshot.reason == "Listed as starter in official confirmed lineup."
        and snapshot.severity is None
        and snapshot.expected_return_at is None
        and snapshot.source == OFFICIAL_LINEUP_STARTER_SOURCE
        and snapshot.source_type == "official"
        and snapshot.source_record_id == source_record_id
        and ensure_utc(snapshot.as_of) == ensure_utc(as_of)
        and snapshot.confidence == 1.0
        and snapshot.metadata_json == metadata
    )


def availability_reference_at(
    db: Session,
    *,
    match_id: str,
    fallback: datetime,
) -> datetime:
    prediction = db.scalars(
        select(MatchPrediction)
        .where(
            MatchPrediction.match_id == match_id,
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.desc())
    ).first()
    if prediction is None:
        return ensure_utc(fallback)
    return ensure_utc(prediction.predicted_at)


def availability_readiness_for_match(
    db: Session,
    *,
    match: Match,
    reference_at: datetime,
) -> AvailabilityReadinessState:
    reference = ensure_utc(reference_at)
    snapshots = latest_availability_snapshots(db, match_id=match.id)
    if not snapshots:
        return AvailabilityReadinessState(
            match_id=match.id,
            reference_at=reference,
            snapshots=[],
            freshness_status="missing",
            completeness_status="missing",
            source_key=None,
            source_type=None,
            latest_as_of=None,
            missing_team_ids=[match.home_team_id, match.away_team_id],
            missing_player_ids=[],
            warnings=[official_availability_feed_missing_warning()],
        )

    required_players = required_availability_players(db, match=match)
    required_team_ids = [match.home_team_id, match.away_team_id]
    players_by_team = {
        team_id: {
            snapshot.player_id
            for snapshot in snapshots
            if snapshot.team_id == team_id
        }
        for team_id in required_team_ids
    }
    missing_team_ids = [
        team_id
        for team_id in required_team_ids
        if not players_by_team.get(team_id)
    ]
    missing_player_ids: list[str] = []
    for team_id, required_ids in required_players.items():
        present_ids = players_by_team.get(team_id, set())
        missing_player_ids.extend(sorted(required_ids - present_ids))
    if not any(required_players.values()):
        for team_id in required_team_ids:
            if len(players_by_team.get(team_id, set())) < 11 and team_id not in missing_team_ids:
                missing_team_ids.append(team_id)

    critical_snapshots = [
        snapshot
        for snapshot in snapshots
        if snapshot.team_id in required_team_ids
        and (
            not required_players.get(snapshot.team_id)
            or snapshot.player_id in required_players[snapshot.team_id]
        )
    ]
    latest_as_of = max((ensure_utc(snapshot.as_of) for snapshot in snapshots), default=None)
    freshness_status = freshness_status_for_snapshots(
        critical_snapshots or snapshots,
        reference_at=reference,
    )
    completeness_status = (
        "complete" if not missing_team_ids and not missing_player_ids else "incomplete"
    )
    source_snapshot = max(
        snapshots,
        key=lambda snapshot: (ensure_utc(snapshot.as_of), snapshot.id),
    )
    warnings = availability_readiness_warnings(
        freshness_status=freshness_status,
        completeness_status=completeness_status,
        missing_team_ids=missing_team_ids,
        missing_player_ids=missing_player_ids,
        snapshots=critical_snapshots or snapshots,
        reference_at=reference,
    )
    return AvailabilityReadinessState(
        match_id=match.id,
        reference_at=reference,
        snapshots=snapshots,
        freshness_status=freshness_status,
        completeness_status=completeness_status,
        source_key=source_snapshot.source,
        source_type=source_snapshot.source_type,
        latest_as_of=latest_as_of,
        missing_team_ids=missing_team_ids,
        missing_player_ids=missing_player_ids,
        warnings=warnings,
    )


def latest_availability_snapshots(
    db: Session,
    *,
    match_id: str,
) -> list[PlayerAvailabilitySnapshot]:
    rows = db.scalars(
        select(PlayerAvailabilitySnapshot)
        .where(PlayerAvailabilitySnapshot.match_id == match_id)
        .order_by(
            PlayerAvailabilitySnapshot.as_of.desc(),
            PlayerAvailabilitySnapshot.id.desc(),
        )
    ).all()
    latest_by_player: dict[tuple[str, str], PlayerAvailabilitySnapshot] = {}
    for snapshot in rows:
        latest_by_player.setdefault((snapshot.team_id, snapshot.player_id), snapshot)
    return sorted(
        latest_by_player.values(),
        key=lambda snapshot: (snapshot.team_id, snapshot.player_id),
    )


def required_availability_players(
    db: Session,
    *,
    match: Match,
) -> dict[str, set[str]]:
    confirmed_lineups = official_confirmed_lineups(db, match=match)
    if confirmed_lineups is not None:
        return {
            team_id: {lineup_player.player_id for lineup_player in official_starters(lineup)}
            for team_id, lineup in confirmed_lineups.items()
        }
    snapshot = latest_lineup_snapshot(db, match_id=match.id)
    if snapshot is None or not isinstance(snapshot.features_json, dict):
        return {match.home_team_id: set(), match.away_team_id: set()}
    required: dict[str, set[str]] = {}
    for side, fallback_team_id in (
        ("home", match.home_team_id),
        ("away", match.away_team_id),
    ):
        team_payload = snapshot.features_json.get(side)
        if not isinstance(team_payload, dict):
            required[fallback_team_id] = set()
            continue
        team_id = str(team_payload.get("team_id") or fallback_team_id)
        starters = team_payload.get("starters")
        required[team_id] = {
            str(starter["player_id"])
            for starter in starters
            if isinstance(starter, dict) and starter.get("player_id")
        } if isinstance(starters, list) else set()
    return required


def freshness_status_for_snapshots(
    snapshots: list[PlayerAvailabilitySnapshot],
    *,
    reference_at: datetime,
) -> str:
    if not snapshots:
        return "missing"
    reference = ensure_utc(reference_at)
    if any(
        (ensure_utc(snapshot.as_of) - reference).total_seconds()
        > SNAPSHOT_FUTURE_TOLERANCE_SECONDS
        for snapshot in snapshots
    ):
        return "after_prediction"
    if any(
        (reference - ensure_utc(snapshot.as_of)).total_seconds()
        > SNAPSHOT_FRESHNESS_HOURS * 3600
        for snapshot in snapshots
    ):
        return "stale"
    return "fresh"


def availability_readiness_warnings(
    *,
    freshness_status: str,
    completeness_status: str,
    missing_team_ids: list[str],
    missing_player_ids: list[str],
    snapshots: list[PlayerAvailabilitySnapshot],
    reference_at: datetime,
) -> list[DataQualityWarning]:
    warnings: list[DataQualityWarning] = []
    if completeness_status == "incomplete":
        missing_bits: list[str] = []
        if missing_team_ids:
            missing_bits.append(f"teams: {', '.join(missing_team_ids)}")
        if missing_player_ids:
            missing_bits.append(f"players: {', '.join(missing_player_ids[:10])}")
            if len(missing_player_ids) > 10:
                missing_bits[-1] = f"{missing_bits[-1]}, +{len(missing_player_ids) - 10} more"
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="player_availability_snapshots_incomplete",
                message=(
                    "Player availability snapshots are incomplete for this match "
                    f"({'; '.join(missing_bits)})."
                ),
            )
        )
    if freshness_status == "stale":
        oldest_age_hours = max(
            (ensure_utc(reference_at) - ensure_utc(snapshot.as_of)).total_seconds() / 3600
            for snapshot in snapshots
        )
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="player_availability_snapshots_stale",
                message=(
                    "Player availability snapshots are older than the 6 hour matchday "
                    f"freshness SLA (oldest required row is {oldest_age_hours:.1f} hours old)."
                ),
            )
        )
    elif freshness_status == "after_prediction":
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="player_availability_snapshots_after_prediction",
                message=(
                    "Player availability snapshots were collected after the prediction timestamp; "
                    "rerun live predictions so the model can consume the latest availability facts."
                ),
            )
        )
    unknown_snapshots = [
        snapshot for snapshot in snapshots if snapshot.status == "unknown"
    ]
    if unknown_snapshots:
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="player_availability_status_unknown",
                message=(
                    f"{len(unknown_snapshots)} player availability row(s) are explicitly unknown; "
                    "injury/suspension readiness remains blocked for those players."
                ),
            )
        )
    low_confidence = [
        snapshot
        for snapshot in snapshots
        if snapshot.confidence < LOW_CONFIDENCE_THRESHOLD
    ]
    if low_confidence:
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="player_availability_low_confidence",
                message=(
                    f"{len(low_confidence)} player availability row(s) are below "
                    f"{LOW_CONFIDENCE_THRESHOLD:.0%} confidence."
                ),
            )
        )
    if official_lineup_starter_only_snapshots(snapshots):
        warnings.append(official_lineup_starter_limited_warning())
    return warnings


def official_lineup_starter_only_snapshots(
    snapshots: list[PlayerAvailabilitySnapshot],
) -> bool:
    return bool(snapshots) and all(
        snapshot.source == OFFICIAL_LINEUP_STARTER_SOURCE
        and snapshot.source_type == "official"
        for snapshot in snapshots
    )


def availability_response_from_snapshots(
    match: Match,
    *,
    state: AvailabilityReadinessState,
    generated_at: datetime,
) -> MatchAvailabilityResponse:
    source_status = availability_source_status(state.source_type)
    caveats = snapshot_caveats(state)
    return MatchAvailabilityResponse(
        match_id=match.id,
        generated_at=generated_at,
        source=MatchAvailabilitySourceView(
            status=source_status,  # type: ignore[arg-type]
            source_key=state.source_key or "player_availability_snapshots",
            source_label=source_label(state.source_key, state.source_type),
            is_official=state.source_type == "official",
            last_updated_at=state.latest_as_of,
            detail=(
                "Availability rows come from durable player_availability_snapshots "
                f"and are evaluated against a {SNAPSHOT_FRESHNESS_HOURS} hour freshness SLA."
            ),
        ),
        home=snapshot_team_availability(
            team_id=match.home_team_id,
            snapshots=state.snapshots,
            source_status=source_status,
            warnings=state.warnings,
            caveats=caveats,
        ),
        away=snapshot_team_availability(
            team_id=match.away_team_id,
            snapshots=state.snapshots,
            source_status=source_status,
            warnings=state.warnings,
            caveats=caveats,
        ),
        caveats=caveats,
        warnings=state.warnings,
    )


def availability_source_status(source_type: str | None) -> str:
    if source_type in {"official", "provider", "manual"}:
        return source_type
    return "unavailable"


def source_label(source_key: str | None, source_type: str | None) -> str:
    if source_key is None:
        return "Player availability snapshots"
    if source_key == OFFICIAL_LINEUP_STARTER_SOURCE and source_type == "official":
        return "Official lineup starter evidence"
    prefix = {
        "official": "Official availability source",
        "provider": "Provider availability source",
        "manual": "Manual availability import",
    }.get(source_type or "", "Availability source")
    return f"{prefix}: {source_key}"


def snapshot_caveats(state: AvailabilityReadinessState) -> list[str]:
    caveats = [
        "Availability readiness is based on stored player_availability_snapshots rows."
    ]
    if state.source_type == "manual":
        caveats.append(
            "Manual availability imports are accepted as auditable evidence but are not labeled official."
        )
    elif state.source_type == "provider":
        caveats.append(
            "Provider availability imports are source-backed but not labeled official."
        )
    if state.source_key == OFFICIAL_LINEUP_STARTER_SOURCE:
        caveats.append(OFFICIAL_LINEUP_STARTER_CAVEAT)
        caveats.append(OFFICIAL_LINEUP_LIMITATION_CAVEAT)
    if not state.is_ready:
        caveats.append(
            "Availability snapshots are not complete and fresh enough for trusted publication."
        )
    if state.freshness_status == "stale":
        caveats.append(
            f"Player availability snapshots are stale against the {SNAPSHOT_FRESHNESS_HOURS} hour matchday freshness SLA."
        )
    elif state.freshness_status == "after_prediction":
        caveats.append(
            "Player availability snapshots were collected after the current prediction; rerun live predictions."
        )
    if state.completeness_status == "incomplete":
        caveats.append(
            "Player availability snapshots do not cover both match teams or required players."
        )
    return caveats


def snapshot_team_availability(
    *,
    team_id: str,
    snapshots: list[PlayerAvailabilitySnapshot],
    source_status: str,
    warnings: list[DataQualityWarning],
    caveats: list[str],
) -> TeamAvailabilityView:
    rows = [
        snapshot_player_availability_row(snapshot)
        for snapshot in snapshots
        if snapshot.team_id == team_id
    ]
    lineup_status = (
        "confirmed"
        if rows and source_status == "official" and all(row.is_starter for row in rows)
        else "unavailable"
    )
    return TeamAvailabilityView(
        team_id=team_id,
        lineup_status=lineup_status,
        source_status=source_status,  # type: ignore[arg-type]
        formation=snapshot_team_formation(snapshots, team_id=team_id),
        rows=rows,
        caveats=caveats,
        warnings=warnings,
    )


def snapshot_player_availability_row(
    snapshot: PlayerAvailabilitySnapshot,
) -> PlayerAvailabilityRow:
    metadata = snapshot.metadata_json if isinstance(snapshot.metadata_json, dict) else {}
    caveats = merge_caveats(
        snapshot_caveats(
            AvailabilityReadinessState(
                match_id=snapshot.match_id or "",
                reference_at=ensure_utc(snapshot.as_of),
                snapshots=[snapshot],
                freshness_status="fresh",
                completeness_status="complete",
                source_key=snapshot.source,
                source_type=snapshot.source_type,
                latest_as_of=snapshot.as_of,
                missing_team_ids=[],
                missing_player_ids=[],
                warnings=[],
            )
        ),
        metadata_caveats(metadata),
    )
    is_starter = bool(metadata.get("is_starter")) or snapshot.source == OFFICIAL_LINEUP_STARTER_SOURCE
    position_group = metadata.get("position_group") or snapshot.player.position_group
    assigned_position = metadata.get("position") or snapshot.player.primary_position
    return PlayerAvailabilityRow(
        player_id=snapshot.player_id,
        player_name=snapshot.player.canonical_name,
        team_id=snapshot.team_id,
        position_group=str(position_group),
        assigned_position=assigned_position and str(assigned_position),
        is_starter=is_starter,
        availability_status=snapshot.status,
        availability_source=snapshot.source,
        source_status=availability_source_status(snapshot.source_type),  # type: ignore[arg-type]
        projected_xi_probability=1.0 if is_starter else None,
        start_score=None,
        reason=snapshot.reason,
        severity=snapshot.severity,
        expected_return_at=snapshot.expected_return_at,
        as_of=snapshot.as_of,
        confidence=snapshot.confidence,
        source_record_id=snapshot.source_record_id,
        caveats=caveats,
    )


def snapshot_team_formation(
    snapshots: list[PlayerAvailabilitySnapshot],
    *,
    team_id: str,
) -> str | None:
    for snapshot in snapshots:
        if snapshot.team_id != team_id or not isinstance(snapshot.metadata_json, dict):
            continue
        formation = snapshot.metadata_json.get("formation")
        if formation:
            return str(formation)
    return None


def validate_import_request(
    request: PlayerAvailabilitySnapshotImportRequest,
    *,
    source: str,
) -> None:
    if not SOURCE_KEY_PATTERN.match(source):
        raise HTTPException(
            status_code=422,
            detail=(
                "source must be a stable source key using letters, numbers, underscore, "
                "dash, period, or colon"
            ),
        )
    if request.provider is not None:
        provider = request.provider.strip()
        if not provider:
            raise HTTPException(status_code=422, detail="provider cannot be blank when supplied")
        if len(provider) > PROVIDER_NAME_MAX_LENGTH:
            raise HTTPException(status_code=422, detail="provider is too long")
        validate_no_leaky_text(provider, path="provider")
    validate_import_caveats(request.caveats, label="caveats")
    for index, row in enumerate(request.rows):
        source_record_id = normalized_source_record_id(row.source_record_id)
        if request.source_type in {"official", "provider"} and source_record_id is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"rows[{index}].source_record_id is required for "
                    f"{request.source_type} availability imports"
                ),
            )
        if source_record_id is not None and len(source_record_id) > SOURCE_RECORD_ID_MAX_LENGTH:
            raise HTTPException(
                status_code=422,
                detail=f"rows[{index}].source_record_id is too long",
            )
        if row.reason is not None:
            validate_no_leaky_text(row.reason, path=f"rows[{index}].reason")
        if row.severity is not None:
            validate_no_leaky_text(row.severity, path=f"rows[{index}].severity")
        validate_no_leaky_text(source_record_id or "", path=f"rows[{index}].source_record_id")
        validate_import_caveats(row.caveats, label=f"rows[{index}].caveats")
        validate_snapshot_metadata(row.metadata, path=f"rows[{index}].metadata")


def normalized_source_record_id(value: str | None) -> str | None:
    if value is None:
        return None
    source_record_id = value.strip()
    return source_record_id or None


def normalized_snapshot_metadata(
    request: PlayerAvailabilitySnapshotImportRequest,
    row: Any,
) -> dict[str, object]:
    metadata: dict[str, object] = dict(row.metadata)
    caveats = merge_caveats(request.caveats, row.caveats)
    if caveats:
        metadata["caveats"] = caveats
    if request.provider is not None and request.provider.strip():
        metadata["provider"] = request.provider.strip()
    return metadata


def validate_import_caveats(caveats: list[str], *, label: str) -> None:
    if len(caveats) > MAX_IMPORT_CAVEATS:
        raise HTTPException(status_code=422, detail=f"{label} has too many entries")
    for index, caveat in enumerate(caveats):
        value = caveat.strip()
        if not value:
            raise HTTPException(status_code=422, detail=f"{label}[{index}] cannot be blank")
        if len(value) > IMPORT_CAVEAT_MAX_LENGTH:
            raise HTTPException(status_code=422, detail=f"{label}[{index}] is too long")
        validate_no_leaky_text(value, path=f"{label}[{index}]")


def validate_snapshot_metadata(value: object, *, path: str) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            normalized_key = key_text.lower().replace("-", "_").replace(" ", "_")
            if normalized_key in LEAKY_METADATA_KEYS or any(
                part in normalized_key for part in LEAKY_METADATA_KEY_PARTS
            ):
                raise HTTPException(
                    status_code=422,
                    detail=f"metadata key {key_text} is not allowed in availability imports",
                )
            validate_snapshot_metadata(child, path=f"{path}.{key_text}")
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            validate_snapshot_metadata(child, path=f"{path}[{index}]")
        return
    if isinstance(value, str):
        validate_no_leaky_text(value, path=path)


def validate_no_leaky_text(value: str, *, path: str) -> None:
    lowered = value.lower()
    if any(marker in lowered for marker in LEAKY_VALUE_MARKERS):
        raise HTTPException(
            status_code=422,
            detail=f"{path} appears to contain secret or raw provider material",
        )


def metadata_caveats(metadata: object) -> list[str]:
    if not isinstance(metadata, dict):
        return []
    caveats = metadata.get("caveats")
    if not isinstance(caveats, list):
        return []
    return [caveat.strip() for caveat in caveats if isinstance(caveat, str) and caveat.strip()]


def merge_caveats(*caveat_groups: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for caveats in caveat_groups:
        for caveat in caveats:
            normalized = caveat.strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            merged.append(normalized)
    return merged


def validate_import_rows(
    db: Session,
    *,
    match: Match,
    rows: list[Any],
) -> None:
    match_team_ids = {match.home_team_id, match.away_team_id}
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if row.team_id not in match_team_ids:
            raise HTTPException(
                status_code=422,
                detail=f"team_id {row.team_id} is not a team in match {match.id}",
            )
        if (row.team_id, row.player_id) in seen:
            raise HTTPException(
                status_code=422,
                detail=f"duplicate availability row for {row.team_id}/{row.player_id}",
            )
        seen.add((row.team_id, row.player_id))
        if db.get(Team, row.team_id) is None:
            raise HTTPException(status_code=422, detail=f"team_id {row.team_id} not found")
        if db.get(Player, row.player_id) is None:
            raise HTTPException(status_code=422, detail=f"player_id {row.player_id} not found")
        if not player_maps_to_team(db, match=match, team_id=row.team_id, player_id=row.player_id):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"player_id {row.player_id} is not mapped to team_id {row.team_id} "
                    f"for match {match.id}"
                ),
            )


def player_maps_to_team(
    db: Session,
    *,
    match: Match,
    team_id: str,
    player_id: str,
) -> bool:
    membership = db.scalars(
        select(TeamMembership)
        .where(
            TeamMembership.team_id == team_id,
            TeamMembership.player_id == player_id,
        )
        .limit(1)
    ).first()
    if membership is not None:
        return True
    lineup_player = db.scalars(
        select(LineupPlayer)
        .join(Lineup)
        .where(
            Lineup.match_id == match.id,
            LineupPlayer.team_id == team_id,
            LineupPlayer.player_id == player_id,
        )
        .limit(1)
    ).first()
    return lineup_player is not None


def existing_availability_snapshot(
    db: Session,
    *,
    match_id: str,
    team_id: str,
    player_id: str,
    source: str,
    source_record_id: str | None,
    as_of: datetime,
) -> PlayerAvailabilitySnapshot | None:
    query = select(PlayerAvailabilitySnapshot).where(
        PlayerAvailabilitySnapshot.match_id == match_id,
        PlayerAvailabilitySnapshot.team_id == team_id,
        PlayerAvailabilitySnapshot.player_id == player_id,
        PlayerAvailabilitySnapshot.source == source,
        PlayerAvailabilitySnapshot.as_of == ensure_utc(as_of),
    )
    if source_record_id is None:
        query = query.where(PlayerAvailabilitySnapshot.source_record_id.is_(None))
    else:
        query = query.where(PlayerAvailabilitySnapshot.source_record_id == source_record_id)
    return db.scalars(
        query.order_by(
            PlayerAvailabilitySnapshot.imported_at.desc(),
            PlayerAvailabilitySnapshot.id.desc(),
        )
    ).first()


def availability_snapshot_id(
    *,
    match_id: str,
    team_id: str,
    player_id: str,
    source: str,
    source_record_id: str | None,
    as_of: datetime,
) -> str:
    natural_key = "|".join(
        [
            match_id,
            team_id,
            player_id,
            source,
            source_record_id or "",
            ensure_utc(as_of).isoformat(),
        ]
    )
    digest = hashlib.sha256(natural_key.encode("utf-8")).hexdigest()[:32]
    return f"availability_{digest}"


def lineups_as_of(lineup: Lineup) -> datetime:
    if lineup.as_of_date is None:
        return datetime.now(timezone.utc)
    return ensure_utc(lineup.as_of_date)


def official_team_availability(
    lineup: Lineup,
    *,
    warnings: list[DataQualityWarning],
) -> TeamAvailabilityView:
    return TeamAvailabilityView(
        team_id=lineup.team_id,
        lineup_status="confirmed",
        source_status="official",
        formation=lineup.formation,
        rows=[
            official_player_availability_row(lineup_player)
            for lineup_player in official_starters(lineup)
        ],
        caveats=[
            OFFICIAL_LINEUP_LIMITATION_CAVEAT,
            OFFICIAL_FEED_MISSING_CAVEAT,
            OFFICIAL_PROVIDER_MISSING_CAVEAT,
        ],
        warnings=warnings,
    )


def official_player_availability_row(lineup_player: LineupPlayer) -> PlayerAvailabilityRow:
    return PlayerAvailabilityRow(
        player_id=lineup_player.player_id,
        player_name=lineup_player.player.canonical_name,
        team_id=lineup_player.team_id,
        position_group=lineup_player.position_group,
        assigned_position=lineup_player.position,
        is_starter=True,
        availability_status="available",
        availability_source="official_lineup_starter",
        source_status="official",
        projected_xi_probability=1.0,
        start_score=None,
        caveats=[
            OFFICIAL_LINEUP_LIMITATION_CAVEAT,
        ],
    )


def unavailable_team(
    team_id: str,
    *,
    warnings: list[DataQualityWarning],
) -> TeamAvailabilityView:
    return TeamAvailabilityView(
        team_id=team_id,
        lineup_status="unavailable",
        source_status="unavailable",
        formation=None,
        rows=[],
        caveats=[
            OFFICIAL_FEED_MISSING_CAVEAT,
            OFFICIAL_PROVIDER_MISSING_CAVEAT,
            "No proxy lineup snapshot exists for this team in the requested match.",
        ],
        warnings=warnings,
    )


def official_availability_feed_missing_warning() -> DataQualityWarning:
    return DataQualityWarning(
        severity="critical",
        code="official_availability_feed_missing",
        message=(
            "No complete fresh player_availability_snapshots rows or injury/suspension/"
            "sidelined availability provider import is available; official lineup rows, "
            "when present, only prove starter participation."
        ),
    )


def official_lineup_starter_limited_warning() -> DataQualityWarning:
    return DataQualityWarning(
        severity="warning",
        code="official_lineup_starter_availability_limited",
        message=(
            "Official lineup starter snapshots prove listed starters are available to "
            "start, but non-starters and injury/suspension/expected-return statuses may "
            "remain incomplete."
        ),
    )


def team_availability(
    payload: object,
    *,
    fallback_team_id: str,
    aggregate_warnings: list[DataQualityWarning],
) -> TeamAvailabilityView:
    if not isinstance(payload, dict):
        return unavailable_team(fallback_team_id, warnings=aggregate_warnings)

    team_id = str(payload.get("team_id") or fallback_team_id)
    lineup_status = normalize_lineup_status(payload.get("status"))
    starters = payload.get("starters")
    rows = [
        player_availability_row(starter, team_id=team_id)
        for starter in starters
        if isinstance(starter, dict)
    ] if isinstance(starters, list) else []
    team_warnings = aggregate_warnings + [
        warning_from_payload(warning)
        for warning in payload.get("warnings", [])
        if isinstance(warning, dict) and warning.get("code") and warning.get("message")
    ] if isinstance(payload.get("warnings"), list) else aggregate_warnings
    return TeamAvailabilityView(
        team_id=team_id,
        lineup_status=lineup_status,
        source_status="proxy" if rows or lineup_status != "unavailable" else "unavailable",
        formation=payload.get("formation") and str(payload["formation"]),
        rows=rows,
        caveats=[
            PROXY_LINEUP_CAVEAT,
            "Lineup status reflects the generated lineup snapshot, not an official team sheet.",
        ],
        warnings=team_warnings,
    )


def player_availability_row(
    payload: dict[str, Any],
    *,
    team_id: str,
) -> PlayerAvailabilityRow:
    availability = payload.get("availability_status")
    availability_status = normalize_availability_status(availability)
    availability_source = (
        "derived_rating_metadata" if availability_status != "unknown" else "unavailable"
    )
    caveats = [PROXY_LINEUP_CAVEAT]
    if availability_status == "unknown":
        caveats.append(UNKNOWN_AVAILABILITY_CAVEAT)
    return PlayerAvailabilityRow(
        player_id=str(payload["player_id"]),
        player_name=str(payload.get("player_name") or payload["player_id"]),
        team_id=str(payload.get("team_id") or team_id),
        position_group=str(payload.get("position_group") or "unknown"),
        assigned_position=payload.get("assigned_position") and str(payload["assigned_position"]),
        is_starter=True,
        availability_status=availability_status,
        availability_source=availability_source,
        source_status="proxy",
        projected_xi_probability=optional_float(payload.get("projected_xi_probability")),
        start_score=optional_float(payload.get("start_score")),
        caveats=caveats,
    )


def normalize_lineup_status(value: object) -> str:
    status = str(value or "unavailable").strip().lower()
    if status in {"confirmed", "expected", "unavailable"}:
        return status
    return "unavailable"


def normalize_availability_status(value: object) -> str:
    if value is None:
        return "unknown"
    status = str(value).strip().lower().replace(" ", "_")
    return status or "unknown"


def optional_float(value: object) -> float | None:
    if value is None:
        return None
    return float(value)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def warning_from_payload(payload: dict[str, Any]) -> DataQualityWarning:
    return DataQualityWarning(
        severity=str(payload.get("severity") or "warning"),
        code=str(payload["code"]),
        message=str(payload["message"]),
        team_id=payload.get("team_id") and str(payload["team_id"]),
        player_id=payload.get("player_id") and str(payload["player_id"]),
    )
