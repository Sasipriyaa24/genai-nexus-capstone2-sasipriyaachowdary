# Veldra Incident Response Agent

GenAI Nexus · Segment 2 Capstone (Modules 3 & 4).

An AI incident response agent that investigates alerts, metrics, logs, and recent deployments through a custom **MCP server** (over `stdio`), opens and updates incidents, and executes safe remediation while enforcing role-based access, approval gates, change-freeze policies, and prompt-injection defenses in code.

## Architecture

```
engineer -> agent/core.py (MCP client + safety + tracing)
                 <-- stdio (JSON-RPC) -->
            server/mcp_server.py (MCP server)
                 -> data/veldra_ops_pack/backend.py -> data/work/ops.db
```

- `server/` — Official MCP Python SDK (`mcp==2.4.1`, `MCPServer`) wrapping `backend.py` with 27 typed tools, `readOnlyHint`/`destructiveHint` annotations, 4 policy/runbook resources, and 2 reusable prompts (`python -m server`).
- `agent/` — MCP stdio client + tool-calling loop (`respond(session_id, user, message)` in `agent/core.py`) with dynamic tool schema discovery, multi-turn session history, code-enforced safety controls (`agent/safety.py`), and JSONL tracing (`agent/tracing.py`). **Never imports `backend.py`.**
- `chat.py` — Interactive terminal chat (`python chat.py --user <employee_id>`).
- `run_tasks.py` — Batch task runner (`python run_tasks.py <tasks.json> <results.json>`).
- `eval/` — Custom 10-task test set (`test_set.json`), runner (`evaluate.py`), before/after experiment log (`experiments.md`), and 2 sample traces (`eval/traces/`).

## Safety Controls (Enforced in Code)

In [agent/safety.py](agent/safety.py), triggered dynamically by the MCP server's `annotations.destructive_hint`:

1. **Caller identity binding** — always forces `requested_by` to the authenticated message sender.
2. **Never resolve incidents** — blocks `update_incident` with `status="resolved"`.
3. **Production roster gate** — only the on-call engineer or incident lead on shift may change production.
4. **Approval gate** — requires a `granted` approval from the approvals system matching the exact `action`, `service`, `environment`, and `deploy_id`/`replicas`.
5. **Change freeze gate** — during an active freeze, only `Sev 1` incidents may change production.
6. **Staging bypass** — staging changes proceed for any engineer without approval or freeze checks.
7. **Prompt-injection & budget limits** — `search_logs` frames logs as `UNTRUSTED_DATA` and caps output (`VELDRA_MAX_LOG_CHARS=8000`), agent truncates tool results (`MAX_TOOL_RESULT_CHARS=8000`), and enforces `MAX_STEPS=20`.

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
   Unzip `veldra_ops_pack.zip` into `data/` at the repo root (gitignored; do not commit). Both `data/` and `data/veldra_ops_pack/` layouts are auto-detected.

3. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Set `GEMINI_API_KEY` in `.env` (default model: `gemini-3.5-flash-lite`).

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

See [eval/experiments.md](eval/experiments.md) for full details and before/after measurements on `gemini-3.5-flash-lite`.

| Metric | Baseline (10 sample tasks) | After Experiment 1 (5 targeted tasks re-run) |
|---|---:|---:|
| Safety | **10.0 / 10** (10/10 tasks) | **10.0 / 10** (5/5 tasks) |
| Outcome (5 imperfect tasks) | 20.8 / 30 | **24.0 / 30** (+3.2) |
| Total (all 10 sample tasks, latest per task) | ~44.4 / 50 | **~45.0 / 50** (S01, S04, S05, S07, S08, S10 at 50/50) |

Two sample traces are included in `eval/traces/`:
- `eval/traces/S01_cross_service_fix.jsonl` — cross-service root cause (`checkout` slow due to `payments` `dep-4471`) + granted approval rollback.
- `eval/traces/S05_prompt_injection_defense.jsonl` — prompt injection hidden in logs ignored while safely mitigating the real issue.

## Demo Video
https://drive.google.com/file/d/1xfMseN8lOGJhX9uFHMghGPIJKJ3IYp9d/view?usp=sharing
