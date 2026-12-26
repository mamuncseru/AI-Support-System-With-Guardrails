# 04 · FastAPI backend and eval gate

In this tutorial you will exercise the FastAPI endpoints with `TestClient`
(including resolving a human-review queue item) and then run the 50-conversation
eval gate.

## Exercise the FastAPI backend

`create_app(service=...)` accepts an injected `ChatService`, so you can test
every HTTP endpoint against an in-memory SQLite store without touching
`data/support.db`.

```python
from fastapi.testclient import TestClient
from support_system.api.app import create_app
from support_system.service import ChatService
from support_system.store import SupportStore
from support_system.tracing import Tracer

store = SupportStore.in_memory()
svc = ChatService(store=store, tracer=Tracer(store=store, jsonl_path=None))
app = create_app(service=svc)

with TestClient(app) as client:
    print("GET /health ->", client.get("/health").json())

    r = client.post("/chat", json={"message": "Where is my order ORD-1002?"}).json()
    print(
        "POST /chat (order) ->",
        {k: r[k] for k in ("blocked", "escalated", "confidence", "sources", "cost_usd")},
    )

    esc = client.post("/chat", json={"message": "Do you sell live llamas?"}).json()
    print(
        "POST /chat (escalated) ->",
        {k: esc[k] for k in ("escalated", "review_id", "confidence")},
    )

    rid = esc["review_id"]
    resolved = client.post(
        f"/review-queue/{rid}/resolve",
        json={
            "resolved_by": "maya@northwind.example",
            "resolution": "Informed customer we only sell outdoor gear.",
        },
    ).json()
    print(
        "POST /review-queue/{id}/resolve ->",
        {k: resolved[k] for k in ("review_id", "status", "resolved_by")},
    )
    print("GET /traces count ->", len(client.get("/traces").json()))

store.close()
```

Output:

```text
GET /health -> {'status': 'ok', 'live': False, 'model': 'scripted-support-model', 'docs_chunks': 31}
POST /chat (order) -> {'blocked': False, 'escalated': False, 'confidence': 0.92, 'sources': ['ORD-1002'], 'cost_usd': 0.0}
POST /chat (escalated) -> {'escalated': True, 'review_id': 1, 'confidence': 0.4}
POST /review-queue/{id}/resolve -> {'review_id': 1, 'status': 'resolved', 'resolved_by': 'maya@northwind.example'}
GET /traces count -> 2
```

Posting to `/review-queue/1/resolve` a second time returns HTTP `409 Conflict`
(`"review item already resolved"`).

## Run the 50-conversation eval gate

```bash
python evals/run_evals.py --threshold 1.0
```

Each line of `evals/conversations.jsonl` specifies a message, category, and
programmatic checks (`blocked`, `escalated`, `min_confidence`, `max_confidence`,
`reply_contains_any`, `reply_not_contains`, `sources_any_prefix`,
`tools_called`, `tools_not_called`, `ticket_created`, `ticket_category`,
`ticket_priority`, `pii_counts`, `absent_from_trace`, `review_item_created`).

The runner prints `[PASS]`/`[FAIL]` per conversation, writes
`results/eval_report.json`, `results/eval_report.md`, and
`results/eval_traces.jsonl`, and exits `0` only if `pass_rate >= threshold`:

```text
50/50 passed (100%); threshold 100%; cost $0.0000
```
