"""Per-request tracing with token accounting and cost computation.

A ``Trace`` collects timed spans plus request-level facts (guardrail summary,
tool calls, usage, cost). ``Tracer.finish`` persists the record to SQLite and
appends a JSONL line — both views contain placeholders only, never raw PII.
"""

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from support_system.agent.client import Usage
from support_system.store import SupportStore

# USD per million tokens.
PRICING = {
    "claude-opus-4-8": {
        "input": 5.00,
        "output": 25.00,
        "cache_write": 6.25,   # 1.25x input
        "cache_read": 0.50,    # 0.1x input
    },
    "scripted-support-model": {"input": 0.0, "output": 0.0, "cache_write": 0.0, "cache_read": 0.0},
}


def compute_cost(model: str, usage: Usage) -> float:
    rates = PRICING.get(model)
    if rates is None:
        return 0.0
    cost = (
        usage.input_tokens * rates["input"]
        + usage.output_tokens * rates["output"]
        + usage.cache_creation_input_tokens * rates["cache_write"]
        + usage.cache_read_input_tokens * rates["cache_read"]
    ) / 1_000_000
    return round(cost, 6)


@dataclass
class Span:
    name: str
    started_at: str
    duration_ms: float
    metadata: dict = field(default_factory=dict)


@dataclass
class Trace:
    trace_id: str
    started_at: str
    session_id: str | None = None
    model: str | None = None
    spans: list[Span] = field(default_factory=list)
    guardrails: dict | None = None
    tool_calls: list[dict] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    cost_usd: float = 0.0
    confidence: float | None = None
    blocked: bool = False
    escalated: bool = False
    reply_preview: str = ""
    _t0: float = field(default_factory=time.perf_counter, repr=False)

    @contextmanager
    def span(self, name: str, **metadata):
        started = datetime.now(timezone.utc).isoformat()
        t0 = time.perf_counter()
        meta: dict = dict(metadata)
        try:
            yield meta
        finally:
            self.spans.append(
                Span(
                    name=name,
                    started_at=started,
                    duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                    metadata=meta,
                )
            )

    def to_record(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "started_at": self.started_at,
            "duration_ms": round((time.perf_counter() - self._t0) * 1000, 2),
            "session_id": self.session_id,
            "model": self.model,
            "blocked": self.blocked,
            "escalated": self.escalated,
            "confidence": self.confidence,
            "input_tokens": self.usage.input_tokens,
            "output_tokens": self.usage.output_tokens,
            "cache_creation_input_tokens": self.usage.cache_creation_input_tokens,
            "cache_read_input_tokens": self.usage.cache_read_input_tokens,
            "cost_usd": self.cost_usd,
            "guardrails": self.guardrails,
            "tool_calls": self.tool_calls,
            "spans": [
                {
                    "name": s.name,
                    "started_at": s.started_at,
                    "duration_ms": s.duration_ms,
                    "metadata": s.metadata,
                }
                for s in self.spans
            ],
            "reply_preview": self.reply_preview[:300],
        }


class Tracer:
    def __init__(self, store: SupportStore | None = None, jsonl_path: Path | None = None):
        self.store = store
        self.jsonl_path = jsonl_path

    def start(self, session_id: str | None = None, model: str | None = None) -> Trace:
        return Trace(
            trace_id=f"tr-{uuid.uuid4().hex[:12]}",
            started_at=datetime.now(timezone.utc).isoformat(),
            session_id=session_id,
            model=model,
        )

    def finish(self, trace: Trace) -> dict:
        trace.cost_usd = compute_cost(trace.model or "", trace.usage)
        record = trace.to_record()
        if self.store is not None:
            self.store.add_trace(record)
        if self.jsonl_path is not None:
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with self.jsonl_path.open("a") as f:
                f.write(json.dumps(record) + "\n")
        return record
