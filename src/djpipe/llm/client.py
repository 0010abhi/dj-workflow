"""Minimal Ollama client: health checks, model pulls, and schema-constrained JSON chat.

We talk to Ollama's REST API directly with httpx (no SDK) so every request is visible and easy
to learn from. `chat_json` passes a JSON Schema as `format`, which makes Ollama constrain decoding
to valid JSON of that shape - the key trick for reliable tool/agent outputs from a 7B model.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from djpipe.core.config import LLMConfig

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, cfg: LLMConfig, transport: httpx.BaseTransport | None = None) -> None:
        self.cfg = cfg
        self._http = httpx.Client(base_url=cfg.host, timeout=cfg.timeout_s, transport=transport)

    # ---- server / model management -------------------------------------------------------
    def version(self) -> str | None:
        try:
            return self._http.get("/api/version").json().get("version")
        except httpx.HTTPError:
            return None

    def list_models(self) -> list[str]:
        resp = self._http.get("/api/tags")
        resp.raise_for_status()
        return [m["name"] for m in resp.json().get("models", [])]

    def has_model(self, name: str | None = None) -> bool:
        name = name or self.cfg.model
        models = self.list_models()
        return name in models or f"{name}:latest" in models

    def pull(self, name: str | None = None) -> Iterator[dict[str, Any]]:
        """Stream pull progress events: {'status', 'total', 'completed'}."""
        with self._http.stream(
            "POST", "/api/pull", json={"model": name or self.cfg.model}, timeout=None
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if line:
                    event = json.loads(line)
                    if "error" in event:
                        raise LLMError(event["error"])
                    yield event

    # ---- inference ----------------------------------------------------------------------
    def chat(self, messages: list[dict[str, str]], fmt: dict | str | None = None) -> str:
        payload: dict[str, Any] = {
            "model": self.cfg.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": self.cfg.temperature},
        }
        if fmt is not None:
            payload["format"] = fmt
        try:
            resp = self._http.post("/api/chat", json=payload)
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama request failed: {e}") from e
        return resp.json()["message"]["content"]

    def chat_json(
        self,
        system: str,
        user: str,
        schema: type[T],
        retries: int = 2,
        on_retry: Callable[[str], None] | None = None,
    ) -> T:
        """Ask for output matching `schema`; on a validation failure, feed the error back and retry.

        That feedback loop (act -> check -> self-correct) is the smallest unit of agentic behaviour.
        """
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_err = ""
        for _ in range(retries + 1):
            raw = self.chat(messages, fmt=schema.model_json_schema())
            try:
                return schema.model_validate_json(raw)
            except ValidationError as e:
                last_err = str(e)
                if on_retry:
                    on_retry(last_err)
                messages += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": f"That JSON was invalid: {last_err}. Fix it."},
                ]
        raise LLMError(f"model never produced valid {schema.__name__}: {last_err}")

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> OllamaClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
