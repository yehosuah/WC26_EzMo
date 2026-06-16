from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.features.training_dataset import TRAINING_FEATURE_VERSION
from app.models import ModelAlert, ModelArtifact
from app.training.contracts import CLASS_ORDER, TRAINING_FEATURE_NAMES

PACKAGE_VERSION = "wc26-api-0.1.0"


@dataclass(frozen=True)
class ArtifactCompatibilityResult:
    compatible: bool
    reason: str | None


@dataclass(frozen=True)
class ArtifactLoadResult:
    artifact: ModelArtifact | None
    payload: dict[str, object] | None
    status: str
    fallback_reason: str | None = None


def model_artifact_root() -> Path:
    return Path(os.getenv("WC26_MODEL_ARTIFACT_ROOT") or os.getenv("WC26_MODEL_ARTIFACT_DIR") or "model_artifacts")


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def artifact_checksum(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return f"sha256:{hasher.hexdigest()}"


def write_json_artifact(
    *,
    model_key: str,
    model_version: str,
    artifact_type: str,
    payload: Mapping[str, object],
) -> tuple[Path, str]:
    destination = model_artifact_root() / model_key / model_version
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / f"{artifact_type}.json"
    document = dict(payload)
    document.setdefault("model_key", model_key)
    document.setdefault("model_version", model_version)
    document.setdefault("artifact_type", artifact_type)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path, artifact_checksum(path)


def register_artifact(
    db: Session,
    *,
    model_key: str,
    model_version: str,
    artifact_type: str,
    path: Path,
    checksum: str,
    metadata: Mapping[str, object] | None = None,
    status: str = "candidate",
    feature_version: str | None = TRAINING_FEATURE_VERSION,
    class_order: tuple[str, ...] = CLASS_ORDER,
    required_columns: tuple[str, ...] = TRAINING_FEATURE_NAMES,
    parent_artifact_id: str | None = None,
    created_at: datetime | None = None,
) -> ModelArtifact:
    created_at = ensure_utc(created_at or datetime.now(timezone.utc))
    artifact_id = stable_entity_id(
        "artifact",
        model_key,
        model_version,
        artifact_type,
        readable=f"{model_key}_{model_version}",
    )
    artifact = db.get(ModelArtifact, artifact_id)
    if artifact is None:
        artifact = ModelArtifact(id=artifact_id)
        db.add(artifact)
    artifact.model_key = model_key
    artifact.model_version = model_version
    artifact.artifact_type = artifact_type
    artifact.path = str(path)
    artifact.created_at = created_at
    artifact.status = status
    artifact.checksum = checksum
    artifact.feature_version = feature_version
    artifact.package_version = PACKAGE_VERSION
    artifact.class_order_json = list(class_order)
    artifact.required_columns_json = list(required_columns)
    artifact.parent_artifact_id = parent_artifact_id
    artifact.metadata_json = dict(metadata or {})
    return artifact


def latest_artifact(
    db: Session,
    *,
    model_key: str,
    status: str = "promoted",
    before: datetime | None = None,
) -> ModelArtifact | None:
    query = select(ModelArtifact).where(
        ModelArtifact.model_key == model_key,
        ModelArtifact.status == status,
    )
    if before is not None:
        query = query.where(ModelArtifact.created_at <= ensure_utc(before))
    return db.scalars(
        query.order_by(ModelArtifact.promoted_at.desc().nullslast(), ModelArtifact.created_at.desc(), ModelArtifact.id.desc())
    ).first()


def artifact_max_age() -> timedelta | None:
    raw_days = os.getenv("WC26_MODEL_ARTIFACT_MAX_AGE_DAYS", "30")
    try:
        days = int(raw_days)
    except ValueError:
        days = 30
    if days <= 0:
        return None
    return timedelta(days=days)


def artifact_payload(path: str) -> dict[str, object] | None:
    candidate = Path(path)
    if not candidate.exists():
        return None
    raw = json.loads(candidate.read_text(encoding="utf-8"))
    return raw if isinstance(raw, dict) else None


def compatibility_for_artifact(
    artifact: ModelArtifact,
    *,
    predicted_at: datetime | None = None,
) -> ArtifactCompatibilityResult:
    if tuple(artifact.class_order_json) != CLASS_ORDER:
        return ArtifactCompatibilityResult(False, "incompatible_class_order")
    if artifact.feature_version != TRAINING_FEATURE_VERSION:
        return ArtifactCompatibilityResult(False, "incompatible_feature_version")
    if artifact.package_version != PACKAGE_VERSION:
        return ArtifactCompatibilityResult(False, "incompatible_package_version")
    missing_columns = [
        column for column in artifact.required_columns_json if column not in TRAINING_FEATURE_NAMES
    ]
    if missing_columns:
        return ArtifactCompatibilityResult(False, "incompatible_required_columns")
    if predicted_at is not None:
        max_age = artifact_max_age()
        if max_age is not None and ensure_utc(artifact.created_at) < ensure_utc(predicted_at) - max_age:
            return ArtifactCompatibilityResult(False, "stale_artifact")
    path = Path(artifact.path)
    if not path.exists():
        return ArtifactCompatibilityResult(False, "missing_artifact")
    if artifact.checksum and artifact_checksum(path) != artifact.checksum:
        return ArtifactCompatibilityResult(False, "checksum_mismatch")
    payload = artifact_payload(artifact.path)
    if payload is None:
        return ArtifactCompatibilityResult(False, "invalid_payload")
    if payload.get("artifact_type") != artifact.artifact_type:
        return ArtifactCompatibilityResult(False, "incompatible_artifact_type")
    if payload.get("model_key") not in {None, artifact.model_key}:
        return ArtifactCompatibilityResult(False, "incompatible_model_key")
    if payload.get("model_version") not in {None, artifact.model_version}:
        return ArtifactCompatibilityResult(False, "incompatible_model_version")
    if payload.get("package_version") not in {None, PACKAGE_VERSION}:
        return ArtifactCompatibilityResult(False, "incompatible_package_version")
    payload_class_order = payload.get("class_order")
    if payload_class_order is not None:
        if not isinstance(payload_class_order, (list, tuple)) or tuple(payload_class_order) != CLASS_ORDER:
            return ArtifactCompatibilityResult(False, "incompatible_class_order")
    payload_required_columns = payload.get("required_columns")
    if isinstance(payload_required_columns, list):
        missing_payload_columns = [
            column for column in payload_required_columns if column not in TRAINING_FEATURE_NAMES
        ]
        if missing_payload_columns:
            return ArtifactCompatibilityResult(False, "incompatible_required_columns")
    return ArtifactCompatibilityResult(True, None)


def load_active_artifact(
    db: Session,
    *,
    model_key: str,
    predicted_at: datetime,
    alert_on_failure: bool = True,
) -> ArtifactLoadResult:
    artifact = latest_artifact(db, model_key=model_key, status="promoted", before=predicted_at)
    if artifact is None:
        return ArtifactLoadResult(None, None, "missing", "no_promoted_artifact")
    compatibility = compatibility_for_artifact(artifact, predicted_at=predicted_at)
    fallback_reason = compatibility.reason
    if not compatibility.compatible:
        if alert_on_failure:
            persist_model_alert(
                db,
                alert_type="artifact_compatibility",
                severity="critical",
                message=f"Promoted {model_key} artifact {artifact.model_version} is incompatible: {compatibility.reason}.",
                model_key=model_key,
                details={
                    "artifact_id": artifact.id,
                    "artifact_version": artifact.model_version,
                    "fallback_model": "fixed_elo_poisson",
                    "reason": compatibility.reason,
                },
            )
        previous = latest_artifact(db, model_key=model_key, status="superseded", before=predicted_at)
        if previous is not None:
            previous_compatibility = compatibility_for_artifact(previous, predicted_at=predicted_at)
            if previous_compatibility.compatible:
                return ArtifactLoadResult(
                    previous,
                    artifact_payload(previous.path),
                    "loaded_previous",
                    fallback_reason,
                )
            fallback_reason = f"{fallback_reason};previous_{previous_compatibility.reason}"
        return ArtifactLoadResult(artifact, None, "incompatible", fallback_reason)
    return ArtifactLoadResult(artifact, artifact_payload(artifact.path), "loaded")


def persist_model_alert(
    db: Session,
    *,
    alert_type: str,
    severity: str,
    message: str,
    model_key: str,
    metric_name: str | None = None,
    metric_value: float | None = None,
    threshold: float | None = None,
    details: Mapping[str, object] | None = None,
    created_at: datetime | None = None,
) -> ModelAlert:
    created_at = ensure_utc(created_at or datetime.now(timezone.utc))
    alert_id = stable_entity_id(
        "model_alert",
        alert_type,
        model_key,
        message,
        created_at.isoformat(),
        readable=alert_type,
    )
    alert = ModelAlert(
        id=alert_id,
        alert_type=alert_type,
        severity=severity,
        message=message,
        model_key=model_key,
        metric_name=metric_name,
        metric_value=metric_value,
        threshold=threshold,
        created_at=created_at,
        details_json=dict(details or {}),
    )
    db.add(alert)
    return alert


def promote_artifact_set(
    db: Session,
    *,
    model_version: str,
    promoted_at: datetime | None = None,
) -> list[ModelArtifact]:
    promoted_at = ensure_utc(promoted_at or datetime.now(timezone.utc))
    candidates = db.scalars(
        select(ModelArtifact).where(
            ModelArtifact.model_version == model_version,
            ModelArtifact.status.in_(("candidate", "superseded")),
        )
    ).all()
    if not candidates:
        return []
    keys = {artifact.model_key for artifact in candidates}
    for existing in db.scalars(
        select(ModelArtifact).where(
            ModelArtifact.model_key.in_(keys),
            ModelArtifact.status == "promoted",
        )
    ).all():
        existing.status = "superseded"
        existing.superseded_at = promoted_at
    for artifact in candidates:
        artifact.status = "promoted"
        artifact.promoted_at = promoted_at
        artifact.superseded_at = None
        artifact.metadata_json = {
            **artifact.metadata_json,
            "promotion_status": "promoted",
        }
    return candidates


def rollback_artifact(
    db: Session,
    *,
    model_key: str,
    rolled_back_at: datetime | None = None,
) -> ModelArtifact | None:
    rolled_back_at = ensure_utc(rolled_back_at or datetime.now(timezone.utc))
    active = latest_artifact(db, model_key=model_key, status="promoted")
    previous = db.scalars(
        select(ModelArtifact)
        .where(
            ModelArtifact.model_key == model_key,
            ModelArtifact.status == "superseded",
        )
        .order_by(ModelArtifact.superseded_at.desc().nullslast(), ModelArtifact.promoted_at.desc().nullslast(), ModelArtifact.created_at.desc())
    ).first()
    if active is None or previous is None:
        return None
    active.status = "superseded"
    active.superseded_at = rolled_back_at
    previous.status = "promoted"
    previous.promoted_at = rolled_back_at
    previous.superseded_at = None
    previous.metadata_json = {
        **previous.metadata_json,
        "promotion_status": "promoted",
        "rollback_restored_at": rolled_back_at.isoformat(),
    }
    return previous
