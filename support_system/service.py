"""ChatService: the full request pipeline.

    inbound message
      → guardrails (block / redact)
      → agent tool loop + structured synthesis
      → escalation policy (review queue)
      → trace + cost persisted

This is the single entry point the API layer and the eval runner both use, so
evals exercise exactly the production path.
"""

from dataclasses import dataclass, field

from support_system.agent import ScriptedClient, SupportAgent
from support_system.agent.client import AnthropicClient
from support_system.config import Settings, get_settings
from support_system.escalation import EscalationPolicy
from support_system.guardrails import Guardrails
from support_system.guardrails.pipeline import BLOCKED_MESSAGE
from support_system.knowledge import KnowledgeBase
from support_system.store import SupportStore
from support_system.tools import ToolExecutor
from support_system.tracing import Tracer

ESCALATION_MESSAGE = (
    "I want to make sure you get an accurate answer, so I've passed your "
    "question to a human support specialist. They'll follow up with you "
    "shortly — you don't need to do anything else."
)


@dataclass
class ChatOutcome:
    reply: str
    blocked: bool = False
    escalated: bool = False
    review_id: int | None = None
    confidence: float | None = None
    sources: list[str] = field(default_factory=list)
    ticket_ids: list[str] = field(default_factory=list)
    trace_id: str = ""
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0


class ChatService:
    def __init__(
        self,
        settings: Settings | None = None,
        store: SupportStore | None = None,
        kb: KnowledgeBase | None = None,
        client=None,
        tracer: Tracer | None = None,
    ):
        self.settings = settings or get_settings()
        self.store = store or SupportStore.open(self.settings.db_path)
        self.kb = kb or KnowledgeBase.from_docs_dir(
            self.settings.docs_dir, self.settings.chunk_max_chars
        )
        if client is None:
            client = (
                AnthropicClient(self.settings.model, self.settings.max_tokens)
                if self.settings.live
                else ScriptedClient()
            )
        self.client = client
        self.guardrails = Guardrails(self.settings.injection_block_threshold)
        self.policy = EscalationPolicy(self.settings.confidence_escalation_threshold)
        self.tracer = tracer or Tracer(
            store=self.store, jsonl_path=self.settings.traces_jsonl_path
        )

    def handle_message(
        self,
        message: str,
        session_id: str | None = None,
        customer_email: str | None = None,
    ) -> ChatOutcome:
        trace = self.tracer.start(
            session_id=session_id, model=getattr(self.client, "model", None)
        )

        with trace.span("guardrails") as meta:
            report = self.guardrails.apply(message)
            trace.guardrails = report.summary()
            meta.update(report.summary())

        if report.blocked:
            trace.blocked = True
            trace.reply_preview = BLOCKED_MESSAGE
            record = self.tracer.finish(trace)
            return ChatOutcome(
                reply=BLOCKED_MESSAGE,
                blocked=True,
                trace_id=trace.trace_id,
                cost_usd=record["cost_usd"],
            )

        executor = ToolExecutor(
            kb=self.kb,
            store=self.store,
            top_k=self.settings.retrieval_top_k,
            customer_email=customer_email,
        )
        agent = SupportAgent(
            client=self.client,
            executor=executor,
            max_tool_iterations=self.settings.max_tool_iterations,
        )

        with trace.span("agent") as meta:
            result = agent.handle(report.safe_text)
            meta["iterations"] = result.iterations
            meta["api_calls"] = result.api_calls
        trace.usage = result.usage
        trace.confidence = result.answer.confidence
        trace.tool_calls = [
            {
                "name": c.name,
                "input": c.input,
                "is_error": c.is_error,
                "duration_ms": c.duration_ms,
            }
            for c in result.tool_calls
        ]

        with trace.span("escalation") as meta:
            decision = self.policy.decide(result.answer, report)
            meta["escalate"] = decision.escalate
            meta["reasons"] = decision.reasons
            review_id = None
            if decision.escalate:
                item = self.store.add_review_item(
                    customer_message=report.safe_text,
                    draft_answer=result.answer.answer,
                    confidence=result.answer.confidence,
                    reasons=decision.reasons,
                    customer_email=customer_email,
                    trace_id=trace.trace_id,
                )
                review_id = item["review_id"]
                meta["review_id"] = review_id

        if decision.escalate:
            reply = result.answer.answer if result.answer.needs_human else ESCALATION_MESSAGE
        else:
            reply = result.answer.answer

        trace.escalated = decision.escalate
        trace.reply_preview = reply
        record = self.tracer.finish(trace)

        ticket_ids = [s for s in result.answer.sources if s.startswith("TKT-")]
        return ChatOutcome(
            reply=reply,
            blocked=False,
            escalated=decision.escalate,
            review_id=review_id,
            confidence=result.answer.confidence,
            sources=result.answer.sources,
            ticket_ids=ticket_ids,
            trace_id=trace.trace_id,
            cost_usd=record["cost_usd"],
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
        )
