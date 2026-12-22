# drive-csv-analyst

A conversational data analyst agent built with the [Mistral Agents SDK](https://docs.mistral.ai/studio/agents/overview).
You give it a link to a CSV file in your Google Drive and ask questions in plain language;
it answers with real numbers computed from your data, and remembers the file and the
conversation for follow-ups.

## How it works

- The agent reads your files through the `google_drive_mcp` connector, which acts as **you**
  (the session user) with your own Drive permissions. It is read-only there: a permission
  policy denies the Drive write tools (`create_file`, `copy_file`, `update_file`).
- Every data operation goes through five **fixed tools** (see `main.py`, logic in
  `csv_store.py`): `load_csv`, `describe_columns`, `filter_rows`, `reset_filter`,
  `group_by_aggregate`. The loaded dataset is kept in memory per session, so follow-up
  questions reuse it without reloading.
- **No arbitrary code execution**: no sandbox is configured (`sandbox: none`), so there is
  no shell and no filesystem tool. The model only reaches your data through the fixed tools
  and the read-only Drive tools. The SDK's built-in program tool, which the Drive connector
  requires, can only call these same tools.

## Run it

Set `MISTRAL_API_KEY` in your shell or in `.env` (git-ignored), with a key from
[Studio's API keys page](https://console.mistral.ai/api-keys). Your workspace user needs a
role with Workflows access (Developer or Workspace Contributor). Then:

```bash
uv run agents info     # show what the CLI loads
uv run agents chat     # chat with the agent in this process
uv run agents serve    # run it as a durable worker (self-hosted)
```

Connect Google Drive in [Mistral Studio](https://console.mistral.ai/build/connectors)
before the first real run, so the agent can read your files as you.

## Test it

```bash
uv run python -m pytest tests/ -q
```

The tests use a synthetic CSV with known answers and cover loading (text and base64),
column profiling, filter stacking and reset, group-by aggregates, and the trap cases
(unknown columns, aggregating text, ordering text, empty results).

## Limits

- Designed for small to medium CSV files (up to 25 MB decoded; the content passes through
  the conversation once at load time, so a few hundred KB is the comfortable range).
- One dataset per conversation; loading a new file replaces the previous one.
- The dataset lives in the worker's memory: if the worker restarts mid-conversation, the
  agent re-downloads and reloads the file from the link earlier in the conversation.
- A session ends after 24 h idle or 24 h total by default; a new conversation starts fresh.
- Filtering and group-by aggregates only — no joins, plots or arbitrary transformations.

## College tutorial

**[docs/TUTORIAL.md](docs/TUTORIAL.md)** is a step-by-step tutorial built around this agent:
learning outcomes, eight teaching modules with timings, hands-on labs, the demo dataset with
an answer key (`examples/sales_demo.csv`), quizzes, capstone exercises, a troubleshooting
table, diagrams (`docs/images/`) and a screenshot capture checklist for classroom use.
