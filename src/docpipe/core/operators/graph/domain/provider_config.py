# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Flow-node connection settings of the graph backends, declared as `provider_config` schemas."""

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

NEO4J_PROVIDER = "neo4j"
FILE_PROVIDER = "file"
IN_MEMORY_PATH = ":memory:"


class Neo4jGraphConfig(BaseModel):
    """`provider_config` of the `neo4j` provider."""

    # Secret-capable keys; see docpipe.core.operators.secret_fields.
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("password",)

    model_config = ConfigDict(extra="ignore")

    uri: str = Field(min_length=1, description="Bolt URI of the Neo4j server, for example bolt://localhost:7687.")
    username: str = Field(min_length=1, description="Neo4j user name.")
    password: str = Field(
        min_length=1,
        description="Neo4j password. Accepts a vault:// reference.",
        json_schema_extra={"sensitive": True},
    )
    database: str = Field(default="neo4j", min_length=1, description="Neo4j database that holds the graph.")


class FileGraphConfig(BaseModel):
    """`provider_config` of the `file` provider."""

    model_config = ConfigDict(extra="ignore")

    storage_path: str = Field(
        min_length=1,
        description="Path of the local DuckDB file that holds the graph. It must persist data, so ':memory:' is rejected.",
    )

    @field_validator("storage_path")
    @classmethod
    def _reject_in_memory(cls, value: str) -> str:
        """Reject an in-memory database, which would not persist the graph."""
        if value.strip().lower() == IN_MEMORY_PATH:
            msg = "storage_path must be a file path; an in-memory graph would not persist"
            raise ValueError(msg)
        return value


PROVIDER_CONFIGS: dict[str, type[BaseModel]] = {
    NEO4J_PROVIDER: Neo4jGraphConfig,
    FILE_PROVIDER: FileGraphConfig,
}
