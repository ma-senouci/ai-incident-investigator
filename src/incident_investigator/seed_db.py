from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from incident_investigator.config import get_config
from incident_investigator.database import DatabaseManager
from incident_investigator.scenarios import ALERT_PAYLOADS

type ApplicationLogRow = tuple[str, str, str, str, str, str, str]
type DatabaseLogRow = tuple[str, str, float, str, str | None, str]
type SystemMetricRow = tuple[str, str, str, float, str]

SCHEMA_SQL = """
DROP TABLE IF EXISTS application_logs;
DROP TABLE IF EXISTS database_logs;
DROP TABLE IF EXISTS system_metrics;

CREATE TABLE application_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    severity TEXT NOT NULL,
    service TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    message TEXT NOT NULL,
    request_id TEXT NOT NULL
);

CREATE INDEX idx_application_logs_scenario_timestamp
    ON application_logs (scenario_id, timestamp);

CREATE TABLE database_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    duration_ms REAL NOT NULL,
    query_description TEXT NOT NULL,
    error_details TEXT,
    correlation_id TEXT NOT NULL
);

CREATE INDEX idx_database_logs_scenario_timestamp
    ON database_logs (scenario_id, timestamp);

CREATE TABLE system_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scenario_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    value REAL NOT NULL,
    host TEXT NOT NULL
);

CREATE INDEX idx_system_metrics_scenario_timestamp
    ON system_metrics (scenario_id, timestamp);
"""

_INSERT_APPLICATION_LOG_SQL = (
    "INSERT INTO application_logs "
    "(scenario_id, timestamp, severity, service, endpoint, message, request_id) "
    "VALUES (?, ?, ?, ?, ?, ?, ?)"
)
_INSERT_DATABASE_LOG_SQL = (
    "INSERT INTO database_logs "
    "(scenario_id, timestamp, duration_ms, query_description, error_details, correlation_id) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)
_INSERT_SYSTEM_METRIC_SQL = (
    "INSERT INTO system_metrics (scenario_id, timestamp, metric_name, value, host) VALUES (?, ?, ?, ?, ?)"
)


@dataclass(frozen=True)
class _ScenarioDataset:
    application_logs: list[ApplicationLogRow]
    database_logs: list[DatabaseLogRow]
    system_metrics: list[SystemMetricRow]


def _parse_utc(timestamp: str) -> datetime:
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone(timezone.utc)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _offset_ts(anchor: datetime, *, minutes: int = 0, seconds: int = 0) -> str:
    return _format_utc(anchor + timedelta(minutes=minutes, seconds=seconds))


def _build_db_connection_dataset() -> _ScenarioDataset:
    scenario_id = "db_connection"
    triggered_at = _parse_utc(ALERT_PAYLOADS[scenario_id]["triggered_at"])

    app_logs: list[ApplicationLogRow] = []
    db_logs: list[DatabaseLogRow] = []
    metrics: list[SystemMetricRow] = []

    baseline_steps = [
        (-30, "user-service", "/api/users", "SELECT id, email FROM users WHERE id = ?", 22.4),
        (-26, "order-service", "/api/orders", "SELECT id, status FROM orders WHERE user_id = ?", 28.1),
        (-22, "payment-service", "/api/payments", "SELECT id, amount FROM payments WHERE order_id = ?", 19.6),
        (-18, "user-service", "/api/users/profile", "SELECT bio, avatar FROM profiles WHERE user_id = ?", 24.8),
        (
            -14,
            "order-service",
            "/api/orders/recent",
            "SELECT id, created_at FROM orders ORDER BY created_at DESC",
            34.2,
        ),
        (-11, "payment-service", "/api/payments/status", "SELECT status FROM payments WHERE id = ?", 21.0),
    ]
    for idx, (offset_min, service, endpoint, query_desc, duration_ms) in enumerate(baseline_steps, start=1):
        ts = _offset_ts(triggered_at, minutes=offset_min)
        req_id = f"req-dbc-base-{idx:03d}"
        app_logs.append(
            (
                scenario_id,
                ts,
                "INFO",
                service,
                endpoint,
                f"Handled {endpoint} successfully in {duration_ms:.1f}ms",
                req_id,
            )
        )
        db_logs.append((scenario_id, ts, duration_ms, query_desc, None, req_id))

    # Credential rotation onset at triggered_at - 10 minutes (14:20:00Z).
    rotation_ts = _offset_ts(triggered_at, minutes=-10)
    rotation_corr = "req-dbc-rot-001"
    app_logs.append(
        (
            scenario_id,
            rotation_ts,
            "WARNING",
            "user-service",
            "/internal/credentials/rotate",
            "Credential rotation timestamp: rotated database credentials for user 'app_service' on port 5432",
            rotation_corr,
        )
    )
    db_logs.append(
        (
            scenario_id,
            rotation_ts,
            115.0,
            "ALTER ROLE app_service WITH PASSWORD '***' -- credential rotation",
            "Password rotated for user 'app_service'; legacy connection strings now invalid",
            rotation_corr,
        )
    )

    failure_events = [
        (
            -9,
            -45,
            "WARNING",
            "user-service",
            "/api/users",
            "Database auth retry: Authentication failed for user 'app_service' against db-primary:5432",
            "CONNECT host=db-primary port=5432 user=app_service",
            "Authentication failed for user 'app_service' (SQLSTATE 28P01)",
            18.5,
        ),
        (
            -9,
            0,
            "ERROR",
            "order-service",
            "/api/orders",
            "Database connection failed: Authentication failed for user 'app_service'",
            "SELECT id, status FROM orders WHERE user_id = ?",
            "Authentication failed for user 'app_service'",
            12.3,
        ),
        (
            -8,
            0,
            "ERROR",
            "payment-service",
            "/api/payments",
            "Database pool exhausted after auth rejections: Connection refused on port 5432",
            "INSERT INTO payments (order_id, amount) VALUES (?, ?)",
            "Connection refused on port 5432 (pg_hba / max auth failures)",
            8.7,
        ),
        (
            -7,
            0,
            "ERROR",
            "user-service",
            "/api/users",
            "Authentication failed for user 'app_service'; unable to acquire connection on port 5432",
            "SELECT id, email FROM users WHERE id = ?",
            "Authentication failed for user 'app_service'",
            11.2,
        ),
        (
            -6,
            0,
            "WARNING",
            "order-service",
            "/api/orders",
            "Circuit breaker half-open: Connection refused on port 5432",
            "CONNECT host=db-primary port=5432 user=app_service",
            "Connection refused on port 5432",
            6.4,
        ),
        (
            -5,
            0,
            "ERROR",
            "payment-service",
            "/api/payments",
            "Checkout failed: Authentication failed for user 'app_service'",
            "UPDATE payments SET status = ? WHERE id = ?",
            "Authentication failed for user 'app_service'",
            14.0,
        ),
        (
            -3,
            -30,
            "ERROR",
            "user-service",
            "/api/users/login",
            "Login failed: Connection refused on port 5432 after credential rotation",
            "SELECT password_hash FROM users WHERE email = ?",
            "Connection refused on port 5432",
            9.5,
        ),
        (
            -2,
            0,
            "ERROR",
            "order-service",
            "/api/orders",
            "Order lookup aborted: Authentication failed for user 'app_service'",
            "SELECT id, total FROM orders WHERE id = ?",
            "Authentication failed for user 'app_service'",
            13.1,
        ),
        (
            0,
            0,
            "ERROR",
            "payment-service",
            "/api/payments",
            "Alert window failure: Authentication failed for user 'app_service'; Connection refused on port 5432",
            "CONNECT host=db-primary port=5432 user=app_service",
            "Authentication failed for user 'app_service'; Connection refused on port 5432",
            10.8,
        ),
    ]
    for idx, (
        offset_min,
        offset_sec,
        severity,
        service,
        endpoint,
        message,
        query_desc,
        err_detail,
        duration_ms,
    ) in enumerate(failure_events, start=1):
        ts = _offset_ts(triggered_at, minutes=offset_min, seconds=offset_sec)
        req_id = f"req-dbc-err-{idx:03d}"
        app_logs.append((scenario_id, ts, severity, service, endpoint, message, req_id))
        db_logs.append((scenario_id, ts, duration_ms, query_desc, err_detail, req_id))

    metric_points = [
        (-30, 24.5, 45.2, 22.0, 52.0),
        (-25, 25.1, 45.4, 22.4, 52.1),
        (-20, 24.8, 45.3, 21.8, 52.3),
        (-15, 25.4, 45.5, 22.1, 52.2),
        (-10, 26.2, 45.8, 21.5, 52.0),
        (-5, 27.0, 46.0, 20.8, 51.9),
        (0, 26.5, 45.9, 20.4, 51.8),
    ]
    for offset_min, app_cpu, app_mem, db_cpu, db_mem in metric_points:
        ts = _offset_ts(triggered_at, minutes=offset_min)
        metrics.extend(
            [
                (scenario_id, ts, "cpu", app_cpu, "app-host-1"),
                (scenario_id, ts, "memory", app_mem, "app-host-1"),
                (scenario_id, ts, "cpu", db_cpu, "db-host-1"),
                (scenario_id, ts, "memory", db_mem, "db-host-1"),
            ]
        )

    return _ScenarioDataset(application_logs=app_logs, database_logs=db_logs, system_metrics=metrics)


def _build_api_latency_dataset() -> _ScenarioDataset:
    scenario_id = "api_latency"
    triggered_at = _parse_utc(ALERT_PAYLOADS[scenario_id]["triggered_at"])

    app_logs: list[ApplicationLogRow] = []
    db_logs: list[DatabaseLogRow] = []
    metrics: list[SystemMetricRow] = []

    baseline_steps = [
        (-45, "api-gateway", "/api/users", "SELECT id, email, name FROM users WHERE id = ?", 18.2, 135.0),
        (-41, "user-service", "/api/users", "SELECT id, role FROM users WHERE org_id = ?", 24.5, 160.0),
        (-37, "api-gateway", "/api/orders", "SELECT id, total FROM orders WHERE id = ?", 21.0, 148.0),
        (-33, "user-service", "/api/users", "SELECT id, status FROM users WHERE id = ?", 19.4, 142.0),
        (-31, "api-gateway", "/api/orders", "SELECT id, status FROM orders WHERE user_id = ?", 32.8, 195.0),
    ]
    for idx, (offset_min, service, endpoint, query_desc, db_ms, api_ms) in enumerate(baseline_steps, start=1):
        ts = _offset_ts(triggered_at, minutes=offset_min)
        req_id = f"req-api-base-{idx:03d}"
        app_logs.append(
            (
                scenario_id,
                ts,
                "INFO",
                service,
                endpoint,
                f"GET {endpoint} completed with 200 OK in {api_ms:.0f}ms",
                req_id,
            )
        )
        db_logs.append((scenario_id, ts, db_ms, query_desc, None, req_id))

    slow_events = [
        (
            -30,
            "WARNING",
            "user-service",
            "/api/users",
            5420.0,
            5680.0,
            "SELECT * FROM users WHERE email = ? -- Seq Scan on users",
            "Slow query warning (>5000ms): sequential scan due to missing index on column 'email'",
        ),
        (
            -26,
            "WARNING",
            "api-gateway",
            "/api/users",
            6380.5,
            6610.0,
            "SELECT * FROM users WHERE email = ? -- Seq Scan on users",
            "Slow query (>5000ms): missing index on frequently queried column 'email'",
        ),
        (
            -22,
            "ERROR",
            "api-gateway",
            "/api/orders",
            7150.0,
            7490.0,
            "SELECT * FROM orders WHERE customer_email = ? -- Full Table Scan",
            "Query duration exceeded 5000ms: missing index on column 'customer_email'",
        ),
        (
            -18,
            "ERROR",
            "user-service",
            "/api/users",
            8490.0,
            8720.0,
            "SELECT id, email, profile FROM users WHERE email = ? -- Seq Scan on users",
            "Slow query (>5000ms): missing index on frequently queried column 'email'",
        ),
        (
            -14,
            "ERROR",
            "api-gateway",
            "/api/users",
            9120.0,
            9410.0,
            "SELECT * FROM users WHERE external_ref = ? -- Seq Scan on users",
            "Slow query (>5000ms): missing index on frequently queried column 'external_ref'",
        ),
        (
            -10,
            "ERROR",
            "api-gateway",
            "/api/orders",
            10450.0,
            10820.0,
            "SELECT o.* FROM orders o JOIN users u ON o.user_id = u.id WHERE u.email = ?",
            "Slow query (>5000ms): full table scan; missing index on 'users.email'",
        ),
        (
            -6,
            "ERROR",
            "user-service",
            "/api/users",
            11800.0,
            12150.0,
            "SELECT * FROM users WHERE email = ? -- Seq Scan on users",
            "Slow query (>5000ms): missing index on column 'email'",
        ),
        (
            -3,
            "ERROR",
            "api-gateway",
            "/api/orders",
            13400.0,
            13850.0,
            "SELECT * FROM orders WHERE customer_email = ? -- Seq Scan on orders",
            "Slow query (>5000ms): missing index on column 'customer_email'",
        ),
        (
            0,
            "ERROR",
            "api-gateway",
            "/api/users",
            14800.0,
            15020.0,
            "SELECT * FROM users WHERE email = ? -- Seq Scan on users (1.2M rows)",
            "Slow query (>5000ms): missing index on frequently queried column 'email'",
        ),
    ]
    for idx, (offset_min, severity, service, endpoint, db_ms, api_ms, query_desc, err_detail) in enumerate(
        slow_events, start=1
    ):
        ts = _offset_ts(triggered_at, minutes=offset_min)
        req_id = f"req-api-slow-{idx:03d}"
        app_logs.append(
            (
                scenario_id,
                ts,
                severity,
                service,
                endpoint,
                (
                    f"High API response latency on {endpoint}: response_time={api_ms:.0f}ms "
                    f"correlated with slow DB query ({db_ms:.0f}ms)"
                ),
                req_id,
            )
        )
        db_logs.append((scenario_id, ts, db_ms, query_desc, err_detail, req_id))

    metric_points = [
        (-45, 31.2, 48.5, 34.0, 50.2),
        (-35, 32.0, 48.8, 35.4, 50.6),
        (-25, 33.4, 49.1, 36.2, 51.0),
        (-15, 33.8, 49.3, 36.8, 51.2),
        (-5, 34.1, 49.5, 37.1, 51.4),
        (0, 34.0, 49.4, 37.0, 51.3),
    ]
    for offset_min, api_cpu, api_mem, db_cpu, db_mem in metric_points:
        ts = _offset_ts(triggered_at, minutes=offset_min)
        metrics.extend(
            [
                (scenario_id, ts, "cpu", api_cpu, "api-host-1"),
                (scenario_id, ts, "memory", api_mem, "api-host-1"),
                (scenario_id, ts, "cpu", db_cpu, "db-host-1"),
                (scenario_id, ts, "memory", db_mem, "db-host-1"),
            ]
        )

    return _ScenarioDataset(application_logs=app_logs, database_logs=db_logs, system_metrics=metrics)


def _build_memory_leak_dataset() -> _ScenarioDataset:
    scenario_id = "memory_leak"
    triggered_at = _parse_utc(ALERT_PAYLOADS[scenario_id]["triggered_at"])

    app_logs: list[ApplicationLogRow] = []
    db_logs: list[DatabaseLogRow] = []
    metrics: list[SystemMetricRow] = []

    # 2-hour ramp from 16:45Z (-120 min) to 18:45Z (0 min) every 10 minutes.
    ramp_points = [
        (-120, 20.0, 24.0, 42.0),
        (-110, 25.5, 24.3, 41.8),
        (-100, 31.0, 23.9, 42.2),
        (-90, 37.0, 24.5, 42.0),
        (-80, 43.5, 24.1, 41.9),
        (-70, 50.0, 24.6, 42.1),
        (-60, 56.5, 24.2, 42.0),
        (-50, 63.0, 24.8, 41.8),
        (-40, 70.5, 24.4, 42.2),
        (-30, 78.0, 24.7, 42.0),
        (-20, 85.5, 25.0, 41.9),
        (-10, 92.0, 24.6, 42.1),
        (0, 97.0, 24.5, 42.0),
    ]
    for idx, (offset_min, mem_pct, cpu_pct, req_rate) in enumerate(ramp_points, start=1):
        ts = _offset_ts(triggered_at, minutes=offset_min)
        req_id = f"req-mem-job-{idx:03d}"
        metrics.extend(
            [
                (scenario_id, ts, "memory", mem_pct, "worker-3"),
                (scenario_id, ts, "cpu", cpu_pct, "worker-3"),
                (scenario_id, ts, "request_rate", req_rate, "worker-3"),
            ]
        )
        app_logs.append(
            (
                scenario_id,
                ts,
                "INFO",
                "worker-service",
                "/jobs/process",
                (
                    f"Processed scheduled job batch at steady request volume ({req_rate:.1f} req/s); "
                    f"heap_used={mem_pct:.1f}%"
                ),
                req_id,
            )
        )
        if idx % 2 == 1:
            db_logs.append(
                (
                    scenario_id,
                    ts,
                    16.0 + (idx % 5) * 2.1,
                    "SELECT id, payload FROM job_queue WHERE status = 'pending' LIMIT 50",
                    None,
                    req_id,
                )
            )

    warning_events = [
        (-22, "WARNING", "worker-3 memory usage reached 84.0% without corresponding request volume increase"),
        (-12, "WARNING", "worker-3 memory usage reached 90.5%; GC unable to reclaim retained worker-service buffers"),
    ]
    for idx, (offset_min, severity, msg) in enumerate(warning_events, start=1):
        app_logs.append(
            (
                scenario_id,
                _offset_ts(triggered_at, minutes=offset_min),
                severity,
                "worker-service",
                "/internal/health",
                msg,
                f"req-mem-warn-{idx:03d}",
            )
        )

    oom_events = [
        (-17, 14821),
        (-7, 15104),
        (-1, 15492),
    ]
    for idx, (offset_min, pid) in enumerate(oom_events, start=1):
        app_logs.append(
            (
                scenario_id,
                _offset_ts(triggered_at, minutes=offset_min),
                "ERROR",
                "worker-service",
                "/jobs/process",
                (
                    f"OOM killer terminated the application process worker-service on host worker-3 "
                    f"(pid={pid}, exit_code=137)"
                ),
                f"req-mem-oom-{idx:03d}",
            )
        )

    app_logs.sort(key=lambda row: row[1])
    return _ScenarioDataset(application_logs=app_logs, database_logs=db_logs, system_metrics=metrics)


def _build_all_datasets() -> _ScenarioDataset:
    builders = (
        _build_db_connection_dataset,
        _build_api_latency_dataset,
        _build_memory_leak_dataset,
    )
    app_logs: list[ApplicationLogRow] = []
    db_logs: list[DatabaseLogRow] = []
    metrics: list[SystemMetricRow] = []
    for builder in builders:
        dataset = builder()
        app_logs.extend(dataset.application_logs)
        db_logs.extend(dataset.database_logs)
        metrics.extend(dataset.system_metrics)
    return _ScenarioDataset(application_logs=app_logs, database_logs=db_logs, system_metrics=metrics)


def seed_with_manager(db: DatabaseManager) -> dict[str, int]:
    """Reset schema tables and populate deterministic scenario datasets using an active DatabaseManager."""
    dataset = _build_all_datasets()
    db.execute_script(SCHEMA_SQL)
    conn = db.connection
    conn.executemany(_INSERT_APPLICATION_LOG_SQL, dataset.application_logs)
    conn.executemany(_INSERT_DATABASE_LOG_SQL, dataset.database_logs)
    conn.executemany(_INSERT_SYSTEM_METRIC_SQL, dataset.system_metrics)
    conn.commit()
    return {
        "application_logs": len(dataset.application_logs),
        "database_logs": len(dataset.database_logs),
        "system_metrics": len(dataset.system_metrics),
    }


def seed_database(db_path: str | None = None) -> Path:
    """Create or atomically replace the SQLite database at db_path with deterministic incident data."""
    raw_path = db_path if db_path is not None else get_config().incident_db_path
    cleaned_path = raw_path.strip()
    if not cleaned_path or cleaned_path == ":memory:":
        raise ValueError(f"Invalid file-backed database path: {raw_path!r}")

    target_path = Path(raw_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        dir=target_path.parent,
        prefix=f".{target_path.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    fd_closed = False

    try:
        os.close(fd)
        fd_closed = True
        with DatabaseManager(str(tmp_path)) as db:
            seed_with_manager(db)
        os.replace(tmp_path, target_path)
        for suffix in ("-wal", "-shm", "-journal"):
            Path(f"{target_path}{suffix}").unlink(missing_ok=True)
    except BaseException:
        if not fd_closed:
            os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise

    return target_path
