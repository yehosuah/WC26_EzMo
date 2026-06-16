from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import ModelArtifact
from app.training.artifacts import promote_artifact_set, rollback_artifact
from app.training.evaluate_candidate import promotion_gate_results


@dataclass(frozen=True)
class CandidatePromotionResult:
    status: str
    candidate_version: str | None
    warning: str | None
    promoted_artifact_ids: list[str] | None = None


@dataclass(frozen=True)
class CandidateRollbackResult:
    status: str
    model_key: str
    restored_version: str | None
    warning: str | None


def promote_candidate_model(
    db: Session,
    *,
    candidate_version: str | None = None,
) -> CandidatePromotionResult:
    candidate_version = candidate_version or latest_candidate_version(db)
    if candidate_version is None:
        return CandidatePromotionResult(
            status="skipped_no_promotable_candidate",
            candidate_version=None,
            warning="candidate_not_found",
            promoted_artifact_ids=[],
        )
    gates = promotion_gate_results(db, candidate_version=candidate_version)
    if not gates["passed"]:
        return CandidatePromotionResult(
            status="blocked_promotion_gates",
            candidate_version=candidate_version,
            warning=str(gates["warning"]),
            promoted_artifact_ids=[],
        )
    promoted = promote_artifact_set(
        db,
        model_version=candidate_version,
        promoted_at=datetime.now(timezone.utc),
    )
    if not promoted:
        return CandidatePromotionResult(
            status="skipped_no_promotable_candidate",
            candidate_version=candidate_version,
            warning="candidate_not_found_or_already_promoted",
            promoted_artifact_ids=[],
        )
    db.commit()
    return CandidatePromotionResult(
        status="completed",
        candidate_version=candidate_version,
        warning=None,
        promoted_artifact_ids=[artifact.id for artifact in promoted],
    )


def rollback_model_artifact(
    db: Session,
    *,
    model_key: str,
) -> CandidateRollbackResult:
    restored = rollback_artifact(db, model_key=model_key)
    if restored is None:
        return CandidateRollbackResult(
            status="skipped_no_rollback_target",
            model_key=model_key,
            restored_version=None,
            warning="previous_promoted_artifact_not_found",
        )
    db.commit()
    return CandidateRollbackResult(
        status="completed",
        model_key=model_key,
        restored_version=restored.model_version,
        warning=None,
    )


def latest_candidate_version(db: Session) -> str | None:
    artifact = db.scalars(
        select(ModelArtifact)
        .where(ModelArtifact.model_key == "blender_v2", ModelArtifact.status == "candidate")
        .order_by(ModelArtifact.created_at.desc(), ModelArtifact.id.desc())
    ).first()
    return artifact.model_version if artifact is not None else None


def main() -> None:
    with SessionLocal() as db:
        result = promote_candidate_model(db)
    print(json.dumps(result.__dict__, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
