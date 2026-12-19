# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Scores same-name entities of different documents by the similarity of their quoted context."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from docpipe.core.operators.graph.domain.identity import LocalKey, cosine, normalize_name
from docpipe.core.operators.graph.domain.models import SourceEntity
from docpipe.core.ports.llm_embedding_port import LLMEmbeddingPort


class ResolutionError(RuntimeError):
    """The embedding provider failed or returned vectors that cannot be compared."""


@dataclass(frozen=True)
class _Mention:
    """One stored or arriving mention with the embedding inputs of its located quotes."""

    key: LocalKey
    name_key: str
    revision: str | None
    texts: dict[int, str]  # chunk sequence -> embedding input of one located quote


class ContextScorer:
    """Finds the pairs of same-name entities whose quoted contexts reach `merge_above`.

    A quote is embedded as `name`, `entity_type` and `quote` on separate lines. The score of a pair is the
    highest cosine similarity between any quote of one entity and any quote of the other. An entity without
    a located quote is never compared, and a provider failure fails the document: there is no name-only fallback.
    """

    def __init__(self, *, embedder: LLMEmbeddingPort | None, merge_above: float) -> None:
        self._embedder = embedder
        self._merge_above = merge_above

    @staticmethod
    def context_text(*, name: str, entity_type: str | None, quote: str) -> str:
        """Return the text that is embedded for one quote: name, type and quote."""
        return f"{name}\n{entity_type or ''}\n{quote}"

    def qualifying_pairs(
        self,
        *,
        document_id: str,
        revision: str | None,
        arriving: Iterable[SourceEntity],
        stored: Iterable[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Return the support rows between the arriving entities and the stored ones of other documents."""
        arriving_mentions = [
            _Mention((document_id, entity.entity_id), normalize_name(entity.name), revision, texts)
            for entity in arriving
            if (texts := self._arriving_texts(entity=entity))
        ]
        stored_mentions = [
            _Mention((row["document_id"], row["local_id"]), row["name_key"], row["source_revision"], texts)
            for row in stored
            if row["document_id"] != document_id and (texts := self._stored_texts(row=row))
        ]
        candidates = [
            (new, old) for new in arriving_mentions for old in stored_mentions if new.name_key == old.name_key
        ]
        if not candidates:
            return []
        vectors = self._embed(
            texts={text for pair in candidates for mention in pair for text in mention.texts.values()}
        )
        return [row for new, old in candidates if (row := self._support_row(new=new, old=old, vectors=vectors))]

    @staticmethod
    def _arriving_texts(*, entity: SourceEntity) -> dict[int, str]:
        """Build the embedding inputs of the arriving document's mentions."""
        return {
            item.chunk_sequence_number: ContextScorer.context_text(
                name=entity.name, entity_type=entity.entity_type, quote=item.quote
            )
            for item in entity.evidence
            if item.located
        }

    @staticmethod
    def _stored_texts(*, row: dict[str, Any]) -> dict[int, str]:
        """Build the embedding inputs of stored mentions that share a name with the arriving ones."""
        return {
            mention["chunk_sequence"]: ContextScorer.context_text(
                name=row["name"], entity_type=row["entity_type"], quote=mention["quote"]
            )
            for mention in row["quotes"]
        }

    def _support_row(self, *, new: _Mention, old: _Mention, vectors: dict[str, list[float]]) -> dict[str, Any] | None:
        """Build the stored row of one qualifying pair."""
        score, new_chunk, old_chunk = max(
            (cosine(left=vectors[new_text], right=vectors[old_text]), new_sequence, old_sequence)
            for new_sequence, new_text in new.texts.items()
            for old_sequence, old_text in old.texts.items()
        )
        if score < self._merge_above:
            return None
        first, second = sorted([(new, new_chunk), (old, old_chunk)], key=lambda side: side[0].key)
        return {
            "name_key": new.name_key,
            "document_a": first[0].key[0],
            "local_a": first[0].key[1],
            "revision_a": first[0].revision,
            "chunk_a": first[1],
            "document_b": second[0].key[0],
            "local_b": second[0].key[1],
            "revision_b": second[0].revision,
            "chunk_b": second[1],
            "score": round(score, 6),
        }

    def _embed(self, *, texts: set[str]) -> dict[str, list[float]]:
        """Embed the texts in batches and check every vector."""
        if self._embedder is None:
            msg = "Entity resolution needs an embedding provider"
            raise ResolutionError(msg)
        ordered = sorted(texts)
        batch_size = self._embedder.get_embedding_batch_size()
        try:
            vectors = [
                vector
                for start in range(0, len(ordered), batch_size)
                for vector in self._embedder.generate_embeddings_batch(texts=ordered[start : start + batch_size])
            ]
        except Exception as error:
            msg = "Embedding provider failed during entity resolution"
            raise ResolutionError(msg) from error
        self._check_vectors(vectors=vectors, expected=len(ordered))
        return dict(zip(ordered, vectors, strict=True))

    @staticmethod
    def _check_vectors(*, vectors: list[list[float]], expected: int) -> None:
        """Reject a wrong count, a wrong dimension or an invalid vector."""
        if len(vectors) != expected or len({len(vector) for vector in vectors}) > 1:
            msg = "Embedding provider returned vectors of the wrong count or dimension"
            raise ResolutionError(msg)
        for vector in vectors:
            if not vector or not all(math.isfinite(value) for value in vector) or not any(vector):
                msg = "Embedding provider returned a non-finite or zero vector"
                raise ResolutionError(msg)
