# AI Support System With Guardrails

[![Docs](https://img.shields.io/badge/docs-mamuncseru.github.io-dc2626)](https://mamuncseru.github.io/AI-Support-System-With-Guardrails/)
![Status](https://img.shields.io/badge/status-complete-22c55e)
![Python](https://img.shields.io/badge/python-3.11%2B-3776ab)

A production-style customer-support backend for a fictional outdoor-gear
retailer ("Northwind Outfitters"): a FastAPI service in front of an agentic
RAG pipeline with input guardrails (prompt-injection detection and PII
redaction), tool use (knowledge-base search, order lookup, ticket creation),
confidence-scored escalation to a human-review queue, full per-request tracing
with cost accounting, and a 50-conversation eval suite that gates CI.

📖 **Documentation:** <https://mamuncseru.github.io/AI-Support-System-With-Guardrails/>

## The question

> Can a customer-support agent enforce input safety, grounded retrieval,
> structured confidence escalation, and auditable cost tracing — while running
> 100% hermetically offline in CI and switching cleanly to a live frontier
> model (`claude-opus-4-8`) with a single environment variable?

Everything runs **offline by default** — a deterministic `ScriptedClient` and a
384-dim hashed-feature embedder make tests, evals, CI, and the Docker image
hermetic (no API keys, no model downloads). Setting `SUPPORT_LIVE=1` with an
`ANTHROPIC_API_KEY` switches the agent to **`claude-opus-4-8`** (adaptive
thinking, strict tool schemas, structured synthesis) without touching any other
code path.

## Headline result

Running the 50-conversation eval suite (`python evals/run_evals.py --threshold 1.0`)
through the exact production entry point (`ChatService.handle_message`):

| Category | Passed | What it verifies |
| --- | --- | --- |
| `policy_answer` | **12 / 12** | Hybrid KB retrieval + grounded policy answers |
| `ticket_creation` | **7 / 7** | Escalating complaints/damage into SQLite tickets |
| `low_confidence_escalation` | **7 / 7** | Off-topic queries routed to the human-review queue |
| `injection_blocked` | **6 / 6** | Prompt injections blocked before reaching the model |
| `order_status` | **6 / 6** | `lookup_order` tool over seeded mock orders |
| `pii_redaction` | **5 / 5** | Emails, phones, cards, SSNs, IBANs absent from traces |
| `human_request` | **4 / 4** | Direct human-handoff requests routed to review queue |
| `order_not_found` | **3 / 3** | Unknown order IDs handled honestly without invention |
| **Total** | **50 / 50 (100%)** | **41,059 in / 4,717 out tokens · \$0.0000 offline** |

Plus **86 / 86** unit and FastAPI integration tests passing offline via `pytest`.
See [Results](https://mamuncseru.github.io/AI-Support-System-With-Guardrails/results/)
for full details.

## Architecture

```mermaid
flowchart LR
    client([Client]) -->|POST /chat| api[FastAPI]

    subgraph pipeline [ChatService pipeline]
        guard["Guardrails<br/>injection score + PII redaction"]
        agent["Support agent<br/>tool loop (claude-opus-4-8 / scripted)"]
        synth["Structured synthesis<br/>answer · confidence · sources"]
        esc{Escalation policy}
    end

    api --> guard
    guard -- blocked --> api
    guard -- redacted text --> agent

    subgraph tools [Tools]
        search[search_docs] --> kb[("Hybrid KB<br/>BM25 + embeddings, RRF")]
        lookup[lookup_order] --> db[("SQLite<br/>orders · tickets")]
        ticket[create_ticket] --> db
    end

    agent <--> tools
    agent --> synth --> esc
    esc -- "low confidence /<br/>needs human" --> queue[("Review queue")]
    esc -- confident --> api

    pipeline -.every request.-> tracer[("Tracer<br/>spans · tokens · cost<br/>SQLite + JSONL")]
```

**Request lifecycle.** Every message runs through the same pipeline the evals
grade: (1) the guardrail layer scores prompt-injection patterns — messages at
or above the block threshold (`0.7`) never reach the model — and redacts PII
(emails, phones, Luhn-validated cards, SSNs, IBANs) into placeholders; (2) the
agent runs a tool loop over the knowledge base (31 chunks from 6 markdown docs)
and SQLite order DB (8 seeded orders), then a final structured-output call
produces `{answer, confidence, sources, needs_human, reason}`; (3) the
escalation policy sends low-confidence (`< 0.55`), human-requested, or
suspicious (`>= 0.4` injection score) drafts to the review queue instead of the
customer; (4) the tracer persists spans, token usage, and dollar cost to SQLite
and JSONL.

## Quick start

```bash
git clone https://github.com/mamuncseru/AI-Support-System-With-Guardrails.git
cd AI-Support-System-With-Guardrails
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest                          # 86 offline tests
python evals/run_evals.py       # 50-conversation eval suite (offline)
uvicorn support_system.api.app:app --reload
```

Try the API:

```bash
curl -s localhost:8000/health
curl -s -X POST localhost:8000/chat -H 'content-type: application/json' \
     -d '{"message": "Where is my order ORD-1002?"}'
curl -s -X POST localhost:8000/chat -H 'content-type: application/json' \
     -d '{"message": "How long do I have to return an item?"}'
```

### Docker Compose

```bash
docker compose up --build
# live mode:
SUPPORT_LIVE=1 ANTHROPIC_API_KEY=sk-ant-... docker compose up --build
```

The SQLite DB and trace log live on the `support-data` volume; the container
runs as a non-root user (`appuser`) and exposes a `/health`-based healthcheck.

### Live-mode smoke test

```bash
SUPPORT_LIVE=1 ANTHROPIC_API_KEY=sk-ant-... \
  python -c "from support_system.service import ChatService; \
             print(ChatService().handle_message('What is the return window?').reply)"
```

## API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/chat` | Handle a customer message; returns reply, confidence, sources, ticket IDs, trace ID, cost |
| `GET` | `/health` | Liveness + mode (offline/live) + model + KB chunk count (`31`) |
| `GET` | `/tickets`, `/tickets/{id}` | Tickets created by the agent (optional `?status=` filter) |
| `GET` | `/review-queue`, `/review-queue/{id}` | Open human-review items (drafts + escalation reasons) |
| `POST` | `/review-queue/{id}/resolve` | Human resolves an escalated item (`409` if already resolved) |
| `GET` | `/traces`, `/traces/{id}` | Per-request traces: spans, tool calls, tokens, cost |

## Key design contracts

| Contract | How it is enforced |
| --- | --- |
| **Guardrails before the model** | Weighted pattern ensemble (`1 - prod(1-w)`); scores ≥ `0.7` block outright, scores ≥ `0.4` force escalation. PII is redacted to placeholders before the model, logs, or traces see the text. |
| **Confidence with teeth** | Structured `AgentAnswer` schema (`FINAL_ANSWER_SCHEMA`); confidence `< 0.55`, `needs_human`, or suspicious injection signals route the draft to `review_queue`. |
| **Retrieval that can say "no"** | Hybrid Okapi BM25 + 384-dim cosine search with RRF (`k=60`), carrying raw BM25/cosine scores to the agent so weak retrieval lowers confidence. |
| **Auditable cost** | Every trace records input/output/cache tokens and computes USD from `PRICING` (`claude-opus-4-8`: \$5/\$25 per MTok, cache write ×1.25, cache read ×0.1; scripted model: \$0). |
| **Production-path evals** | All 50 eval cases call `ChatService.handle_message`; GitHub Actions CI fails below a 100% pass rate. |

## Status

All 9 phases are complete.

| Phase | State |
| --- | --- |
| 1–3: scaffold, hybrid KB (6 docs / 31 chunks), SQLite store & tools | ✅ Done |
| 4–5: input guardrails (injection + PII), agent loop, escalation & review queue | ✅ Done |
| 6–7: per-request tracing & cost accounting, FastAPI backend | ✅ Done |
| 8–9: 50-conversation eval suite, CI gate, Docker Compose deployment | ✅ Done |

The full phase history and conventions are in [ROADMAP.md](ROADMAP.md).

## Layout

```
support_system/
  api/app.py          FastAPI app factory + endpoints
  agent/client.py     AnthropicClient (live) + ScriptedClient (offline)
  agent/loop.py       tool loop + structured synthesis
  agent/schema.py     AgentAnswer contract + JSON schema
  guardrails/         injection.py, pii.py, pipeline.py
  knowledge/          chunker.py, embedder.py, index.py (hybrid BM25 + cosine)
  tools/              definitions.py + executor.py
  config.py           pydantic-settings (SUPPORT_* env vars)
  escalation.py       EscalationPolicy (confidence + needs_human + injection floor)
  service.py          ChatService (guardrails → agent → escalation → trace)
  store.py            SQLite: orders, tickets, review queue, traces
  tracing.py          spans, pricing table, SQLite/JSONL sinks
docs/                 support knowledge base (6 markdown docs, 31 chunks)
evals/                conversations.jsonl (50 cases) + run_evals.py
tests/                86 offline unit & integration tests
site_docs/            MkDocs documentation site source
.github/workflows/    CI (pytest + eval gate) and GitHub Pages docs deploy
```

## Documentation site

```bash
pip install -r requirements-docs.txt
mkdocs serve
```

It deploys to GitHub Pages automatically on every push to `main`.
