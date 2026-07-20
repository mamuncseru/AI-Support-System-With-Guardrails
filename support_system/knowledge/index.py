"""Hybrid retrieval: Okapi BM25 + embedding cosine, fused with reciprocal-rank fusion."""

import math
import re
from dataclasses import dataclass
from pathlib import Path

from support_system.knowledge.chunker import Chunk, chunk_markdown
from support_system.knowledge.embedder import cosine, embed

_token_re = re.compile(r"[a-z0-9]+")

RRF_K = 60

# Function words carry no relevance signal but inflate BM25 scores of long
# natural-language queries; dropping them keeps raw scores usable as a
# confidence signal.
_STOPWORDS = frozenset(
    """a an and are as at be but by can could did do doe for from get got had
    ha have he her him hi how i if in into it its me my no not of on or our
    she should so some than that the their them then there these they thi to
    u wa we were what when where which who why will with would you your""".split()
)


def _norm(token: str) -> str:
    # Cheap plural folding so "item" matches "items" without a stemmer dep.
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _tokenize(text: str) -> list[str]:
    tokens = (_norm(t) for t in _token_re.findall(text.lower()))
    return [t for t in tokens if t not in _STOPWORDS]


@dataclass(frozen=True)
class SearchResult:
    chunk: Chunk
    score: float        # fused RRF score (rank-based; use raw scores for relevance)
    bm25_rank: int | None
    vector_rank: int | None
    bm25_score: float = 0.0
    vector_score: float = 0.0


class _BM25:
    """Okapi BM25 (k1=1.5, b=0.75) over tokenized chunks."""

    def __init__(self, corpus_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.doc_tokens = corpus_tokens
        self.doc_len = [len(t) for t in corpus_tokens]
        self.avg_len = sum(self.doc_len) / len(self.doc_len) if corpus_tokens else 0.0
        self.tf: list[dict[str, int]] = []
        df: dict[str, int] = {}
        for tokens in corpus_tokens:
            counts: dict[str, int] = {}
            for tok in tokens:
                counts[tok] = counts.get(tok, 0) + 1
            self.tf.append(counts)
            for tok in counts:
                df[tok] = df.get(tok, 0) + 1
        n = len(corpus_tokens)
        self.idf = {
            tok: math.log((n - d + 0.5) / (d + 0.5) + 1.0) for tok, d in df.items()
        }

    def scores(self, query_tokens: list[str]) -> list[float]:
        out = []
        for i in range(len(self.doc_tokens)):
            score = 0.0
            norm = self.k1 * (1 - self.b + self.b * self.doc_len[i] / self.avg_len)
            for tok in query_tokens:
                f = self.tf[i].get(tok, 0)
                if f:
                    score += self.idf.get(tok, 0.0) * f * (self.k1 + 1) / (f + norm)
            out.append(score)
        return out


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk]):
        if not chunks:
            raise ValueError("KnowledgeBase requires at least one chunk")
        self.chunks = chunks
        self._bm25 = _BM25([_tokenize(c.display) for c in chunks])
        self._vectors = [embed(c.display) for c in chunks]

    @classmethod
    def from_docs_dir(cls, docs_dir: Path, max_chars: int = 1600) -> "KnowledgeBase":
        chunks: list[Chunk] = []
        for path in sorted(docs_dir.glob("*.md")):
            chunks.extend(chunk_markdown(path.stem, path.read_text(), max_chars))
        return cls(chunks)

    def search(self, query: str, top_k: int = 4) -> list[SearchResult]:
        bm25_scores = self._bm25.scores(_tokenize(query))
        qvec = embed(query)
        vec_scores = [cosine(qvec, v) for v in self._vectors]

        bm25_rank = _ranks(bm25_scores)
        vec_rank = _ranks(vec_scores)

        fused: list[tuple[float, int]] = []
        for i in range(len(self.chunks)):
            score = 0.0
            if bm25_rank[i] is not None:
                score += 1.0 / (RRF_K + bm25_rank[i])
            if vec_rank[i] is not None:
                score += 1.0 / (RRF_K + vec_rank[i])
            fused.append((score, i))
        fused.sort(key=lambda t: (-t[0], t[1]))

        return [
            SearchResult(
                chunk=self.chunks[i],
                score=score,
                bm25_rank=bm25_rank[i],
                vector_rank=vec_rank[i],
                bm25_score=round(bm25_scores[i], 4),
                vector_score=round(vec_scores[i], 4),
            )
            for score, i in fused[:top_k]
            if score > 0
        ]


def _ranks(scores: list[float]) -> list[int | None]:
    """1-based rank per index for positive scores; None for zero/negative."""
    order = sorted(
        (i for i, s in enumerate(scores) if s > 0),
        key=lambda i: -scores[i],
    )
    ranks: list[int | None] = [None] * len(scores)
    for rank, i in enumerate(order, start=1):
        ranks[i] = rank
    return ranks
