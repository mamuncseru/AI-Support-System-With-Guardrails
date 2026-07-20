import json

import pytest

from support_system.config import get_settings
from support_system.knowledge import KnowledgeBase
from support_system.store import SEED_ORDERS, SupportStore
from support_system.tools import TOOL_DEFINITIONS, ToolExecutor


@pytest.fixture()
def store() -> SupportStore:
    s = SupportStore.in_memory()
    yield s
    s.close()


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_docs_dir(get_settings().docs_dir)


@pytest.fixture()
def executor(kb, store) -> ToolExecutor:
    return ToolExecutor(kb=kb, store=store, customer_email="test@example.com")


# -- store ----------------------------------------------------------------


def test_orders_seeded(store):
    assert store.get_order("ORD-1001")["status"] == "delivered"
    assert len(SEED_ORDERS) == 8


def test_get_order_normalizes_case(store):
    assert store.get_order("ord-1002")["carrier"] == "FedEx"


def test_get_order_missing(store):
    assert store.get_order("ORD-9999") is None


def test_order_items_parsed(store):
    order = store.get_order("ORD-1002")
    assert isinstance(order["items"], list)
    assert order["items"][0]["name"] == "Pro Summit Tent"


def test_create_and_list_tickets(store):
    t1 = store.create_ticket("Lost parcel", "No movement for 8 days", "shipping",
                             priority="high", order_id="ORD-1005")
    t2 = store.create_ticket("Refund missing", "Refund not received", "billing")
    assert t1["ticket_id"] == "TKT-2001"
    assert t2["ticket_id"] == "TKT-2002"
    assert t1["status"] == "open"
    assert [t["ticket_id"] for t in store.list_tickets("open")] == ["TKT-2001", "TKT-2002"]


# -- tool definitions ------------------------------------------------------


def test_tool_definitions_shape():
    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert names == {"search_docs", "lookup_order", "create_ticket"}
    for tool in TOOL_DEFINITIONS:
        assert tool["input_schema"]["additionalProperties"] is False
        assert tool["strict"] is True
        assert "required" in tool["input_schema"]


# -- executor ---------------------------------------------------------------


def test_search_docs_tool(executor):
    result = executor.execute("search_docs", {"query": "express shipping cost"})
    assert not result.is_error
    payload = json.loads(result.content)
    assert payload["results"]
    assert any(r["doc"] == "shipping-and-delivery" for r in payload["results"])


def test_search_docs_empty_query(executor):
    assert executor.execute("search_docs", {"query": "  "}).is_error


def test_lookup_order_found(executor):
    result = executor.execute("lookup_order", {"order_id": "ord-1003"})
    payload = json.loads(result.content)
    assert payload["found"] is True
    assert payload["order"]["status"] == "processing"


def test_lookup_order_not_found(executor):
    payload = json.loads(executor.execute("lookup_order", {"order_id": "ORD-4242"}).content)
    assert payload["found"] is False


def test_lookup_order_bad_format(executor):
    assert executor.execute("lookup_order", {"order_id": "banana"}).is_error


def test_create_ticket_tool(executor, store):
    result = executor.execute(
        "create_ticket",
        {
            "subject": "Warranty claim",
            "body": "Zipper broke after two weeks",
            "category": "warranty",
            "priority": "normal",
            "order_id": "ORD-1008",
        },
    )
    payload = json.loads(result.content)
    assert payload["created"] is True
    ticket = store.get_ticket(payload["ticket"]["ticket_id"])
    assert ticket["customer_email"] == "test@example.com"
    assert ticket["order_id"] == "ORD-1008"


def test_unknown_tool(executor):
    result = executor.execute("delete_database", {})
    assert result.is_error
