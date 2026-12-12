from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from openai import APIConnectionError, APIError, APIStatusError, OpenAI, RateLimitError

from arch_code_agent.config import DEFAULT_BASE_URL, DEFAULT_MODEL


@dataclass
class LLMResponse:

    content: str = ""
    reasoning_content: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)


def _usage_to_dict(usage: Any) -> dict[str, Any]:
    if usage is None:
        return {}
    if isinstance(usage, dict):
        return usage
    if hasattr(usage, "model_dump"):
        return usage.model_dump()
    data: dict[str, Any] = {}
    for key in (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "prompt_cache_hit_tokens",
        "prompt_cache_miss_tokens",
        "prompt_tokens_details",
    ):
        val = getattr(usage, key, None)
        if val is not None:
            data[key] = val.model_dump() if hasattr(val, "model_dump") else val
    return data


class LLMClient:

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        timeout: float = 240.0,
        stop_event: threading.Event | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("API key cannot be empty.")
        self.model = model.strip()
        self.base_url = base_url.strip()
        self._stop_event = stop_event
        self._client = OpenAI(
            api_key=api_key.strip(),
            base_url=self.base_url,
            timeout=timeout,
            max_retries=0,
        )

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass

    def _sleep_or_stop(self, seconds: float) -> None:
        if self._stop_event is not None:
            if self._stop_event.wait(seconds):
                raise RuntimeError("Execution stopped by user.")
        else:
            time.sleep(seconds)

    def create_completion(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 24576,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if self.model.lower().startswith("deepseek-v4"):
            kwargs["reasoning_effort"] = "low"
            kwargs["extra_body"] = {"thinking": {"type": "enabled"}}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        last_err: Exception | None = None
        backoff_delays = (3.0, 8.0, 18.0)
        rate_limit_delays = (5.0, 15.0, 30.0)

        for attempt in range(len(backoff_delays) + 1):
            if self._stop_event is not None and self._stop_event.is_set():
                raise RuntimeError("Execution stopped by user.")
            try:
                resp = self._client.chat.completions.create(**kwargs)
                return self._parse_response(resp)
            except APIStatusError as exc:
                if self._stop_event is not None and self._stop_event.is_set():
                    raise RuntimeError("Execution stopped by user.") from exc
                status = exc.status_code
                if status == 401:
                    raise RuntimeError(
                        "Authentication failed (HTTP 401). Please check your API key."
                    ) from exc
                if status == 402:
                    raise RuntimeError(
                        "Insufficient API balance (HTTP 402). Please check your DeepSeek account credits."
                    ) from exc
                if status == 404:
                    raise RuntimeError(
                        f"Model or endpoint not found (HTTP 404) for model '{self.model}' at '{self.base_url}'."
                    ) from exc
                if status == 429 and attempt < len(rate_limit_delays):
                    last_err = exc
                    self._sleep_or_stop(rate_limit_delays[attempt])
                    continue
                if status in (500, 502, 503, 504) and attempt < len(backoff_delays):
                    last_err = exc
                    self._sleep_or_stop(backoff_delays[attempt])
                    continue
                raise RuntimeError(f"API error (HTTP {status}): {exc.message}") from exc
            except (RateLimitError, APIConnectionError) as exc:
                if self._stop_event is not None and self._stop_event.is_set():
                    raise RuntimeError("Execution stopped by user.") from exc
                if attempt < len(backoff_delays):
                    last_err = exc
                    self._sleep_or_stop(backoff_delays[attempt])
                    continue
                raise RuntimeError(f"Network/rate-limit error after retries: {exc}") from exc
            except APIError as exc:
                if self._stop_event is not None and self._stop_event.is_set():
                    raise RuntimeError("Execution stopped by user.") from exc
                raise RuntimeError(f"LLM API error: {exc}") from exc
            except Exception as exc:
                if self._stop_event is not None and self._stop_event.is_set():
                    raise RuntimeError("Execution stopped by user.") from exc
                raise

        raise RuntimeError(f"LLM request failed after retries: {last_err}")

    @staticmethod
    def _parse_response(resp: Any) -> LLMResponse:
        choice = resp.choices[0]
        msg = choice.message

        parsed_calls: list[dict[str, Any]] = []
        raw_calls = getattr(msg, "tool_calls", None) or []
        for tc in raw_calls:
            fn = getattr(tc, "function", None)
            item: dict[str, Any] = {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": fn.name if fn else "",
                    "arguments": fn.arguments if fn else "{}",
                },
            }
            extra = getattr(tc, "extra_content", None)
            if extra is None and hasattr(tc, "model_dump"):
                dumped = tc.model_dump(exclude_none=True)
                extra = dumped.get("extra_content")
            if extra is not None:
                item["extra_content"] = extra
            parsed_calls.append(item)

        reasoning = getattr(msg, "reasoning_content", None)
        if reasoning is None:
            extra_fields = getattr(msg, "model_extra", None)
            if isinstance(extra_fields, dict):
                reasoning = extra_fields.get("reasoning_content")

        return LLMResponse(
            content=getattr(msg, "content", None) or "",
            reasoning_content=reasoning,
            tool_calls=parsed_calls,
            finish_reason=getattr(choice, "finish_reason", None),
            usage=_usage_to_dict(getattr(resp, "usage", None)),
        )
