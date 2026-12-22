# Hand-off guide: running and using drive-csv-analyst

Everything you need to run the agent on your own machine and talk to it from
Vibe, plus a verification checklist for the first real run.

## 1. Prerequisites

- [ ] **uv** (installs Python 3.12 for you):
      `curl -lsSf https://astral.sh/uv/install.sh | sh` (macOS/Linux), then `uv python install 3.12`.
      Windows PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`.
- [ ] **Mistral CLI**: `curl -fsSL https://mistral.ai/cli/install.sh | bash`.
- [ ] **Mistral API key**: create one at [console.mistral.ai/api-keys](https://console.mistral.ai/api-keys)
      and export it as `MISTRAL_API_KEY` (or put it in `.env`, which is git-ignored — never commit it).
      Your workspace user needs a role with **Workflows access** (Developer or Workspace Contributor);
      an admin assigns it under **Organization → Workspaces → your workspace → Members** in the
      [admin console](https://admin.mistral.ai).
- [ ] **Google Drive connected in Mistral Studio**: open
      [console.mistral.ai/build/connectors](https://console.mistral.ai/build/connectors) and connect
      `google_drive_mcp` with your Google account. The agent reads files as **you**, with your
      permissions.
- [ ] **This repository cloned**: `git clone https://github.com/htrahddis-labaham/Mistral.git && cd Mistral`.

## 2. Run the agent

```bash
uv sync                          # install dependencies (first time only)
uv run agents info               # sanity check: 5 fixed tools, google_drive_mcp, sandbox: none
```

Two ways to run, pick one:

**A. Durable worker (recommended — this is what Vibe talks to):**

```bash
uv run agents serve
```

Keep this process running. It registers the agent as `drive-csv-analyst` and prints a
**Vibe Code Web link** — see section 3.

**B. In-process chat (quick try, nothing registered):**

```bash
uv run agents chat
```

## 3. Interact through Vibe

**Option A — Vibe Code Web (browser, recommended).** With `uv run agents serve` running,
the command prints a link like:

```
https://chat.mistral.ai/managed-agents/drive-csv-analyst?source=agents_api&shareContext=...
```

Open that link, and chat with the agent in the browser. Paste a Google Drive link to a CSV
and ask your question. Follow-ups in the same conversation remember the file, the filters
and everything discussed. The worker must stay running while you chat; your sessions are
stored by Mistral, so a restart resumes from the last finished step.

**Option B — terminal chat against the served agent.** In a second terminal, same folder:

```bash
uv run agents chat drive-csv-analyst
```

**Option C — programmatically (Session API):**

```python
from mistralai import agents

agent = agents.Agent.load_from(agent_name="drive-csv-analyst")
session = await agent.start_session()
state = await session.run("Here is my Drive link: <link>. What are the totals?")
```

See [Sessions](https://docs.mistral.ai/studio/agents/learn/sessions) for details.

You can also watch sessions and traces in
[Studio → Managed Agents](https://console.mistral.ai/build/managed-agents/sessions).

## 4. First real run: verification checklist

1. Upload a **small CSV** (a few hundred KB at most) to your Google Drive.
2. Start the agent (option A or B above) and paste the Drive link with a question, e.g.
   *"Here is my sales CSV: <link>. How many rows and what is the total revenue?"*
3. Check the answer against the file manually — every number must come from a tool call
   (the chat shows each tool call as it runs).
4. Ask a follow-up without re-sending anything: *"Break that down by region."* The agent
   must reuse the loaded file.
5. Ask for a filter: *"Only the East region, then revenue per product."* The filter stays
   active; *"clear the filter"* returns to the full file.
6. Confirm read-only behavior: the agent never creates, copies or modifies Drive files
   (those tools are denied by the permission policy in `main.py`).

## 5. How it works (and what it cannot do)

- **Fixed tools only** (`main.py`, logic in `csv_store.py`): `load_csv`, `describe_columns`,
  `filter_rows`, `reset_filter`, `group_by_aggregate`. All parsing and arithmetic happens in
  these Python functions; the model only chooses which to call and writes answers from their
  results. Its instructions forbid computing statistics itself.
- **No arbitrary code execution**: no sandbox is configured, so there is no shell and no
  filesystem tool. The SDK's built-in program tool (which the Drive connector requires) can
  only call these same tools.
- **Read-only in Drive**: a permission policy denies `create_file`, `copy_file`, `update_file`.
- **Identity**: the Drive connector acts as the user who starts the session (you), so the
  agent only sees files you can access.
- **Memory**: the loaded dataset lives in the worker's memory, keyed by session. If the
  worker restarts mid-conversation, the agent re-downloads and reloads the file from the
  link earlier in the conversation. A session ends after 24 h idle or 24 h total by default
  (raise with `AGENTS_SDK_IDLE_TIMEOUT_SECONDS` / `AGENTS_SDK_LIFETIME_LIMIT_SECONDS`, up to
  a year self-hosted). A new conversation starts fresh.
- **Size**: up to 25 MB decoded, but the content passes through the conversation once at load
  time, so a few hundred KB is the comfortable range.

## 6. Troubleshooting

- **`Agent 'drive-csv-analyst' already exists in this workspace`**: an earlier serve/deploy
  holds the name. Run `uv run agents shutdown drive-csv-analyst`, or serve under a free name:
  `uv run agents serve --name drive-csv-analyst-dev`.
- **Worker stopped for 6 h or more**: Mistral shuts the agent down; run `uv run agents serve`
  again to re-register it. Open sessions resume once it serves again.
- **Permission/403 errors on serve**: your API key's user needs the Workflows access role
  (see prerequisites).
- **Drive tools unavailable in a session**: connect `google_drive_mcp` in Studio (see
  prerequisites); the agent will ask you to sign in if `auto_auth` triggers.
- **Logs**: a served agent logs to the terminal running `uv run agents serve` (not to
  `agents logs`, which is for Mistral-managed deployments).
- **Tests**: `uv run python -m pytest tests/ -q` (30 tests, synthetic CSVs with known answers).

## 7. Moving to Mistral Cloud later

Managed deployments need pay-as-you-go or Enterprise on your organization (Pro with
pay-as-you-go off gets a 403). Once enabled, the same project deploys managed — a
`Dockerfile` is already included:

```bash
git push origin master
uv run agents deploy
```
