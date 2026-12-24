from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RetrievalBaseline:
    name: str
    description: str
    retriever: Callable[..., Sequence[str] | Awaitable[Sequence[str]]]


KEYWORD_BASELINE = RetrievalBaseline(
    name="keyword",
    description="PostgreSQL full-text keyword search",
    retriever=lambda query: [],
)

SEMANTIC_BASELINE = RetrievalBaseline(
    name="semantic",
    description="Vector embedding semantic search",
    retriever=lambda query: [],
)

HYBRID_BASELINE = RetrievalBaseline(
    name="hybrid",
    description="Reciprocal rank fusion of keyword and semantic search",
    retriever=lambda query: [],
)


__all__ = [
    "RetrievalBaseline",
    "KEYWORD_BASELINE",
    "SEMANTIC_BASELINE",
    "HYBRID_BASELINE",
]