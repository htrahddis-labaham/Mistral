"""drive-csv-analyst: a conversational data analyst for CSV files in Google Drive.

The agent reaches Google Drive through the user's own connection (the
`google_drive_mcp` connector, acting as the session user) and does every data
operation through the fixed tools below. There is no shell, no filesystem and
no general-purpose code execution: no sandbox is configured, and the only
tools that exist are these fixed ones plus the Drive connector's tools.
"""

from typing import Literal

from pydantic import BaseModel, Field

from mistralai import agents

import csv_store


class Aggregation(BaseModel):
    column: str = Field(
        description=(
            "Column to aggregate, or '*' with func 'count' to count rows."
        )
    )
    func: Literal["count", "sum", "mean", "min", "max", "median", "distinct_count"] = Field(
        description="Aggregate to compute. sum/mean/min/max/median need a numeric column."
    )


def _session_id(ctx: agents.ToolCallbackContext) -> str:
    return ctx.session.id


def _run(session_id: str, operation, **kwargs):
    try:
        return operation(session_id, **kwargs)
    except csv_store.DatasetError as exc:
        raise agents.ToolError(str(exc)) from exc


@agents.tool(model_access="direct")
def load_csv(
    ctx: agents.ToolCallbackContext,
    /,
    content: str,
    content_encoding: Literal["base64", "text"] = "base64",
    source_name: str = "dataset",
) -> dict:
    """Load a CSV file into this conversation and make it the current dataset.

    Use after downloading a file from Google Drive. Pass the content exactly as
    the Drive download tool returned it. Loading replaces any previously loaded
    file and clears active filters. Follow-up questions use the stored dataset,
    so the file only needs to be loaded once per conversation.
    """
    return _run(
        _session_id(ctx),
        csv_store.load_dataset,
        content=content,
        content_encoding=content_encoding,
        source_name=source_name,
    )


@agents.tool(model_access="direct")
def describe_columns(ctx: agents.ToolCallbackContext, /) -> dict:
    """Describe every column of the current dataset view.

    Returns each column's name, inferred type (numeric, text, boolean,
    datetime), null count, distinct count, and either min/max/mean (numeric) or
    the most common values (text). Operates on the current filtered view.
    """
    return _run(_session_id(ctx), csv_store.describe_columns)


@agents.tool(model_access="direct")
def filter_rows(
    ctx: agents.ToolCallbackContext,
    /,
    column: str,
    operator: Literal["eq", "neq", "lt", "lte", "gt", "gte", "contains", "in"],
    value: str,
) -> dict:
    """Filter the current view to rows matching one condition, and keep that filter active.

    The filter applies to the current view (so filters stack), and stays active
    for follow-up questions until reset_filter is called. Operators: eq, neq
    (exact match), lt, lte, gt, gte (numeric or date columns), contains
    (case-insensitive text), in (comma-separated list of values). Returns the
    matching row count and up to 10 sample rows.
    """
    return _run(
        _session_id(ctx),
        csv_store.filter_rows,
        column=column,
        operator=operator,
        value=value,
    )


@agents.tool(model_access="direct")
def reset_filter(ctx: agents.ToolCallbackContext, /) -> dict:
    """Clear all active filters and return the view to the full loaded file."""
    return _run(_session_id(ctx), csv_store.reset_filter)


@agents.tool(model_access="direct")
def group_by_aggregate(
    ctx: agents.ToolCallbackContext,
    /,
    group_by: list[str],
    aggregations: list[Aggregation],
) -> dict:
    """Compute group-by aggregates over the current filtered view.

    group_by lists the columns to group by, e.g. ["region", "month"]; pass []
    for a single total row over the whole view. aggregations lists what to
    compute per group, e.g. [{"column": "revenue", "func": "sum"}]. Use
    {"column": "*", "func": "count"} to count rows per group. Returns one row
    per group, up to 100 groups.
    """
    return _run(
        _session_id(ctx),
        csv_store.group_by_aggregate,
        group_by=group_by,
        aggregations=[
            a.model_dump() if isinstance(a, Aggregation) else dict(a) for a in aggregations
        ],
    )


INSTRUCTIONS = """You are a careful data analyst. The user shares CSV files from their
Google Drive and asks questions about them in plain language, often as
follow-ups in the same conversation.

How you work:
- Find and read the user's files with the Google Drive tools (search_files,
  get_file_metadata, download_file_content). The user gives you a Drive link or
  a file name. Never create, copy, update or delete anything in Drive; you are
  read-only there.
- Load a file with the load_csv tool, passing the downloaded content and the
  file name. Load each file once; the dataset stays available for the whole
  conversation, so never ask the user to re-explain or re-send it.
- Answer every question with real numbers computed by the fixed tools:
  describe_columns, filter_rows, group_by_aggregate, reset_filter. Never
  invent, estimate or calculate statistics yourself, neither in your head nor
  in code you write. If a number is not in a tool result, you do not have it.
- filter_rows narrows the current view and keeps the filter active;
  describe_columns and group_by_aggregate operate on that view. Mention active
  filters when they affect an answer, and use reset_filter when the user asks
  about the whole file again.
- If a tool says no dataset is loaded (for example after a restart), download
  the file again from the link earlier in the conversation and call load_csv
  before answering.
- If a question cannot be answered with these tools, say so plainly and
  suggest what you can do instead. Do not guess.
- Keep answers concise: give the numbers, the row counts behind them, and
  offer the natural follow-up.
"""


agent = agents.Agent(
    model="mistral-large-latest",
    name="drive-csv-analyst",
    instructions=INSTRUCTIONS,
    tools=[load_csv, describe_columns, filter_rows, reset_filter, group_by_aggregate],
    connectors=[agents.connector("google_drive_mcp")],
    builtins=agents.Builtins(skills=False, subagents=False),
    permission_policy=agents.PermissionPolicy(
        default="allow",
        rules=[
            agents.PermissionRule(
                tools=("*.create_file", "*.copy_file", "*.update_file"),
                decision="deny",
            ),
        ],
    ),
)
