from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from arch_code_agent.config import (
    DEFAULT_MODEL,
    MAX_BUDGET_USD,
    SAFETY_STOP_USD,
    get_model_pricing,
)


class BudgetExceededError(RuntimeError):
    pass


def _extract_int(obj: Any, *keys: str) -> int:
    for key in keys:
        if isinstance(obj, dict) and key in obj and obj[key] is not None:
            return int(obj[key])
        if hasattr(obj, key):
            val = getattr(obj, key)
            if val is not None:
                return int(val)
    return 0


def _extract_cached_tokens(usage: Any) -> tuple[int, int]:
    prompt_tokens = _extract_int(usage, "prompt_tokens", "input_tokens")
    hit = _extract_int(usage, "prompt_cache_hit_tokens")
    miss = _extract_int(usage, "prompt_cache_miss_tokens")

    if hit > 0 or miss > 0:
        if miss == 0 and prompt_tokens >= hit:
            miss = prompt_tokens - hit
        return hit, miss

    details = (
        usage.get("prompt_tokens_details")
        if isinstance(usage, dict)
        else getattr(usage, "prompt_tokens_details", None)
    )
    if details is not None:
        cached = _extract_int(details, "cached_tokens")
        if cached > 0:
            return cached, max(0, prompt_tokens - cached)

    return 0, prompt_tokens


@dataclass
class CostTracker:

    model: str = DEFAULT_MODEL
    budget_limit_usd: float = MAX_BUDGET_USD
    safety_stop_usd: float = SAFETY_STOP_USD

    api_calls: int = 0
    prompt_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    off_peak_cost_usd: float = 0.0
    _pricing: dict[str, dict[str, float]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._pricing = get_model_pricing(self.model)

    @property
    def cache_hit_ratio(self) -> float:
        if self.prompt_tokens <= 0:
            return 0.0
        return self.cache_hit_tokens / self.prompt_tokens

    def record_usage(self, usage: Any) -> dict[str, Any]:
        if not usage:
            return self.summary_dict()

        prompt = _extract_int(usage, "prompt_tokens", "input_tokens")
        completion = _extract_int(usage, "completion_tokens", "output_tokens")
        total = _extract_int(usage, "total_tokens") or (prompt + completion)
        hit, miss = _extract_cached_tokens(usage)

        self.api_calls += 1
        self.prompt_tokens += prompt
        self.cache_hit_tokens += hit
        self.cache_miss_tokens += miss
        self.completion_tokens += completion
        self.total_tokens += total

        peak = self._pricing["peak"]
        off_peak = self._pricing["off_peak"]

        self.estimated_cost_usd += (
            (hit / 1_000_000.0) * peak["input_hit"]
            + (miss / 1_000_000.0) * peak["input_miss"]
            + (completion / 1_000_000.0) * peak["output"]
        )
        self.off_peak_cost_usd += (
            (hit / 1_000_000.0) * off_peak["input_hit"]
            + (miss / 1_000_000.0) * off_peak["input_miss"]
            + (completion / 1_000_000.0) * off_peak["output"]
        )

        return self.summary_dict()

    def check_budget(self) -> None:
        if self.estimated_cost_usd >= self.safety_stop_usd:
            raise BudgetExceededError(
                f"Stopped before hitting ${self.budget_limit_usd:.2f} limit: "
                f"estimated spend ${self.estimated_cost_usd:.4f} >= safety cap "
                f"${self.safety_stop_usd:.2f}."
            )

    def summary_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "api_calls": self.api_calls,
            "prompt_tokens": self.prompt_tokens,
            "cache_hit_tokens": self.cache_hit_tokens,
            "cache_miss_tokens": self.cache_miss_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cache_hit_ratio": round(self.cache_hit_ratio, 4),
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "off_peak_cost_usd": round(self.off_peak_cost_usd, 6),
            "budget_limit_usd": self.budget_limit_usd,
        }

    def format_status(self) -> str:
        pct = min(100.0, (self.estimated_cost_usd / self.budget_limit_usd) * 100.0)
        return (
            f"Cost: ${self.estimated_cost_usd:.4f} / ${self.budget_limit_usd:.2f} ({pct:.1f}%) | "
            f"Tokens: {self.total_tokens:,} (Cache hit: {self.cache_hit_ratio * 100:.0f}%)"
        )
