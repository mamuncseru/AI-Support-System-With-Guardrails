from pathlib import Path

import pytest

from support_system.config import get_settings
from support_system.knowledge import KnowledgeBase, chunk_markdown
from support_system.knowledge.embedder import cosine, embed

DOCS_DIR = get_settings().docs_dir


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_docs_dir(DOCS_DIR)


def test_docs_corpus_exists():
    assert len(list(DOCS_DIR.glob("*.md"))) == 6


def test_chunker_sections():
    text = Path(DOCS_DIR / "returns-and-refunds.md").read_text()
    chunks = chunk_markdown("returns-and-refunds", text)
    sections = {c.section for c in chunks}
    assert "Return window and conditions" in sections
    assert all(c.title == "Returns and Refunds" for c in chunks)
    assert all(c.chunk_id.startswith("returns-and-refunds::") for c in chunks)


def test_chunker_splits_long_sections():
    body = "\n\n".join(f"Paragraph {i} " + "x" * 200 for i in range(10))
    text = f"# Long Doc\n\n## Big Section\n\n{body}\n"
    chunks = chunk_markdown("long-doc", text, max_chars=500)
    assert len(chunks) > 1
    assert all(c.section == "Big Section" for c in chunks)


def test_embedder_deterministic():
    assert embed("return policy") == embed("return policy")
    assert cosine(embed("return policy"), embed("return policy")) == pytest.approx(1.0)


def test_search_returns_relevant_doc(kb):
    results = kb.search("How long do I have to return an item for a refund?")
    assert results
    assert results[0].chunk.doc == "returns-and-refunds"


@pytest.mark.parametrize(
    "query,expected_doc",
    [
        ("how much does express shipping cost", "shipping-and-delivery"),
        ("I was charged twice for my order", "billing-and-payments"),
        ("how do I enable two-factor authentication", "account-management"),
        ("is water damage covered by the warranty", "product-warranty"),
        ("my order is stuck in processing", "troubleshooting"),
    ],
)
def test_search_top3_hit(kb, query, expected_doc):
    docs = [r.chunk.doc for r in kb.search(query, top_k=3)]
    assert expected_doc in docs


def test_search_respects_top_k(kb):
    assert len(kb.search("shipping", top_k=2)) == 2


def test_search_result_has_component_ranks(kb):
    top = kb.search("prepaid return label fee")[0]
    assert top.bm25_rank is not None or top.vector_rank is not None
    assert top.score > 0
