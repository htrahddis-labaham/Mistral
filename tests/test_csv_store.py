import base64

import pytest

import csv_store
from csv_store import DatasetError

SAMPLE_CSV = """region,month,product,units,revenue,note
East,2024-01,Widget,10,1000.0,first
East,2024-02,Widget,20,2000.0,
West,2024-01,Gadget,5,500.0,bulk
West,2024-02,Gadget,15,1500.0,bulk
East,2024-03,Gadget,7,700.0,
West,2024-03,Widget,25,2500.0,promo
"""


@pytest.fixture
def session_id():
    sid = "test-session"
    csv_store._datasets.pop(sid, None)
    yield sid
    csv_store._datasets.pop(sid, None)


def load(session_id, content=SAMPLE_CSV, encoding="text"):
    return csv_store.load_dataset(session_id, content, encoding, "sales.csv")


def test_load_summary(session_id):
    result = load(session_id)
    assert result["row_count"] == 6
    assert result["column_count"] == 6
    assert result["columns"] == ["region", "month", "product", "units", "revenue", "note"]


def test_load_base64_matches_text(session_id):
    encoded = base64.b64encode(SAMPLE_CSV.encode()).decode()
    result = load(session_id, content=encoded, encoding="base64")
    assert result["row_count"] == 6


def test_load_rejects_invalid_base64(session_id):
    with pytest.raises(DatasetError, match="not valid base64"):
        load(session_id, content="!!!not-base64!!!", encoding="base64")


def test_load_rejects_non_csv(session_id):
    with pytest.raises(DatasetError, match="Could not parse"):
        load(session_id, content="\n", encoding="text")


def test_load_replaces_previous_dataset(session_id):
    load(session_id)
    load(session_id, content="a,b\n1,2\n", encoding="text")
    result = csv_store.describe_columns(session_id)
    assert result["row_count"] == 1
    assert result["total_row_count"] == 1


def test_describe_columns(session_id):
    load(session_id)
    result = csv_store.describe_columns(session_id)
    columns = {c["name"]: c for c in result["columns"]}
    assert columns["revenue"]["type"] == "numeric"
    assert columns["revenue"]["min"] == 500.0
    assert columns["revenue"]["max"] == 2500.0
    assert columns["revenue"]["mean"] == pytest.approx(8200.0 / 6)
    assert columns["region"]["type"] == "text"
    assert columns["region"]["distinct_count"] == 2
    assert columns["note"]["null_count"] == 2
    assert columns["units"]["null_count"] == 0


def test_operations_require_a_loaded_dataset(session_id):
    with pytest.raises(DatasetError, match="No CSV is loaded"):
        csv_store.describe_columns(session_id)
    with pytest.raises(DatasetError, match="No CSV is loaded"):
        csv_store.filter_rows(session_id, "region", "eq", "East")
    with pytest.raises(DatasetError, match="No CSV is loaded"):
        csv_store.group_by_aggregate(session_id, [], [{"column": "*", "func": "count"}])


def test_filter_eq_and_view_persistence(session_id):
    load(session_id)
    result = csv_store.filter_rows(session_id, "region", "eq", "East")
    assert result["matched_rows"] == 3
    assert result["active_filters"] == ["region eq East"]
    described = csv_store.describe_columns(session_id)
    assert described["row_count"] == 3
    assert described["total_row_count"] == 6


def test_filter_numeric_comparison(session_id):
    load(session_id)
    result = csv_store.filter_rows(session_id, "revenue", "gte", "1500")
    assert result["matched_rows"] == 3


def test_filter_contains_case_insensitive(session_id):
    load(session_id)
    result = csv_store.filter_rows(session_id, "note", "contains", "BULK")
    assert result["matched_rows"] == 2


def test_filter_in_list(session_id):
    load(session_id)
    result = csv_store.filter_rows(session_id, "product", "in", "Widget, Gadget")
    assert result["matched_rows"] == 6
    result = csv_store.filter_rows(session_id, "product", "in", "Widget")
    assert result["matched_rows"] == 3


def test_filter_stacks(session_id):
    load(session_id)
    csv_store.filter_rows(session_id, "region", "eq", "East")
    result = csv_store.filter_rows(session_id, "product", "eq", "Widget")
    assert result["matched_rows"] == 2
    assert result["active_filters"] == ["region eq East", "product eq Widget"]


def test_filter_no_match_empties_view(session_id):
    load(session_id)
    result = csv_store.filter_rows(session_id, "region", "eq", "North")
    assert result["matched_rows"] == 0
    assert result["sample_rows"] == []


def test_reset_filter(session_id):
    load(session_id)
    csv_store.filter_rows(session_id, "region", "eq", "East")
    result = csv_store.reset_filter(session_id)
    assert result["row_count"] == 6
    assert result["active_filters"] == []


def test_filter_unknown_column(session_id):
    load(session_id)
    with pytest.raises(DatasetError, match="No column named 'bogus'"):
        csv_store.filter_rows(session_id, "bogus", "eq", "x")


def test_filter_text_column_rejects_ordering(session_id):
    load(session_id)
    with pytest.raises(DatasetError, match="needs a numeric or date column"):
        csv_store.filter_rows(session_id, "region", "lt", "West")


def test_filter_numeric_column_rejects_bad_value(session_id):
    load(session_id)
    with pytest.raises(DatasetError, match="not a number"):
        csv_store.filter_rows(session_id, "revenue", "eq", "abc")


def test_group_by_region_sum(session_id):
    load(session_id)
    result = csv_store.group_by_aggregate(
        session_id,
        ["region"],
        [{"column": "revenue", "func": "sum"}, {"column": "*", "func": "count"}],
    )
    rows = {r["region"]: r for r in result["rows"]}
    assert result["group_count"] == 2
    assert rows["East"]["sum_revenue"] == 3700.0
    assert rows["East"]["count"] == 3
    assert rows["West"]["sum_revenue"] == 4500.0
    assert rows["West"]["count"] == 3


def test_group_by_multiple_columns(session_id):
    load(session_id)
    result = csv_store.group_by_aggregate(
        session_id, ["region", "product"], [{"column": "units", "func": "sum"}]
    )
    rows = {(r["region"], r["product"]): r["sum_units"] for r in result["rows"]}
    assert rows[("East", "Widget")] == 30.0
    assert rows[("East", "Gadget")] == 7.0
    assert rows[("West", "Gadget")] == 20.0
    assert rows[("West", "Widget")] == 25.0


def test_overall_totals_with_empty_group_by(session_id):
    load(session_id)
    result = csv_store.group_by_aggregate(
        session_id,
        [],
        [
            {"column": "revenue", "func": "sum"},
            {"column": "revenue", "func": "median"},
            {"column": "product", "func": "distinct_count"},
            {"column": "*", "func": "count"},
        ],
    )
    assert result["group_count"] == 1
    row = result["rows"][0]
    assert row["sum_revenue"] == 8200.0
    assert row["median_revenue"] == 1250.0
    assert row["distinct_count_product"] == 2
    assert row["count"] == 6


def test_aggregate_respects_active_filter(session_id):
    load(session_id)
    csv_store.filter_rows(session_id, "region", "eq", "East")
    result = csv_store.group_by_aggregate(
        session_id, ["product"], [{"column": "revenue", "func": "sum"}]
    )
    rows = {r["product"]: r["sum_revenue"] for r in result["rows"]}
    assert rows == {"Widget": 3000.0, "Gadget": 700.0}
    assert result["active_filters"] == ["region eq East"]


def test_aggregate_mean_min_max(session_id):
    load(session_id)
    result = csv_store.group_by_aggregate(
        session_id,
        ["region"],
        [
            {"column": "revenue", "func": "mean"},
            {"column": "revenue", "func": "min"},
            {"column": "revenue", "func": "max"},
        ],
    )
    rows = {r["region"]: r for r in result["rows"]}
    assert rows["East"]["mean_revenue"] == pytest.approx(3700.0 / 3)
    assert rows["East"]["min_revenue"] == 700.0
    assert rows["East"]["max_revenue"] == 2000.0


def test_aggregate_on_text_column_rejected(session_id):
    load(session_id)
    with pytest.raises(DatasetError, match="needs a numeric column"):
        csv_store.group_by_aggregate(
            session_id, ["region"], [{"column": "product", "func": "sum"}]
        )


def test_aggregate_count_and_distinct_allowed_on_text(session_id):
    load(session_id)
    result = csv_store.group_by_aggregate(
        session_id,
        [],
        [
            {"column": "note", "func": "count"},
            {"column": "note", "func": "distinct_count"},
        ],
    )
    row = result["rows"][0]
    assert row["count_note"] == 4
    assert row["distinct_count_note"] == 3


def test_aggregate_unknown_column_and_func(session_id):
    load(session_id)
    with pytest.raises(DatasetError, match="No column named 'bogus'"):
        csv_store.group_by_aggregate(
            session_id, [], [{"column": "bogus", "func": "sum"}]
        )
    with pytest.raises(DatasetError, match="Unknown aggregation"):
        csv_store.group_by_aggregate(
            session_id, [], [{"column": "revenue", "func": "std"}]
        )


def test_aggregate_requires_at_least_one(session_id):
    load(session_id)
    with pytest.raises(DatasetError, match="at least one aggregation"):
        csv_store.group_by_aggregate(session_id, ["region"], [])
