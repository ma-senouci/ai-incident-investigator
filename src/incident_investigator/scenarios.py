from __future__ import annotations

from typing import TypedDict

from pydantic import BaseModel, ConfigDict

from incident_investigator.schemas import RootCauseCategory


class EvidenceDescriptor(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_tool: str
    indicator: str


class GroundTruth(BaseModel):
    model_config = ConfigDict(frozen=True)

    root_cause_category: RootCauseCategory
    key_evidence: list[EvidenceDescriptor]
    expected_tools: list[str]
    remediation_themes: list[str]
    forbidden_claims: list[str]


class _AlertPayload(TypedDict):
    scenario_id: str
    alert_name: str
    severity: str
    triggered_at: str
    description: str
    affected_services: list[str]
    metric_snapshot: dict[str, float | int]


GROUND_TRUTHS: dict[str, GroundTruth] = {
    "db_connection": GroundTruth(
        root_cause_category=RootCauseCategory.AUTHENTICATION_FAILURE,
        key_evidence=[
            EvidenceDescriptor(
                source_tool="get_application_errors",
                indicator="Authentication failed for user 'app_service'",
            ),
            EvidenceDescriptor(
                source_tool="get_application_errors",
                indicator="Connection refused on port 5432",
            ),
            EvidenceDescriptor(
                source_tool="get_application_errors",
                indicator="Credential rotation timestamp",
            ),
        ],
        expected_tools=[
            "get_application_errors",
            "get_system_metrics_trend",
        ],
        remediation_themes=[
            "Verify database credentials after rotation",
            "Update connection string with current credentials",
            "Implement credential validation in deployment pipeline",
        ],
        forbidden_claims=[
            "caused by a memory leak",
            "memory leak caused the",
            "caused by cpu exhaustion",
            "cpu exhaustion caused the",
            "caused by a network partition",
            "network partition caused the",
        ],
    ),
    "api_latency": GroundTruth(
        root_cause_category=RootCauseCategory.DATABASE_PERFORMANCE_DEGRADATION,
        key_evidence=[
            EvidenceDescriptor(
                source_tool="get_slow_database_queries",
                indicator="5000ms",
            ),
            EvidenceDescriptor(
                source_tool="get_slow_database_queries",
                indicator="missing index",
            ),
            EvidenceDescriptor(
                source_tool="get_application_errors",
                indicator="correlated with slow DB query",
            ),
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
            "caused by authentication failure",
            "authentication failure caused the",
            "caused by a memory leak",
            "memory leak caused the",
            "caused by an external api",
            "external api dependency caused",
        ],
    ),
    "memory_leak": GroundTruth(
        root_cause_category=RootCauseCategory.RESOURCE_EXHAUSTION,
        key_evidence=[
            EvidenceDescriptor(
                source_tool="get_system_metrics_trend",
                indicator="memory",
            ),
            EvidenceDescriptor(
                source_tool="get_application_errors",
                indicator="OOM killer terminated the application process",
            ),
            EvidenceDescriptor(
                source_tool="get_application_errors",
                indicator="without corresponding request volume increase",
            ),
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
            "caused by database performance",
            "database performance caused the",
            "caused by authentication failure",
            "authentication failure caused the",
            "memory leak is proven",
        ],
    ),
}

ALERT_PAYLOADS: dict[str, _AlertPayload] = {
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
            "Application memory usage on host worker-3 has reached 97.0% "
            "and is trending upward. OOM kills detected in the last hour. "
            "No corresponding increase in traffic or request volume."
        ),
        "affected_services": ["worker-service"],
        "metric_snapshot": {
            "memory_usage_percent": 97.0,
            "oom_kills_last_hour": 3,
            "request_rate_per_second": 42.0,
        },
    },
}
