from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional, Sequence


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database import PlatformDatabase  # noqa: E402
from app.database_schema import POSTGRES_SCHEMA_SQL  # noqa: E402


TARGET_BUS_PATTERN = re.compile(r"(?:target_bus|sumo_bus|(?:^|[_-])bus[_-]?\d+)", re.IGNORECASE)
STATIC_TABLES = (
    "metadata",
    "scenes",
    "roadnet_assets",
    "devices",
    "data_sources",
    "spatial_bindings",
    "sensor_tasks",
    "control_tasks",
    "algorithms",
    "task_runtime",
    "control_commands",
    "computer_jobs",
    "result_records",
    "control_runtime_logs",
)
CONFLICT_KEYS = {
    "metadata": ("key",),
    "scenes": ("id",),
    "roadnet_assets": ("roadnet_id",),
    "devices": ("id",),
    "data_sources": ("id",),
    "spatial_bindings": ("id",),
    "sensor_tasks": ("id",),
    "control_tasks": ("id",),
    "algorithms": ("key",),
    "task_runtime": ("task_id",),
    "control_commands": ("command_id",),
    "computer_jobs": ("job_id",),
    "result_records": ("result_id",),
    "control_runtime_logs": ("run_id", "kind", "sim_time_s", "entity_id"),
    "perception_stream_runs": ("run_id",),
    "perceived_lane_state": ("run_id", "sim_time_s", "lane_id", "created_at"),
    "perceived_event": ("run_id", "sim_time_s", "event_id", "created_at"),
    "perceived_signal_state": ("run_id", "sim_time_s", "signal_id", "created_at"),
    "perception_run_summaries": ("run_id",),
}
JSON_COLUMNS = {
    "tags_json",
    "semantic_objects_json",
    "asset_json",
    "upload_meta_json",
    "capabilities_json",
    "point_ids_json",
    "config_json",
    "position_json",
    "coverage_area_json",
    "transform_json",
    "binding_json",
    "manifest_json",
    "health_json",
    "latest_frame_json",
    "runtime_json",
    "ack_json",
    "signal_json",
    "audit_json",
    "params_json",
    "result_json",
    "trace_json",
    "metadata_json",
    "task_ids_json",
    "payload_json",
    "summary_json",
    "detail_json",
}


def chunks(cursor: sqlite3.Cursor, size: int) -> Iterator[list[sqlite3.Row]]:
    while True:
        rows = cursor.fetchmany(size)
        if not rows:
            return
        yield rows


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
    )


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row["name"]) for row in conn.execute("PRAGMA table_info(%s)" % table)]


def insert_sql(table: str, columns: Sequence[str], conflict_keys: Sequence[str]) -> str:
    placeholders = [
        "?::jsonb" if column in JSON_COLUMNS else "?"
        for column in columns
    ]
    updates = [
        "%s = excluded.%s" % (column, column)
        for column in columns
        if column not in conflict_keys and column != "created_at"
    ]
    action = "DO UPDATE SET %s" % ", ".join(updates) if updates else "DO NOTHING"
    return (
        "INSERT INTO %s(%s) VALUES (%s) ON CONFLICT(%s) %s"
        % (
            table,
            ", ".join(columns),
            ", ".join(placeholders),
            ", ".join(conflict_keys),
            action,
        )
    )


def copy_query(
    source: sqlite3.Connection,
    target: PlatformDatabase,
    table: str,
    query: str,
    params: Sequence[Any] = (),
    *,
    conflict_keys: Optional[Sequence[str]] = None,
    batch_size: int = 2000,
) -> int:
    cursor = source.execute(query, tuple(params))
    columns = [str(item[0]) for item in cursor.description or ()]
    if not columns:
        return 0
    sql = insert_sql(table, columns, conflict_keys or CONFLICT_KEYS[table])
    count = 0
    for batch in chunks(cursor, batch_size):
        values = [tuple(row[column] for column in columns) for row in batch]
        with target.connect() as conn:
            conn.executemany(sql, values)
        count += len(values)
        print(json.dumps({"table": table, "migrated": count}, ensure_ascii=False), flush=True)
    return count


def selected_run_ids(source: sqlite3.Connection, cutoff_ms: int) -> list[str]:
    if not table_exists(source, "perception_stream_runs"):
        return []
    return [
        str(row["run_id"])
        for row in source.execute(
            """
            SELECT run_id FROM perception_stream_runs
            WHERE updated_at >= ? OR status = 'running'
            ORDER BY updated_at
            """,
            (cutoff_ms,),
        )
    ]


def migrate_vehicle_run(
    source: sqlite3.Connection,
    target: PlatformDatabase,
    run_id: str,
    cutoff_ms: int,
    batch_size: int,
) -> tuple[int, int]:
    history_count = 0
    latest_count = 0
    cursor = source.execute(
        """
        SELECT run_id, scene_id, task_id, sim_time_s, object_id, payload_json, created_at, updated_at
        FROM perceived_object_state
        WHERE run_id = ? AND created_at >= ?
          AND (
              lower(object_id) LIKE '%bus%'
              OR CAST(sim_time_s AS INTEGER) % 5 = 0
          )
        ORDER BY created_at, id
        """,
        (run_id, cutoff_ms),
    )
    history_sql = """
        INSERT INTO vehicle_state_history(
            run_id, scene_id, task_id, sim_time_s, object_id,
            target_bus, payload_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?::jsonb, ?)
        ON CONFLICT(run_id, sim_time_s, object_id, created_at) DO NOTHING
    """
    latest_sql = """
        INSERT INTO vehicle_latest_state(
            scene_id, object_id, run_id, task_id, sim_time_s,
            target_bus, payload_json, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?::jsonb, ?)
        ON CONFLICT(scene_id, object_id) DO UPDATE SET
            run_id = excluded.run_id,
            task_id = excluded.task_id,
            sim_time_s = excluded.sim_time_s,
            target_bus = excluded.target_bus,
            payload_json = excluded.payload_json,
            updated_at = excluded.updated_at
        WHERE excluded.updated_at >= vehicle_latest_state.updated_at
    """
    for batch in chunks(cursor, batch_size):
        history_rows = []
        hours = set()
        for row in batch:
            target_bus = bool(TARGET_BUS_PATTERN.search(str(row["object_id"] or "")))
            created_at = int(row["created_at"] or row["updated_at"] or cutoff_ms)
            hours.add(created_at // 3_600_000)
            history_rows.append(
                (
                    row["run_id"],
                    row["scene_id"],
                    row["task_id"],
                    row["sim_time_s"],
                    row["object_id"],
                    target_bus,
                    row["payload_json"],
                    created_at,
                )
            )
        for hour in hours:
            target.ensure_vehicle_history_partition(hour * 3_600_000)
        with target.connect() as conn:
            conn.executemany(history_sql, history_rows)
        history_count += len(history_rows)
        print(
            json.dumps(
                {"table": "vehicle_state_history", "runId": run_id, "migrated": history_count},
                ensure_ascii=False,
            ),
            flush=True,
        )
    latest_cursor = source.execute(
        """
        SELECT item.run_id, item.scene_id, item.task_id, item.sim_time_s,
               item.object_id, item.payload_json, item.updated_at
        FROM perceived_object_state AS item
        JOIN (
            SELECT scene_id, object_id, MAX(id) AS max_id
            FROM perceived_object_state
            WHERE run_id = ?
            GROUP BY scene_id, object_id
        ) AS latest ON latest.max_id = item.id
        ORDER BY item.scene_id, item.object_id
        """,
        (run_id,),
    )
    for batch in chunks(latest_cursor, batch_size):
        rows = [
            (
                row["scene_id"],
                row["object_id"],
                row["run_id"],
                row["task_id"],
                row["sim_time_s"],
                bool(TARGET_BUS_PATTERN.search(str(row["object_id"] or ""))),
                row["payload_json"],
                int(row["updated_at"] or cutoff_ms),
            )
            for row in batch
        ]
        with target.connect() as conn:
            conn.executemany(latest_sql, rows)
        latest_count += len(rows)
    return history_count, latest_count


def save_run_summary(
    source: sqlite3.Connection,
    target: PlatformDatabase,
    run_id: str,
    *,
    detailed: bool = True,
) -> None:
    stream = source.execute(
        "SELECT * FROM perception_stream_runs WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    if not stream:
        return
    summary = {"migratedFromSQLite": True, "detailMigrated": detailed}
    if detailed:
        summary.update(
            {
                "vehicleCount": source.execute(
                    "SELECT COUNT(DISTINCT object_id) AS count FROM perceived_object_state WHERE run_id = ?",
                    (run_id,),
                ).fetchone()["count"],
                "laneRowCount": source.execute(
                    "SELECT COUNT(*) AS count FROM perceived_lane_state WHERE run_id = ?",
                    (run_id,),
                ).fetchone()["count"],
                "eventCount": source.execute(
                    "SELECT COUNT(*) AS count FROM perceived_event WHERE run_id = ?",
                    (run_id,),
                ).fetchone()["count"],
                "signalRowCount": source.execute(
                    "SELECT COUNT(*) AS count FROM perceived_signal_state WHERE run_id = ?",
                    (run_id,),
                ).fetchone()["count"],
            }
        )
    timestamp = int(stream["stopped_at"] or stream["updated_at"] or time.time() * 1000)
    with target.connect() as conn:
        conn.execute(
            """
            INSERT INTO perception_run_summaries(
                run_id, scene_id, status, reason, started_at, stopped_at,
                sim_time_s, summary_json, created_at, updated_at
            ) VALUES (?, ?, ?, 'sqlite-migration', ?, ?, ?, ?::jsonb, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status = excluded.status,
                stopped_at = excluded.stopped_at,
                sim_time_s = excluded.sim_time_s,
                summary_json = excluded.summary_json,
                updated_at = excluded.updated_at
            """,
            (
                run_id,
                stream["scene_id"],
                stream["status"],
                stream["started_at"],
                stream["stopped_at"],
                stream["sim_time_s"],
                json.dumps(summary, ensure_ascii=False),
                timestamp,
                timestamp,
            ),
        )


def sync_sequences(target: PlatformDatabase) -> None:
    with target.connect() as conn:
        for table in (
            "control_runtime_logs",
            "perceived_object_state",
            "perceived_motion_state",
            "perceived_lane_state",
            "perceived_event",
            "perceived_signal_state",
        ):
            row = conn.execute("SELECT pg_get_serial_sequence(?, 'id') AS sequence_name", (table,)).fetchone()
            sequence_name = str(row["sequence_name"] or "") if row else ""
            if not sequence_name:
                continue
            conn.execute(
                "SELECT setval(?, COALESCE((SELECT MAX(id) FROM %s), 1), true)" % table,
                (sequence_name,),
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate ClawTLC SQLite data to PostgreSQL.")
    parser.add_argument("--sqlite", required=True)
    parser.add_argument("--database-url", default=os.getenv("CLAWTLC_DATABASE_URL", ""))
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--batch-size", type=int, default=2000)
    parser.add_argument("--report", default="")
    args = parser.parse_args()
    if not args.database_url:
        raise SystemExit("缺少 --database-url 或 CLAWTLC_DATABASE_URL。")

    sqlite_path = Path(args.sqlite).resolve()
    source = sqlite3.connect("file:%s?mode=ro" % sqlite_path.as_posix(), uri=True)
    source.row_factory = sqlite3.Row
    target = PlatformDatabase(Path("unused.sqlite3"), args.database_url)
    with target.connect() as conn:
        conn.executescript(POSTGRES_SCHEMA_SQL)

    cutoff_ms = int(time.time() * 1000) - max(1, args.hours) * 3_600_000
    report: dict[str, Any] = {
        "source": str(sqlite_path),
        "databaseBackend": target.backend,
        "cutoffMs": cutoff_ms,
        "tables": {},
        "runIds": [],
        "startedAt": int(time.time() * 1000),
    }
    for table in STATIC_TABLES:
        if not table_exists(source, table):
            continue
        columns = table_columns(source, table)
        report["tables"][table] = copy_query(
            source,
            target,
            table,
            "SELECT %s FROM %s" % (", ".join(columns), table),
            conflict_keys=CONFLICT_KEYS[table],
            batch_size=args.batch_size,
        )

    run_ids = selected_run_ids(source, cutoff_ms)
    report["runIds"] = run_ids
    if table_exists(source, "perception_stream_runs"):
        for row in source.execute("SELECT run_id FROM perception_stream_runs ORDER BY started_at"):
            save_run_summary(source, target, str(row["run_id"]), detailed=False)
    if table_exists(source, "perception_stream_runs"):
        placeholders = ",".join("?" for _item in run_ids)
        if run_ids:
            columns = table_columns(source, "perception_stream_runs")
            report["tables"]["perception_stream_runs"] = copy_query(
                source,
                target,
                "perception_stream_runs",
                "SELECT %s FROM perception_stream_runs WHERE run_id IN (%s)"
                % (", ".join(columns), placeholders),
                run_ids,
                batch_size=args.batch_size,
            )
    for run_id in run_ids:
        history_count, latest_count = migrate_vehicle_run(
            source,
            target,
            run_id,
            cutoff_ms,
            args.batch_size,
        )
        report["tables"]["vehicle_state_history"] = (
            report["tables"].get("vehicle_state_history", 0) + history_count
        )
        report["tables"]["vehicle_latest_state"] = (
            report["tables"].get("vehicle_latest_state", 0) + latest_count
        )
        for table in ("perceived_lane_state", "perceived_event", "perceived_signal_state"):
            if not table_exists(source, table):
                continue
            for row in source.execute(
                "SELECT DISTINCT CAST(created_at / 3600000 AS INTEGER) AS hour "
                "FROM %s WHERE run_id = ? AND created_at >= ?" % table,
                (run_id, cutoff_ms),
            ):
                target.ensure_perception_history_partitions(int(row["hour"]) * 3_600_000)
            columns = table_columns(source, table)
            count = copy_query(
                source,
                target,
                table,
                "SELECT %s FROM %s WHERE run_id = ? AND created_at >= ?"
                % (", ".join(columns), table),
                (run_id, cutoff_ms),
                batch_size=args.batch_size,
            )
            report["tables"][table] = report["tables"].get(table, 0) + count
        save_run_summary(source, target, run_id)

    sync_sequences(target)
    report["finishedAt"] = int(time.time() * 1000)
    report["durationSeconds"] = round((report["finishedAt"] - report["startedAt"]) / 1000, 3)
    report["databaseHealth"] = target.health()
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    print(text)
    source.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
