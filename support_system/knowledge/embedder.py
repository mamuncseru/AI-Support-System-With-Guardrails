"""Deterministic hashed-feature embedder.

Maps word unigrams/bigrams and character trigrams into a fixed-dimension
vector via md5 hashing, L2-normalized. No model download, no network — the
same text always yields the same vector, which keeps tests, CI, and Docker
builds hermetic. Quality is adequate for a small curated corpus; swap in a
real embedding model behind the same `embed` signature for production scale.
"""

import hashlib
import math
import re

DIM = 384

_word_re = re.compile(r"[a-z0-9]+")


def _norm(token: str) -> str:
    # Same plural folding as the BM25 tokenizer, so both views agree.
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _features(text: str) -> list[str]:
    words = [_norm(w) for w in _word_re.findall(text.lower())]
    feats = list(words)
    feats += [f"{a}_{b}" for a, b in zip(words, words[1:])]
    joined = " ".join(words)
    feats += [joined[i : i + 3] for i in range(len(joined) - 2)]
    return feats


def embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    for feat in _features(text):
        digest = hashlib.md5(feat.encode()).digest()
        idx = int.from_bytes(digest[:4], "little") % DIM
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))
