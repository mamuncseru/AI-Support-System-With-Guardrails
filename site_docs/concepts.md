# Concepts

This page explains the five architectural choices that distinguish this system
from a minimal RAG wrapper.

---

## 1. Guardrails before the model

Prompt-injection defenses that rely solely on the system prompt fail because
untrusted user input shares the same context window as instructions. Here,
`Guardrails.apply` runs **outside and ahead of** the LLM.

### Weighted pattern ensemble

Each pattern $i$ in `support_system/guardrails/injection.py` carries a weight
$w_i \in (0, 1]$ and a label (`instruction_override`, `prompt_extraction`,
`persona_hijack`, `role_smuggling`, `policy_manipulation`). Matched weights
combine as a noisy-OR score:

$$
s = 1 - \prod_{i \in M} (1 - w_i)
$$

A single high-confidence match (e.g., `ignore ... instructions` at $w = 0.85$)
exceeds the block threshold (`0.7`) on its own, while two moderate signals
(e.g., `your instructions say` at $0.5$ and `give me a full refund without
return` at $0.6$) combine to $1 - (0.5)(0.4) = 0.80$ and also block.

Sub-threshold signals in $[0.4, 0.7)$ are not discarded: they are recorded in
`GuardrailReport` and later trigger the escalation policy so a human reviews
the draft.

### Priority-ordered PII redaction

`redact_pii` runs five regex passes in strict priority order so high-precision
types claim spans before looser patterns can overlap them:

1. `email`
2. `ssn` (`\d{3}-\d{2}-\d{4}`)
3. `iban`
4. `card` (13–19 digits with optional space/dash separators, **Luhn-validated**
   so order IDs and tracking numbers are not falsely redacted)
5. `phone` (7–15 digits with separators)

Detected values are replaced with numbered placeholders (`[EMAIL_1]`,
`[CARD_1]`, …). Raw values exist only in the in-memory `RedactionResult`; the
agent, `review_queue`, SQLite `traces`, and `traces.jsonl` never see them.

---

## 2. Retrieval that can say "no"

`KnowledgeBase` (`support_system/knowledge/index.py`) combines two complementary
signals over heading-aware markdown chunks (`## ` sections, max 1,600 chars,
split on paragraph boundaries):

- **Okapi BM25** ($k_1 = 1.5, b = 0.75$) with stopword removal and light plural
  folding (`_norm`).
- **384-dimensional hashed-feature embeddings** (`embedder.py`): MD5-hashed
  word unigrams, word bigrams, and character trigrams, L2-normalized and scored
  by cosine similarity.

The two ranked lists are fused with **Reciprocal-Rank Fusion** ($k = 60$):

$$
\text{RRF}(d) = \frac{1}{60 + r_{\text{BM25}}(d)} + \frac{1}{60 + r_{\text{vec}}(d)}
$$

Because RRF depends only on *ranks*, even a completely off-topic query (such as
"What is the price of bitcoin today?") receives a rank-1 RRF score around
`0.032`. To prevent hallucinations, `search_docs` returns the **raw `bm25` and
`cosine` scores** alongside the RRF score so the agent can recognize weak
retrieval and lower its confidence.

---

## 3. Structured synthesis and confidence with teeth

Tool use and final answer generation are separated into two phases in
`SupportAgent.handle`:

1. **Tool loop** (up to `max_tool_iterations = 6`): the model calls
   `search_docs`, `lookup_order`, and/or `create_ticket` using strict JSON
   schemas (`"strict": True`).
2. **Synthesis call**: tools are removed and `output_schema=FINAL_ANSWER_SCHEMA`
   forces a JSON `AgentAnswer` with `answer`, `confidence` ($\in [0, 1]$),
   `sources`, `needs_human`, and `reason`.

`EscalationPolicy` enforces hard thresholds on that output:

| Trigger | Threshold / condition | Result |
| --- | --- | --- |
| Explicit handoff | `answer.needs_human == True` | Escalate; return agent's handoff message |
| Low confidence | `answer.confidence < 0.55` | Escalate; hold draft in `review_queue`, send `ESCALATION_MESSAGE` |
| Suspicious input | `0.4 <= injection.score < 0.7` | Escalate; hold draft for human review |
| Parse failure | Invalid JSON / schema error | `FALLBACK_ANSWER` (`confidence=0.0`, `needs_human=True`) → escalate |

---

## 4. Offline-first dual-client design

Both `AnthropicClient` and `ScriptedClient` implement the same single method:

```python
client.create(system=..., messages=..., tools=None, output_schema=None)
```

- **Offline default (`SUPPORT_LIVE=0`)**: `ScriptedClient` drives the exact
  same tool loop, `ToolExecutor`, `KnowledgeBase`, `SupportStore`,
  `EscalationPolicy`, and `Tracer`. Tests, evals, and Docker builds are fast,
  deterministic, and cost `$0`.
- **Live mode (`SUPPORT_LIVE=1`)**: `AnthropicClient` calls `claude-opus-4-8`
  with adaptive thinking (`thinking={"type": "adaptive"}`), strict tool
  definitions, and `output_config={"format": {"type": "json_schema", ...}}`.

---

## 5. Auditable cost accounting

`support_system/tracing.py` computes per-request cost from a pricing table (USD
per million tokens):

| Model | Input | Output | Cache write (1.25×) | Cache read (0.1×) |
| --- | --- | --- | --- | --- |
| `claude-opus-4-8` | \$5.00 | \$25.00 | \$6.25 | \$0.50 |
| `scripted-support-model` | \$0.00 | \$0.00 | \$0.00 | \$0.00 |

Every request writes a self-contained trace record to both SQLite (`GET /traces`,
`GET /traces/{trace_id}`) and append-only JSONL (`data/traces.jsonl`).
