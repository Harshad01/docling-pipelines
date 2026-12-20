# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""File-backend helpers: publish a neutral world through the real writer and read it back."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

from docpipe.core.operators.graph.adapters.file.adapter import FileGraphStore
from docpipe.core.operators.graph.adapters.file.graph_reader import FileGraphReader
from docpipe.core.operators.graph.application.context_scoring import ContextScorer
from docpipe.core.operators.graph.application.publisher import DocumentPublisher
from docpipe.core.operators.graph.domain.models import SourceDocument, StageTimers
from docpipe.core.operators.graph.domain.read_contract import CallDeadline, RecordBudget
from tests.unit.core.operators.graph.adapters.read_fixtures import NAMESPACE, World
from tests.unit.operators.storage.graph_store.graph_documents import KeywordEmbedder


def publish_world(*, world: World, path: Path, order: Sequence[str] | None = None, skip: Sequence[str] = ()) -> None:
    """Write the world's documents through the real writer, then release the file."""
    embedder = KeywordEmbedder(list(world.keywords)) if world.keywords else None
    documents = {document.document_id: document for document in world.documents}
    with closing(FileGraphStore(storage_path=str(path), namespace=NAMESPACE)) as store:
        publisher = DocumentPublisher(store=store, scorer=ContextScorer(embedder=embedder, merge_above=world.threshold))
        for document_id in order or list(documents):
            if document_id not in skip:
                publisher.publish(document=documents[document_id], timers=StageTimers())


@contextmanager
def open_reader(*, path: Path) -> Iterator[FileGraphReader]:
    """Open the stored file read-only for one test."""
    with closing(FileGraphReader.open(storage_path=str(path))) as reader:
        yield reader


def fresh_call(*, budget: int | None = None) -> tuple[CallDeadline, RecordBudget]:
    """Start a full-length deadline and a fresh (or limited) record budget."""
    return CallDeadline.start(), RecordBudget() if budget is None else RecordBudget(limit=budget)


def republish(*, world: World, document: SourceDocument, path: Path) -> None:
    """Replace one stored document through the real writer, as a later revision of its source would."""
    embedder = KeywordEmbedder(list(world.keywords)) if world.keywords else None
    with closing(FileGraphStore(storage_path=str(path), namespace=NAMESPACE)) as store:
        publisher = DocumentPublisher(store=store, scorer=ContextScorer(embedder=embedder, merge_above=world.threshold))
        publisher.publish(document=document, timers=StageTimers())
