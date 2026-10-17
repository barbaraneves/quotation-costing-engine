"""Model client returning validated Pydantic objects.

Two strategies. `native` uses the provider's own schema enforcement and only
works on OpenAI models. `json_mode` puts the schema in the prompt, asks for JSON,
validates here and feeds validation errors back for a bounded retry. DeepSeek,
Llama, Mistral and Phi have no native structured outputs, so `json_mode` is the
default and the model stays a configuration choice rather than a design one.
"""

from __future__ import annotations

import json
import logging
from typing import Optional, Type, TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from .. import config

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_client: Optional["LLMClient"] = None


class LLMClient:
    """Calls the model and returns objects that already validated."""

    def __init__(self) -> None:
        if not config.llm_configured():
            raise RuntimeError(
                "Azure is not configured. Set AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY "
                "and AZURE_OPENAI_DEPLOYMENT in .env (see .env.example)."
            )
        self._api = OpenAI(base_url=config.AZURE_ENDPOINT, api_key=config.AZURE_API_KEY)
        self._model = config.AZURE_DEPLOYMENT
        self._strategy = config.EXTRACTION_STRATEGY

    def complete_json(self, system: str, user: str, schema: Type[T]) -> T:
        """Ask for a JSON object conforming to `schema` and return it validated.

        Raises:
            ValueError: If nothing conforming came back within the retry budget.
        """
        if self._strategy == "native":
            return self._native(system, user, schema)
        return self._json_mode(system, user, schema)

    def _native(self, system: str, user: str, schema: Type[T]) -> T:
        """Provider-enforced schema. OpenAI models only."""
        response = self._api.chat.completions.create(
            model=self._model,
            max_tokens=config.MAX_OUTPUT_TOKENS,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "schema": schema.model_json_schema(),
                    "strict": False,
                },
            },
        )
        return schema.model_validate_json(response.choices[0].message.content)

    def _json_mode(self, system: str, user: str, schema: Type[T]) -> T:
        """Schema in the prompt, validation here, errors fed back on retry."""
        messages = [
            {
                "role": "system",
                "content": (
                    f"{system}\n\nReply with one JSON object and nothing else. No prose, "
                    "no code fences. It must conform to this JSON Schema:\n"
                    f"{json.dumps(schema.model_json_schema())}"
                ),
            },
            {"role": "user", "content": user},
        ]

        last_error = ""
        for attempt in range(config.MAX_RETRIES + 1):
            response = self._api.chat.completions.create(
                model=self._model,
                max_tokens=config.MAX_OUTPUT_TOKENS,
                messages=messages,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or ""
            usage = response.usage
            if usage:
                logger.info(
                    "%s: %d in, %d out", schema.__name__, usage.prompt_tokens, usage.completion_tokens
                )
            try:
                return schema.model_validate_json(_strip_fences(content))
            except (ValidationError, ValueError) as error:
                last_error = str(error)[:2000]
                logger.warning("Validation failed, attempt %d", attempt + 1)
                messages.append({"role": "assistant", "content": content})
                messages.append(
                    {
                        "role": "user",
                        "content": "That did not validate. Reply with corrected JSON only.\n"
                        f"Errors:\n{last_error}",
                    }
                )

        raise ValueError(f"{schema.__name__} never validated. Last error:\n{last_error}")


def _strip_fences(content: str) -> str:
    """Remove markdown code fences a model may have wrapped the JSON in."""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text.rsplit("```", 1)[0]
    return text.strip()


def get_client() -> LLMClient:
    """Return the shared client, building it on first use."""
    global _client
    if _client is None:
        _client = LLMClient()
    return _client
