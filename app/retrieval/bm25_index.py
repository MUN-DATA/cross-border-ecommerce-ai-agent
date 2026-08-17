from collections import Counter
from dataclasses import dataclass
from datetime import date
from math import log
import re
import unicodedata

from app.retrieval.policy_documents import PolicyChunk


TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*|[\u4e00-\u9fff]+")


def tokenize_policy_text(text: str) -> list[str]:
    """Return deterministic Latin terms and Chinese character bigrams."""

    normalized = unicodedata.normalize("NFKC", text).lower()
    tokens: list[str] = []
    for segment in TOKEN_PATTERN.findall(normalized):
        if segment.isascii() or len(segment) == 1:
            tokens.append(segment)
            continue
        tokens.extend(
            segment[index : index + 2]
            for index in range(len(segment) - 1)
        )
    return tokens


@dataclass(frozen=True)
class BM25SearchMatch:
    """One lexical retrieval result with an unbounded BM25 score."""

    chunk: PolicyChunk
    score: float


class InMemoryBM25PolicyIndex:
    """Small deterministic BM25 index for the fixed policy corpus."""

    def __init__(
        self,
        chunks: list[PolicyChunk],
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        if not chunks:
            raise ValueError("At least one policy chunk is required.")
        if k1 <= 0:
            raise ValueError("k1 must be greater than zero.")
        if not 0.0 <= b <= 1.0:
            raise ValueError("b must be between zero and one.")

        self._k1 = k1
        self._b = b
        self._entries = [
            (
                chunk,
                Counter(
                    tokenize_policy_text(
                        f"{chunk.section}\n{chunk.content}"
                    )
                ),
            )
            for chunk in chunks
        ]
        if any(not term_frequencies for _, term_frequencies in self._entries):
            raise ValueError(
                "Every policy chunk must contain searchable BM25 text."
            )

    def search(
        self,
        query: str,
        top_k: int = 10,
        as_of_date: date | None = None,
    ) -> list[BM25SearchMatch]:
        """Return effective chunks ranked by BM25 lexical relevance."""

        query_terms = set(tokenize_policy_text(query))
        if not query_terms:
            raise ValueError("Search query must contain searchable text.")
        if top_k <= 0:
            raise ValueError("top_k must be greater than zero.")

        eligible_entries = [
            (chunk, term_frequencies)
            for chunk, term_frequencies in self._entries
            if as_of_date is None or chunk.is_effective_on(as_of_date)
        ]
        if not eligible_entries:
            return []

        document_count = len(eligible_entries)
        document_frequencies = {
            term: sum(
                term in term_frequencies
                for _, term_frequencies in eligible_entries
            )
            for term in query_terms
        }
        average_length = sum(
            sum(term_frequencies.values())
            for _, term_frequencies in eligible_entries
        ) / document_count

        matches: list[BM25SearchMatch] = []
        for chunk, term_frequencies in eligible_entries:
            document_length = sum(term_frequencies.values())
            score = sum(
                self._term_score(
                    term_frequency=term_frequencies.get(term, 0),
                    document_frequency=document_frequencies[term],
                    document_count=document_count,
                    document_length=document_length,
                    average_length=average_length,
                )
                for term in query_terms
            )
            if score > 0:
                matches.append(BM25SearchMatch(chunk=chunk, score=score))

        matches.sort(key=lambda match: (-match.score, match.chunk.chunk_id))
        return matches[:top_k]

    def _term_score(
        self,
        *,
        term_frequency: int,
        document_frequency: int,
        document_count: int,
        document_length: int,
        average_length: float,
    ) -> float:
        if term_frequency == 0 or document_frequency == 0:
            return 0.0
        inverse_document_frequency = log(
            1.0
            + (
                document_count - document_frequency + 0.5
            ) / (document_frequency + 0.5)
        )
        length_normalization = 1.0 - self._b + self._b * (
            document_length / average_length
        )
        return inverse_document_frequency * (
            term_frequency * (self._k1 + 1.0)
        ) / (term_frequency + self._k1 * length_normalization)
