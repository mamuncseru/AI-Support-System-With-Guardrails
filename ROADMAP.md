# Roadmap — AI Support System with Guardrails (project #7)

Production-style customer-support system: FastAPI backend, agentic RAG over a
docs folder, order-lookup / ticket-creation tools, input guardrails (prompt
injection detection + PII redaction), confidence scoring with escalation to a
human-review queue, full tracing and cost logging, a 50-conversation eval suite
wired into GitHub Actions CI, and Docker Compose deployment.

Everything runs offline by default (deterministic scripted LLM client, hash
embedder); a live `ANTHROPIC_API_KEY` switches the agent to `claude-opus-4-8`.
One commit per phase.

## Phases

- [x] **Phase 1 — Scaffold**: git repo, `.venv`, `pyproject.toml`, package
  skeleton (`support_system/`), settings module, pytest wiring, smoke test.
- [x] **Phase 2 — Knowledge base**: authored support docs corpus (`docs/`),
  heading-aware markdown chunker, hybrid retrieval (BM25 + embedding cosine,
  reciprocal-rank fusion), deterministic hash embedder for offline use,
  ingest + search API, tests.
- [ ] **Phase 3 — Mock DB + tools**: SQLite store with seeded mock orders,
  tickets table, tool registry (`search_docs`, `lookup_order`,
  `create_ticket`) with JSON schemas + handlers, tests.
- [ ] **Phase 4 — Input guardrails**: prompt-injection detector (scored
  pattern heuristics), PII redactor (email / phone / credit card / SSN / IBAN),
  guardrail pipeline with block / redact / pass decisions, tests.
- [ ] **Phase 5 — Agent core**: Anthropic tool-use loop (adaptive thinking,
  `claude-opus-4-8`), structured final answer (answer + confidence + sources +
  escalation request), scripted offline client, confidence scoring +
  escalation policy, human-review queue, tests.
- [ ] **Phase 6 — Tracing & cost logging**: per-request tracer (spans, token
  usage, cost from pricing table), SQLite + JSONL sinks, wired through
  guardrails → agent → escalation, tests.
- [ ] **Phase 7 — FastAPI backend**: `/chat`, `/tickets`, `/review-queue`,
  `/traces`, `/health` endpoints, app factory + dependency wiring, integration
  tests via `TestClient`.
- [ ] **Phase 8 — Eval suite + CI**: 50 graded test conversations across
  8 categories, eval runner with programmatic checks + pass-rate threshold,
  JSON/markdown report, GitHub Actions workflow (tests + evals, offline).
- [ ] **Phase 9 — Deployment + docs**: Dockerfile, `docker-compose.yml`
  (healthcheck, volume, key passthrough), README with mermaid architecture
  diagram and runbook.

## Conventions

- Commits: `Phase N: <summary>` — one commit per phase, roadmap checked off in
  the same commit that completes the phase.
- Tests must pass offline (no API keys, no network) before each commit.
- Live mode is config-driven (`SUPPORT_LIVE=1` + `ANTHROPIC_API_KEY`); nothing
  in tests or CI depends on it.
