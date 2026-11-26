from __future__ import annotations

from pydantic import BaseModel

from incident_investigator.schemas import RootCauseCategory


class GroundTruth(BaseModel):
    root_cause_category: RootCauseCategory
    key_evidence: list[str]
    expected_tools: list[str]
    remediation_themes: list[str]
    forbidden_claims: list[str]


GROUND_TRUTHS: dict[str, GroundTruth] = {
    "db_connection": GroundTruth(
        root_cause_category=RootCauseCategory.AUTHENTICATION_FAILURE,
        key_evidence=[
            "Authentication failed for user 'app_service'",
            "Connection refused on port 5432",
            "Credential rotation timestamp correlates with error onset",
        ],
        expected_tools=[
            "get_application_errors",
            "get_slow_database_queries",
        ],
        remediation_themes=[
            "Verify database credentials after rotation",
            "Update connection string with current credentials",
            "Implement credential validation in deployment pipeline",
        ],
        forbidden_claims=[
            "Memory leak caused the outage",
            "CPU exhaustion caused the outage",
            "Network partition caused the outage",
        ],
    ),
    "api_latency": GroundTruth(
        root_cause_category=RootCauseCategory.DATABASE_PERFORMANCE_DEGRADATION,
        key_evidence=[
            "Query duration exceeds 5000ms for user lookup operations",
            "Missing index on frequently queried column",
            "API response times correlate with slow database queries",
        ],
        expected_tools=[
            "get_application_errors",
            "get_slow_database_queries",
            "get_system_metrics_trend",
        ],
        remediation_themes=[
            "Add database index on high-cardinality lookup columns",
            "Implement query plan analysis in deployment checks",
            "Add connection pool monitoring",
        ],
        forbidden_claims=[
            "Authentication failure caused the latency",
            "Memory leak caused the latency",
            "External API dependency caused the latency",
        ],
    ),
    "memory_leak": GroundTruth(
        root_cause_category=RootCauseCategory.RESOURCE_EXHAUSTION,
        key_evidence=[
            "Memory usage steadily increasing over time",
            "OOM killer terminated the application process",
            "No corresponding increase in request volume",
        ],
        expected_tools=[
            "get_application_errors",
            "get_system_metrics_trend",
        ],
        remediation_themes=[
            "Profile application memory allocation patterns",
            "Implement memory usage alerts and auto-restart thresholds",
            "Review object lifecycle and garbage collection behavior",
        ],
        forbidden_claims=[
            "Database performance caused the memory issue",
            "Authentication failure caused the memory issue",
            "Network issues caused the memory issue",
        ],
    ),
}

ALERT_PAYLOADS: dict[str, dict] = {
    "db_connection": {
        "scenario_id": "db_connection",
        "alert_name": "Database Connection Failures",
        "severity": "critical",
        "triggered_at": "2024-01-15T14:30:00Z",
        "description": (
            "Multiple services reporting database connection failures. "
            "Error rate spiked from 0.1% to 45% over the last 10 minutes. "
            "Affected services: user-service, order-service, payment-service."
        ),
        "affected_services": ["user-service", "order-service", "payment-service"],
        "metric_snapshot": {
            "error_rate_percent": 45.0,
            "p99_latency_ms": 12000,
            "active_connections": 0,
        },
    },
    "api_latency": {
        "scenario_id": "api_latency",
        "alert_name": "API Latency Degradation",
        "severity": "warning",
        "triggered_at": "2024-01-15T10:15:00Z",
        "description": (
            "API response times have increased significantly. "
            "P95 latency moved from 200ms to 8500ms over the last 30 minutes. "
            "Primary impact on /api/users and /api/orders endpoints."
        ),
        "affected_services": ["api-gateway", "user-service"],
        "metric_snapshot": {
            "error_rate_percent": 5.2,
            "p95_latency_ms": 8500,
            "p99_latency_ms": 15000,
        },
    },
    "memory_leak": {
        "scenario_id": "memory_leak",
        "alert_name": "Memory Usage Critical",
        "severity": "critical",
        "triggered_at": "2024-01-15T18:45:00Z",
        "description": (
            "Application memory usage on host worker-3 has reached 95% "
            "and is trending upward. OOM kills detected in the last hour. "
            "No corresponding increase in traffic or request volume."
        ),
        "affected_services": ["worker-service"],
        "metric_snapshot": {
            "memory_usage_percent": 95.0,
            "oom_kills_last_hour": 3,
            "request_rate_per_second": 42.0,
        },
    },
}
