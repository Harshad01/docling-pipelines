# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pure resolution from a document set's data card to its derivatives."""

from datetime import UTC, datetime

from docpipe.core.assets.derivatives.domain.models.derivative import (
    AclState,
    ColumnMapping,
    ConflictKind,
    DerivativeConflict,
    DocumentSetDerivative,
    EmbeddingSpec,
    GraphExtractionSpec,
    GraphResolutionEmbeddingSpec,
    GraphResolutionSpec,
    GraphStoreDerivative,
    VectorStoreDerivative,
    effective_graph_connection,
)
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardDerivativeStore,
    DataCardEmbedding,
    DataCardFeatureMapping,
    DataCardFlow,
    DataCardOperator,
    DataCardRun,
)

_StoreKey = tuple[str, str | None, str]


class DerivativeResolution:
    """Stateless resolver turning a ``DataCard`` into a ``DocumentSetDerivative``."""

    _VECTORDB_TYPE = "vectordb"
    _GRAPH_STORE_TYPE = "graph_store"
    _KG_EXTRACT_TYPE = "kg_extract"
    _EMBEDDINGS_TYPE = "embeddings"
    _EARLIEST = datetime.min.replace(tzinfo=UTC)
    _DOCUMENT_ID_FEATURE = "id"
    _TEXT_FEATURE = "content"
    _SPARSE_FEATURE = "sparse_embeddings"
    _ACL_FEATURE = "allowed_users"
    _NAME_FEATURE = "name"

    @staticmethod
    def resolve(*, card: DataCard | None, merge_default_connection: bool = False) -> DocumentSetDerivative:
        """Resolve vector and graph stores, ACL state, hints, and conflicts from a data card.

        Graph stores keep their recorded connection, so a null and an explicit ``default`` stay two entries.
        ``merge_default_connection`` makes them one, as they are for a library's graph target.
        """
        if card is None:
            return DocumentSetDerivative()

        acl_state, acl_protected = DerivativeResolution._resolve_acl(propagate_source_acls=card.propagate_source_acls)
        candidates: list[tuple[datetime, VectorStoreDerivative]] = []
        graph_candidates: list[tuple[datetime, GraphStoreDerivative]] = []
        for flow in card.flows:
            latest = DerivativeResolution._latest_run(flow=flow)
            if latest is None:
                continue
            executed_at = DerivativeResolution._parse_timestamp(value=latest.executed_at)
            for store in DerivativeResolution._collect_run_stores(run=latest):
                candidates.append((executed_at, store))
            for graph_store in DerivativeResolution._collect_run_graph_stores(run=latest):
                graph_candidates.append((executed_at, graph_store))

        vector_stores, conflicts = DerivativeResolution._deduplicate(candidates=candidates)
        graph_stores, graph_conflicts = DerivativeResolution._deduplicate_graph(
            candidates=graph_candidates, merge_default_connection=merge_default_connection
        )
        return DocumentSetDerivative(
            vector_stores=vector_stores,
            graph_stores=graph_stores,
            acl_state=acl_state,
            acl_protected=acl_protected,
            purpose=card.purpose,
            summary=card.summary,
            language=card.language,
            conflicts=[*conflicts, *graph_conflicts],
        )

    @staticmethod
    def _resolve_acl(*, propagate_source_acls: bool | None) -> tuple[AclState, bool]:
        """Map three-state ACL propagation to a fail-closed state and boolean."""
        if propagate_source_acls is True:
            return AclState.PROTECTED, True
        if propagate_source_acls is False:
            return AclState.UNPROTECTED, False
        return AclState.UNKNOWN, True

    @staticmethod
    def _latest_run(*, flow: DataCardFlow) -> DataCardRun | None:
        """Pick the run with the latest ``executed_at`` across all jobs of a flow."""
        runs = [run for job in flow.details.jobs for run in job.runs]
        if not runs:
            return None
        return max(runs, key=lambda run: DerivativeResolution._parse_timestamp(value=run.executed_at))

    @staticmethod
    def _parse_timestamp(*, value: str | None) -> datetime:
        """Parse an RFC 3339 timestamp; unparsable or missing values sort as the oldest."""
        if not value:
            return DerivativeResolution._EARLIEST
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return DerivativeResolution._EARLIEST
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    @staticmethod
    def _collect_run_stores(*, run: DataCardRun) -> list[VectorStoreDerivative]:
        """Collect all ``vectordb`` entries in one run that name a provider and path."""
        stores: list[VectorStoreDerivative] = []
        for index, operator in enumerate(run.operators):
            if operator.type != DerivativeResolution._VECTORDB_TYPE:
                continue
            store_info = operator.derivative_store
            if store_info is None or not store_info.name or not store_info.path:
                continue

            paired = DerivativeResolution._pair_embedding(
                operators=run.operators,
                store_index=index,
                feature_mappings=store_info.feature_mappings,
            )
            embedding = (
                EmbeddingSpec(
                    embedding_type=paired.type,
                    provider=paired.provider,
                    model_id=paired.model_id,
                    dimension_size=paired.dimension_size,
                )
                if paired is not None
                else None
            )
            column_mapping, correlatable = DerivativeResolution._build_column_mapping(
                feature_mappings=store_info.feature_mappings,
                vector_feature=paired.feature if paired is not None else None,
            )
            stores.append(
                VectorStoreDerivative(
                    provider=store_info.name,
                    path=store_info.path,
                    connection=store_info.connection,
                    add_sparse_vector=store_info.add_sparse_vector,
                    embedding=embedding,
                    column_mapping=column_mapping,
                    correlatable=correlatable,
                )
            )
        return stores

    @staticmethod
    def _collect_run_graph_stores(*, run: DataCardRun) -> list[GraphStoreDerivative]:
        """Collect all ``graph_store`` entries in one run that name a backend, a namespace and a resolution."""
        stores: list[GraphStoreDerivative] = []
        for operator in run.operators:
            if operator.type != DerivativeResolution._GRAPH_STORE_TYPE:
                continue
            store_info = operator.derivative_store
            if store_info is None or not store_info.name or not store_info.path or store_info.resolution is None:
                continue

            resolution = store_info.resolution
            embedding = (
                GraphResolutionEmbeddingSpec(
                    provider=resolution.embedding.provider, model_id=resolution.embedding.model_id
                )
                if resolution.embedding is not None
                else None
            )
            stores.append(
                GraphStoreDerivative(
                    backend=store_info.name,
                    connection=store_info.connection,
                    namespace=store_info.path,
                    extraction=DerivativeResolution._pair_extraction(operators=run.operators, store=store_info),
                    resolution=GraphResolutionSpec(
                        strategy=resolution.strategy,
                        merge_above=resolution.merge_above,
                        embedding=embedding,
                    ),
                    retrievable=store_info.retrievable is not False,
                )
            )
        return stores

    @staticmethod
    def _pair_extraction(
        *,
        operators: list[DataCardOperator],
        store: DataCardDerivativeStore,
    ) -> GraphExtractionSpec | None:
        """Return the extraction of the one ``kg_extract`` node the card names as the store's producer."""
        if len(store.producing_extraction_node_ids) != 1:
            return None
        producer_id = store.producing_extraction_node_ids[0]
        for operator in operators:
            if operator.type != DerivativeResolution._KG_EXTRACT_TYPE or operator.node_id != producer_id:
                continue
            if operator.extraction is None:
                return None
            return GraphExtractionSpec(
                provider=operator.extraction.provider,
                model_id=operator.extraction.model_id,
                sources=list(operator.extraction.sources),
            )
        return None

    @staticmethod
    def _pair_embedding(
        *,
        operators: list[DataCardOperator],
        store_index: int,
        feature_mappings: list[DataCardFeatureMapping] | None,
    ) -> DataCardEmbedding | None:
        """Pair a vectordb entry with an embeddings entry from the same run.

        Explicit ``feature_mappings`` match first; otherwise the nearest preceding
        ``embeddings`` entry wins.
        """
        if feature_mappings:
            mapped_features = {m.feature_name for m in feature_mappings if m.feature_name is not None}
            for operator in operators:
                if operator.type != DerivativeResolution._EMBEDDINGS_TYPE:
                    continue
                for embedding in operator.embeddings:
                    if embedding.feature is not None and embedding.feature in mapped_features:
                        return embedding

        for operator in reversed(operators[:store_index]):
            if operator.type == DerivativeResolution._EMBEDDINGS_TYPE and operator.embeddings:
                return operator.embeddings[-1]
        return None

    @staticmethod
    def _build_column_mapping(
        *,
        feature_mappings: list[DataCardFeatureMapping] | None,
        vector_feature: str | None,
    ) -> tuple[ColumnMapping, bool]:
        """Extract explicit column mappings without defaults and compute ``correlatable``."""
        if not feature_mappings:
            return ColumnMapping(), True

        mapped: dict[str, str] = {}
        for item in feature_mappings:
            if item.feature_name is None or item.mapped_column_name is None:
                continue
            mapped.setdefault(item.feature_name, item.mapped_column_name)

        document_id = mapped.get(DerivativeResolution._DOCUMENT_ID_FEATURE)
        column_mapping = ColumnMapping(
            document_id=document_id,
            text=mapped.get(DerivativeResolution._TEXT_FEATURE),
            vector=mapped.get(vector_feature) if vector_feature is not None else None,
            sparse=mapped.get(DerivativeResolution._SPARSE_FEATURE),
            allowed_users=mapped.get(DerivativeResolution._ACL_FEATURE),
            document_name=mapped.get(DerivativeResolution._NAME_FEATURE),
        )
        return column_mapping, document_id is not None

    @staticmethod
    def _deduplicate(
        *,
        candidates: list[tuple[datetime, VectorStoreDerivative]],
    ) -> tuple[list[VectorStoreDerivative], list[DerivativeConflict]]:
        """Keep the newest entry per ``(provider, connection, path)`` and record embedding conflicts."""
        ordered = sorted(candidates, key=lambda item: item[0], reverse=True)
        winners: dict[_StoreKey, VectorStoreDerivative] = {}
        seen_conflicts: set[tuple[_StoreKey, ConflictKind]] = set()
        conflicts: list[DerivativeConflict] = []

        for _, store in ordered:
            key: _StoreKey = (store.provider, store.connection, store.path)
            winner = winners.get(key)
            if winner is None:
                winners[key] = store
                continue

            DerivativeResolution._record_conflicts(
                key=key,
                winner=winner,
                candidate=store,
                seen=seen_conflicts,
                conflicts=conflicts,
            )
        return list(winners.values()), conflicts

    @staticmethod
    def _record_conflicts(
        *,
        key: _StoreKey,
        winner: VectorStoreDerivative,
        candidate: VectorStoreDerivative,
        seen: set[tuple[_StoreKey, ConflictKind]],
        conflicts: list[DerivativeConflict],
    ) -> None:
        """Append model or dimension conflicts once per store key and kind."""
        winner_emb = winner.embedding
        candidate_emb = candidate.embedding

        checks: tuple[tuple[ConflictKind, object, object], ...] = (
            (
                "embedding_model",
                winner_emb.model_id if winner_emb is not None else None,
                candidate_emb.model_id if candidate_emb is not None else None,
            ),
            (
                "embedding_dimension",
                winner_emb.dimension_size if winner_emb is not None else None,
                candidate_emb.dimension_size if candidate_emb is not None else None,
            ),
        )
        for kind, expected, actual in checks:
            if expected != actual and (key, kind) not in seen:
                seen.add((key, kind))
                conflicts.append(DerivativeConflict(provider=candidate.provider, kind=kind))

    @staticmethod
    def _deduplicate_graph(
        *,
        candidates: list[tuple[datetime, GraphStoreDerivative]],
        merge_default_connection: bool,
    ) -> tuple[list[GraphStoreDerivative], list[DerivativeConflict]]:
        """Keep the newest entry per ``(backend, connection, namespace)`` and record setting conflicts.

        With ``merge_default_connection`` a null connection counts as ``default``, as on the server.
        """
        ordered = sorted(candidates, key=lambda item: item[0], reverse=True)
        winners: dict[_StoreKey, GraphStoreDerivative] = {}
        seen_conflicts: set[tuple[_StoreKey, ConflictKind]] = set()
        conflicts: list[DerivativeConflict] = []

        for _, store in ordered:
            connection = effective_graph_connection(store.connection) if merge_default_connection else store.connection
            key: _StoreKey = (store.backend, connection, store.namespace)
            winner = winners.get(key)
            if winner is None:
                winners[key] = store
                continue

            DerivativeResolution._record_graph_conflicts(
                key=key,
                winner=winner,
                candidate=store,
                seen=seen_conflicts,
                conflicts=conflicts,
            )
        return list(winners.values()), conflicts

    @staticmethod
    def _record_graph_conflicts(
        *,
        key: _StoreKey,
        winner: GraphStoreDerivative,
        candidate: GraphStoreDerivative,
        seen: set[tuple[_StoreKey, ConflictKind]],
        conflicts: list[DerivativeConflict],
    ) -> None:
        """Append merge threshold or extraction model conflicts once per store key and kind."""
        checks: tuple[tuple[ConflictKind, object, object], ...] = (
            ("resolution_threshold", winner.resolution.merge_above, candidate.resolution.merge_above),
            (
                "extraction_model",
                winner.extraction.model_id if winner.extraction is not None else None,
                candidate.extraction.model_id if candidate.extraction is not None else None,
            ),
        )
        for kind, expected, actual in checks:
            if expected != actual and (key, kind) not in seen:
                seen.add((key, kind))
                conflicts.append(DerivativeConflict(provider=candidate.backend, kind=kind))
