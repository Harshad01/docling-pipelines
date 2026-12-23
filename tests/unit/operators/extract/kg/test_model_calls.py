# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Every request asks for its JSON schema, and a provider that rejects schemas is asked without one."""

import pytest

from docpipe.core.operators.extract.kg.application import model_calls
from docpipe.core.operators.extract.kg.application.answer_schemas import (
    ADMISSION_FORMAT,
    CARD_FORMAT,
    EXTRACTION_FORMAT,
    TABLE_SHAPE_FORMAT,
)
from docpipe.core.operators.extract.kg.application.model_calls import ModelCaller
from docpipe.core.ports.llm_inference_port import LLMInferencePort
from docpipe.exceptions.docpipe_exceptions import ExternalServiceError


class HttpError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"status {status_code}")
        self.status_code = status_code


class Provider(LLMInferencePort):
    """Fails with `with_schema` when a request holds a schema and with `without_schema` when it holds none.

    LiteLLM errors arrive wrapped, watsonx errors carry the status themselves.
    """

    def __init__(
        self, *, with_schema: int | None = None, without_schema: int | None = None, wraps: bool = True
    ) -> None:
        self.wraps = wraps
        self.failures = {True: with_schema, False: without_schema}
        self.formats: list[dict | None] = []

    def chat(self, *, messages, **kwargs):
        self.formats.append(kwargs.get("response_format"))
        status = self.failures["response_format" in kwargs]
        if status and not self.wraps:
            raise ExternalServiceError("rejected", status_code=status)
        if status:
            raise ExternalServiceError("wrapped by the adapter") from HttpError(status)
        return "answer"

    def generate(self, *, prompt, **kwargs):
        raise AssertionError("The operator only chats")


@pytest.fixture
def warnings(monkeypatch):
    found = []
    monkeypatch.setattr(model_calls.logger, "warning", lambda message, *args: found.append(message % args))
    return found


def ask(caller: ModelCaller) -> str:
    return caller.ask(system="s", user="u", answer_format=CARD_FORMAT)


def caller_of(provider: Provider) -> ModelCaller:
    return ModelCaller(port=provider, temperature=0.0, max_output_tokens=10)


def test_the_schema_is_part_of_every_request(warnings):
    provider = Provider()
    caller = caller_of(provider)

    assert [ask(caller), ask(caller)] == ["answer", "answer"]
    assert provider.formats == [CARD_FORMAT, CARD_FORMAT]
    assert warnings == []


@pytest.mark.parametrize("wraps", [True, False])
@pytest.mark.parametrize("status", [400, 422])
def test_a_provider_that_rejects_the_schema_is_asked_without_it_from_then_on(status, wraps, warnings):
    provider = Provider(with_schema=status, wraps=wraps)
    caller = caller_of(provider)

    assert [ask(caller), ask(caller)] == ["answer", "answer"]
    assert provider.formats == [CARD_FORMAT, None, None]
    assert len(warnings) == 1


def test_a_request_that_fails_either_way_is_an_error_and_the_schema_stays(warnings):
    provider = Provider(with_schema=400, without_schema=400)
    caller = caller_of(provider)

    for _ in range(2):
        with pytest.raises(ExternalServiceError):
            ask(caller)
    assert provider.formats == [CARD_FORMAT, None, CARD_FORMAT, None]
    assert warnings == []


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_provider_that_is_down_is_not_asked_again_without_the_schema(status):
    provider = Provider(with_schema=status)
    caller = caller_of(provider)

    for _ in range(2):
        with pytest.raises(ExternalServiceError):
            ask(caller)
    assert provider.formats == [CARD_FORMAT, CARD_FORMAT]


def test_one_rejected_request_does_not_turn_off_a_schema_that_worked_before(warnings):
    provider = Provider()
    caller = caller_of(provider)
    ask(caller)

    provider.failures[True] = 400
    assert ask(caller) == "answer"
    provider.failures[True] = None
    ask(caller)

    assert provider.formats == [CARD_FORMAT, CARD_FORMAT, None, CARD_FORMAT]
    assert warnings == []


def objects_in(schema: dict) -> list[dict]:
    nested = [*schema.get("properties", {}).values(), *([schema["items"]] if "items" in schema else [])]
    return [
        *([schema] if schema["type"] == "object" else []),
        *(found for item in nested for found in objects_in(item)),
    ]


@pytest.mark.parametrize("answer_format", [EXTRACTION_FORMAT, ADMISSION_FORMAT, TABLE_SHAPE_FORMAT, CARD_FORMAT])
def test_schemas_meet_the_rules_of_strict_providers(answer_format):
    assert answer_format["type"] == "json_schema" and answer_format["json_schema"]["strict"] is True
    for found in objects_in(answer_format["json_schema"]["schema"]):
        assert found["required"] == list(found["properties"])
        assert found["additionalProperties"] is False
