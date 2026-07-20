# AI Support System with Guardrails

A production-style customer-support backend for a fictional outdoor-gear
retailer ("Northwind Outfitters"): a FastAPI service in front of an agentic
RAG pipeline with input guardrails, tool use (order lookup, ticket creation),
confidence-scored escalation to a human-review queue, full per-request tracing
with cost accounting, and a 50-conversation eval suite that gates CI.

Everything runs **offline by default** — a deterministic scripted LLM client
and a hash embedder make tests, evals, CI, and the Docker image hermetic (no
API keys, no model downloads). Setting `SUPPORT_LIVE=1` with an
`ANTHROPIC_API_KEY` switches the agent to **`claude-opus-4-8`** (adaptive
thinking, strict tool schemas, structured synthesis) without touching any
other code path.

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
or above the block threshold never reach the model — and redacts PII
(emails, phones, Luhn-validated cards, SSNs, IBANs) into placeholders; (2) the
agent runs a tool loop over the knowledge base and mock order DB, then a final
structured-output call produces `{answer, confidence, sources, needs_human}`;
(3) the escalation policy sends low-confidence or human-requested drafts to
the review queue instead of the customer; (4) the tracer persists spans,
token usage, and dollar cost for the request to SQLite and JSONL.

## Quickstart

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest                          # 86 offline tests
python evals/run_evals.py       # 50-conversation eval suite (offline)
uvicorn support_system.api.app:app --reload
```

Try it:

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
runs as a non-root user and exposes a `/health`-based healthcheck.

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/chat` | Handle a customer message; returns reply, confidence, sources, ticket IDs, trace ID, cost |
| `GET` | `/health` | Liveness + mode (offline/live) + KB chunk count |
| `GET` | `/tickets`, `/tickets/{id}` | Tickets created by the agent |
| `GET` | `/review-queue` | Open human-review items (drafts + escalation reasons) |
| `POST` | `/review-queue/{id}/resolve` | Human resolves an escalated item (409 if already resolved) |
| `GET` | `/traces`, `/traces/{id}` | Per-request traces: spans, tool calls, tokens, cost |

## Key design points

- **Guardrails before the model.** Injection detection is a weighted pattern
  ensemble (`1 - prod(1-w)` scoring); at ≥ 0.7 the message is blocked outright,
  and sub-threshold signals still force escalation of the final answer. PII
  redaction happens before the model, the logs, or the trace store see the
  text — traces contain placeholders only (tested).
- **Confidence with teeth.** The model must emit a structured final answer
  with a self-assessed confidence; the escalation policy (confidence < 0.55,
  `needs_human`, or suspicious injection signals) routes the draft to the
  review queue and tells the customer a human will follow up.
- **Retrieval that can say "no".** Hybrid BM25 + embedding search with
  reciprocal-rank fusion for ranking, but raw BM25/cosine scores are carried
  through to the agent so weak retrieval maps to low confidence instead of a
  hallucinated answer.
- **Cost you can audit.** Every trace records input/output/cache tokens and
  computes dollars from a per-model pricing table (`claude-opus-4-8`:
  $5/$25 per MTok, cache write ×1.25, cache read ×0.1; scripted model: $0).
- **Evals run the production path.** The 50 conversations (8 categories:
  policy answers, order status, unknown orders, ticket creation, human
  requests, injection blocking, PII redaction, low-confidence escalation) call
  `ChatService.handle_message` — the same code the API serves — and CI fails
  below a 100% pass rate.

## Project layout

```
support_system/
  api/app.py          FastAPI app factory + endpoints
  agent/client.py     AnthropicClient (live) + ScriptedClient (offline)
  agent/loop.py       tool loop + structured synthesis
  agent/schema.py     AgentAnswer contract
  guardrails/         injection.py, pii.py, pipeline.py
  knowledge/          chunker, hash embedder, hybrid index
  tools/              tool schemas + executor
  escalation.py       escalation policy
  service.py          ChatService (guardrails → agent → escalation → trace)
  store.py            SQLite: orders, tickets, review queue, traces
  tracing.py          spans, pricing table, SQLite/JSONL sinks
docs/                 support knowledge base (6 markdown docs)
evals/                conversations.jsonl (50 cases) + run_evals.py
tests/                86 offline tests
.github/workflows/    CI: pytest + eval gate
```

## Development

See [ROADMAP.md](ROADMAP.md) for the phase history (one commit per phase).
Live-mode smoke test once a key is available:

```bash
SUPPORT_LIVE=1 ANTHROPIC_API_KEY=sk-ant-... \
  python -c "from support_system.service import ChatService; \
             print(ChatService().handle_message('What is the return window?').reply)"
```
