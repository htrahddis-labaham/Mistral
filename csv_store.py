"""Per-session CSV dataset store and the fixed analytics operations.

All data operations the agent can perform live here as plain, deterministic
functions. The tools in main.py are thin wrappers around them. There is no
general-purpose query or code execution path: loading, describing, filtering
and grouping are the only operations that exist.
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from typing import Any, Literal

import pandas as pd

MAX_CONTENT_BYTES = 25 * 1024 * 1024
MAX_SAMPLE_ROWS = 10
MAX_GROUPS = 100
MAX_TOP_VALUES = 5

Operator = Literal["eq", "neq", "lt", "lte", "gt", "gte", "contains", "in"]
AggregateFunc = Literal["count", "sum", "mean", "min", "max", "median", "distinct_count"]


class DatasetError(ValueError):
    """A failure the model should read as written."""


@dataclass
class Dataset:
    source_name: str
    frame: pd.DataFrame
    view: pd.DataFrame
    active_filters: list[str]


_datasets: dict[str, Dataset] = {}


def _decode_content(content: str, content_encoding: str) -> bytes:
    if content_encoding == "base64":
        try:
            raw = base64.b64decode(content, validate=True)
        except Exception as exc:
            raise DatasetError(
                "The content is not valid base64. Pass the content exactly as the "
                "Drive download tool returned it, with content_encoding='base64'."
            ) from exc
    elif content_encoding == "text":
        raw = content.encode("utf-8")
    else:
        raise DatasetError(
            f"Unknown content_encoding {content_encoding!r}; use 'base64' or 'text'."
        )
    if len(raw) > MAX_CONTENT_BYTES:
        raise DatasetError(
            f"The file is {len(raw)} bytes decoded, over the {MAX_CONTENT_BYTES} byte limit. "
            "This agent is designed for small to medium CSV files."
        )
    if not raw:
        raise DatasetError("The file content is empty.")
    return raw


def load_dataset(
    session_id: str,
    content: str,
    content_encoding: str,
    source_name: str,
) -> dict[str, Any]:
    """Parse CSV content and store it as the session's current dataset."""
    raw = _decode_content(content, content_encoding)
    try:
        frame = pd.read_csv(io.BytesIO(raw))
    except Exception as exc:
        raise DatasetError(f"Could not parse the content as CSV: {exc}") from exc
    if frame.empty and len(frame.columns) == 0:
        raise DatasetError("The CSV has no columns.")
    frame.columns = [str(c) for c in frame.columns]
    dataset = Dataset(
        source_name=source_name,
        frame=frame,
        view=frame,
        active_filters=[],
    )
    _datasets[session_id] = dataset
    return {
        "source_name": source_name,
        "row_count": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "columns": list(frame.columns),
        "message": (
            f"Loaded {source_name}: {len(frame)} rows, {len(frame.columns)} columns. "
            "The dataset is stored for this conversation; follow-up questions use it "
            "without reloading."
        ),
    }


def get_dataset(session_id: str) -> Dataset:
    dataset = _datasets.get(session_id)
    if dataset is None:
        raise DatasetError(
            "No CSV is loaded in this conversation. Ask the user for the Google Drive "
            "link, download the file with the Drive tools, and call load_csv again."
        )
    return dataset


def _column_kind(series: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_numeric_dtype(series):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    return "text"


def _profile_column(series: pd.Series) -> dict[str, Any]:
    kind = _column_kind(series)
    profile: dict[str, Any] = {
        "name": str(series.name),
        "type": kind,
        "null_count": int(series.isna().sum()),
        "distinct_count": int(series.nunique(dropna=True)),
    }
    non_null = series.dropna()
    if kind == "numeric" and not non_null.empty:
        profile["min"] = float(non_null.min())
        profile["max"] = float(non_null.max())
        profile["mean"] = float(non_null.mean())
    elif not non_null.empty:
        top = non_null.value_counts().head(MAX_TOP_VALUES)
        profile["top_values"] = [
            {"value": str(value), "count": int(count)} for value, count in top.items()
        ]
    return profile


def describe_columns(session_id: str) -> dict[str, Any]:
    """Profile every column of the current view."""
    dataset = get_dataset(session_id)
    view = dataset.view
    return {
        "source_name": dataset.source_name,
        "row_count": int(len(view)),
        "total_row_count": int(len(dataset.frame)),
        "active_filters": dataset.active_filters,
        "columns": [_profile_column(view[column]) for column in view.columns],
    }


def _coerce_values(series: pd.Series, value: str, operator: Operator) -> list[Any]:
    raw_values = [v.strip() for v in value.split(",")] if operator == "in" else [value]
    kind = _column_kind(series)
    if kind == "numeric":
        coerced: list[Any] = []
        for raw in raw_values:
            try:
                coerced.append(float(raw))
            except ValueError as exc:
                raise DatasetError(
                    f"Column {series.name!r} is numeric, but {raw!r} is not a number."
                ) from exc
        return coerced
    if kind == "datetime":
        coerced = []
        for raw in raw_values:
            try:
                coerced.append(pd.Timestamp(raw))
            except ValueError as exc:
                raise DatasetError(
                    f"Column {series.name!r} holds dates, but {raw!r} is not a date."
                ) from exc
        return coerced
    return raw_values


def filter_rows(
    session_id: str,
    column: str,
    operator: Operator,
    value: str,
) -> dict[str, Any]:
    """Narrow the current view to rows matching one condition."""
    dataset = get_dataset(session_id)
    view = dataset.view
    if column not in view.columns:
        raise DatasetError(
            f"No column named {column!r}. Available columns: {list(view.columns)}."
        )
    series = view[column]
    kind = _column_kind(series)
    if operator in ("lt", "lte", "gt", "gte") and kind == "text":
        raise DatasetError(
            f"Operator {operator!r} needs a numeric or date column, but {column!r} is text. "
            "Use 'eq', 'neq', 'contains' or 'in' for text."
        )
    if operator == "contains" and kind != "text":
        raise DatasetError(
            f"Operator 'contains' is for text columns, but {column!r} is {kind}."
        )
    values = _coerce_values(series, value, operator)
    if operator == "eq":
        mask = series == values[0]
    elif operator == "neq":
        mask = series != values[0]
    elif operator == "lt":
        mask = series < values[0]
    elif operator == "lte":
        mask = series <= values[0]
    elif operator == "gt":
        mask = series > values[0]
    elif operator == "gte":
        mask = series >= values[0]
    elif operator == "contains":
        mask = series.astype("string").str.contains(
            values[0], case=False, regex=False, na=False
        )
    else:
        mask = series.isin(values)
    new_view = view[mask.fillna(False)]
    dataset.view = new_view
    description = f"{column} {operator} {value}"
    dataset.active_filters = dataset.active_filters + [description]
    sample = new_view.head(MAX_SAMPLE_ROWS)
    return {
        "filter": description,
        "matched_rows": int(len(new_view)),
        "total_row_count": int(len(dataset.frame)),
        "active_filters": dataset.active_filters,
        "sample_rows": sample.to_dict(orient="records"),
        "message": (
            f"{len(new_view)} of {len(dataset.frame)} rows match. This filter stays active "
            "for follow-up questions until reset_filter is called."
            if len(new_view) < len(dataset.frame)
            else "All rows match; the view is unchanged."
        ),
    }


def reset_filter(session_id: str) -> dict[str, Any]:
    """Return the current view to the full loaded file."""
    dataset = get_dataset(session_id)
    dataset.view = dataset.frame
    dataset.active_filters = []
    return {
        "row_count": int(len(dataset.frame)),
        "active_filters": [],
        "message": f"Filters cleared. The view is back to all {len(dataset.frame)} rows.",
    }


def _aggregate(series: pd.Series, func: AggregateFunc, column: str) -> Any:
    if func == "count":
        return int(series.notna().sum())
    if func == "distinct_count":
        return int(series.nunique(dropna=True))
    if not pd.api.types.is_numeric_dtype(series):
        raise DatasetError(
            f"Aggregation {func!r} needs a numeric column, but {column!r} is "
            f"{_column_kind(series)}. Use 'count' or 'distinct_count' for text."
        )
    non_null = series.dropna()
    if non_null.empty:
        return None
    if func == "sum":
        return float(non_null.sum())
    if func == "mean":
        return float(non_null.mean())
    if func == "min":
        return float(non_null.min())
    if func == "max":
        return float(non_null.max())
    return float(non_null.median())


def group_by_aggregate(
    session_id: str,
    group_by: list[str],
    aggregations: list[dict[str, str]],
) -> dict[str, Any]:
    """Compute aggregates over the current view, grouped by the given columns."""
    dataset = get_dataset(session_id)
    view = dataset.view
    for column in group_by:
        if column not in view.columns:
            raise DatasetError(
                f"No column named {column!r}. Available columns: {list(view.columns)}."
            )
    parsed: list[tuple[str, AggregateFunc]] = []
    for aggregation in aggregations:
        column = aggregation.get("column", "")
        func = aggregation.get("func", "")
        if func not in ("count", "sum", "mean", "min", "max", "median", "distinct_count"):
            raise DatasetError(
                f"Unknown aggregation {func!r}. Use one of: count, sum, mean, min, max, "
                "median, distinct_count."
            )
        if func == "count" and column == "*":
            parsed.append(("*", "count"))
            continue
        if column not in view.columns:
            raise DatasetError(
                f"No column named {column!r}. Available columns: {list(view.columns)}."
            )
        parsed.append((column, func))
    if not parsed:
        raise DatasetError("Give at least one aggregation.")

    def compute(group: pd.DataFrame) -> dict[str, Any]:
        row: dict[str, Any] = {}
        for column, func in parsed:
            if column == "*":
                row["count"] = int(len(group))
            else:
                row[f"{func}_{column}"] = _aggregate(group[column], func, column)
        return row

    if group_by:
        grouped = view.groupby(group_by, dropna=False)
        rows = []
        for keys, group in grouped:
            if not isinstance(keys, tuple):
                keys = (keys,)
            row = dict(zip(group_by, (str(k) for k in keys)))
            row.update(compute(group))
            rows.append(row)
    else:
        rows = [compute(view)]
    truncated = len(rows) > MAX_GROUPS
    return {
        "source_name": dataset.source_name,
        "active_filters": dataset.active_filters,
        "group_by": group_by,
        "group_count": len(rows),
        "truncated": truncated,
        "rows": rows[:MAX_GROUPS],
        "message": (
            f"{len(rows)} groups computed over {len(view)} rows."
            + (f" Only the first {MAX_GROUPS} groups are shown." if truncated else "")
        ),
    }
