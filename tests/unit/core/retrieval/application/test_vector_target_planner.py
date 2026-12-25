# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the vector target planner: which stores of a library the baseline search may query."""

import pytest

from docpipe.core.assets.derivatives.domain.models.derivative import ColumnMapping, EmbeddingSpec
from docpipe.core.retrieval.application.vector_target_planner import VectorTargetPlanner
from tests.unit.core.retrieval.vector_fakes import (
    FakeSearcher,
    allowlist,
    connections,
    derivative,
    embedding,
    vector_store,
)

SEARCHERS = {"opensearch": FakeSearcher()}


def plan(*derivatives, **overrides):
    arguments = {"connections": connections(), "allowlist": allowlist(), "searchers": SEARCHERS, **overrides}
    return VectorTargetPlanner.plan(derivatives=list(derivatives), **arguments)


def test_a_routable_store_becomes_a_target_with_operator_default_fields():
    result = plan(derivative(vector_store(mapping=ColumnMapping())))

    (target,) = result.targets
    assert (target.document_id_field, target.text_field, target.vector_field) == (
        "document_id",
        "text",
        "vector_embeddings",
    )
    assert (target.set_id, target.index_name, target.provider) == ("set-1", "index-1", "opensearch")
    assert target.output_fields == ["document_id", "text"]
    assert not result.incomplete


def test_mapped_columns_replace_the_defaults():
    mapping = ColumnMapping(
        document_id="doc", text="body", vector="knn_vec", allowed_users="acl", document_name="title"
    )

    (target,) = plan(derivative(vector_store(mapping=mapping), protected=True)).targets

    assert (target.document_id_field, target.text_field, target.vector_field, target.acl_field) == (
        "doc",
        "body",
        "knn_vec",
        "acl",
    )
    assert target.output_fields == ["doc", "body", "title"]


def test_a_protected_set_needs_a_mapped_acl_field():
    store = vector_store(mapping=ColumnMapping())

    result = plan(derivative(store, protected=True))

    assert result.targets == ()
    assert result.notes == ("acl_protected_store_skipped",)


def test_a_protected_set_is_skipped_when_the_provider_cannot_filter_by_user():
    class NoAclSearcher(FakeSearcher):
        supports_acl_filter = False

    result = plan(derivative(vector_store(), protected=True), searchers={"opensearch": NoAclSearcher()})

    assert result.notes == ("acl_protected_store_skipped",)


def test_an_unprotected_set_carries_no_acl_field_even_when_one_is_mapped():
    (target,) = plan(derivative(vector_store(), protected=False)).targets

    assert target.acl_field is None


@pytest.mark.parametrize(
    ("spec", "note"),
    [
        pytest.param(None, "no_embedding_model", id="no-embedding"),
        pytest.param(embedding(model_id=None), "no_embedding_model", id="no-model-id"),
        pytest.param(embedding(dimension=None), "no_embedding_model", id="no-dimension"),
        pytest.param(
            EmbeddingSpec(embedding_type="binary", provider="litellm", model_id="embed-1", dimension_size=4),
            "embedding_type_unsupported",
            id="binary",
        ),
        pytest.param(embedding(model_id="other-model"), "embedding_model_not_allowed", id="not-allowed"),
    ],
)
def test_a_store_without_a_usable_allowed_embedding_is_skipped_with_a_fixed_note(spec, note):
    store = vector_store(spec=spec)
    store = store if spec is not None else type(store)(provider="opensearch", path="index-1")

    result = plan(derivative(store))

    assert (result.targets, result.notes) == ((), (note,))


def test_a_null_embedding_provider_uses_the_default_provider():
    (target,) = plan(derivative(vector_store(spec=embedding(provider=None)))).targets

    assert target.embedding_provider == "litellm"


def test_an_unsupported_provider_is_skipped():
    store = vector_store(provider="milvus")

    assert plan(derivative(store)).notes == ("provider_unsupported",)


def test_an_unmapped_connection_label_is_skipped_and_never_reaches_default():
    result = plan(derivative(vector_store(connection="eu-cluster")))

    assert (result.targets, result.notes) == ((), ("connection_not_configured",))


def test_a_set_without_vector_stores_is_reported_not_silent():
    result = plan(derivative())

    assert (result.targets, result.notes, result.incomplete) == ((), ("no_vector_store",), True)


def test_one_skipped_store_does_not_hide_a_routable_one_and_notes_are_distinct():
    result = plan(
        derivative(vector_store(provider="milvus"), vector_store(provider="weaviate"), vector_store(path="index-2"))
    )

    assert [target.index_name for target in result.targets] == ["index-2"]
    assert result.notes == ("provider_unsupported",)


def test_the_target_repr_hides_connection_settings():
    (target,) = plan(derivative(vector_store())).targets

    assert "pw-never-shown" not in repr(target)
