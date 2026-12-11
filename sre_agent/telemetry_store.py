"""SQLite-backed synthetic telemetry, exposed through scoped read-only queries."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .telemetry import MAX_RECORDS_PER_TOOL, TelemetryBatch, TelemetryRecord


TABLES = {"log": "logs", "metric": "metrics", "trace": "traces", "deployment": "deployments"}


def _create_tables(connection):
    for table in TABLES.values():
        connection.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
            id TEXT PRIMARY KEY, app TEXT NOT NULL, incident TEXT NOT NULL,
            service TEXT NOT NULL, timestamp TEXT NOT NULL, source TEXT NOT NULL,
            message TEXT NOT NULL, level TEXT NOT NULL, trace_id TEXT,
            duration_ms REAL, metric TEXT, value REAL, unit TEXT
        )""")
        connection.execute(f"""CREATE INDEX IF NOT EXISTS {table}_scope
            ON {table}(app, incident, service, timestamp)""")


def _insert(connection, records):
    for row in records:
        data = row.model_dump(exclude={"kind"})
        data["timestamp"] = row.timestamp.astimezone(timezone.utc).isoformat()
        columns = ", ".join(data)
        placeholders = ", ".join("?" for _ in data)
        connection.execute(
            f"INSERT INTO {TABLES[row.kind]} ({columns}) VALUES ({placeholders})",
            list(data.values()),
        )


def seed_database(path, replays):
    """Rebuild only the four owned tables in the generated demo database."""
    connection = sqlite3.connect(path)
    try:
        with connection:
            _create_tables(connection)
            for table in TABLES.values():
                connection.execute(f"DELETE FROM {table}")
            for replay in replays:
                _insert(connection, replay.telemetry)
    finally:
        connection.close()


class TelemetryStore:
    def __init__(self, path=None, replay=None):
        if path is not None:
            self.connection = sqlite3.connect(
                Path(path).resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False,
            )
        elif replay is not None:
            self.connection = sqlite3.connect(":memory:", check_same_thread=False)
            _create_tables(self.connection)
            _insert(self.connection, replay.telemetry)
            self.connection.commit()
        else:
            raise ValueError("a telemetry database or replay is required")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA query_only = ON")

    def close(self):
        self.connection.close()

    def query(self, kind, app, incident, services, start, end):
        if kind not in TABLES or not services:
            raise ValueError("unknown telemetry kind or empty service scope")
        start_time, end_time = datetime.fromisoformat(start), datetime.fromisoformat(end)
        if start_time.tzinfo is None or end_time.tzinfo is None or start_time >= end_time:
            raise ValueError("invalid telemetry query window")
        parameters = [
            app, incident, *services,
            start_time.astimezone(timezone.utc).isoformat(),
            end_time.astimezone(timezone.utc).isoformat(),
        ]
        service_slots = ", ".join("?" for _ in services)
        where = f"app = ? AND incident = ? AND service IN ({service_slots}) AND timestamp >= ? AND timestamp < ?"
        table = TABLES[kind]
        total = self.connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {where}", parameters,
        ).fetchone()[0]
        rows = self.connection.execute(
            f"SELECT id, app, incident, service, timestamp, source, message, level, "
            f"trace_id, duration_ms, metric, value, unit FROM {table} "
            f"WHERE {where} ORDER BY timestamp, id LIMIT ?", parameters + [MAX_RECORDS_PER_TOOL],
        ).fetchall()
        records = [TelemetryRecord.model_validate_json(json.dumps(dict(row) | {"kind": kind})) for row in rows]
        return TelemetryBatch(records=records, total=total).model_dump(mode="json")
