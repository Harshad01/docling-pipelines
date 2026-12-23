# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""One chat call to the configured inference port with the operator's sampling settings."""

from typing import Any, Protocol

from docpipe.core.ports.llm_inference_port import LLMInferencePort
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)

_REJECTED_REQUEST = (400, 422)


class AskModel(Protocol):
    """Sends a system and a user message with the wanted answer format and returns the answer text."""

    def __call__(self, *, system: str, user: str, answer_format: dict[str, Any]) -> str: ...


class ModelCaller:
    """Sends a system and user message through the port. Retries of the provider stay in the provider adapter.

    Not every provider can enforce a JSON schema. The first one that rejects a request with a schema, but answers it
    without, gets no schema from then on. The prompts describe the format, so its answers can still be read.
    """

    def __init__(self, *, port: LLMInferencePort, temperature: float, max_output_tokens: int) -> None:
        self._port = port
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._sends_format = True

    def ask(self, *, system: str, user: str, answer_format: dict[str, Any]) -> str:
        """Return the model's answer text."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if not self._sends_format:
            return self._chat(messages=messages)
        try:
            return self._chat(messages=messages, response_format=answer_format)
        except Exception as error:
            if not _is_rejected_request(error=error):
                raise
            answer = self._chat(messages=messages)  # a request that is wrong for another reason fails again here
        self._sends_format = False
        logger.warning("The model provider does not accept a JSON schema. Answers are checked without its help.")
        return answer

    def _chat(self, *, messages: list[dict[str, str]], **options: Any) -> str:
        return self._port.chat(
            messages=messages, temperature=self._temperature, max_tokens=self._max_output_tokens, **options
        )


def _is_rejected_request(*, error: BaseException) -> bool:
    """Tell whether the provider refused the request itself. Adapters wrap that error, so its causes are searched."""
    cause: BaseException | None = error
    while cause is not None:
        if getattr(cause, "status_code", None) in _REJECTED_REQUEST:
            return True
        cause = cause.__cause__
    return False
