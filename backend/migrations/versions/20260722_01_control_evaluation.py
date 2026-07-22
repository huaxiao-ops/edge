"""Add control run evaluation and sequential experiment storage.

Revision ID: 20260722_01
Revises: 20260721_01
Create Date: 2026-07-22
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op


revision: str = "20260722_01"
down_revision: Union[str, Sequence[str], None] = "20260721_01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    statements = (
        """
        CREATE TABLE IF NOT EXISTS control_run_evaluations (
            run_id TEXT PRIMARY KEY, task_id BIGINT NOT NULL, scene_id BIGINT NOT NULL,
            algorithm_key TEXT NOT NULL, algorithm_version TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'running', complete BOOLEAN NOT NULL DEFAULT FALSE,
            eta_source TEXT NOT NULL DEFAULT 'none', checkpoint_version TEXT NOT NULL,
            sumo_fingerprint TEXT NOT NULL, experiment_id TEXT, variant_id TEXT,
            parameter_preset TEXT NOT NULL DEFAULT '',
            parameter_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            parameter_metadata_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            expected_bus_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            evidence_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            started_at BIGINT NOT NULL, stopped_at BIGINT, sim_time_s DOUBLE PRECISION NOT NULL DEFAULT 0,
            created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS control_checkpoint_samples (
            id BIGSERIAL, run_id TEXT NOT NULL, bus_id TEXT NOT NULL,
            checkpoint_key TEXT NOT NULL, sim_time_s DOUBLE PRECISION NOT NULL,
            predicted_arrival_sim_time_s DOUBLE PRECISION, prediction_source TEXT NOT NULL,
            stage TEXT NOT NULL DEFAULT '', payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at BIGINT NOT NULL,
            PRIMARY KEY(id, created_at)
        ) PARTITION BY RANGE (created_at)
        """,
        """
        CREATE TABLE IF NOT EXISTS control_checkpoint_results (
            run_id TEXT NOT NULL, bus_id TEXT NOT NULL, checkpoint_key TEXT NOT NULL,
            actual_arrival_sim_time_s DOUBLE PRECISION NOT NULL,
            first_prediction_sim_time_s DOUBLE PRECISION, last_prediction_sim_time_s DOUBLE PRECISION,
            sample_count BIGINT NOT NULL DEFAULT 0, mae_s DOUBLE PRECISION,
            p90_abs_error_s DOUBLE PRECISION, bias_s DOUBLE PRECISION,
            final_error_s DOUBLE PRECISION, coverage DOUBLE PRECISION,
            detail_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL,
            PRIMARY KEY(run_id, bus_id, checkpoint_key)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS control_experiments (
            experiment_id TEXT PRIMARY KEY, name TEXT NOT NULL, scene_id BIGINT NOT NULL,
            algorithm_key TEXT NOT NULL, algorithm_version TEXT NOT NULL, base_task_id BIGINT NOT NULL,
            reference_variant_id TEXT NOT NULL, cycles_per_variant BIGINT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', current_variant_index BIGINT NOT NULL DEFAULT 0,
            current_cycle_index BIGINT NOT NULL DEFAULT 0, retry_count BIGINT NOT NULL DEFAULT 0,
            sumo_fingerprint TEXT NOT NULL, checkpoint_version TEXT NOT NULL,
            message TEXT NOT NULL DEFAULT '', created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL,
            completed_at BIGINT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS control_experiment_variants (
            variant_id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL, variant_order BIGINT NOT NULL,
            label TEXT NOT NULL, source_task_id BIGINT,
            parameter_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            parameter_preset TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
            completed_cycles BIGINT NOT NULL DEFAULT 0, invalid_cycles BIGINT NOT NULL DEFAULT 0,
            run_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
            metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at BIGINT NOT NULL, updated_at BIGINT NOT NULL,
            UNIQUE(experiment_id, variant_order)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_control_run_evaluations_task ON control_run_evaluations(task_id, started_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_control_checkpoint_samples_run ON control_checkpoint_samples(run_id, bus_id, checkpoint_key, sim_time_s)",
        "CREATE INDEX IF NOT EXISTS idx_control_checkpoint_samples_created ON control_checkpoint_samples(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_control_experiments_scene ON control_experiments(scene_id, algorithm_key, status)",
    )
    for statement in statements:
        connection.exec_driver_sql(statement)


def downgrade() -> None:
    # Evaluation records are retained so rollback cannot discard experiment evidence.
    pass
