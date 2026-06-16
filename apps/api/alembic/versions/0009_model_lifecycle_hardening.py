"""model lifecycle hardening

Revision ID: 0009_model_lifecycle_hardening
Revises: 0008_public_source_expansion
Create Date: 2026-06-12 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0009_model_lifecycle_hardening"
down_revision = "0008_public_source_expansion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "prediction_runs",
        sa.Column("run_kind", sa.String(length=32), nullable=False, server_default="live"),
    )
    op.alter_column("prediction_runs", "run_kind", server_default=None)

    op.add_column(
        "model_artifacts",
        sa.Column("status", sa.String(length=32), nullable=False, server_default="candidate"),
    )
    op.add_column("model_artifacts", sa.Column("checksum", sa.String(length=128), nullable=True))
    op.add_column("model_artifacts", sa.Column("feature_version", sa.String(length=128), nullable=True))
    op.add_column("model_artifacts", sa.Column("package_version", sa.String(length=96), nullable=True))
    op.add_column(
        "model_artifacts",
        sa.Column("class_order_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "model_artifacts",
        sa.Column("required_columns_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column("model_artifacts", sa.Column("promoted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("model_artifacts", sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("model_artifacts", sa.Column("parent_artifact_id", sa.String(length=220), nullable=True))
    op.alter_column("model_artifacts", "status", server_default=None)
    op.alter_column("model_artifacts", "class_order_json", server_default=None)
    op.alter_column("model_artifacts", "required_columns_json", server_default=None)
    op.create_index("ix_model_artifacts_status", "model_artifacts", ["status"], unique=False)
    op.create_index("ix_model_artifacts_key_status", "model_artifacts", ["model_key", "status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_model_artifacts_key_status", table_name="model_artifacts")
    op.drop_index("ix_model_artifacts_status", table_name="model_artifacts")
    op.drop_column("model_artifacts", "parent_artifact_id")
    op.drop_column("model_artifacts", "superseded_at")
    op.drop_column("model_artifacts", "promoted_at")
    op.drop_column("model_artifacts", "required_columns_json")
    op.drop_column("model_artifacts", "class_order_json")
    op.drop_column("model_artifacts", "package_version")
    op.drop_column("model_artifacts", "feature_version")
    op.drop_column("model_artifacts", "checksum")
    op.drop_column("model_artifacts", "status")
    op.drop_column("prediction_runs", "run_kind")
