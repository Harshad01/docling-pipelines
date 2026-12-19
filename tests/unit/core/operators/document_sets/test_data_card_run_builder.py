# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DataCardRunBuilder: DAG walk, allowlisted details, derived fields, run header, secrets."""

import json
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.assets.document_sets.domain.models.data_card import DataCardGraphEmbedding
from docpipe.core.operators.document_sets.data_card_run_builder import DataCardRunBuilder

DOC_SET = "node-docset"


def _node(node_id: str, operator: str, *, parents: tuple[str, ...] = (), config: dict | None = None) -> dict:
    return {
        "id": node_id,
        "name": f"{node_id}-name",
        "operator": operator,
        "config": config or {},
        "input_edges": [{"node_id_ref": parent} for parent in parents],
    }


def _config(dag: list[Any], **extra: Any) -> dict[str, Any]:
    return {
        "id": DOC_SET,
        "job_id": "job-1",
        "job_run_id": "run-1",
        "flow_definition": {"name": "my-flow", "dag": dag},
        **extra,
    }


def _table(rows: int = 3, **columns: Any) -> pa.Table:
    data: dict[str, Any] = {"id": [str(i) for i in range(rows)]}
    data.update(columns)
    return pa.table(data)


def _build(config: dict[str, Any], table: pa.Table | None = None, start_time: int | None = None):
    return DataCardRunBuilder.build(config=config, table=table or _table(), start_time=start_time)


def _types(record) -> list[str]:
    return [operator.type for operator in record.run.operators]


def _ingest(provider: str, provider_config: dict, node_id: str = "ing") -> dict:
    return _node(node_id, "ingest_source", config={"provider": provider, "provider_config": provider_config})


def _source(provider: str, provider_config: dict):
    record = _build(_config([_ingest(provider, provider_config), _node(DOC_SET, "document_set", parents=("ing",))]))
    return record.run.operators[0].sources[0]


class TestDag:
    def test_linear_flow_lists_ancestors_upstream_first(self):
        dag = [
            _node("a", "ingest_source"),
            _node("b", "extract_operator", parents=("a",)),
            _node("c", "chunker", parents=("b",)),
            _node(DOC_SET, "document_set", parents=("c",)),
        ]
        record = _build(_config(dag))
        assert _types(record) == ["ingest_source", "extract_operator", "chunker"]
        assert [op.node_id for op in record.run.operators] == ["a", "b", "c"]
        assert [op.name for op in record.run.operators] == ["a-name", "b-name", "c-name"]

    def test_merge_lists_both_branches_and_merge_node(self):
        dag = [
            _node("a", "ingest_source"),
            _node("left", "chunker", parents=("a",)),
            _node("right", "lang_detect", parents=("a",)),
            _node("m", "merge", parents=("left", "right")),
            _node(DOC_SET, "document_set", parents=("m",)),
        ]
        record = _build(_config(dag))
        assert _types(record) == ["ingest_source", "chunker", "lang_detect", "merge"]

    def test_diamond_lists_each_node_once(self):
        dag = [
            _node("a", "ingest_source"),
            _node("l", "chunker", parents=("a",)),
            _node("r", "noop", parents=("a",)),
            _node("m", "merge", parents=("l", "r")),
            _node(DOC_SET, "document_set", parents=("m",)),
        ]
        record = _build(_config(dag))
        assert [op.node_id for op in record.run.operators].count("a") == 1
        assert len(record.run.operators) == 4

    def test_unrelated_sibling_excluded(self):
        dag = [
            _node("a", "ingest_source"),
            _node("sib", "chunker", parents=("a",)),
            _node("b", "extract_operator", parents=("a",)),
            _node(DOC_SET, "document_set", parents=("b",)),
        ]
        assert _types(_build(_config(dag))) == ["ingest_source", "extract_operator"]

    def test_downstream_vectordb_listed_after_embeddings(self):
        dag = [
            _node("a", "ingest_source"),
            _node("c", "chunker", parents=("a",)),
            _node("e", "embeddings", parents=("c",)),
            _node(DOC_SET, "document_set", parents=("e",)),
            _node("v", "vectordb", parents=(DOC_SET,), config={"provider": "opensearch"}),
        ]
        record = _build(_config(dag))
        assert _types(record) == ["ingest_source", "chunker", "embeddings", "vectordb"]
        assert record.run.operators[-1].derivative_store.name == "opensearch"

    def test_two_embedding_branches_are_both_listed(self):
        dag = [
            _node("a", "ingest_source"),
            _node("e1", "embeddings", parents=("a",), config={"embeddings_column": "v1"}),
            _node("e2", "embeddings", parents=("a",), config={"embeddings_column": "v2"}),
            _node("m", "merge", parents=("e1", "e2")),
            _node(DOC_SET, "document_set", parents=("m",)),
        ]
        record = _build(_config(dag))
        assert _types(record) == ["ingest_source", "embeddings", "embeddings", "merge"]
        assert [op.embeddings[0].feature for op in record.run.operators if op.embeddings] == ["v1", "v2"]

    def test_other_document_set_node_and_its_vectordb_are_not_listed(self):
        dag = [
            _node("a", "ingest_source"),
            _node(DOC_SET, "document_set", parents=("a",)),
            _node("v1", "vectordb", parents=(DOC_SET,), config={"provider": "opensearch"}),
            _node("other", "document_set", parents=("a",)),
            _node("v2", "vectordb", parents=("other",), config={"provider": "milvus"}),
        ]
        record = _build(_config(dag))
        assert [op.node_id for op in record.run.operators] == ["a", "v1"]

    def test_downstream_noop_not_listed(self):
        dag = [
            _node("a", "ingest_source"),
            _node(DOC_SET, "document_set", parents=("a",)),
            _node("n", "noop", parents=(DOC_SET,)),
        ]
        assert _types(_build(_config(dag))) == ["ingest_source"]

    def test_sibling_vectordb_not_listed(self):
        dag = [
            _node("a", "ingest_source"),
            _node("e", "embeddings", parents=("a",)),
            _node("v", "vectordb", parents=("e",)),
            _node(DOC_SET, "document_set", parents=("a",)),
        ]
        assert _types(_build(_config(dag))) == ["ingest_source"]

    def test_vectordb_after_downstream_noop_is_listed(self):
        dag = [
            _node("a", "ingest_source"),
            _node(DOC_SET, "document_set", parents=("a",)),
            _node("n", "noop", parents=(DOC_SET,)),
            _node("v", "vectordb", parents=("n",)),
        ]
        assert _types(_build(_config(dag))) == ["ingest_source", "vectordb"]

    def test_ties_follow_definition_order(self):
        dag = [
            _node("z", "ingest_source"),
            _node("a", "extract_operator"),
            _node(DOC_SET, "document_set", parents=("a", "z")),
        ]
        assert [op.node_id for op in _build(_config(dag)).run.operators] == ["z", "a"]

    def test_cycle_does_not_hang(self):
        dag = [
            _node("a", "chunker", parents=("b",)),
            _node("b", "noop", parents=("a",)),
            _node(DOC_SET, "document_set", parents=("a",)),
        ]
        assert sorted(op.node_id for op in _build(_config(dag)).run.operators) == ["a", "b"]

    @pytest.mark.parametrize(
        "config",
        [
            {"id": DOC_SET, "job_run_id": "r"},
            {"id": DOC_SET, "flow_definition": "not-a-dict"},
            {"id": DOC_SET, "flow_definition": {"name": "f"}},
            {"id": DOC_SET, "flow_definition": {"name": "f", "dag": "nope"}},
        ],
    )
    def test_missing_definition_gives_empty_operators(self, config):
        record = _build(config)
        assert record.run.operators == []
        assert record.propagate_source_acls is None
        assert record.language is None

    def test_node_missing_gives_empty_operators(self):
        config = _config([_node("a", "ingest_source")])
        config["id"] = "other"
        assert _build(config).run.operators == []

    def test_node_id_fallback(self):
        config = _config([_node("a", "ingest_source"), _node(DOC_SET, "document_set", parents=("a",))])
        del config["id"]
        config["node_id"] = DOC_SET
        assert _types(_build(config)) == ["ingest_source"]

    def test_edges_to_unknown_nodes_and_junk_are_ignored(self):
        node = _node(DOC_SET, "document_set", parents=("ghost",))
        node["input_edges"].extend(["junk", {"node_id_ref": 5}])
        dag: list[Any] = [node, "junk-node", {"operator": "x"}]
        assert _build(_config(dag)).run.operators == []


class TestFlowIdentity:
    def test_name_from_definition_and_id_from_config(self):
        record = _build(_config([_node(DOC_SET, "document_set")], flow_id="flow-1"))
        assert (record.flow_id, record.flow_name, record.job_id, record.run.id) == (
            "flow-1",
            "my-flow",
            "job-1",
            "run-1",
        )

    def test_config_flow_id_wins(self):
        record = _build(_config([_node(DOC_SET, "document_set")], flow_id="from-config"))
        assert record.flow_id == "from-config"

    def test_inline_flow_keyed_by_name(self):
        config = _config([_node(DOC_SET, "document_set")])
        config["flow_definition"]["name"] = "adhoc-docs"
        record = _build(config)
        assert (record.flow_id, record.flow_name) == ("adhoc-docs", "adhoc-docs")

    def test_definition_flow_id_is_not_a_source(self):
        # The authoring compiler mints a random flow_id for a flow without one, so it must not key the card.
        config = _config([_node(DOC_SET, "document_set")])
        config["flow_definition"]["flow_id"] = "random-compiler-uuid"
        record = _build(config)
        assert (record.flow_id, record.flow_name) == ("my-flow", "my-flow")

    def test_flow_name_falls_back_to_authoring_key(self):
        config = _config([_node(DOC_SET, "document_set")])
        del config["flow_definition"]["name"]
        config["flow_definition"]["flow_name"] = "authoring-name"
        assert _build(config).flow_name == "authoring-name"

    def test_unnamed_flow(self):
        config = _config([_node(DOC_SET, "document_set")])
        del config["flow_definition"]["name"]
        record = _build(config)
        assert (record.flow_id, record.flow_name) == ("unknown-flow", "unknown-flow")


class TestIngestSources:
    def test_s3(self):
        source = _source("s3", {"bucket": "docs", "prefix": "incoming/", "access_key": "AKIA", "secret_key": "sk"})
        assert (source.input, source.name, source.paths) == ("s3", "docs", ["incoming/"])

    def test_s3_without_prefix(self):
        source = _source("s3", {"bucket": "docs"})
        assert (source.name, source.paths) == ("docs", [])

    def test_filesystem(self):
        source = _source("filesystem", {"paths": ["./a", "./b", 7]})
        assert (source.input, source.name, source.paths) == ("filesystem", "./a", ["./a", "./b"])

    def test_web_strips_credentials_query_and_fragment(self):
        source = _source("web", {"urls": ["https://user:pw@example.com:8443/a/b?token=x#frag", "http://other.org/x"]})
        assert source.name == "example.com"
        assert source.paths == ["https://example.com:8443/a/b", "http://other.org/x"]

    def test_web_plain_url(self):
        assert _source("web", {"urls": ["https://example.com/a/b"]}).paths == ["https://example.com/a/b"]

    def test_web_skips_unparsable_and_vault_urls(self):
        source = _source("web", {"urls": ["not a url", "vault://p/k", "https://h:notaport/x"]})
        assert (source.name, source.paths) == (None, [])

    def test_web_placeholder_kept_without_query(self):
        assert _source("web", {"urls": ["${BASE_URL}/docs?key=1"]}).paths == ["${BASE_URL}/docs"]

    @pytest.mark.parametrize(
        ("url", "reduced", "host"),
        [
            ("https://${MY_HOST}/docs?k=1", "https://${MY_HOST}/docs", "${MY_HOST}"),
            ("https://${MY_HOST}:${MY_PORT}/docs#f", "https://${MY_HOST}:${MY_PORT}/docs", "${MY_HOST}"),
            ("https://${My_Host}:8443/a", "https://${My_Host}:8443/a", "${My_Host}"),
            ("https://${USER}:${PW}@${MY_HOST}/a", "https://${MY_HOST}/a", "${MY_HOST}"),
            ("HTTPS://${MY_HOST}", "https://${MY_HOST}", "${MY_HOST}"),
        ],
    )
    def test_web_placeholder_host_and_port_keep_their_case(self, url, reduced, host):
        source = _source("web", {"urls": [url]})
        assert (source.name, source.paths) == (host, [reduced])

    def test_web_placeholder_in_path_only_still_lowercases_host(self):
        assert _source("web", {"urls": ["https://Example.COM/${PATH}"]}).paths == ["https://example.com/${PATH}"]

    def test_sharepoint(self):
        source = _source("sharepoint", {"document_library_id": "lib-1", "folder_path": "/Shared", "client_secret": "s"})
        assert (source.name, source.paths) == ("lib-1", ["/Shared"])

    @pytest.mark.parametrize("provider", ["sharepoint", "onedrive", "dropbox"])
    def test_url_location_is_reduced(self, provider):
        url = "https://user:pw@contoso.sharepoint.com/sites/a/doc.pdf?sig=SECRET&sourcedoc=%7Bid%7D#frag"  # pragma: allowlist secret
        source = _source(provider, {"file_path": url, "folder_path": "/plain/folder"})
        assert sorted(source.paths) == ["/plain/folder", "https://contoso.sharepoint.com/sites/a/doc.pdf"]
        assert "SECRET" not in json.dumps(source.to_dict())
        assert "pw" not in json.dumps(source.to_dict())

    def test_url_location_with_query_is_absent_from_the_serialized_card(self):
        record = _build(
            _config(
                [
                    _ingest("sharepoint", {"drive_id": "d", "file_path": "https://x.example/doc?sig=SECRET#f"}),
                    _node(DOC_SET, "document_set", parents=("ing",)),
                ]
            )
        )
        assert "SECRET" not in json.dumps(record.run.to_dict())

    def test_unparsable_url_location_is_skipped(self):
        source = _source("sharepoint", {"file_path": "https://h:notaport/x?sig=SECRET", "folder_path": "/ok"})
        assert source.paths == ["/ok"]

    def test_onedrive_and_dropbox(self):
        assert _source("onedrive", {"drive_id": "d1", "file_path": "/a.pdf"}).name == "d1"
        dropbox = _source("dropbox", {"folder_path": "/f", "file_path": "/f/a.pdf"})
        assert (dropbox.name, dropbox.paths) == (None, ["/f", "/f/a.pdf"])

    def test_google_drive(self):
        source = _source("google_drive", {"drive_id": "gd", "folder_id": "fo", "credentials_json": "{}"})
        assert (source.name, source.paths) == ("gd", ["fo"])

    def test_box_keeps_placeholder_as_written(self):
        source = _source("box_driver", {"folder_id": "${BOX_FOLDER}", "credentials_json_path": "/secret.json"})
        assert (source.name, source.paths) == (None, ["${BOX_FOLDER}"])

    def test_slack_prefers_channel_names(self):
        source = _source("slack", {"channel_names": ["general"], "channel_ids": ["C1"], "api_token": "xoxb"})
        assert (source.name, source.paths) == (None, ["general"])
        assert _source("slack", {"channel_ids": ["C1"]}).paths == ["C1"]

    def test_unknown_provider_yields_name_only(self):
        source = _source("mystery", {"bucket": "b", "paths": ["/p"], "api_key": "k"})
        assert (source.input, source.name, source.paths) == ("mystery", None, [])

    def test_vault_reference_location_skipped(self):
        source = _source("s3", {"bucket": "vault://aws/bucket", "prefix": "vault://aws/prefix"})
        assert (source.input, source.name, source.paths) == ("s3", None, [])

    def test_missing_provider(self):
        record = _build(_config([_node("ing", "ingest_source"), _node(DOC_SET, "document_set", parents=("ing",))]))
        assert record.run.operators[0].sources[0].input is None


class TestChunker:
    def _details(self, config: dict):
        dag = [_node("c", "chunker", config=config), _node(DOC_SET, "document_set", parents=("c",))]
        return _build(_config(dag)).run.operators[0].chunk_details

    def test_type_and_size(self):
        details = self._details({"chunk_type": "hybrid", "chunk_size": 512})
        assert (details.type, details.size) == ("hybrid", 512)

    def test_unset_and_invalid_size(self):
        details = self._details({"chunk_size": "512"})
        assert (details.type, details.size) == (None, None)
        assert self._details({"chunk_size": True}).size is None


class TestEmbeddings:
    def _embedding(self, config: dict, table: pa.Table | None = None):
        dag = [_node("e", "embeddings", config=config), _node(DOC_SET, "document_set", parents=("e",))]
        return _build(_config(dag), table).run.operators[0].embeddings[0]

    def test_provider_set_and_model(self):
        embedding = self._embedding(
            {"provider": "watsonx", "provider_config": {"model_id": "ibm/slate-125m-english-rtrvr", "api_key": "k"}}
        )
        assert (embedding.provider, embedding.model_id) == ("watsonx", "ibm/slate-125m-english-rtrvr")

    def test_huggingface_lowercased(self):
        embedding = self._embedding(
            {"provider": "HuggingFace", "provider_config": {"model_id": "sentence-transformers/all-MiniLM-L6-v2"}}
        )
        assert embedding.provider == "huggingface"

    def test_provider_defaults_to_litellm(self):
        assert self._embedding({}).provider == "litellm"

    def test_vault_provider_omitted(self):
        assert self._embedding({"provider": "vault://x/provider"}).provider is None

    def test_vault_model_omitted(self):
        assert self._embedding({"provider_config": {"model_id": "vault://x/model"}}).model_id is None

    def test_feature_defaults_and_custom_column(self):
        assert self._embedding({}).feature == "embeddings"
        assert self._embedding({"embeddings_column": "vecs"}).feature == "vecs"

    def test_flat_float_dimension(self):
        table = _table(2, embeddings=[[0.1] * 384, [0.2] * 384])
        embedding = self._embedding({}, table)
        assert (embedding.dimension_size, embedding.type, embedding.feature) == (384, "dense", "embeddings")

    def test_nested_chunked_dimension(self):
        table = _table(1, embeddings=[[[0.1] * 8, [0.2] * 8]])
        assert self._embedding({}, table).dimension_size == 8

    def test_binary_bytes_dimension(self):
        table = _table(1, embeddings=pa.array([b"\x00" * 16], type=pa.binary()))
        embedding = self._embedding({}, table)
        assert (embedding.dimension_size, embedding.type) == (128, "binary")

    def test_binary_list_of_bytes(self):
        table = _table(1, embeddings=pa.array([[b"\x00" * 4]], type=pa.list_(pa.binary())))
        assert self._embedding({}, table).type == "binary"

    def test_empty_first_value_does_not_decide_the_type(self):
        table = _table(2, embeddings=pa.array([[], [b"\x00" * 4]], type=pa.list_(pa.binary())))
        assert self._embedding({}, table).type == "binary"

    def test_quantization_marks_binary(self):
        assert self._embedding({"quantization": "ubinary"}).type == "binary"

    def test_memmap_dimension(self, monkeypatch):
        from docpipe.core.constants.constants import DocpipeConstants

        monkeypatch.setattr("docpipe.utils.core.memmap_file_utils.read_embedding_metadata", lambda path: 256)
        table = _table(1, embeddings=pa.array([{DocpipeConstants.EMBEDDINGS_MEMMAP_FILE: "/tmp/x.mm"}]))
        assert self._embedding({}, table).dimension_size == 256

    def test_absent_column_gives_null_dimension(self):
        assert self._embedding({}).dimension_size is None


class TestVectorDB:
    def _store(self, config: dict):
        dag = [_node(DOC_SET, "document_set"), _node("v", "vectordb", parents=(DOC_SET,), config=config)]
        return _build(_config(dag)).run.operators[0].derivative_store

    def test_opensearch_index(self):
        store = self._store(
            {"provider": "opensearch", "provider_config": {"index_name": "docs_v1", "host": "h", "port": 9200}}
        )
        assert (store.name, store.path, store.connection) == ("opensearch", "docs_v1", None)

    def test_collection_name(self):
        assert self._store({"provider": "milvus", "provider_config": {"collection_name": "c1"}}).path == "c1"

    def test_connection_label_recorded(self):
        assert self._store({"provider": "opensearch", "connection": "opensearch-prod"}).connection == "opensearch-prod"

    @pytest.mark.parametrize(
        "value", ["", 5, "vault://a/b", "https://u:p@h/x", "${CONN}", "-bad", "a" * 65, "with space"]
    )
    def test_unusable_explicit_connection_omits_the_store(self, value):
        # Retrieval reads a missing connection as "default", so a typo must not be recorded as null.
        assert self._store({"provider": "opensearch", "connection": value}) is None

    def test_unset_connection_is_null(self):
        assert self._store({"provider": "opensearch", "connection": None}).connection is None
        assert self._store({"provider": "opensearch"}).connection is None

    def test_omitted_provider_defaults_to_opensearch(self):
        assert self._store({"provider_config": {"index_name": "i"}}).name == "opensearch"

    def test_vault_provider_has_no_name(self):
        assert self._store({"provider": "vault://a/b"}).name is None

    def test_sparse_on_node(self):
        assert self._store({"add_sparse_vector": True}).add_sparse_vector is True

    def test_sparse_in_provider_config_only(self):
        assert self._store({"provider_config": {"add_sparse_vector": True}}).add_sparse_vector is True

    def test_node_overrides_provider_config(self):
        store = self._store({"add_sparse_vector": False, "provider_config": {"add_sparse_vector": True}})
        assert store.add_sparse_vector is False

    def test_vector_mode_sparse(self):
        store = self._store({"provider": "milvus", "provider_config": {"vector_mode": "sparse"}})
        assert store.add_sparse_vector is True

    def test_vector_mode_sparse_overrides_false_flag(self):
        store = self._store(
            {"provider": "milvus", "add_sparse_vector": False, "provider_config": {"vector_mode": "sparse"}}
        )
        assert store.add_sparse_vector is True

    def test_vector_mode_dense_overrides_true_flag(self):
        store = self._store(
            {"provider": "milvus", "add_sparse_vector": True, "provider_config": {"vector_mode": "dense"}}
        )
        assert store.add_sparse_vector is False

    def test_vector_mode_is_ignored_outside_milvus(self):
        store = self._store({"provider": "opensearch", "provider_config": {"vector_mode": "sparse"}})
        assert store.add_sparse_vector is False

    def test_sparse_default(self):
        assert self._store({}).add_sparse_vector is False

    def test_feature_mappings_recorded_as_written(self):
        mappings = [
            {"feature_name": "embeddings", "mapped_column_name": "vec"},
            {"feature_name": "id", "mapped_column_name": "doc_id"},
            {"feature_name": "allowed_users", "mapped_column_name": "allowed_users"},
        ]
        store = self._store({"feature_mappings": mappings})
        assert [(m.feature_name, m.mapped_column_name) for m in store.feature_mappings] == [
            ("embeddings", "vec"),
            ("id", "doc_id"),
            ("allowed_users", "allowed_users"),
        ]

    def test_invalid_mapping_items_dropped(self):
        store = self._store(
            {
                "feature_mappings": [
                    {"feature_name": "id"},
                    "junk",
                    {"feature_name": "text", "mapped_column_name": "body"},
                    {"feature_name": "x", "mapped_column_name": "vault://a/b"},
                ]
            }
        )
        assert [(m.feature_name, m.mapped_column_name) for m in store.feature_mappings] == [("text", "body")]

    @pytest.mark.parametrize("value", [None, [], "nope", [{"feature_name": "id"}]])
    def test_unset_or_unusable_mappings_are_null(self, value):
        assert self._store({"feature_mappings": value}).feature_mappings is None

    def test_connection_parameters_not_recorded(self):
        store = self._store(
            {
                "provider": "opensearch",
                "provider_config": {"index_name": "i", "host": "secret-host", "port": 9999, "uri": "http://u"},
            }
        )
        assert "secret-host" not in json.dumps(store.to_dict())
        assert "9999" not in json.dumps(store.to_dict())


_FACT_TYPE = pa.struct([("fact_id", pa.string()), ("sources", pa.list_(pa.string()))])


def _facts_table(*documents: list[list[str]]) -> pa.Table:
    """One row per document; each document lists its facts, and each fact lists its sources."""
    facts = [[{"fact_id": f"f{index}", "sources": sources} for index, sources in enumerate(doc)] for doc in documents]
    return _table(len(documents), kg_facts=pa.array(facts, type=pa.list_(_FACT_TYPE)))


def _graph_dag(*, store: dict | None = None, extract: dict | None = None) -> list[dict]:
    """Dual-branch flow: vector branch and graph branch joined by a merge before the document set."""
    return [
        _node("ing", "ingest_source"),
        _node("chunk", "chunker", parents=("ing",)),
        _node("emb", "embeddings", parents=("chunk",)),
        _node("vec", "vectordb", parents=("emb",), config={"provider": "opensearch"}),
        _node("kg", "kg_extract", parents=("chunk",), config=extract or {}),
        _node("graph", "graph_store", parents=("kg",), config=store or {}),
        _node("join", "merge", parents=("vec", "graph")),
        _node(DOC_SET, "document_set", parents=("join",)),
    ]


class TestGraphStore:
    @staticmethod
    def _entry(*, config: dict, dag: list[dict] | None = None):
        record = _build(_config(dag or _graph_dag(store=config)))
        return next(op for op in record.run.operators if op.node_id == "graph")

    @staticmethod
    def _store(config: dict):
        return TestGraphStore._entry(config=config).derivative_store

    def test_file_backend_without_connection(self):
        store = self._store(
            {"provider": "file", "namespace": "kb_v1", "provider_config": {"storage_path": "/data/secret-dir/kg.db"}}
        )
        assert (store.name, store.connection, store.path, store.retrievable) == ("file", None, "kb_v1", True)
        assert (store.resolution.strategy, store.resolution.merge_above) == ("contextual", 0.88)
        assert "secret-dir" not in json.dumps(store.to_dict())

    def test_neo4j_backend_with_named_connection(self):
        store = self._store(
            {
                "provider": "neo4j",
                "connection": "neo4j-analytics",
                "namespace": "contracts",
                "merge_above": 0.92,
                "provider_config": {
                    "uri": "bolt://sentinel-host:7687",
                    "username": "sentinel-user",
                    "password": "sentinel-pass",  # pragma: allowlist secret
                    "database": "sentinel-db",
                },
            }
        )
        assert (store.name, store.connection, store.path, store.retrievable) == (
            "neo4j",
            "neo4j-analytics",
            "contracts",
            True,
        )
        assert store.resolution.merge_above == 0.92
        payload = json.dumps(store.to_dict())
        for leaked in ("sentinel-host", "7687", "sentinel-user", "sentinel-pass", "sentinel-db"):
            assert leaked not in payload

    def test_provider_defaults_to_neo4j(self):
        assert self._store({"namespace": "ns"}).name == "neo4j"

    def test_semantic_resolution_records_the_embedding_model(self):
        store = self._store({"embedding_provider": "WatsonX", "embedding_model": "ibm/slate-125m-english-rtrvr"})
        assert (store.resolution.embedding.provider, store.resolution.embedding.model_id) == (
            "watsonx",
            "ibm/slate-125m-english-rtrvr",
        )

    def test_lexical_resolution_records_no_embedding(self):
        assert self._store({"namespace": "ns"}).resolution.embedding is None

    def test_vault_embedding_provider_is_omitted(self):
        store = self._store({"embedding_provider": "vault://a/provider", "embedding_model": "m"})
        assert (store.resolution.embedding.provider, store.resolution.embedding.model_id) == (None, "m")
        assert "vault://" not in json.dumps(store.to_dict())

    def test_vault_provider_and_model_are_configured_but_recorded_as_null(self):
        store = self._store({"embedding_provider": "vault://a/p", "embedding_model": "vault://a/m"})
        assert store.resolution.embedding == DataCardGraphEmbedding(provider=None, model_id=None)
        assert "vault://" not in json.dumps(store.to_dict())

    def test_vault_provider_without_a_model_is_not_lexical_only(self):
        store = self._store({"embedding_provider": "vault://secrets/embedder"})
        assert store.resolution.embedding == DataCardGraphEmbedding(provider=None, model_id=None)
        assert "vault://" not in json.dumps(store.to_dict())
        assert "secrets/embedder" not in json.dumps(store.to_dict())

    def test_provider_without_a_model_is_recorded(self):
        store = self._store({"embedding_provider": "WatsonX"})
        assert store.resolution.embedding == DataCardGraphEmbedding(provider="watsonx", model_id=None)

    def test_model_without_a_provider_is_recorded(self):
        store = self._store({"embedding_model": "ibm/slate-125m-english-rtrvr"})
        assert store.resolution.embedding == DataCardGraphEmbedding(
            provider=None, model_id="ibm/slate-125m-english-rtrvr"
        )

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_blank_embedding_settings_are_lexical_only(self, value):
        store = self._store({"embedding_provider": value, "embedding_model": value})
        assert store.resolution.embedding is None

    def test_embedding_provider_config_is_not_recorded(self):
        store = self._store(
            {
                "embedding_provider": "watsonx",
                "embedding_model": "m",
                "embedding_provider_config": {
                    "api_key": "sentinel-embed-key",  # pragma: allowlist secret
                    "url": "https://sentinel-embed-url",
                },
            }
        )
        assert "sentinel" not in json.dumps(store.to_dict())

    @pytest.mark.parametrize("label", ["neo4j-prod.eu_1", "a", "A" * 64])
    def test_valid_connection_label_is_recorded(self, label):
        assert self._store({"connection": label}).connection == label

    def test_unset_connection_is_null_not_default(self):
        assert self._store({"connection": None}).connection is None
        assert self._store({}).connection is None

    @pytest.mark.parametrize(
        "value", ["", 5, "vault://a/b", "https://u:p@h/x", "${CONN}", "-bad", "a" * 65, "with space"]
    )
    def test_invalid_explicit_connection_omits_the_store_but_keeps_the_entry(self, value):
        entry = self._entry(config={"connection": value, "namespace": "ns"})
        assert entry.type == "graph_store"
        assert entry.derivative_store is None

    @pytest.mark.parametrize(
        "value",
        [
            None,
            True,
            False,
            "0.9",
            [0.9],
            float("nan"),
            float("inf"),
            float("-inf"),
            -0.1,
            1.1,
            2,
            pytest.param(10**400, id="huge-int"),
            pytest.param(-(10**400), id="negative-huge-int"),
        ],
    )
    def test_threshold_that_is_not_a_number_from_zero_to_one_omits_the_store(self, value):
        assert self._store({"merge_above": value}) is None

    def test_invalid_threshold_keeps_the_rest_of_the_run(self):
        record = _build(_config(_graph_dag(store={"merge_above": 10**400})))
        graph = next(op for op in record.run.operators if op.node_id == "graph")
        assert graph.derivative_store is None
        assert _types(record) == [
            "ingest_source",
            "chunker",
            "embeddings",
            "vectordb",
            "kg_extract",
            "graph_store",
            "merge",
        ]

    @pytest.mark.parametrize("value", [0, 0.0, 1, 1.0, 0.5])
    def test_threshold_from_zero_to_one_inclusive_is_recorded(self, value):
        assert self._store({"merge_above": value}).resolution.merge_above == value

    def test_missing_threshold_defaults(self):
        assert self._store({}).resolution.merge_above == 0.88

    def test_integer_threshold_is_recorded_as_a_float(self):
        threshold = self._store({"merge_above": 1}).resolution.merge_above
        assert threshold == 1.0
        assert isinstance(threshold, float)

    def test_extraction_backed_store_records_its_extractor(self):
        assert self._store({}).producing_extraction_node_ids == ["kg"]

    def test_lexical_only_store_has_no_producer(self):
        dag = [
            _node("ing", "ingest_source"),
            _node("chunk", "chunker", parents=("ing",)),
            _node("graph", "graph_store", parents=("chunk",)),
            _node(DOC_SET, "document_set", parents=("graph",)),
        ]
        assert self._entry(config={}, dag=dag).derivative_store.producing_extraction_node_ids == []

    def test_producer_is_found_through_intermediate_nodes(self):
        dag = [
            _node("kg", "kg_extract"),
            _node("noop", "noop", parents=("kg",)),
            _node("graph", "graph_store", parents=("noop",)),
            _node(DOC_SET, "document_set", parents=("graph",)),
        ]
        assert self._entry(config={}, dag=dag).derivative_store.producing_extraction_node_ids == ["kg"]

    def test_one_extractor_feeding_two_sinks_is_recorded_on_both(self):
        dag = [
            _node("kg", "kg_extract"),
            _node("graph-a", "graph_store", parents=("kg",), config={"namespace": "a"}),
            _node("graph-b", "graph_store", parents=("kg",), config={"namespace": "b"}),
            _node("join", "merge", parents=("graph-a", "graph-b")),
            _node(DOC_SET, "document_set", parents=("join",)),
        ]
        stores = [op.derivative_store for op in _build(_config(dag)).run.operators if op.type == "graph_store"]
        assert [store.producing_extraction_node_ids for store in stores] == [["kg"], ["kg"]]

    def test_extractor_on_another_branch_is_not_a_producer(self):
        dag = [
            _node("kg", "kg_extract"),
            _node("other", "noop"),
            _node("graph", "graph_store", parents=("other",)),
            _node("join", "merge", parents=("kg", "graph")),
            _node(DOC_SET, "document_set", parents=("join",)),
        ]
        assert self._entry(config={}, dag=dag).derivative_store.producing_extraction_node_ids == []

    def test_two_upstream_extractors_omit_the_ambiguous_store(self):
        dag = [
            _node("kg-a", "kg_extract"),
            _node("kg-b", "kg_extract", parents=("kg-a",)),
            _node("graph", "graph_store", parents=("kg-b",)),
            _node(DOC_SET, "document_set", parents=("graph",)),
        ]
        entry = self._entry(config={}, dag=dag)
        assert entry.type == "graph_store"
        assert entry.derivative_store is None

    def test_dual_branch_flow_lists_the_ancestors_of_both_branches(self):
        record = _build(_config(_graph_dag()))
        assert _types(record) == [
            "ingest_source",
            "chunker",
            "embeddings",
            "vectordb",
            "kg_extract",
            "graph_store",
            "merge",
        ]

    def test_graph_store_after_the_document_set_is_not_recorded(self):
        dag = [
            _node("ing", "ingest_source"),
            _node(DOC_SET, "document_set", parents=("ing",)),
            _node("graph", "graph_store", parents=(DOC_SET,), config={"namespace": "late"}),
        ]
        assert _types(_build(_config(dag))) == ["ingest_source"]

    def test_vectordb_entries_carry_no_graph_fields(self):
        store = next(op for op in _build(_config(_graph_dag())).run.operators if op.type == "vectordb").derivative_store
        assert (store.resolution, store.retrievable, store.producing_extraction_node_ids) == (None, None, [])


class TestKgExtract:
    @staticmethod
    def _extraction(*, config: dict | None = None, table: pa.Table | None = None):
        record = _build(_config(_graph_dag(extract=config)), table)
        return next(op for op in record.run.operators if op.node_id == "kg").extraction

    def test_provider_model_and_observed_sources(self):
        extraction = self._extraction(
            config={"provider": "watsonx", "model_name": "ibm/granite-13b-chat-v2"},
            table=_facts_table([["structure"], ["open_llm", "structure"]], [["open_llm"]]),
        )
        assert (extraction.provider, extraction.model_id) == ("watsonx", "ibm/granite-13b-chat-v2")
        assert extraction.sources == ["open_llm", "structure"]

    def test_all_three_sources_are_sorted_and_unique(self):
        table = _facts_table([["structure", "schema_llm"], ["open_llm"]], [["structure"]])
        assert self._extraction(table=table).sources == ["open_llm", "schema_llm", "structure"]

    def test_documents_without_facts_give_empty_sources(self):
        assert self._extraction(table=_facts_table([], [])).sources == []

    def test_table_without_the_facts_column_gives_empty_sources(self):
        assert self._extraction().sources == []

    def test_unlisted_sources_are_ignored(self):
        assert self._extraction(table=_facts_table([["docling_graph", "structure"]])).sources == ["structure"]

    def test_provider_is_lower_cased_and_a_vault_reference_is_omitted(self):
        assert self._extraction(config={"provider": "WatsonX"}).provider == "watsonx"
        assert self._extraction(config={"provider": "vault://a/b"}).provider is None

    def test_credentials_and_endpoint_are_not_recorded(self):
        extraction = self._extraction(
            config={
                "provider": "watsonx",
                "model_name": "m",
                "api_key": "sentinel-key",  # pragma: allowlist secret
                "url": "https://sentinel-url",
            }
        )
        assert "sentinel" not in json.dumps(extraction.to_dict())


class TestDerivedFields:
    def _record(self, languages: list[str | None] | None, *, lang_detect_upstream: bool = True, acl: str | None = None):
        dag = [_node("a", "ingest_source")]
        parent = "a"
        if lang_detect_upstream:
            dag.append(_node("ld", "lang_detect", parents=(parent,)))
            parent = "ld"
        if acl == "upstream":
            dag.append(_node("acl", "acl_operator", parents=(parent,)))
            parent = "acl"
        dag.append(_node(DOC_SET, "document_set", parents=(parent,)))
        if acl == "sibling":
            dag.append(_node("acl", "acl_operator", parents=("a",)))
        table = _table(len(languages), lang_name=languages) if languages is not None else _table()
        return _build(_config(dag), table)

    def test_language_most_frequent(self):
        assert self._record(["en", "en", "fr"]).language == "en"

    def test_language_ignores_unknown(self):
        assert self._record(["UNKNOWN", "UNKNOWN", "fr", None]).language == "fr"

    def test_language_all_unknown(self):
        assert self._record(["UNKNOWN", "UNKNOWN"]).language is None

    def test_language_tie_is_deterministic(self):
        assert self._record(["fr", "en"]).language == "en"

    def test_language_no_column(self):
        assert self._record(None).language is None

    def test_language_needs_upstream_lang_detect(self):
        assert self._record(["en", "en"], lang_detect_upstream=False).language is None

    def test_acl_node_upstream(self):
        assert self._record(["en"], acl="upstream").propagate_source_acls is True

    def test_acl_node_on_sibling_branch_counts(self):
        assert self._record(["en"], acl="sibling").propagate_source_acls is True

    @pytest.mark.parametrize("dag_value", [[], ["junk"], "nope", None])
    def test_unusable_dag_leaves_the_acl_flag_unknown(self, dag_value):
        config = _config([_node(DOC_SET, "document_set")])
        config["flow_definition"]["dag"] = dag_value
        assert _build(config).propagate_source_acls is None

    def test_no_acl_node(self):
        assert self._record(["en"]).propagate_source_acls is False


class TestFlowHasAclOperator:
    def test_acl_node_anywhere_in_the_dag(self):
        dag = [
            _node("a", "ingest_source"),
            _node("acl", "acl_operator", parents=("a",)),
            _node(DOC_SET, "document_set"),
        ]

        assert DataCardRunBuilder.flow_has_acl_operator(config=_config(dag)) is True

    def test_no_acl_node(self):
        dag = [_node("a", "ingest_source"), _node(DOC_SET, "document_set", parents=("a",))]

        assert DataCardRunBuilder.flow_has_acl_operator(config=_config(dag)) is False

    @pytest.mark.parametrize("flow_definition", [None, "not a dict", {}, {"dag": "not a list"}, {"dag": []}])
    def test_missing_or_malformed_definition_is_false(self, flow_definition):
        assert DataCardRunBuilder.flow_has_acl_operator(config={"flow_definition": flow_definition}) is False

    def test_missing_definition_key_is_false(self):
        assert DataCardRunBuilder.flow_has_acl_operator(config={}) is False


class TestRunHeader:
    def test_start_time_present(self):
        started = int(datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC).timestamp())
        record = _build(_config([_node(DOC_SET, "document_set")]), start_time=started)
        assert record.run.executed_at == "2026-01-02T03:04:05Z"
        assert record.run.duration >= 0
        assert datetime.fromisoformat(record.run.executed_at.replace("Z", "+00:00")).tzinfo is not None

    def test_duration_counts_whole_seconds_since_start(self):
        started = int(datetime.now(UTC).timestamp()) - 90
        record = _build(_config([_node(DOC_SET, "document_set")]), start_time=started)
        assert 90 <= record.run.duration <= 95

    @pytest.mark.parametrize("start", [None, 0, -5, True, 10**20])
    def test_start_time_unusable_falls_back_to_now(self, start):
        before = datetime.now(UTC).replace(microsecond=0)
        record = DataCardRunBuilder.build(
            config=_config([_node(DOC_SET, "document_set")]), table=_table(), start_time=start
        )
        executed = datetime.fromisoformat(record.run.executed_at.replace("Z", "+00:00"))
        assert executed >= before
        assert record.run.duration in (0, 1)

    def test_counts_come_from_the_table(self):
        record = _build(_config([_node(DOC_SET, "document_set")]), _table(10))
        assert (record.documents_received, record.documents_stored) == (10, 10)


SENTINELS = {
    "access_key": "SENTINEL-ACCESS-KEY",
    "secret_key": "SENTINEL-SECRET-KEY",  # pragma: allowlist secret
    "api_key": "SENTINEL-API-KEY",  # pragma: allowlist secret
    "client_secret": "SENTINEL-CLIENT-SECRET",  # pragma: allowlist secret
    "password": "SENTINEL-PASSWORD",  # pragma: allowlist secret
    "token": "SENTINEL-TOKEN",
    "uri": "SENTINEL-URI",
    "host": "SENTINEL-HOST",
    "port": "SENTINEL-PORT",
    "reference": "vault://sentinel/provider/key",
}


class TestNoSecrets:
    def _dag(self) -> list[dict]:
        creds = dict(SENTINELS)
        return [
            _ingest("s3", {"bucket": "docs", "prefix": "in/", **creds}, node_id="s3"),
            _ingest("sharepoint", {"document_library_id": "lib", **creds}, node_id="sp"),
            _ingest("web", {"urls": ["https://example.com/a"], **creds}, node_id="web"),
            _ingest("slack", {"channel_names": ["gen"], **creds}, node_id="slack"),
            _ingest("mystery", dict(creds), node_id="mystery"),
            _node("c", "chunker", parents=("s3", "sp", "web", "slack", "mystery"), config=dict(creds)),
            _node(
                "e",
                "embeddings",
                parents=("c",),
                config={"provider": "watsonx", "provider_config": {"model_id": "m", **creds}, **creds},
            ),
            _node(DOC_SET, "document_set", parents=("e",), config=dict(creds)),
            _node(
                "v",
                "vectordb",
                parents=(DOC_SET,),
                config={
                    "provider": "opensearch",
                    "provider_config": {"index_name": "idx", **creds},
                    "connection": "opensearch-prod",
                    **creds,
                },
            ),
        ]

    def test_no_sentinel_reaches_the_card(self):
        record = _build(_config(self._dag(), **SENTINELS), _table(2, embeddings=[[0.1, 0.2], [0.3, 0.4]]))
        payload = json.dumps(
            {
                "run": record.run.to_dict(),
                "flow_id": record.flow_id,
                "flow_name": record.flow_name,
                "job_id": record.job_id,
            },
            default=str,
        )
        for sentinel in SENTINELS.values():
            assert sentinel not in payload
        assert "vault://" not in payload
        assert "opensearch-prod" in payload

    def test_recording_a_whole_config_would_be_caught(self):
        """Guards the test above: it fails when a config is copied into a source."""
        leaky = DataCardRunBuilder.build(config=_config(self._dag()), table=_table(), start_time=None)
        leaky.run.operators[0].sources[0].paths.append(json.dumps(self._dag()[0]["config"]))
        payload = json.dumps([op.to_dict() for op in leaky.run.operators])
        assert any(sentinel in payload for sentinel in SENTINELS.values())
