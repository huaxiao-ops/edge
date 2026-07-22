from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


_CONFLICT_KEYS = {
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
    "perception_stream_runs": ("run_id",),
}


def _replace_qmark_placeholders(statement: str) -> str:
    output: list[str] = []
    quote = ""
    index = 0
    while index < len(statement):
        char = statement[index]
        if quote:
            if char == "%":
                output.append("%%")
            else:
                output.append(char)
            if char == quote:
                if index + 1 < len(statement) and statement[index + 1] == quote:
                    output.append(statement[index + 1])
                    index += 1
                else:
                    quote = ""
        elif char in {"'", '"'}:
            quote = char
            output.append(char)
        elif char == "?":
            output.append("%s")
        elif char == "%":
            # psycopg treats every percent sign as part of its placeholder
            # syntax, including signs inside SQL string literals.
            output.append("%%")
        else:
            output.append(char)
        index += 1
    return "".join(output)


def _rewrite_insert_or_replace(statement: str) -> str:
    match = re.search(
        r"\bINSERT\s+OR\s+REPLACE\s+INTO\s+([a-zA-Z0-9_]+)\s*\(([^)]+)\)",
        statement,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return statement
    table = match.group(1).lower()
    conflict_keys = _CONFLICT_KEYS.get(table)
    if not conflict_keys:
        raise RuntimeError("PostgreSQL upsert 未声明冲突键：%s" % table)
    columns = [item.strip() for item in match.group(2).split(",") if item.strip()]
    updates = [
        "%s = EXCLUDED.%s" % (column, column)
        for column in columns
        if column.lower() not in conflict_keys and column.lower() != "created_at"
    ]
    rewritten = re.sub(
        r"\bINSERT\s+OR\s+REPLACE\s+INTO\b",
        "INSERT INTO",
        statement,
        count=1,
        flags=re.IGNORECASE,
    ).rstrip().rstrip(";")
    action = " DO UPDATE SET %s" % ", ".join(updates) if updates else " DO NOTHING"
    return "%s ON CONFLICT(%s)%s" % (rewritten, ", ".join(conflict_keys), action)


def _split_sql_script(script: str) -> list[str]:
    statements: list[str] = []
    buffer: list[str] = []
    quote = ""
    dollar_quote = False
    index = 0
    while index < len(script):
        char = script[index]
        pair = script[index : index + 2]
        if not quote and pair == "$$":
            dollar_quote = not dollar_quote
            buffer.append(pair)
            index += 2
            continue
        if not dollar_quote:
            if quote:
                buffer.append(char)
                if char == quote:
                    if index + 1 < len(script) and script[index + 1] == quote:
                        buffer.append(script[index + 1])
                        index += 1
                    else:
                        quote = ""
                index += 1
                continue
            if char in {"'", '"'}:
                quote = char
                buffer.append(char)
                index += 1
                continue
            if char == ";":
                statement = "".join(buffer).strip()
                if statement:
                    statements.append(statement)
                buffer = []
                index += 1
                continue
        buffer.append(char)
        index += 1
    statement = "".join(buffer).strip()
    if statement:
        statements.append(statement)
    return statements


class DatabaseRow(Mapping):
    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        self._columns = tuple(columns)
        self._values = tuple(self._normalize(value) for value in values)
        self._mapping = dict(zip(self._columns, self._values))

    @staticmethod
    def _normalize(value: Any) -> Any:
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        return value

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return self._mapping[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._columns)

    def __len__(self) -> int:
        return len(self._columns)

    def keys(self):
        return self._mapping.keys()

    def get(self, key: str, default: Any = None) -> Any:
        return self._mapping.get(key, default)


class DatabaseResult:
    def __init__(self, cursor: Any) -> None:
        self.cursor = cursor
        self.columns = tuple(item[0] for item in (cursor.description or ()))

    @property
    def rowcount(self) -> int:
        return int(self.cursor.rowcount or 0)

    def fetchone(self) -> Optional[DatabaseRow]:
        row = self.cursor.fetchone()
        return DatabaseRow(self.columns, row) if row is not None else None

    def fetchall(self) -> list[DatabaseRow]:
        return [DatabaseRow(self.columns, row) for row in self.cursor.fetchall()]

    def __iter__(self) -> Iterator[DatabaseRow]:
        while True:
            row = self.fetchone()
            if row is None:
                return
            yield row


class DatabaseConnection:
    def __init__(self, raw: Any, backend: str) -> None:
        self.raw = raw
        self.backend = backend
        self.closed = False

    def execute(self, statement: str, parameters: Sequence[Any] = ()) -> DatabaseResult:
        cursor = self.raw.cursor()
        sql = statement
        if self.backend == "postgresql":
            sql = _rewrite_insert_or_replace(sql)
            sql = _replace_qmark_placeholders(sql)
            sql = re.sub(r"\bpayload_json\s+LIKE\b", "payload_json::text LIKE", sql)
        cursor.execute(sql, tuple(parameters or ()))
        return DatabaseResult(cursor)

    def executemany(self, statement: str, rows: Sequence[Sequence[Any]]) -> DatabaseResult:
        cursor = self.raw.cursor()
        sql = statement
        if self.backend == "postgresql":
            sql = _replace_qmark_placeholders(_rewrite_insert_or_replace(sql))
        cursor.executemany(sql, [tuple(row) for row in rows])
        return DatabaseResult(cursor)

    def executescript(self, script: str) -> None:
        if self.backend == "sqlite":
            self.raw.executescript(script)
            return
        cursor = self.raw.cursor()
        for statement in _split_sql_script(script):
            cursor.execute(statement)

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
        self.raw.rollback()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.raw.close()

    def __enter__(self) -> "DatabaseConnection":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        finally:
            self.close()


class PlatformDatabase:
    def __init__(self, sqlite_path: Path, database_url: str = "") -> None:
        self.sqlite_path = Path(sqlite_path)
        self.database_url = str(database_url or "").strip()
        self.backend = "postgresql" if self.database_url.startswith(("postgresql://", "postgresql+")) else "sqlite"
        self.engine: Optional[Engine] = None
        self._partition_lock = threading.RLock()
        self._known_partitions: set[str] = set()
        if self.backend == "postgresql":
            pool_size = max(2, int(os.getenv("CLAWTLC_DB_POOL_SIZE", "10") or 10))
            max_overflow = max(0, int(os.getenv("CLAWTLC_DB_MAX_OVERFLOW", "20") or 20))
            self.engine = create_engine(
                self.database_url,
                pool_pre_ping=True,
                pool_recycle=1800,
                pool_size=pool_size,
                max_overflow=max_overflow,
            )
        else:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> DatabaseConnection:
        if self.backend == "postgresql":
            if self.engine is None:
                raise RuntimeError("PostgreSQL engine 未初始化。")
            raw = self.engine.raw_connection()
            return DatabaseConnection(raw, self.backend)
        raw = sqlite3.connect(str(self.sqlite_path), timeout=30.0)
        raw.execute("PRAGMA foreign_keys = ON")
        raw.execute("PRAGMA busy_timeout = 30000")
        return DatabaseConnection(raw, self.backend)

    def health(self) -> dict[str, Any]:
        started = time.monotonic()
        try:
            with self.connect() as conn:
                conn.execute("SELECT 1").fetchone()
            latency_ms = round((time.monotonic() - started) * 1000, 3)
            pool = self.engine.pool.status() if self.engine is not None else "sqlite"
            return {
                "ok": True,
                "backend": self.backend,
                "latencyMs": latency_ms,
                "pool": pool,
            }
        except Exception as exc:
            return {
                "ok": False,
                "backend": self.backend,
                "latencyMs": round((time.monotonic() - started) * 1000, 3),
                "error": str(exc),
            }

    def table_columns(self, table: str) -> set[str]:
        safe_table = re.sub(r"[^a-zA-Z0-9_]", "", table)
        with self.connect() as conn:
            if self.backend == "sqlite":
                return {str(row["name"]) for row in conn.execute("PRAGMA table_info(%s)" % safe_table)}
            return {
                str(row["column_name"])
                for row in conn.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = ?
                    """,
                    (safe_table,),
                )
            }

    def ensure_vehicle_history_partition(self, created_at_ms: int) -> None:
        self._ensure_hour_partition("vehicle_state_history", created_at_ms)

    def ensure_perception_history_partitions(self, created_at_ms: int) -> None:
        for table in ("perceived_lane_state", "perceived_event", "perceived_signal_state"):
            self._ensure_hour_partition(table, created_at_ms)

    def ensure_control_diagnostic_partition(self, created_at_ms: int) -> None:
        self._ensure_hour_partition("control_runtime_diagnostics", created_at_ms)

    def ensure_control_checkpoint_partition(self, created_at_ms: int) -> None:
        self._ensure_hour_partition("control_checkpoint_samples", created_at_ms)

    def _ensure_hour_partition(self, table: str, created_at_ms: int) -> None:
        if self.backend != "postgresql":
            return
        safe_table = re.sub(r"[^a-zA-Z0-9_]", "", table)
        hour_ms = 3_600_000
        start_ms = int(created_at_ms // hour_ms * hour_ms)
        end_ms = start_ms + hour_ms
        suffix = time.strftime("%Y%m%d%H", time.gmtime(start_ms / 1000.0))
        name = "%s_%s" % (safe_table, suffix)
        with self._partition_lock:
            if name in self._known_partitions:
                return
            with self.connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS %s
                    PARTITION OF %s
                    FOR VALUES FROM (%s) TO (%s)
                    """
                    % (name, safe_table, start_ms, end_ms)
                )
            self._known_partitions.add(name)

    def drop_vehicle_history_before(self, cutoff_ms: int) -> list[str]:
        return self.drop_history_partitions_before(
            cutoff_ms,
            (
                "vehicle_state_history",
                "perceived_lane_state",
                "perceived_event",
                "perceived_signal_state",
            ),
        )

    def drop_history_partitions_before(
        self,
        cutoff_ms: int,
        tables: Sequence[str],
    ) -> list[str]:
        if self.backend != "postgresql":
            return []
        dropped: list[str] = []
        safe_tables = tuple(re.sub(r"[^a-zA-Z0-9_]", "", table) for table in tables)
        placeholders = ", ".join("?" for _table in safe_tables)
        with self._partition_lock, self.connect() as conn:
            conn.execute("SET LOCAL lock_timeout = '1000ms'")
            conn.execute("SET LOCAL statement_timeout = '5000ms'")
            rows = conn.execute(
                """
                SELECT parent.relname AS parent_name,
                       child.relname AS partition_name,
                       pg_get_expr(child.relpartbound, child.oid) AS partition_bound
                FROM pg_inherits
                JOIN pg_class parent ON pg_inherits.inhparent = parent.oid
                JOIN pg_class child ON pg_inherits.inhrelid = child.oid
                WHERE parent.relname IN (%s)
                """ % placeholders,
                safe_tables,
            ).fetchall()
            for row in rows:
                name = str(row["partition_name"])
                match = re.search(r"TO \('([0-9]+)'\)", str(row["partition_bound"]))
                if not match or int(match.group(1)) > int(cutoff_ms):
                    continue
                conn.execute("DROP TABLE IF EXISTS %s" % name)
                dropped.append(name)
                self._known_partitions.discard(name)
        return dropped
