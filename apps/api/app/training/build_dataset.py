from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.features.training_dataset import build_training_feature_rows
from app.training.artifacts import model_artifact_root
from app.training.contracts import training_feature_schema, validate_training_rows


@dataclass(frozen=True)
class TrainingDatasetBuildResult:
    status: str
    row_count: int
    output_path: str | None
    feature_version: str | None


def build_training_dataset_artifact(
    db: Session,
    *,
    as_of: datetime | None = None,
    limit: int | None = None,
) -> TrainingDatasetBuildResult:
    as_of = ensure_utc(as_of or datetime.now(timezone.utc))
    rows = build_training_feature_rows(db, as_of=as_of, limit=limit)
    validation = validate_training_rows(rows)
    schema = training_feature_schema()
    version = as_of.strftime("%Y%m%d_%H%M%S")
    output_dir = model_artifact_root() / "candidates" / f"training_dataset_{version}"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "training_rows.jsonl"
    with output_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row.to_record(), sort_keys=True) + "\n")
    manifest = {
        "artifact_type": "training_dataset",
        "contract_version": schema.contract_version,
        "as_of": as_of.isoformat(),
        "row_count": len(rows),
        "feature_version": rows[0].feature_version if rows else None,
        "class_order": list(schema.class_order),
        "feature_names": list(schema.feature_names),
        "missing_value_policy": schema.missing_value_policy,
        "target_counts": validation.target_counts,
        "valid": validation.valid,
        "issues": validation.issues,
        "path": str(output_path),
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return TrainingDatasetBuildResult(
        status="completed",
        row_count=len(rows),
        output_path=str(output_path),
        feature_version=rows[0].feature_version if rows else None,
    )


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def main() -> None:
    with SessionLocal() as db:
        result = build_training_dataset_artifact(db)
    print(json.dumps(result.__dict__, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
