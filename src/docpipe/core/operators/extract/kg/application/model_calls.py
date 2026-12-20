# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""One chat call to the configured inference port with the operator's sampling settings."""

from typing import Protocol

from docpipe.core.ports.llm_inference_port import LLMInferencePort


class AskModel(Protocol):
    """Sends a system and a user message and returns the answer text."""

    def __call__(self, *, system: str, user: str) -> str: ...


class ModelCaller:
    """Sends a system and user message through the port. Retries of the provider stay in the provider adapter."""

    def __init__(self, *, port: LLMInferencePort, temperature: float, max_output_tokens: int) -> None:
        self._port = port
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens

    def ask(self, *, system: str, user: str) -> str:
        """Return the model's answer text."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return self._port.chat(messages=messages, temperature=self._temperature, max_tokens=self._max_output_tokens)
