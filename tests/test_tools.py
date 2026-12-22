import base64

import pytest

import csv_store
from main import (
    agent,
    describe_columns,
    filter_rows,
    group_by_aggregate,
    load_csv,
    reset_filter,
)
from mistralai import agents

SAMPLE_CSV = """region,month,product,units,revenue,note
East,2024-01,Widget,10,1000.0,first
East,2024-02,Widget,20,2000.0,
West,2024-01,Gadget,5,500.0,bulk
West,2024-02,Gadget,15,1500.0,bulk
East,2024-03,Gadget,7,700.0,
West,2024-03,Widget,25,2500.0,promo
"""


@pytest.fixture(autouse=True)
def clear_store():
    csv_store._datasets.clear()
    yield
    csv_store._datasets.clear()


def test_agent_constructs_with_fixed_tools_only():
    tools = [load_csv, describe_columns, filter_rows, reset_filter, group_by_aggregate]
    assert all(isinstance(t, agents.PythonTool) for t in tools)
    assert {t.name for t in tools} == {
        "load_csv",
        "describe_columns",
        "filter_rows",
        "reset_filter",
        "group_by_aggregate",
    }
    assert agent.name == "drive-csv-analyst"


def test_tool_schemas_are_built():
    schema = group_by_aggregate.tool_definition.input_schema
    assert schema["type"] == "object"
    properties = schema["properties"]
    assert set(properties) >= {"group_by", "aggregations"}
    load_schema = load_csv.tool_definition.input_schema
    assert set(load_schema["properties"]) >= {"content", "content_encoding", "source_name"}


def test_tools_run_end_to_end_without_context():
    encoded = base64.b64encode(SAMPLE_CSV.encode()).decode()
    loaded = load_csv(content=encoded, content_encoding="base64", source_name="sales.csv")
    assert loaded["row_count"] == 6

    described = describe_columns()
    assert described["row_count"] == 6

    filtered = filter_rows(column="region", operator="eq", value="East")
    assert filtered["matched_rows"] == 3

    grouped = group_by_aggregate(
        group_by=["product"],
        aggregations=[{"column": "revenue", "func": "sum"}],
    )
    rows = {r["product"]: r["sum_revenue"] for r in grouped["rows"]}
    assert rows == {"Widget": 3000.0, "Gadget": 700.0}

    reset = reset_filter()
    assert reset["row_count"] == 6


def test_tool_errors_are_tool_errors():
    with pytest.raises(agents.ToolError, match="No CSV is loaded"):
        describe_columns()
    load_csv(content=SAMPLE_CSV, content_encoding="text", source_name="sales.csv")
    with pytest.raises(agents.ToolError, match="No column named 'bogus'"):
        filter_rows(column="bogus", operator="eq", value="x")
