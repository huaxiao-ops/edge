"""Add tiered control diagnostics and permanent run summaries.

Revision ID: 20260721_01
Revises: 20260718_01
Create Date: 2026-07-21
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op


revision: str = "20260721_01"
down_revision: Union[str, Sequence[str], None] = "20260718_01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    statements = (
        """
        CREATE TABLE IF NOT EXISTS control_runtime_diagnostics (
            id BIGSERIAL,
            run_id TEXT NOT NULL,
            task_id BIGINT NOT NULL,
            scene_id BIGINT,
            kind TEXT NOT NULL,
            sim_time_s DOUBLE PRECISION NOT NULL,
            entity_id TEXT NOT NULL DEFAULT '',
            state_hash TEXT NOT NULL,
            payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at BIGINT NOT NULL,
            updated_at BIGINT NOT NULL
        ) PARTITION BY RANGE (created_at)
        """,
        """
        CREATE TABLE IF NOT EXISTS control_run_summaries (
            run_id TEXT PRIMARY KEY,
            task_id BIGINT NOT NULL,
            scene_id BIGINT,
            status TEXT NOT NULL DEFAULT 'running',
            started_at BIGINT NOT NULL,
            stopped_at BIGINT,
            sim_time_s DOUBLE PRECISION NOT NULL DEFAULT 0,
            audit_count BIGINT NOT NULL DEFAULT 0,
            diagnostic_count BIGINT NOT NULL DEFAULT 0,
            skipped_count BIGINT NOT NULL DEFAULT 0,
            summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at BIGINT NOT NULL,
            updated_at BIGINT NOT NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_task_time
        ON control_runtime_diagnostics(task_id, run_id, kind, sim_time_s DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_created
        ON control_runtime_diagnostics(created_at)
        """,
    )
    for statement in statements:
        connection.exec_driver_sql(statement)


def downgrade() -> None:
    # Additive storage tables are intentionally retained so a code rollback does not discard audit data.
    pass
