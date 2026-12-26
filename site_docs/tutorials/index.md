# Tutorials

Four hands-on walkthroughs covering every layer of the support system. Every
snippet runs locally offline with no API keys and no model downloads.

| # | Tutorial | What you'll build / inspect | Time |
| --- | --- | --- | --- |
| 01 | [Guardrails: injection and PII](guardrails.md) | Score prompt injections, redact Luhn-validated cards and emails, inspect `GuardrailReport.summary()` | 10 min |
| 02 | [Hybrid RAG knowledge base](hybrid-rag.md) | Load the 31 chunks from `docs/`, run BM25 + cosine RRF search, compare in-domain vs. off-topic raw scores | 10 min |
| 03 | [Agent, escalation, and tracing](agent-and-escalation.md) | Drive `ChatService.handle_message` across all four outcomes and inspect SQLite spans & `review_queue` | 15 min |
| 04 | [FastAPI backend and eval gate](api-and-evals.md) | Exercise every HTTP endpoint with `TestClient`, resolve a review item, and run the 50-conversation eval gate | 15 min |
