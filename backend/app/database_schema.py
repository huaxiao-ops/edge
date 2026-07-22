from __future__ import annotations


POSTGRES_SCHEMA_SQL = r"""
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_cast
        WHERE castsource = 'text'::regtype
          AND casttarget = 'jsonb'::regtype
    ) THEN
        CREATE CAST (text AS jsonb) WITH INOUT AS ASSIGNMENT;
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scenes (
    id BIGINT PRIMARY KEY,
    name TEXT NOT NULL,
    roadnet_id TEXT NOT NULL,
    roadnet_format TEXT NOT NULL,
    roadnet_fmt TEXT NOT NULL,
    roadnet_source_type TEXT NOT NULL,
    roadnet_file_name TEXT,
    data_mode TEXT NOT NULL,
    scene_type TEXT NOT NULL DEFAULT 'intersection',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ready',
    tags_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    semantic_objects_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS roadnet_assets (
    roadnet_id TEXT PRIMARY KEY,
    asset_json JSONB NOT NULL,
    upload_meta_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    scene_id BIGINT NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    vendor TEXT NOT NULL,
    proto TEXT NOT NULL,
    endpoint TEXT,
    data_config TEXT,
    status TEXT,
    capabilities_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    role TEXT,
    point_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS data_sources (
    id TEXT PRIMARY KEY,
    scene_id BIGINT NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    endpoint TEXT,
    status TEXT NOT NULL,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS spatial_bindings (
    id TEXT PRIMARY KEY,
    scene_id BIGINT NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    roadnet_element_type TEXT NOT NULL,
    roadnet_element_id TEXT,
    label TEXT,
    position_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    coverage_area_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    transform_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS sensor_tasks (
    id BIGINT PRIMARY KEY,
    type_name TEXT NOT NULL,
    algo_name TEXT NOT NULL,
    algo_key TEXT NOT NULL,
    status TEXT NOT NULL,
    scene_id BIGINT,
    scene_name TEXT,
    parameter_summary TEXT,
    data_summary TEXT,
    binding_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS control_tasks (
    id BIGINT PRIMARY KEY,
    type_name TEXT NOT NULL,
    algo_name TEXT NOT NULL,
    algo_key TEXT NOT NULL,
    status TEXT NOT NULL,
    scene_id BIGINT,
    scene_name TEXT,
    parameter_summary TEXT,
    data_summary TEXT,
    binding_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS algorithms (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    domain TEXT NOT NULL,
    input TEXT NOT NULL,
    output TEXT NOT NULL,
    metric TEXT NOT NULL,
    status TEXT NOT NULL,
    implementation TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    runner_mode TEXT NOT NULL DEFAULT '',
    manifest_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    health_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    source TEXT NOT NULL DEFAULT 'legacy',
    enabled INTEGER NOT NULL DEFAULT 0,
    last_seen_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS task_runtime (
    task_id BIGINT PRIMARY KEY,
    status TEXT NOT NULL,
    started_at BIGINT,
    updated_at BIGINT,
    stopped_at BIGINT,
    cursor BIGINT NOT NULL DEFAULT -1,
    source TEXT NOT NULL,
    error TEXT,
    latest_frame_json JSONB,
    runtime_json JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE IF NOT EXISTS control_commands (
    command_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    type TEXT NOT NULL,
    target_phase INTEGER NOT NULL,
    requested_seconds INTEGER NOT NULL,
    status TEXT NOT NULL,
    ack_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    signal_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    audit_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS computer_jobs (
    job_id TEXT PRIMARY KEY,
    runner_key TEXT NOT NULL,
    algorithm_key TEXT NOT NULL,
    status TEXT NOT NULL,
    params_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    result_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    trace_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    message TEXT NOT NULL DEFAULT '',
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    stopped_at BIGINT
);
CREATE TABLE IF NOT EXISTS result_records (
    result_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    scene_id BIGINT,
    task_id BIGINT,
    job_id TEXT,
    status TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    artifact_url TEXT NOT NULL DEFAULT '',
    artifact_path TEXT NOT NULL DEFAULT '',
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    expires_at BIGINT
);
CREATE TABLE IF NOT EXISTS perception_stream_runs (
    run_id TEXT PRIMARY KEY,
    scene_id BIGINT NOT NULL,
    status TEXT NOT NULL,
    task_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    started_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    stopped_at BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'sumo-perception',
    error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS scene_execution_sessions (
    execution_id TEXT PRIMARY KEY,
    scene_id BIGINT NOT NULL,
    status TEXT NOT NULL,
    requested_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    speed_rate DOUBLE PRECISION NOT NULL DEFAULT 2,
    token_cost DOUBLE PRECISION NOT NULL DEFAULT 1,
    owner_id TEXT NOT NULL DEFAULT '',
    runner_slot BIGINT,
    execution_epoch BIGINT NOT NULL DEFAULT 0,
    run_id TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    first_frame_persisted_at BIGINT,
    last_persisted_sequence BIGINT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_scene_execution_sessions_status
ON scene_execution_sessions(status, requested_at);
CREATE INDEX IF NOT EXISTS idx_scene_execution_sessions_scene
ON scene_execution_sessions(scene_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS perceived_object_state (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    scene_id BIGINT NOT NULL,
    task_id BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL,
    object_id TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE(run_id, sim_time_s, object_id)
);
CREATE TABLE IF NOT EXISTS perceived_motion_state (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    scene_id BIGINT NOT NULL,
    task_id BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL,
    object_id TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE(run_id, sim_time_s, object_id)
);
CREATE TABLE IF NOT EXISTS perceived_lane_state (
    id BIGSERIAL,
    run_id TEXT NOT NULL,
    scene_id BIGINT NOT NULL,
    task_id BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL,
    lane_id TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE(run_id, sim_time_s, lane_id, created_at)
) PARTITION BY RANGE (created_at);
CREATE TABLE IF NOT EXISTS perceived_event (
    id BIGSERIAL,
    run_id TEXT NOT NULL,
    scene_id BIGINT NOT NULL,
    task_id BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL,
    event_id TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE(run_id, sim_time_s, event_id, created_at)
) PARTITION BY RANGE (created_at);
CREATE TABLE IF NOT EXISTS perceived_signal_state (
    id BIGSERIAL,
    run_id TEXT NOT NULL,
    scene_id BIGINT NOT NULL,
    task_id BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL,
    signal_id TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE(run_id, sim_time_s, signal_id, created_at)
) PARTITION BY RANGE (created_at);
CREATE TABLE IF NOT EXISTS control_runtime_logs (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    task_id BIGINT NOT NULL,
    scene_id BIGINT,
    kind TEXT NOT NULL,
    sim_time_s DOUBLE PRECISION NOT NULL,
    entity_id TEXT NOT NULL DEFAULT '',
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE(run_id, kind, sim_time_s, entity_id)
);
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
) PARTITION BY RANGE (created_at);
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
);
CREATE TABLE IF NOT EXISTS control_run_evaluations (
    run_id TEXT PRIMARY KEY,
    task_id BIGINT NOT NULL,
    scene_id BIGINT NOT NULL,
    algorithm_key TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    complete BOOLEAN NOT NULL DEFAULT FALSE,
    eta_source TEXT NOT NULL DEFAULT 'none',
    checkpoint_version TEXT NOT NULL,
    sumo_fingerprint TEXT NOT NULL,
    experiment_id TEXT,
    variant_id TEXT,
    parameter_preset TEXT NOT NULL DEFAULT '',
    parameter_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    parameter_metadata_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    expected_bus_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at BIGINT NOT NULL,
    stopped_at BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL DEFAULT 0,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS control_checkpoint_samples (
    id BIGSERIAL,
    run_id TEXT NOT NULL,
    bus_id TEXT NOT NULL,
    checkpoint_key TEXT NOT NULL,
    sim_time_s DOUBLE PRECISION NOT NULL,
    predicted_arrival_sim_time_s DOUBLE PRECISION,
    prediction_source TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT '',
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    PRIMARY KEY(id, created_at)
) PARTITION BY RANGE (created_at);
CREATE TABLE IF NOT EXISTS control_checkpoint_results (
    run_id TEXT NOT NULL,
    bus_id TEXT NOT NULL,
    checkpoint_key TEXT NOT NULL,
    actual_arrival_sim_time_s DOUBLE PRECISION NOT NULL,
    first_prediction_sim_time_s DOUBLE PRECISION,
    last_prediction_sim_time_s DOUBLE PRECISION,
    sample_count BIGINT NOT NULL DEFAULT 0,
    mae_s DOUBLE PRECISION,
    p90_abs_error_s DOUBLE PRECISION,
    bias_s DOUBLE PRECISION,
    final_error_s DOUBLE PRECISION,
    coverage DOUBLE PRECISION,
    detail_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    PRIMARY KEY(run_id, bus_id, checkpoint_key)
);
CREATE TABLE IF NOT EXISTS control_experiments (
    experiment_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    scene_id BIGINT NOT NULL,
    algorithm_key TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    base_task_id BIGINT NOT NULL,
    reference_variant_id TEXT NOT NULL,
    cycles_per_variant BIGINT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    current_variant_index BIGINT NOT NULL DEFAULT 0,
    current_cycle_index BIGINT NOT NULL DEFAULT 0,
    retry_count BIGINT NOT NULL DEFAULT 0,
    sumo_fingerprint TEXT NOT NULL,
    checkpoint_version TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    completed_at BIGINT
);
CREATE TABLE IF NOT EXISTS control_experiment_variants (
    variant_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    variant_order BIGINT NOT NULL,
    label TEXT NOT NULL,
    source_task_id BIGINT,
    parameter_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    parameter_preset TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    completed_cycles BIGINT NOT NULL DEFAULT 0,
    invalid_cycles BIGINT NOT NULL DEFAULT 0,
    run_ids_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    metrics_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    UNIQUE(experiment_id, variant_order)
);
CREATE TABLE IF NOT EXISTS vehicle_latest_state (
    scene_id BIGINT NOT NULL,
    object_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    task_id BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL,
    target_bus BOOLEAN NOT NULL DEFAULT FALSE,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at BIGINT NOT NULL,
    PRIMARY KEY(scene_id, object_id)
);
CREATE TABLE IF NOT EXISTS vehicle_state_history (
    run_id TEXT NOT NULL,
    scene_id BIGINT NOT NULL,
    task_id BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL,
    object_id TEXT NOT NULL,
    target_bus BOOLEAN NOT NULL DEFAULT FALSE,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    UNIQUE(run_id, sim_time_s, object_id, created_at)
) PARTITION BY RANGE (created_at);
CREATE INDEX IF NOT EXISTS idx_vehicle_history_run_time
ON vehicle_state_history(run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_vehicle_history_scene_object_time
ON vehicle_state_history(scene_id, object_id, created_at DESC);
CREATE TABLE IF NOT EXISTS perception_run_summaries (
    run_id TEXT PRIMARY KEY,
    scene_id BIGINT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    started_at BIGINT NOT NULL,
    stopped_at BIGINT,
    sim_time_s DOUBLE PRECISION NOT NULL DEFAULT 0,
    summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS storage_maintenance (
    key TEXT PRIMARY KEY,
    last_run_at BIGINT,
    status TEXT NOT NULL DEFAULT 'idle',
    detail_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at BIGINT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_perception_stream_scene_status
ON perception_stream_runs(scene_id, status, updated_at);
CREATE INDEX IF NOT EXISTS idx_perceived_object_run_time
ON perceived_object_state(run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_perceived_motion_run_time
ON perceived_motion_state(run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_perceived_lane_run_time
ON perceived_lane_state(run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_perceived_event_run_time
ON perceived_event(run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_perceived_signal_run_time
ON perceived_signal_state(run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_control_runtime_logs_task_time
ON control_runtime_logs(task_id, run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_task_time
ON control_runtime_diagnostics(task_id, run_id, kind, sim_time_s DESC);
CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_created
ON control_runtime_diagnostics(created_at);
CREATE INDEX IF NOT EXISTS idx_control_run_evaluations_task
ON control_run_evaluations(task_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_control_checkpoint_samples_run
ON control_checkpoint_samples(run_id, bus_id, checkpoint_key, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_control_checkpoint_samples_created
ON control_checkpoint_samples(created_at);
CREATE INDEX IF NOT EXISTS idx_control_experiments_scene
ON control_experiments(scene_id, algorithm_key, status);
"""


SQLITE_TELEMETRY_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS vehicle_latest_state (
    scene_id INTEGER NOT NULL,
    object_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    task_id INTEGER,
    sim_time_s REAL NOT NULL,
    target_bus INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(scene_id, object_id)
);
CREATE TABLE IF NOT EXISTS vehicle_state_history (
    run_id TEXT NOT NULL,
    scene_id INTEGER NOT NULL,
    task_id INTEGER,
    sim_time_s REAL NOT NULL,
    object_id TEXT NOT NULL,
    target_bus INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    UNIQUE(run_id, sim_time_s, object_id)
);
CREATE INDEX IF NOT EXISTS idx_vehicle_history_run_time
ON vehicle_state_history(run_id, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_vehicle_history_scene_object_time
ON vehicle_state_history(scene_id, object_id, created_at DESC);
CREATE TABLE IF NOT EXISTS perception_run_summaries (
    run_id TEXT PRIMARY KEY,
    scene_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    started_at INTEGER NOT NULL,
    stopped_at INTEGER,
    sim_time_s REAL NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS control_runtime_diagnostics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    task_id INTEGER NOT NULL,
    scene_id INTEGER,
    kind TEXT NOT NULL,
    sim_time_s REAL NOT NULL,
    entity_id TEXT NOT NULL DEFAULT '',
    state_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_task_time
ON control_runtime_diagnostics(task_id, run_id, kind, sim_time_s DESC);
CREATE INDEX IF NOT EXISTS idx_control_runtime_diagnostics_created
ON control_runtime_diagnostics(created_at);
CREATE TABLE IF NOT EXISTS control_run_summaries (
    run_id TEXT PRIMARY KEY,
    task_id INTEGER NOT NULL,
    scene_id INTEGER,
    status TEXT NOT NULL DEFAULT 'running',
    started_at INTEGER NOT NULL,
    stopped_at INTEGER,
    sim_time_s REAL NOT NULL DEFAULT 0,
    audit_count INTEGER NOT NULL DEFAULT 0,
    diagnostic_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS control_run_evaluations (
    run_id TEXT PRIMARY KEY,
    task_id INTEGER NOT NULL,
    scene_id INTEGER NOT NULL,
    algorithm_key TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    complete INTEGER NOT NULL DEFAULT 0,
    eta_source TEXT NOT NULL DEFAULT 'none',
    checkpoint_version TEXT NOT NULL,
    sumo_fingerprint TEXT NOT NULL,
    experiment_id TEXT,
    variant_id TEXT,
    parameter_preset TEXT NOT NULL DEFAULT '',
    parameter_json TEXT NOT NULL DEFAULT '{}',
    parameter_metadata_json TEXT NOT NULL DEFAULT '[]',
    expected_bus_ids_json TEXT NOT NULL DEFAULT '[]',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    started_at INTEGER NOT NULL,
    stopped_at INTEGER,
    sim_time_s REAL NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS control_checkpoint_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    bus_id TEXT NOT NULL,
    checkpoint_key TEXT NOT NULL,
    sim_time_s REAL NOT NULL,
    predicted_arrival_sim_time_s REAL,
    prediction_source TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    UNIQUE(run_id, bus_id, checkpoint_key, sim_time_s)
);
CREATE TABLE IF NOT EXISTS control_checkpoint_results (
    run_id TEXT NOT NULL,
    bus_id TEXT NOT NULL,
    checkpoint_key TEXT NOT NULL,
    actual_arrival_sim_time_s REAL NOT NULL,
    first_prediction_sim_time_s REAL,
    last_prediction_sim_time_s REAL,
    sample_count INTEGER NOT NULL DEFAULT 0,
    mae_s REAL,
    p90_abs_error_s REAL,
    bias_s REAL,
    final_error_s REAL,
    coverage REAL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(run_id, bus_id, checkpoint_key)
);
CREATE TABLE IF NOT EXISTS control_experiments (
    experiment_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    scene_id INTEGER NOT NULL,
    algorithm_key TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    base_task_id INTEGER NOT NULL,
    reference_variant_id TEXT NOT NULL,
    cycles_per_variant INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    current_variant_index INTEGER NOT NULL DEFAULT 0,
    current_cycle_index INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    sumo_fingerprint TEXT NOT NULL,
    checkpoint_version TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    completed_at INTEGER
);
CREATE TABLE IF NOT EXISTS control_experiment_variants (
    variant_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    variant_order INTEGER NOT NULL,
    label TEXT NOT NULL,
    source_task_id INTEGER,
    parameter_json TEXT NOT NULL DEFAULT '{}',
    parameter_preset TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    completed_cycles INTEGER NOT NULL DEFAULT 0,
    invalid_cycles INTEGER NOT NULL DEFAULT 0,
    run_ids_json TEXT NOT NULL DEFAULT '[]',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(experiment_id, variant_order)
);
CREATE INDEX IF NOT EXISTS idx_control_run_evaluations_task
ON control_run_evaluations(task_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_control_checkpoint_samples_run
ON control_checkpoint_samples(run_id, bus_id, checkpoint_key, sim_time_s);
CREATE INDEX IF NOT EXISTS idx_control_checkpoint_samples_created
ON control_checkpoint_samples(created_at);
CREATE INDEX IF NOT EXISTS idx_control_experiments_scene
ON control_experiments(scene_id, algorithm_key, status);
CREATE TABLE IF NOT EXISTS storage_maintenance (
    key TEXT PRIMARY KEY,
    last_run_at INTEGER,
    status TEXT NOT NULL DEFAULT 'idle',
    detail_json TEXT NOT NULL DEFAULT '{}',
    updated_at INTEGER NOT NULL
);
"""
