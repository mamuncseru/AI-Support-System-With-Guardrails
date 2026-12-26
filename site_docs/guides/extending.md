# Extending tools and guardrails

The package is structured around small, single-responsibility modules so you
can add new support tools, guardrail patterns, or knowledge-base documents
without changing `ChatService`.

## Adding a knowledge-base document

Drop a new `.md` file into `docs/` with an H1 title (`# Title`) and H2 sections
(`## Section`). `KnowledgeBase.from_docs_dir` picks up every `docs/*.md` file
automatically, splits on `## ` headings (and paragraph boundaries above
`chunk_max_chars = 1600`), and indexes it into both BM25 and the 384-dim
hashed-feature vector store.

## Adding a support tool

1. **Declare the schema** in `support_system/tools/definitions.py`
   (`TOOL_DEFINITIONS`). Keep `"strict": True` and `"additionalProperties": False`,
   and describe *when* the agent should call the tool in `description`.
2. **Implement the handler** as `_run_<tool_name>(self, tool_input: dict) -> ToolResult`
   on `ToolExecutor` in `support_system/tools/executor.py`. `ToolExecutor.execute`
   dispatches dynamically via `getattr(self, f"_run_{name}", None)` and catches
   exceptions so tool errors are returned to the model with `is_error=True`.
3. **Add tests** in `tests/test_store_and_tools.py` and optionally add eval
   cases to `evals/conversations.jsonl`.

## Tuning or extending guardrails

- **Prompt-injection patterns**: append `(regex, weight, label)` tuples to
  `_PATTERNS` in `support_system/guardrails/injection.py`. Weights combine via
  $1 - \prod (1 - w_i)$.
- **Block vs. escalation thresholds**:
  - Block threshold defaults to `0.7` (`SUPPORT_INJECTION_BLOCK_THRESHOLD`).
  - Suspicious escalation floor is `SUSPICIOUS_INJECTION_FLOOR = 0.4` in
    `support_system/escalation.py`.
- **PII entity types**: add a `(regex, etype, validator)` tuple to `passes` in
  `support_system/guardrails/pii.py`. Place higher-precision patterns earlier
  in `passes` so they claim character spans before looser patterns run.

## Swapping the embedder

`support_system/knowledge/embedder.py` exposes two functions:
`embed(text: str) -> list[float]` and `cosine(a: list[float], b: list[float]) -> float`.
To move from the hermetic 384-dim hash embedder to a dense embedding model for
a large corpus, replace `embed` while keeping the same signature.
