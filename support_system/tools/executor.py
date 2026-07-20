"""Executes tool calls emitted by the agent against the KB and the store."""

import json
import re
from dataclasses import dataclass, field

from support_system.knowledge import KnowledgeBase
from support_system.store import SupportStore

_ORDER_ID_RE = re.compile(r"^ORD-\d{3,6}$", re.IGNORECASE)


@dataclass
class ToolResult:
    content: str            # JSON string fed back to the model
    is_error: bool = False
    data: dict | list | None = field(default=None, repr=False)  # parsed, for tracing/evals


class ToolExecutor:
    def __init__(
        self,
        kb: KnowledgeBase,
        store: SupportStore,
        top_k: int = 4,
        customer_email: str | None = None,
    ):
        self.kb = kb
        self.store = store
        self.top_k = top_k
        self.customer_email = customer_email

    def execute(self, name: str, tool_input: dict) -> ToolResult:
        try:
            handler = getattr(self, f"_run_{name}", None)
            if handler is None:
                return ToolResult(
                    json.dumps({"error": f"unknown tool: {name}"}), is_error=True
                )
            return handler(tool_input)
        except Exception as exc:  # tool errors go back to the model, not up the stack
            return ToolResult(json.dumps({"error": str(exc)}), is_error=True)

    def _run_search_docs(self, tool_input: dict) -> ToolResult:
        query = str(tool_input.get("query", "")).strip()
        if not query:
            return ToolResult(json.dumps({"error": "query must not be empty"}), is_error=True)
        results = self.kb.search(query, top_k=self.top_k)
        payload = [
            {
                "chunk_id": r.chunk.chunk_id,
                "doc": r.chunk.doc,
                "section": f"{r.chunk.title} — {r.chunk.section}",
                "text": r.chunk.text,
                "score": round(r.score, 4),
                "bm25": r.bm25_score,
                "cosine": r.vector_score,
            }
            for r in results
        ]
        return ToolResult(json.dumps({"results": payload}), data=payload)

    def _run_lookup_order(self, tool_input: dict) -> ToolResult:
        order_id = str(tool_input.get("order_id", "")).strip().upper()
        if not _ORDER_ID_RE.match(order_id):
            return ToolResult(
                json.dumps(
                    {"error": f"invalid order id format: {order_id!r} (expected ORD-XXXX)"}
                ),
                is_error=True,
            )
        order = self.store.get_order(order_id)
        if order is None:
            return ToolResult(
                json.dumps({"found": False, "order_id": order_id}),
                data={"found": False, "order_id": order_id},
            )
        payload = {"found": True, "order": order}
        return ToolResult(json.dumps(payload), data=payload)

    def _run_create_ticket(self, tool_input: dict) -> ToolResult:
        ticket = self.store.create_ticket(
            subject=str(tool_input["subject"]).strip(),
            body=str(tool_input["body"]).strip(),
            category=str(tool_input.get("category", "other")),
            priority=str(tool_input.get("priority") or "normal"),
            customer_email=self.customer_email,
            order_id=tool_input.get("order_id"),
        )
        payload = {"created": True, "ticket": ticket}
        return ToolResult(json.dumps(payload), data=payload)
