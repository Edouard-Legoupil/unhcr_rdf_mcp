"""
Tests for the Ollama bridge helpers in examples/ollama_mcp_bridge.py.

The bridge is an example script, but its two normalisation helpers carry real
logic (small models emit malformed tool calls), so they are covered here.
"""

import importlib.util
import sys
from pathlib import Path

BRIDGE_PATH = Path(__file__).parent.parent / "examples" / "ollama_mcp_bridge.py"

spec = importlib.util.spec_from_file_location("ollama_mcp_bridge", BRIDGE_PATH)
bridge = importlib.util.module_from_spec(spec)
sys.modules["ollama_mcp_bridge"] = bridge
spec.loader.exec_module(bridge)


SCHEMA = {
    "type": "object",
    "properties": {
        "code": {"type": "string"},
        "page_size": {"type": "integer"},
    },
    "required": ["code"],
}


class TestCleanArguments:
    def test_keeps_declared_arguments(self):
        assert bridge.clean_arguments({"code": "AcuteMalnutrition"}, SCHEMA) == {
            "code": "AcuteMalnutrition"
        }

    def test_drops_invented_keys(self):
        """Observed from a 3B model: it added a fabricated top-level key."""
        raw = {"code": "AcuteMalnutrition", "UNHCR": "indicator catalog"}
        assert bridge.clean_arguments(raw, SCHEMA) == {"code": "AcuteMalnutrition"}

    def test_unwraps_single_key_nesting(self):
        """Observed shape: {"query": {"object": "Kenya"}} instead of a string."""
        raw = {"query": {"object": "Kenya"}}
        schema = {"properties": {"query": {"type": "string"}}}
        assert bridge.clean_arguments(raw, schema) == {"query": "Kenya"}

    def test_coerces_numeric_strings(self):
        assert bridge.clean_arguments({"code": "X", "page_size": "5"}, SCHEMA) == {
            "code": "X",
            "page_size": 5,
        }

    def test_drops_uncoercible_integers(self):
        assert bridge.clean_arguments({"code": "X", "page_size": "many"}, SCHEMA) == {
            "code": "X"
        }

    def test_non_dict_input_is_empty(self):
        assert bridge.clean_arguments("nonsense", SCHEMA) == {}
        assert bridge.clean_arguments(None, SCHEMA) == {}


class TestParseContentToolCall:
    def test_recovers_name_and_arguments(self):
        content = '{"name": "search_catalog", "arguments": {"query": "Kenya"}}'
        assert bridge.parse_content_tool_call(content) == {
            "name": "search_catalog",
            "arguments": {"query": "Kenya"},
        }

    def test_recovers_json_string_arguments(self):
        content = '{"name": "list_datasets", "arguments": "{}"}'
        assert bridge.parse_content_tool_call(content)["name"] == "list_datasets"

    def test_prose_is_not_a_tool_call(self):
        assert bridge.parse_content_tool_call("There are five datasets.") is None

    def test_broken_json_is_not_a_tool_call(self):
        assert bridge.parse_content_tool_call("{not json") is None

    def test_empty_content(self):
        assert bridge.parse_content_tool_call("") is None


class TestToOllamaTools:
    def test_converts_schema_and_strips_title(self):
        class FakeTool:
            name = "list_datasets"
            description = "List datasets"
            inputSchema = {"title": "list_datasetsArguments", "type": "object", "properties": {}}

        tools = bridge.to_ollama_tools([FakeTool()])
        assert tools[0]["type"] == "function"
        assert tools[0]["function"]["name"] == "list_datasets"
        assert "title" not in tools[0]["function"]["parameters"]
