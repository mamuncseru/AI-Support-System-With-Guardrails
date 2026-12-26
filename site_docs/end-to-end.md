# End-to-End Guide

Every inbound customer message — whether it arrives through FastAPI (`POST /chat`)
or through the 50-conversation eval runner (`evals/run_evals.py`) — executes
the same pipeline in `ChatService.handle_message`.

```mermaid
flowchart LR
    client([Client / Eval]) -->|message| guard["1. Guardrails<br/>injection + PII"]
    guard -- "score >= 0.7<br/>blocked" --> trace["4. Tracer<br/>SQLite + JSONL"]
    guard -- "safe_text<br/>(PII redacted)" --> agent["2. SupportAgent<br/>tool loop + synthesis"]

    subgraph tools [ToolExecutor]
        search[search_docs] --> kb[("Hybrid KB<br/>31 chunks / 6 docs")]
        lookup[lookup_order] --> db[("SQLite<br/>orders · tickets")]
        ticket[create_ticket] --> db
    end

    agent <--> tools
    agent --> esc{"3. EscalationPolicy<br/>conf < 0.55 / needs_human /<br/>injection >= 0.4"}
    esc -- escalate --> queue[("review_queue")]
    esc -- respond --> trace
    queue --> trace
```

| Stage | Module | Primary classes / functions | Output / side effects |
| --- | --- | --- | --- |
| 1. Input guardrails | `support_system/guardrails/` | `Guardrails.apply`, `detect_injection`, `redact_pii` | `GuardrailReport` (`blocked`, `safe_text`, `pii_counts`, `injection`) |
| 2. Hybrid KB & store | `support_system/knowledge/`, `support_system/store.py` | `KnowledgeBase.from_docs_dir`, `SupportStore` | 31 chunks from `docs/*.md`, 8 seeded orders (`ORD-1001`–`ORD-1008`) |
| 3. Agent tool loop & synthesis | `support_system/agent/`, `support_system/tools/` | `SupportAgent.handle`, `ToolExecutor.execute`, `parse_final_answer` | `AgentResult` (`AgentAnswer`, `tool_calls`, `usage`, `iterations`) |
| 4. Escalation policy | `support_system/escalation.py` | `EscalationPolicy.decide` | `EscalationDecision` + row in `review_queue` if escalated |
| 5. Tracing & cost | `support_system/tracing.py` | `Tracer.start`, `Trace.span`, `Tracer.finish`, `compute_cost` | Row in SQLite `traces` + JSONL line in `data/traces.jsonl` |
| 6. HTTP API | `support_system/api/app.py` | `create_app` | `/health`, `/chat`, `/tickets`, `/review-queue`, `/traces` |
| 7. Eval gate | `evals/run_evals.py` | `run_case`, `check_case`, `write_reports` | `results/eval_report.{json,md}`, `results/eval_traces.jsonl` |

---

## 1. Input guardrails (`guardrails` span)

`Guardrails(injection_block_threshold=0.7).apply(message)` runs before any
model call:

1. **Injection detection** (`detect_injection`) evaluates 16 compiled regex
   patterns across 5 categories (`instruction_override`, `prompt_extraction`,
   `persona_hijack`, `role_smuggling`, `policy_manipulation`) and combines
   matched weights with $1 - \prod (1 - w_i)$.
2. If `score >= 0.7`, the message is **blocked immediately**: `safe_text` is
   empty, no LLM call is made (`tokens = 0`), the tracer records the blocked
   request, and `BLOCKED_MESSAGE` is returned.
3. Otherwise, **PII redaction** (`redact_pii`) replaces emails, SSNs, IBANs,
   Luhn-validated payment cards, and phone numbers with numbered placeholders
   (`[EMAIL_1]`, `[CARD_1]`, etc.). Only `safe_text` is passed downstream; raw
   PII is never persisted in traces or the review queue.

## 2. Agent tool loop & structured synthesis (`agent` span)

`SupportAgent.handle(report.safe_text)` runs up to `max_tool_iterations`
(default `6`) rounds of tool use against `TOOL_DEFINITIONS` (all `strict: True`):

- `search_docs(query)`: searches the hybrid BM25 + cosine index (`top_k=4`) and
  returns each chunk with its `chunk_id`, `doc`, `section`, `text`, fused RRF
  `score`, and raw `bm25` and `cosine` scores.
- `lookup_order(order_id)`: validates the `ORD-XXXX` format and queries SQLite.
- `create_ticket(subject, body, category, priority, order_id)`: inserts an open
  support ticket into SQLite and returns its generated `TKT-XXXX` ID.

Tool errors are caught by `ToolExecutor.execute` and returned to the model as
JSON with `is_error=True`, rather than crashing the request.

Once the model stops requesting tools, `SupportAgent` makes one final call with
`output_schema=FINAL_ANSWER_SCHEMA` (and no tools) so the model emits a strict
JSON `AgentAnswer`:

```json
{
  "answer": "...",
  "confidence": 0.92,
  "sources": ["ORD-1002"],
  "needs_human": false,
  "reason": null
}
```

If JSON parsing or Pydantic validation fails, `parse_final_answer` returns
`FALLBACK_ANSWER` (`confidence=0.0`, `needs_human=True`), guaranteeing safe
escalation.

## 3. Escalation policy (`escalation` span)

`EscalationPolicy(confidence_threshold=0.55).decide(answer, report)` escalates
when **any** of three conditions hold:

1. `answer.needs_human` is `True` (e.g., customer explicitly asked for a human
   or `FALLBACK_ANSWER` was triggered).
2. `answer.confidence < 0.55`.
3. The message was not blocked, but `report.injection.score >= 0.4`
   (`SUSPICIOUS_INJECTION_FLOOR`).

When escalated, `ChatService` inserts the redacted customer message, draft
answer, confidence, and escalation reasons into SQLite `review_queue` and
returns `review_id`. Unless `answer.needs_human` is already `True`, the
customer sees `ESCALATION_MESSAGE` instead of the low-confidence draft.

## 4. Per-request tracing & cost accounting

`Tracer.finish(trace)` computes dollar cost from `PRICING` (in USD per million
tokens) and writes the trace record to both SQLite (`traces` table) and
`data/traces.jsonl`. Each trace captures:

- `trace_id`, `started_at`, `duration_ms`, `model`, `session_id`
- `blocked`, `escalated`, `confidence`, `reply_preview` (truncated to 300 chars)
- `input_tokens`, `output_tokens`, `cache_creation_input_tokens`,
  `cache_read_input_tokens`, `cost_usd`
- `guardrails` summary (placeholder counts and injection score/labels only)
- `tool_calls` (tool name, input dict, `is_error`, `duration_ms`)
- `spans` (`guardrails`, `agent`, `escalation` with per-span `duration_ms` and metadata)

## 5. CI verification

`.github/workflows/ci.yml` runs on every push to `main` and every pull request:

```bash
pip install -e ".[dev]"
pytest
python evals/run_evals.py --threshold 1.0
```

Because offline mode is deterministic and requires no secrets, every PR is
gated on all 86 unit/integration tests and a 100% pass rate across all 50
conversations.
