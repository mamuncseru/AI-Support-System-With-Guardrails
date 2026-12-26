# 02 · Hybrid RAG knowledge base

In this tutorial you will load the 6 Northwind Outfitters help-center markdown
documents from `docs/` into `KnowledgeBase`, and compare hybrid retrieval
scores on an in-domain policy question versus an off-topic query.

## Load and query the index

```python
from pathlib import Path
from support_system.knowledge import KnowledgeBase

kb = KnowledgeBase.from_docs_dir(Path("docs"))
print(f"Loaded {len(kb.chunks)} chunks from 6 docs")

for query in [
    "How long do I have to return an item?",
    "What is the price of bitcoin today?",
]:
    hits = kb.search(query, top_k=3)
    print(f"\nQuery: {query!r}")
    for h in hits:
        print(
            f"  {h.chunk.chunk_id:42s} "
            f"rrf={h.score:.4f} bm25={h.bm25_score:.2f} cos={h.vector_score:.3f}"
        )
```

Output:

```text
Loaded 31 chunks from 6 docs

Query: 'How long do I have to return an item?'
  troubleshooting::wrong-item-received       rrf=0.0328 bm25=4.98 cos=0.326
  returns-and-refunds::return-window-and-conditions rrf=0.0323 bm25=4.32 cos=0.266
  returns-and-refunds::return-shipping-fees  rrf=0.0315 bm25=4.00 cos=0.231

Query: 'What is the price of bitcoin today?'
  billing-and-payments::invoices-and-receipts rrf=0.0320 bm25=0.49 cos=0.291
  billing-and-payments::when-your-card-is-charged rrf=0.0307 bm25=0.59 cos=0.213
  shipping-and-delivery::order-tracking      rrf=0.0293 bm25=0.57 cos=0.170
```

## Why raw scores matter alongside RRF

Look closely at the two `rrf` columns:

- For `"How long do I have to return an item?"`, the top RRF score is `0.0328`.
- For `"What is the price of bitcoin today?"`, the top RRF score is **still**
  `0.0320`!

Because Reciprocal-Rank Fusion ($1/(60 + r_{\text{BM25}}) + 1/(60 + r_{\text{vec}})$)
only sees *ranks*, rank 1 in an off-topic query looks almost identical to rank 1
in a relevant query.

Now compare the **raw `bm25` column**: `4.98 / 4.32 / 4.00` for the return
question versus `0.49 / 0.59 / 0.57` for the bitcoin question. That is why
`ToolExecutor._run_search_docs` returns both `bm25` and `cosine` to the agent:
weak raw scores tell the agent the knowledge base does not cover the question,
so it drops `confidence` below `0.55` and triggers human escalation instead of
hallucinating.
