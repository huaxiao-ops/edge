from __future__ import annotations

import argparse
import json
import os
import time
from typing import Any

from sqlalchemy import bindparam, create_engine, text


AUDIT_PREDICATE = """
(
    logs.kind IN ('execution', 'feedback', 'signal_supply', 'effect',
                  'lane_command', 'signal_command', 'section_execution')
    OR (
        logs.kind = 'candidate'
        AND EXISTS (
            SELECT 1
            FROM selected_control_candidates decisions
            WHERE decisions.run_id = logs.run_id
              AND decisions.source_decision_id
                  = COALESCE(logs.payload_json->>'source_decision_id', logs.payload_json->>'decision_id', '')
              AND decisions.pair_id = COALESCE(logs.payload_json->>'pair_id', '')
              AND decisions.action
                  = COALESCE(logs.payload_json->>'candidate_action', logs.payload_json->>'action_type', '')
        )
    )
    OR (
        logs.kind = 'decision'
        AND LOWER(COALESCE(logs.payload_json->>'issue_command', logs.payload_json->>'control_action_issued', 'false'))
            IN ('1', 'true', 'yes', 'on')
    )
    OR (
        logs.kind = 'command'
        AND UPPER(COALESCE(logs.payload_json->>'command_type', logs.payload_json->>'kind', ''))
            NOT IN ('', 'MONITOR_ONLY', 'MONITOR')
    )
)
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Online compaction for legacy control runtime diagnostics.")
    parser.add_argument("--database-url", default=os.getenv("CLAWTLC_DATABASE_URL", ""))
    parser.add_argument("--batch-size", type=int, default=5000)
    parser.add_argument("--sleep-ms", type=int, default=2000)
    parser.add_argument("--max-batches", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--vacuum", action="store_true")
    parser.add_argument("--reindex", action="store_true")
    parser.add_argument("--maintenance-work-mem-mb", type=int, default=16)
    return parser.parse_args()


def active_runs_without_diagnostics(connection: Any) -> list[str]:
    rows = connection.execute(
        text(
            """
            SELECT DISTINCT runtime_json->>'controlRunId' AS run_id
            FROM task_runtime runtime
            JOIN control_tasks task ON task.id = runtime.task_id
            WHERE task.status = 'running' AND runtime.status = 'running'
              AND COALESCE(runtime_json->>'controlRunId', '') <> ''
              AND NOT EXISTS (
                  SELECT 1 FROM control_runtime_diagnostics diagnostic
                  WHERE diagnostic.run_id = runtime.runtime_json->>'controlRunId'
              )
            """
        )
    )
    return [str(row[0]) for row in rows if row[0]]


def prepare_selected_candidates(connection: Any) -> int:
    connection.execute(
        text(
            """
            CREATE TEMP TABLE selected_control_candidates (
                run_id TEXT NOT NULL,
                source_decision_id TEXT NOT NULL,
                pair_id TEXT NOT NULL,
                action TEXT NOT NULL,
                PRIMARY KEY(run_id, source_decision_id, pair_id, action)
            ) ON COMMIT PRESERVE ROWS
            """
        )
    )
    result = connection.execute(
        text(
            """
            INSERT INTO selected_control_candidates(run_id, source_decision_id, pair_id, action)
            SELECT DISTINCT
                   logs.run_id,
                   COALESCE(logs.payload_json->>'source_decision_id', logs.payload_json->>'decision_id', ''),
                   COALESCE(logs.payload_json->>'pair_id', ''),
                   COALESCE(logs.payload_json->>'chosen_action', logs.payload_json->>'selected_action', '')
            FROM control_runtime_logs logs
            WHERE logs.kind = 'decision'
              AND LOWER(COALESCE(
                    logs.payload_json->>'issue_command',
                    logs.payload_json->>'control_action_issued',
                    'false'
                  )) IN ('1', 'true', 'yes', 'on')
              AND COALESCE(logs.payload_json->>'source_decision_id', logs.payload_json->>'decision_id', '') <> ''
              AND COALESCE(logs.payload_json->>'chosen_action', logs.payload_json->>'selected_action', '') <> ''
            ON CONFLICT DO NOTHING
            """
        )
    )
    return max(0, int(result.rowcount or 0))


def main() -> int:
    args = parse_args()
    if not args.database_url.startswith(("postgresql://", "postgresql+")):
        raise SystemExit("compact_control_logs.py requires a PostgreSQL CLAWTLC_DATABASE_URL")
    engine = create_engine(args.database_url, pool_pre_ping=True)
    started = time.time()
    deleted = 0
    batches = 0

    with engine.connect() as connection:
        selected_candidates = prepare_selected_candidates(connection)
        protected_runs = active_runs_without_diagnostics(connection)
        count_statement = text(
            "SELECT COUNT(*) FROM control_runtime_logs logs WHERE NOT " + AUDIT_PREDICATE
            + (" AND logs.run_id NOT IN :protected_runs" if protected_runs else "")
        )
        if protected_runs:
            count_statement = count_statement.bindparams(bindparam("protected_runs", expanding=True))
        pending = int(connection.execute(count_statement, {"protected_runs": protected_runs}).scalar_one())
        connection.commit()
        print(
            json.dumps(
                {
                    "pending": pending,
                    "selectedCandidates": selected_candidates,
                    "protectedRuns": protected_runs,
                    "dryRun": args.dry_run,
                }
            )
        )
        if args.dry_run:
            return 0

        while True:
            statement = text(
                """
                WITH victims AS (
                    SELECT logs.id
                    FROM control_runtime_logs logs
                    WHERE NOT """
                + AUDIT_PREDICATE
                + (" AND logs.run_id NOT IN :protected_runs" if protected_runs else "")
                + """
                    ORDER BY id ASC
                    LIMIT :batch_size
                )
                DELETE FROM control_runtime_logs logs
                USING victims
                WHERE logs.id = victims.id
                """
            )
            if protected_runs:
                statement = statement.bindparams(bindparam("protected_runs", expanding=True))
            with connection.begin():
                result = connection.execute(
                    statement,
                    {"batch_size": max(100, args.batch_size), "protected_runs": protected_runs},
                )
                batch_deleted = max(0, int(result.rowcount or 0))
            deleted += batch_deleted
            batches += 1
            if batch_deleted == 0 or (args.max_batches and batches >= args.max_batches):
                break
            if batches % 20 == 0:
                print(json.dumps({"batches": batches, "deleted": deleted, "elapsedS": round(time.time() - started, 1)}))
            time.sleep(max(0, args.sleep_ms) / 1000.0)

    if args.vacuum:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(
                text("SET maintenance_work_mem = '%dMB'" % max(4, min(64, args.maintenance_work_mem_mb)))
            )
            connection.execute(text("SET max_parallel_maintenance_workers = 0"))
            connection.execute(text("VACUUM (ANALYZE) control_runtime_logs"))
    if args.reindex:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(
                text("SET maintenance_work_mem = '%dMB'" % max(4, min(64, args.maintenance_work_mem_mb)))
            )
            connection.execute(text("SET max_parallel_maintenance_workers = 0"))
            connection.execute(text("REINDEX TABLE CONCURRENTLY control_runtime_logs"))
    print(
        json.dumps(
            {
                "batches": batches,
                "deleted": deleted,
                "elapsedS": round(time.time() - started, 1),
                "vacuum": args.vacuum,
                "reindex": args.reindex,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
