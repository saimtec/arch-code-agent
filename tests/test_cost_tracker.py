from __future__ import annotations

import pytest

from arch_code_agent.api.cost_tracker import BudgetExceededError, CostTracker


def test_deepseek_v4_pro_peak_and_cache_hit_math() -> None:
    tracker = CostTracker(model="deepseek-v4-pro", budget_limit_usd=1.00, safety_stop_usd=0.95)
    tracker.record_usage(
        {
            "prompt_tokens": 500_000,
            "prompt_cache_hit_tokens": 400_000,
            "prompt_cache_miss_tokens": 100_000,
            "completion_tokens": 50_000,
            "total_tokens": 550_000,
        }
    )
    expected_peak = (0.4 * 0.044) + (0.1 * 1.32) + (0.05 * 3.96)
    assert tracker.estimated_cost_usd == pytest.approx(expected_peak, rel=1e-6)
    assert tracker.off_peak_cost_usd == pytest.approx(expected_peak * 0.5, rel=1e-6)
    assert tracker.cache_hit_ratio == pytest.approx(0.8, rel=1e-6)


def test_openai_style_cached_tokens_extraction() -> None:
    tracker = CostTracker(model="deepseek-v4-pro")
    tracker.record_usage(
        {
            "prompt_tokens": 10_000,
            "completion_tokens": 1_000,
            "prompt_tokens_details": {"cached_tokens": 8_000},
        }
    )
    assert tracker.cache_hit_tokens == 8_000
    assert tracker.cache_miss_tokens == 2_000


def test_budget_exceeded_triggers_at_safety_stop() -> None:
    tracker = CostTracker(model="deepseek-v4-pro", budget_limit_usd=1.00, safety_stop_usd=0.95)
    tracker.record_usage(
        {
            "prompt_tokens": 100_000,
            "prompt_cache_hit_tokens": 0,
            "prompt_cache_miss_tokens": 100_000,
            "completion_tokens": 220_000,
        }
    )
    assert tracker.estimated_cost_usd >= 0.95
    with pytest.raises(BudgetExceededError):
        tracker.check_budget()
