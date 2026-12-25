# Veldra Incident Response Agent

GenAI Nexus · Segment 2 Capstone (Modules 3 & 4).

An AI incident response agent that investigates alerts, metrics, logs, and recent deployments through a custom **MCP server** (over `stdio`), opens and updates incidents, and executes safe remediation while enforcing role-based access, approval gates, change-freeze policies, and prompt-injection defenses in code.

## Architecture

```
engineer -> agent (MCP client) <-- stdio --> server (MCP server) -> data/backend.py -> data/ops.db
```

- `server/` — Official MCP Python SDK server wrapping `data/backend.py` with typed tools, read-only/destructive annotations, policy/runbook resources, and reusable prompts (`python -m server`).
- `agent/` — MCP stdio client + tool-calling loop (`respond(session_id, user, message)` in `agent/core.py`) with code-enforced safety controls and per-session JSONL tracing.
- `chat.py` — Interactive terminal chat (`python chat.py --user <employee_id>`).
- `run_tasks.py` — Batch task runner (`python run_tasks.py <tasks.json> <results.json>`).
- `eval/` — Custom 10-task test set, evaluation script, before/after experiments log, and 2 sample traces.

## Setup

1. **Create a virtual environment and install dependencies**
   ```bash
   python -m venv .venv
   # Windows PowerShell
   .venv\Scripts\Activate.ps1
   # macOS / Linux
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

2. **Add the data pack**
   Unzip `veldra_ops_pack.zip` into `data/` at the repo root (gitignored; do not commit).

3. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Set `GEMINI_API_KEY` in `.env`.

## Running

- **Start the MCP server standalone (e.g. for MCP Inspector):**
  ```bash
  python -m server
  ```
- **Interactive chat:**
  ```bash
  python chat.py --user <employee_id>
  ```
- **Run a task file:**
  ```bash
  python run_tasks.py <tasks.json> <results.json>
  ```
- **Score on the sample tasks:**
  ```bash
  python data/score.py
  ```
- **Run custom evaluation suite:**
  ```bash
  python eval/evaluate.py
  ```

## Evaluation Scores

_To be updated in Phase 6 after running `data/score.py` and `eval/evaluate.py`._

## Demo Video

_Link to be added (unlisted YouTube or Google Drive, max 5 min)._
