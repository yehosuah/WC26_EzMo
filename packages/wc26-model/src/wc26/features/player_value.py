from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import isfinite, log1p
from typing import Iterable, Optional


@dataclass(frozen=True)
class PlayerValueRecord:
    player_id: str
    team_id: str
    as_of_date: datetime
    market_value: float
    currency: str
    source: str


@dataclass(frozen=True)
class PlayerValueSnapshot:
    player_id: str
    team_id: str
    market_value: Optional[float]
    currency: Optional[str]
    as_of_date: Optional[datetime]
    source: Optional[str]
    market_value_missing: bool

    def to_json(self) -> dict[str, object]:
        payload = asdict(self)
        if self.as_of_date is not None:
            payload["as_of_date"] = ensure_utc(self.as_of_date).isoformat()
        return payload


def latest_player_values(
    values: Iterable[PlayerValueRecord],
    *,
    team_id: str,
    player_ids: Iterable[str],
    prediction_time_utc: datetime,
) -> dict[str, PlayerValueSnapshot]:
    prediction_time_utc = ensure_utc(prediction_time_utc)
    requested_ids = sorted(set(player_ids))
    latest: dict[str, PlayerValueSnapshot] = {
        player_id: PlayerValueSnapshot(
            player_id=player_id,
            team_id=team_id,
            market_value=None,
            currency=None,
            as_of_date=None,
            source=None,
            market_value_missing=True,
        )
        for player_id in requested_ids
    }
    eligible = [
        row
        for row in values
        if row.team_id == team_id
        and row.player_id in latest
        and ensure_utc(row.as_of_date) <= prediction_time_utc
    ]
    eligible.sort(
        key=lambda row: (
            row.player_id,
            ensure_utc(row.as_of_date),
            row.source,
            row.currency,
        ),
        reverse=True,
    )
    for row in eligible:
        current = latest[row.player_id]
        if not current.market_value_missing:
            continue
        latest[row.player_id] = PlayerValueSnapshot(
            player_id=row.player_id,
            team_id=row.team_id,
            market_value=max(0.0, float(row.market_value)),
            currency=row.currency,
            as_of_date=ensure_utc(row.as_of_date),
            source=row.source,
            market_value_missing=False,
        )
    return latest


def player_quality_score(
    *,
    market_value: Optional[float],
    minutes_share: float,
    recent_form: float,
    position_adjusted_output: float,
) -> float:
    value_component = log1p(max(0.0, market_value or 0.0)) / 20.0
    score = (
        value_component
        + 0.25 * _clamp(minutes_share, 0.0, 1.0)
        + 0.15 * _clamp(recent_form, -1.0, 1.0)
        + 0.15 * _clamp(position_adjusted_output, -1.0, 1.0)
    )
    return _finite_round(max(0.0, score))


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _clamp(value: float, low: float, high: float) -> float:
    if not isfinite(value):
        return low
    return min(high, max(low, float(value)))


def _finite_round(value: float) -> float:
    if not isfinite(value):
        return 0.0
    return round(value, 6)
