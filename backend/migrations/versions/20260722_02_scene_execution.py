"""Add durable scene execution scheduling sessions.

Revision ID: 20260722_02
Revises: 20260722_01
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op


revision: str = "20260722_02"
down_revision: Union[str, Sequence[str], None] = "20260722_01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    statements = (
        """
        CREATE TABLE IF NOT EXISTS scene_execution_sessions (
            execution_id TEXT PRIMARY KEY, scene_id BIGINT NOT NULL, status TEXT NOT NULL,
            requested_at BIGINT NOT NULL, updated_at BIGINT NOT NULL,
            speed_rate DOUBLE PRECISION NOT NULL DEFAULT 2, token_cost DOUBLE PRECISION NOT NULL DEFAULT 1,
            owner_id TEXT NOT NULL DEFAULT '', runner_slot BIGINT,
            execution_epoch BIGINT NOT NULL DEFAULT 0, run_id TEXT NOT NULL DEFAULT '',
            message TEXT NOT NULL DEFAULT '', first_frame_persisted_at BIGINT,
            last_persisted_sequence BIGINT NOT NULL DEFAULT 0
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_scene_execution_sessions_status ON scene_execution_sessions(status, requested_at)",
        "CREATE INDEX IF NOT EXISTS idx_scene_execution_sessions_scene ON scene_execution_sessions(scene_id, updated_at DESC)",
    )
    for statement in statements:
        connection.exec_driver_sql(statement)
    connection.exec_driver_sql(
        "ALTER TABLE scene_execution_sessions ALTER COLUMN token_cost TYPE DOUBLE PRECISION USING token_cost::double precision"
    )


def downgrade() -> None:
    pass
