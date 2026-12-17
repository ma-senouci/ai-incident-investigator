import pytest
from pydantic import ValidationError

from incident_investigator.scenarios import ALERT_PAYLOADS, GROUND_TRUTHS, EvidenceDescriptor, GroundTruth
from incident_investigator.schemas import RootCauseCategory

EXPECTED_SCENARIO_IDS = {"db_connection", "api_latency", "memory_leak"}
VALID_TOOLS = {
    "get_application_errors",
    "get_slow_database_queries",
    "get_system_metrics_trend",
}

ROOT_CAUSE_MAP = {
    "db_connection": RootCauseCategory.AUTHENTICATION_FAILURE,
    "api_latency": RootCauseCategory.DATABASE_PERFORMANCE_DEGRADATION,
    "memory_leak": RootCauseCategory.RESOURCE_EXHAUSTION,
}


class TestGroundTruths:
    def test_all_scenarios_present(self):
        assert set(GROUND_TRUTHS.keys()) == EXPECTED_SCENARIO_IDS

    def test_values_are_ground_truth_instances(self):
        for gt in GROUND_TRUTHS.values():
            assert isinstance(gt, GroundTruth)

    def test_root_cause_categories_match(self):
        for scenario_id, expected_category in ROOT_CAUSE_MAP.items():
            assert GROUND_TRUTHS[scenario_id].root_cause_category == expected_category

    def test_ground_truth_has_all_five_fields(self):
        for scenario_id, gt in GROUND_TRUTHS.items():
            assert isinstance(gt.root_cause_category, RootCauseCategory)
            assert isinstance(gt.key_evidence, list) and len(gt.key_evidence) > 0
            assert isinstance(gt.expected_tools, list) and len(gt.expected_tools) > 0
            assert isinstance(gt.remediation_themes, list) and len(gt.remediation_themes) > 0
            assert isinstance(gt.forbidden_claims, list) and len(gt.forbidden_claims) > 0

    def test_key_evidence_descriptors_valid(self):
        for gt in GROUND_TRUTHS.values():
            for item in gt.key_evidence:
                assert isinstance(item, EvidenceDescriptor)
                assert item.source_tool in VALID_TOOLS
                assert isinstance(item.indicator, str) and item.indicator.strip()

    def test_expected_tools_are_valid_names(self):
        for gt in GROUND_TRUTHS.values():
            for tool in gt.expected_tools:
                assert tool in VALID_TOOLS

    def test_ground_truth_models_are_frozen(self):
        gt = GROUND_TRUTHS["db_connection"]
        with pytest.raises(ValidationError):
            gt.root_cause_category = RootCauseCategory.RESOURCE_EXHAUSTION
        with pytest.raises(ValidationError):
            gt.key_evidence[0].indicator = "mutated"


class TestAlertPayloads:
    def test_all_scenarios_present(self):
        assert set(ALERT_PAYLOADS.keys()) == EXPECTED_SCENARIO_IDS

    def test_payloads_contain_scenario_id(self):
        for scenario_id, payload in ALERT_PAYLOADS.items():
            assert payload["scenario_id"] == scenario_id

    def test_payloads_have_descriptive_context(self):
        for payload in ALERT_PAYLOADS.values():
            assert "alert_name" in payload
            assert "description" in payload
            assert isinstance(payload["description"], str) and payload["description"].strip()
