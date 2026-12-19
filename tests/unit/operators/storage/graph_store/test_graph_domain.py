# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the pure graph domain: Arrow contract, identity rules and provider schemas."""

from itertools import permutations

import pyarrow as pa
import pytest
from pydantic import ValidationError

from docpipe.core.operators.graph.domain import arrow_schema
from docpipe.core.operators.graph.domain.identity import (
    assign_name_group,
    canonical_entity_id,
    normalize_name,
    pair_key,
)
from docpipe.core.operators.graph.domain.models import DECISION_AMBIGUOUS, DECISION_MERGED, DECISION_NEW
from docpipe.core.operators.graph.domain.provider_config import FileGraphConfig, Neo4jGraphConfig

A, B, C = ("a", "e"), ("b", "e"), ("c", "e")


class TestArrowContract:
    @pytest.mark.parametrize(
        ("struct", "fields"),
        [
            (
                arrow_schema.EVIDENCE_TYPE,
                ["document_id", "chunk_sequence_number", "quote", "quote_start", "quote_end", "source_refs"],
            ),
            (arrow_schema.ENTITY_TYPE, ["entity_id", "name", "entity_type", "evidence", "party_roles"]),
            (arrow_schema.ROLE_TYPE, ["role", "entity_id"]),
            (
                arrow_schema.FACT_TYPE,
                [
                    "fact_id",
                    "document_id",
                    "statement",
                    "predicate",
                    "roles",
                    "attributes_json",
                    "anchor_kind",
                    "anchor_id",
                    "sources",
                    "evidence",
                    "disposition",
                    "flag_reasons",
                ],
            ),
            (
                arrow_schema.ALIAS_TYPE,
                ["document_id", "entity_id", "short_name", "full_name", "evidence", "disposition", "flag_reasons"],
            ),
            (
                arrow_schema.CHUNK_OUTCOME_TYPE,
                ["chunk_sequence_number", "status", "sources", "accepted_facts", "flagged_facts", "reason"],
            ),
            (
                arrow_schema.CARD_TYPE,
                ["kind", "title", "summary", "party_entity_ids", "date_fact_ids", "generated_text"],
            ),
        ],
    )
    def test_records_keep_the_producer_field_order(self, struct, fields):
        assert [field.name for field in struct] == fields

    def test_columns_use_the_producer_list_types(self):
        types = arrow_schema.KG_COLUMN_TYPES
        assert types["kg_entities"] == pa.list_(arrow_schema.ENTITY_TYPE)
        assert types["kg_facts"] == pa.list_(arrow_schema.FACT_TYPE)
        assert types["kg_aliases"] == pa.list_(arrow_schema.ALIAS_TYPE)
        assert types["kg_chunk_status"] == pa.list_(arrow_schema.CHUNK_OUTCOME_TYPE)
        assert types["kg_document_card"] == arrow_schema.CARD_TYPE


class TestNameNormalization:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("General\u00a0Electric  Capital", "general electric capital"),
            ("General Electric Capital", "general electric capital"),
            ("  ACME\tCorp\n", "acme corp"),
            ("Stra\u00dfe", "strasse"),
            ("A\u2003B\u202fC", "a b c"),
        ],
    )
    def test_every_unicode_space_counts_as_a_space(self, name, expected):
        assert normalize_name(name) == expected

    def test_no_break_space_variant_matches_plain_name(self):
        assert normalize_name("General\u00a0Electric Capital") == normalize_name("General Electric Capital")

    def test_articles_and_suffixes_are_not_stripped(self):
        assert normalize_name("The Acme Corp.") != normalize_name("Acme Corp")


class TestNameGroupAssignment:
    @staticmethod
    def assign(members, pairs):
        return assign_name_group(
            namespace="library",
            name_key="acme",
            members=members,
            qualifying_pairs={pair_key(first=pair[0], second=pair[1]): score for pair, score in pairs.items()},
        )

    def test_unrelated_members_stay_separate(self):
        result = self.assign([A, B], {})

        assert {key: value.decision for key, value in result.items()} == {A: DECISION_NEW, B: DECISION_NEW}
        assert result[A].entity_id != result[B].entity_id

    def test_one_qualifying_candidate_merges(self):
        result = self.assign([B, A], {(A, B): 0.93})

        assert result[A].decision == DECISION_NEW
        assert result[B].decision == DECISION_MERGED
        assert result[B].entity_id == result[A].entity_id

    @pytest.mark.parametrize("arrival_order", list(permutations([A, B, C])))
    def test_middle_mention_bridges_the_endpoints_in_every_order(self, arrival_order):
        result = self.assign(arrival_order, {(A, B): 0.9, (B, C): 0.9})

        assert len({assignment.entity_id for assignment in result.values()}) == 1
        assert result[A].entity_id == canonical_entity_id(namespace="library", name_key="acme", first_member=A)

    def test_removing_the_middle_mention_separates_the_endpoints(self):
        result = self.assign([A, C], {})

        assert result[A].entity_id != result[C].entity_id

    def test_several_qualifying_candidates_make_a_separate_ambiguous_entity(self):
        result = self.assign([A, B, C], {(A, C): 0.91, (B, C): 0.95})

        assert result[C].decision == DECISION_AMBIGUOUS
        assert result[C].entity_id not in (result[A].entity_id, result[B].entity_id)
        assert dict(result[C].candidates) == {result[A].entity_id: 0.91, result[B].entity_id: 0.95}

    def test_a_group_never_takes_two_entities_of_one_document(self):
        same_document = ("a", "other")

        result = self.assign([A, same_document, B], {(A, B): 0.9, (same_document, B): 0.9})

        assert result[B].decision == DECISION_AMBIGUOUS
        assert result[same_document].entity_id != result[A].entity_id

    def test_entity_ids_depend_on_namespace_and_first_member_only(self):
        first = self.assign([A, B], {(A, B): 0.9})
        other_namespace = assign_name_group(
            namespace="other", name_key="acme", members=[A, B], qualifying_pairs={pair_key(first=A, second=B): 0.9}
        )

        assert first[B].entity_id == first[A].entity_id
        assert other_namespace[A].entity_id != first[A].entity_id


class TestProviderConfig:
    def test_neo4j_requires_connection_fields_and_defaults_database(self):
        config = Neo4jGraphConfig.model_validate({"uri": "bolt://host:7687", "username": "u", "password": "p"})

        assert config.database == "neo4j"
        with pytest.raises(ValidationError) as error:
            Neo4jGraphConfig.model_validate({"uri": "bolt://host:7687"})
        assert {item["loc"][0] for item in error.value.errors()} == {"username", "password"}

    def test_neo4j_password_is_the_only_secret_field(self):
        schema = Neo4jGraphConfig.model_json_schema()["properties"]

        assert Neo4jGraphConfig.SECRET_FIELDS == ("password",)
        assert schema["password"]["sensitive"] is True
        assert not any(schema[name].get("sensitive") for name in ("uri", "username", "database"))

    @pytest.mark.parametrize("path", [":memory:", " :MEMORY: "])
    def test_file_rejects_an_in_memory_graph(self, path):
        with pytest.raises(ValidationError):
            FileGraphConfig.model_validate({"storage_path": path})

    def test_file_requires_a_storage_path(self):
        assert FileGraphConfig.model_validate({"storage_path": "data/graph.duckdb"}).storage_path == "data/graph.duckdb"
        with pytest.raises(ValidationError):
            FileGraphConfig.model_validate({})
