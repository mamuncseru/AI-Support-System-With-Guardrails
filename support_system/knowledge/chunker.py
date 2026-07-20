"""Heading-aware markdown chunking.

Each ``## section`` becomes one chunk (prefixed with the document title so a
chunk is self-describing). Sections longer than ``max_chars`` are split on
paragraph boundaries.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc: str          # source file stem, e.g. "returns-and-refunds"
    title: str        # document H1 title
    section: str      # H2 section heading
    text: str         # section body (without headings)

    @property
    def display(self) -> str:
        return f"{self.title} — {self.section}\n{self.text}"


def _split_long(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    current: list[str] = []
    size = 0
    for para in text.split("\n\n"):
        if size + len(para) > max_chars and current:
            parts.append("\n\n".join(current))
            current, size = [], 0
        current.append(para)
        size += len(para) + 2
    if current:
        parts.append("\n\n".join(current))
    return parts


def chunk_markdown(doc: str, text: str, max_chars: int = 1600) -> list[Chunk]:
    title_match = re.search(r"^# (.+)$", text, re.MULTILINE)
    title = title_match.group(1).strip() if title_match else doc

    # Split on H2 headings, keeping the heading with its body.
    pieces = re.split(r"^## ", text, flags=re.MULTILINE)
    chunks: list[Chunk] = []
    for piece in pieces[1:]:  # pieces[0] is the preamble before the first H2
        heading, _, body = piece.partition("\n")
        body = body.strip()
        if not body:
            continue
        for i, part in enumerate(_split_long(body, max_chars)):
            suffix = f"-{i}" if i else ""
            section = heading.strip()
            chunks.append(
                Chunk(
                    chunk_id=f"{doc}::{_slug(section)}{suffix}",
                    doc=doc,
                    title=title,
                    section=section,
                    text=part,
                )
            )
    return chunks


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
