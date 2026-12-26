# Roadmap

All **9 phases** are complete. The project was built one commit per phase, with
every phase verified offline before committing.

| Phase | Scope | Status |
| --- | --- | --- |
| **Phase 1 — Scaffold** | Git repo, `.venv`, `pyproject.toml`, `support_system/` skeleton, `Settings`, pytest wiring, smoke test | ✅ Done |
| **Phase 2 — Knowledge base** | 6 authored Northwind Outfitters support docs (`docs/`), heading-aware markdown chunker (31 chunks), hybrid BM25 + 384-dim cosine RRF index, deterministic hash embedder, tests | ✅ Done |
| **Phase 3 — Mock DB + tools** | SQLite store with 8 seeded mock orders (`ORD-1001`–`ORD-1008`), tickets table, strict tool schemas (`search_docs`, `lookup_order`, `create_ticket`), `ToolExecutor`, tests | ✅ Done |
| **Phase 4 — Input guardrails** | Weighted pattern prompt-injection detector, priority-ordered PII redactor (email, SSN, IBAN, Luhn-checked card, phone), `Guardrails` pipeline, tests | ✅ Done |
| **Phase 5 — Agent core** | `AnthropicClient` (`claude-opus-4-8`, adaptive thinking, structured output), `ScriptedClient` (offline), `SupportAgent` tool loop + synthesis, `EscalationPolicy`, human-review queue, tests | ✅ Done |
| **Phase 6 — Tracing & cost logging** | Per-request `Tracer` with timed spans, token accounting, per-model `PRICING` table, SQLite + JSONL sinks, `ChatService` pipeline, tests | ✅ Done |
| **Phase 7 — FastAPI backend** | `/health`, `/chat`, `/tickets`, `/review-queue`, `/review-queue/{id}/resolve`, `/traces` endpoints, `create_app` factory, `TestClient` integration tests | ✅ Done |
| **Phase 8 — Eval suite + CI** | 50 graded conversations across 8 categories (`evals/conversations.jsonl`), `evals/run_evals.py` with programmatic checks and `--threshold 1.0` CI gate, GitHub Actions workflow | ✅ Done |
| **Phase 9 — Deployment + docs** | `Dockerfile` (non-root `appuser`, `/health` healthcheck), `docker-compose.yml` (`support-data` volume, `SUPPORT_LIVE` + `ANTHROPIC_API_KEY` passthrough), README with mermaid architecture diagram | ✅ Done |

## Project conventions

- **One commit per phase**: each phase landed as `Phase N: <summary>` with
  `ROADMAP.md` updated in the same commit.
- **Offline by default**: all 86 tests and all 50 evals run without API keys or
  network access.
- **Config-driven live mode**: `SUPPORT_LIVE=1` + `ANTHROPIC_API_KEY` switches
  to `claude-opus-4-8` without modifying any code path.

For the original checklist in the repository root, see `ROADMAP.md`.
