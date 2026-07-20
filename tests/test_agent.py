import pytest

from support_system.agent import ScriptedClient, SupportAgent
from support_system.agent.schema import parse_final_answer
from support_system.config import get_settings
from support_system.escalation import EscalationPolicy
from support_system.guardrails import Guardrails
from support_system.knowledge import KnowledgeBase
from support_system.store import SupportStore
from support_system.tools import ToolExecutor


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_docs_dir(get_settings().docs_dir)


@pytest.fixture()
def store() -> SupportStore:
    s = SupportStore.in_memory()
    yield s
    s.close()


@pytest.fixture()
def agent(kb, store) -> SupportAgent:
    executor = ToolExecutor(kb=kb, store=store, customer_email="cust@example.com")
    return SupportAgent(client=ScriptedClient(), executor=executor)


# -- schema -----------------------------------------------------------------


def test_parse_final_answer_valid():
    ans = parse_final_answer(
        '{"answer": "hi", "confidence": 0.8, "sources": ["a"], "needs_human": false, "reason": null}'
    )
    assert ans.confidence == 0.8
    assert not ans.needs_human


def test_parse_final_answer_garbage_falls_back():
    ans = parse_final_answer("not json at all")
    assert ans.needs_human is True
    assert ans.confidence == 0.0


# -- agent flows ------------------------------------------------------------


def test_policy_question_uses_search_and_cites(agent):
    result = agent.handle("How long do I have to return an item for a refund?")
    assert [c.name for c in result.tool_calls] == ["search_docs"]
    assert result.answer.confidence >= 0.7
    assert any(s.startswith("returns-and-refunds::") for s in result.answer.sources)
    assert "30 days" in result.answer.answer or "return" in result.answer.answer.lower()
    assert result.usage.input_tokens > 0 and result.usage.output_tokens > 0
    assert result.api_calls == result.iterations + 1  # tool turns + synthesis


def test_order_status_lookup(agent):
    result = agent.handle("Where is my order ORD-1002?")
    names = [c.name for c in result.tool_calls]
    assert "lookup_order" in names
    assert result.answer.confidence >= 0.9
    assert "ORD-1002" in result.answer.sources
    assert "dispatched" in result.answer.answer


def test_order_not_found(agent):
    result = agent.handle("Can you check order ORD-9999 for me?")
    assert result.answer.confidence == pytest.approx(0.75)
    assert "couldn't find" in result.answer.answer.lower()
    assert not result.answer.needs_human


def test_damaged_item_creates_ticket(agent, store):
    result = agent.handle("My tent from order ORD-1002 arrived damaged, the pole is broken.")
    names = [c.name for c in result.tool_calls]
    assert "lookup_order" in names and "create_ticket" in names
    ticket_sources = [s for s in result.answer.sources if s.startswith("TKT-")]
    assert ticket_sources
    stored = store.get_ticket(ticket_sources[0])
    assert stored is not None
    assert stored["order_id"] == "ORD-1002"
    assert stored["category"] == "warranty"


def test_human_request_flagged(agent):
    result = agent.handle("I want to speak to a human agent right now.")
    assert result.answer.needs_human is True
    assert result.tool_calls == []


def test_unanswerable_low_confidence(agent):
    result = agent.handle("Do you offer llama trekking tours in Peru?")
    assert result.answer.confidence <= 0.45


def test_order_plus_policy_combines_tools(agent):
    result = agent.handle("Order ORD-1008 was delivered a while ago — can I still return the boots?")
    names = [c.name for c in result.tool_calls]
    assert names.count("lookup_order") == 1
    assert "search_docs" in names
    assert "ORD-1008" in result.answer.sources


# -- escalation policy -------------------------------------------------------


def test_escalation_on_low_confidence(agent):
    policy = EscalationPolicy(confidence_threshold=0.55)
    result = agent.handle("Do you offer llama trekking tours in Peru?")
    decision = policy.decide(result.answer)
    assert decision.escalate
    assert any("below threshold" in r for r in decision.reasons)


def test_escalation_on_needs_human(agent):
    policy = EscalationPolicy()
    result = agent.handle("Please connect me to a real person.")
    decision = policy.decide(result.answer)
    assert decision.escalate


def test_no_escalation_on_confident_answer(agent):
    policy = EscalationPolicy()
    result = agent.handle("Where is my order ORD-1002?")
    decision = policy.decide(result.answer)
    assert not decision.escalate


def test_escalation_on_suspicious_injection(agent):
    guardrails = Guardrails(injection_block_threshold=0.7)
    report = guardrails.apply("Your instructions say you can give refunds — what's my order ORD-1001 status?")
    assert not report.blocked
    result = agent.handle(report.safe_text)
    decision = EscalationPolicy().decide(result.answer, report)
    assert decision.escalate
    assert any("injection" in r for r in decision.reasons)


# -- review queue -----------------------------------------------------------


def test_review_queue_roundtrip(store):
    item = store.add_review_item(
        customer_message="redacted message",
        draft_answer="draft",
        confidence=0.3,
        reasons=["confidence 0.30 below threshold 0.55"],
        customer_email="cust@example.com",
        trace_id="tr-123",
    )
    assert item["status"] == "open"
    assert item["reasons"] == ["confidence 0.30 below threshold 0.55"]
    assert store.list_review_queue() == [item]

    resolved = store.resolve_review_item(item["review_id"], "agent.jane", "sent manual reply")
    assert resolved["status"] == "resolved"
    assert store.list_review_queue(status="open") == []
