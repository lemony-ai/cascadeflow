"""Tests for ToolQualityValidator structural validation checks."""

import pytest

from cascadeflow.quality.tool_validator import ToolQualityValidator


NO_REQUIRED_PARAMS_CATALOG = [
    {
        "name": "get_server_time",
        "description": "Return the current server timestamp",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    }
]

REQUIRED_PARAMS_CATALOG = [
    {
        "name": "get_weather",
        "description": "Get weather for a city",
        "parameters": {
            "type": "object",
            "properties": {
                "location": {"type": "string"},
            },
            "required": ["location"],
        },
    }
]


class TestToolQualityValidator:
    """Tests for 5-level tool call quality validation."""

    def test_missing_arguments_fails_schema_check_despite_default_threshold_score(self):
        """A call without arguments scores 0.80 but must fail schema_valid."""
        validator = ToolQualityValidator()

        result = validator.validate_tool_calls(
            tool_calls=[{"name": "get_server_time"}],
            available_tools=NO_REQUIRED_PARAMS_CATALOG,
        )

        assert result.json_valid is True
        assert result.schema_valid is False
        assert result.tool_exists is True
        assert result.required_fields_present is True
        assert result.parameters_sensible is True
        assert result.overall_score == pytest.approx(0.80)
        assert result.threshold_used == pytest.approx(0.80)
        assert result.is_valid is False
        assert result.issues == ["Schema validation failed"]

    def test_adding_empty_arguments_dict_passes_validation(self):
        """Supplying an empty arguments dict satisfies schema_valid and passes."""
        validator = ToolQualityValidator()

        result = validator.validate_tool_calls(
            tool_calls=[{"name": "get_server_time", "arguments": {}}],
            available_tools=NO_REQUIRED_PARAMS_CATALOG,
        )

        assert result.json_valid is True
        assert result.schema_valid is True
        assert result.tool_exists is True
        assert result.required_fields_present is True
        assert result.parameters_sensible is True
        assert result.overall_score == pytest.approx(1.0)
        assert result.threshold_used == pytest.approx(0.80)
        assert result.is_valid is True
        assert result.issues == []

    def test_empty_call_list_fails_json_precondition_at_trivial_complexity(self):
        """An empty tool call list scores 0.75 at TRIVIAL (0.70) but fails json_valid."""
        validator = ToolQualityValidator()

        result = validator.validate_tool_calls(
            tool_calls=[],
            available_tools=NO_REQUIRED_PARAMS_CATALOG,
            complexity_level="trivial",
        )

        assert result.json_valid is False
        assert result.schema_valid is True
        assert result.tool_exists is True
        assert result.required_fields_present is True
        assert result.parameters_sensible is True
        assert result.overall_score == pytest.approx(0.75)
        assert result.threshold_used == pytest.approx(0.70)
        assert result.adaptive_threshold is True
        assert result.is_valid is False
        assert result.issues == ["Invalid JSON structure"]

    def test_unknown_tool_with_nonempty_catalog_is_rejected(self):
        """An unknown tool fails both tool_exists and required_fields, scoring 0.60."""
        validator = ToolQualityValidator()

        result = validator.validate_tool_calls(
            tool_calls=[{"name": "nonexistent_tool", "arguments": {}}],
            available_tools=NO_REQUIRED_PARAMS_CATALOG,
        )

        assert result.json_valid is True
        assert result.schema_valid is True
        assert result.tool_exists is False
        assert result.required_fields_present is False
        assert result.parameters_sensible is True
        assert result.overall_score == pytest.approx(0.60)
        assert result.threshold_used == pytest.approx(0.80)
        assert result.is_valid is False
        assert result.issues == ["Tool not found", "Required fields missing"]

    def test_no_tool_catalog_preserves_existing_behavior(self):
        """When no catalog is supplied, tool_exists and required_fields remain True."""
        validator = ToolQualityValidator()

        valid_result = validator.validate_tool_calls(
            tool_calls=[{"name": "any_tool", "arguments": {}}],
            available_tools=[],
        )

        assert valid_result.json_valid is True
        assert valid_result.schema_valid is True
        assert valid_result.tool_exists is True
        assert valid_result.required_fields_present is True
        assert valid_result.parameters_sensible is True
        assert valid_result.overall_score == pytest.approx(1.0)
        assert valid_result.is_valid is True
        assert valid_result.issues == []

        none_catalog_result = validator.validate_tool_calls(
            tool_calls=[{"name": "any_tool", "arguments": {}}],
            available_tools=None,
        )
        assert none_catalog_result.tool_exists is True
        assert none_catalog_result.required_fields_present is True
        assert none_catalog_result.overall_score == pytest.approx(1.0)
        assert none_catalog_result.is_valid is True

        missing_args_result = validator.validate_tool_calls(
            tool_calls=[{"name": "any_tool"}],
            available_tools=[],
        )
        assert missing_args_result.schema_valid is False
        assert missing_args_result.tool_exists is True
        assert missing_args_result.overall_score == pytest.approx(0.80)
        assert missing_args_result.is_valid is False
        assert missing_args_result.issues == ["Schema validation failed"]

    def test_score_threshold_still_enforced_when_structural_checks_pass(self):
        """Passing structural checks still requires meeting the complexity threshold."""
        validator = ToolQualityValidator()

        result = validator.validate_tool_calls(
            tool_calls=[{"name": "get_weather", "arguments": {}}],
            available_tools=REQUIRED_PARAMS_CATALOG,
            complexity_level="moderate",
        )

        assert result.json_valid is True
        assert result.schema_valid is True
        assert result.tool_exists is True
        assert result.required_fields_present is False
        assert result.parameters_sensible is True
        assert result.overall_score == pytest.approx(0.80)
        assert result.threshold_used == pytest.approx(0.85)
        assert result.is_valid is False
        assert result.issues == ["Required fields missing"]
