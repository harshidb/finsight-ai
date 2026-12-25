"""Chunking and retrieval over filing sections.

Metadata filters are applied *before* ranking. BM25 always; FAISS over local embeddings is
optional and fused with reciprocal rank fusion.
"""

import logging
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

log = logging.getLogger(__name__)

TOKEN = re.compile(r"[a-z0-9]+")
STOP = frozenset("a an and are as at be by for from in is it of on or our that the to we with".split())


@dataclass(frozen=True)
class Chunk:
    text: str
    ticker: str
    form: str
    fiscal_year: int
    section: str
    accession: str
    url: str
    filed: str
    index: int


def chunk_text(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    chunks, current = [], ""
    for paragraph in text.split("\n"):
        while len(paragraph) > size:
            cut = paragraph.rfind(". ", 0, size) + 1 or size
            paragraph, head = paragraph[cut:].strip(), paragraph[:cut]
            if current:
                chunks.append(current)
                current = ""
            chunks.append(head)
        if current and len(current) + len(paragraph) + 1 > size:
            chunks.append(current)
            current = current[-overlap:].split(" ", 1)[-1] if overlap else ""
        current = f"{current} {paragraph}".strip()
    if current:
        chunks.append(current)
    return chunks


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP]


def bm25(query: str, documents: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    docs = [Counter(tokenize(d)) for d in documents]
    lengths = [sum(d.values()) for d in docs]
    average = sum(lengths) / len(docs) if docs else 0
    scores = [0.0] * len(docs)
    for term in set(tokenize(query)):
        containing = sum(1 for d in docs if term in d)
        if not containing:
            continue
        idf = math.log(1 + (len(docs) - containing + 0.5) / (containing + 0.5))
        for i, doc in enumerate(docs):
            freq = doc[term]
            if freq:
                norm = k1 * (1 - b + b * lengths[i] / (average or 1))
                scores[i] += idf * freq * (k1 + 1) / (freq + norm)
    return scores


class Retriever:
    def __init__(self, embed=None):
        """`embed` is a LangChain Embeddings object, or None for BM25 only."""
        self.embed = embed
        self.chunks: list[Chunk] = []

    def add(self, chunks: Iterable[Chunk]) -> None:
        self.chunks.extend(chunks)

    def _dense(self, query: str, texts: list[str]) -> list[int]:
        import faiss
        import numpy as np

        vectors = np.array(self.embed.embed_documents(texts), dtype="float32")
        target = np.array([self.embed.embed_query(query)], dtype="float32")
        faiss.normalize_L2(vectors)
        faiss.normalize_L2(target)
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return [int(i) for i in index.search(target, len(texts))[1][0]]

    def search(
        self,
        query: str,
        k: int = 4,
        *,
        sections: Iterable[str] | None = None,
        forms: Iterable[str] | None = None,
        fiscal_years: Iterable[int] | None = None,
        ticker: str | None = None,
    ) -> list[Chunk]:
        pool = [
            c
            for c in self.chunks
            if (ticker is None or c.ticker == ticker)
            and (sections is None or c.section in sections)
            and (forms is None or c.form in forms)
            and (fiscal_years is None or c.fiscal_year in fiscal_years)
        ]
        if not pool:
            return []
        texts = [c.text for c in pool]
        scores = bm25(query, texts)
        rankings = [sorted((i for i in range(len(pool)) if scores[i] > 0), key=lambda i: -scores[i])]
        if self.embed is not None:
            try:
                rankings.append(self._dense(query, texts))
            except Exception as exc:  # missing faiss or embedding model: keep BM25
                log.warning("vector retrieval unavailable (%s)", type(exc).__name__)
        fused: dict[int, float] = defaultdict(float)
        for ranking in rankings:
            for rank, i in enumerate(ranking):
                fused[i] += 1 / (60 + rank)
        return [pool[i] for i in sorted(fused, key=lambda i: -fused[i])[:k]]
