# Getting Started

This guide takes you from a fresh clone to running the offline test suite,
the 50-conversation eval gate, and the FastAPI backend. Nothing here requires
an API key, a GPU, or a model download.

---

## Requirements

- **Python 3.11 or later** (`pyproject.toml` requires `>=3.11`).
- Runtime dependencies (installed via `pyproject.toml`): `anthropic`, `fastapi`,
  `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `email-validator`.
- Dev dependencies (`[dev]`): `pytest`, `httpx`.
- An `ANTHROPIC_API_KEY` is **only** needed if you opt into live Claude mode
  (`SUPPORT_LIVE=1`).

## Install

```bash
git clone https://github.com/mamuncseru/AI-Support-System-With-Guardrails.git
cd AI-Support-System-With-Guardrails

python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

The package is installed in editable mode (`support_system/`), so scripts,
tests, and `uvicorn` all import `support_system` directly without setting
`PYTHONPATH`.

---

## Step 1: Run the offline test suite

```bash
pytest
```

You should see **86 passed** across seven test modules:

| Test file | What it covers |
| --- | --- |
| `tests/test_smoke.py` | Package import and default `Settings` |
| `tests/test_knowledge.py` | Heading-aware markdown chunker, deterministic hash embedder, hybrid BM25 + cosine RRF search |
| `tests/test_store_and_tools.py` | Seeded SQLite orders (`ORD-1001`–`ORD-1008`), ticket creation, `ToolExecutor` error handling |
| `tests/test_guardrails.py` | Prompt-injection scoring, Luhn-checked PII redaction, guardrail pipeline |
| `tests/test_agent.py` | Tool loop, structured `AgentAnswer` synthesis, `EscalationPolicy`, `ScriptedClient` |
| `tests/test_tracing_and_service.py` | Timed spans, pricing table cost calculation, placeholder-only trace persistence, `ChatService` |
| `tests/test_api.py` | All FastAPI endpoints (`/health`, `/chat`, `/tickets`, `/review-queue`, `/traces`) via `TestClient` |

---

## Step 2: Run the 50-conversation eval gate

```bash
python evals/run_evals.py --threshold 1.0
```

This replays all 50 graded conversations in `evals/conversations.jsonl` through
`ChatService.handle_message` using an in-memory SQLite store per conversation,
writes `results/eval_report.json`, `results/eval_report.md`, and
`results/eval_traces.jsonl`, and exits with code `0` only if the pass rate
meets `--threshold`:

```text
50/50 passed (100%); threshold 100%; cost $0.0000
```

---

## Step 3: Start the FastAPI server

```bash
uvicorn support_system.api.app:app --reload
```

Verify liveness and send a few requests:

```bash
curl -s localhost:8000/health
```

```json
{"status":"ok","live":false,"model":"scripted-support-model","docs_chunks":31}
```

Ask about a seeded order:

```bash
curl -s -X POST localhost:8000/chat \
  -H 'content-type: application/json' \
  -d '{"message": "Where is my order ORD-1002?"}'
```

Ask a policy question backed by the knowledge base (`docs/`):

```bash
curl -s -X POST localhost:8000/chat \
  -H 'content-type: application/json' \
  -d '{"message": "How long do I have to return an item?"}'
```

Inspect persisted traces and any escalated items:

```bash
curl -s localhost:8000/traces
curl -s localhost:8000/review-queue
```

---

## Step 4: Optional — run with Docker Compose

```bash
docker compose up --build
```

The container listens on port `8000`, persists `support.db` and `traces.jsonl`
on the `support-data` volume, runs as a non-root user (`appuser`), and exposes
a `/health` healthcheck. See the [Docker Compose deployment guide](guides/deployment.md)
and the [live Claude mode guide](guides/live-mode.md) for production configuration.
