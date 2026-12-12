from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

APP_NAME = "ArchCodeAgent"
DEFAULT_PRESET = "DeepSeek Official"
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-v4-pro"
MAX_BUDGET_USD = 1.00
SAFETY_STOP_USD = 0.95
MAX_TURNS = 40

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "DeepSeek Official": {
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-v4-pro",
    },
}

MODEL_PRICING: dict[str, dict[str, dict[str, float]]] = {
    "deepseek-v4-pro": {
        "peak": {"input_miss": 1.32, "input_hit": 0.044, "output": 3.96},
        "off_peak": {"input_miss": 0.66, "input_hit": 0.022, "output": 1.98},
    },
    "deepseek-chat": {
        "peak": {"input_miss": 0.27, "input_hit": 0.07, "output": 1.10},
        "off_peak": {"input_miss": 0.135, "input_hit": 0.035, "output": 0.55},
    },
}

SETTINGS_DIR = Path.home() / ".arch_code_agent"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"


class AgentConfig(BaseModel):

    provider_preset: str = DEFAULT_PRESET
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    budget_limit_usd: float = Field(default=MAX_BUDGET_USD, gt=0.0)
    safety_stop_usd: float = Field(default=SAFETY_STOP_USD, gt=0.0)
    max_turns: int = Field(default=MAX_TURNS, ge=1, le=50)
    last_doc_path: str = ""
    last_view_path: str = ""
    last_output_dir: str = ""


def get_model_pricing(model: str) -> dict[str, dict[str, float]]:
    normalized = (model or "").strip().lower()
    for key, pricing in MODEL_PRICING.items():
        if normalized == key or normalized.startswith(f"{key}-"):
            return pricing
    return MODEL_PRICING[DEFAULT_MODEL]


def load_user_settings(settings_path: Path | None = None) -> AgentConfig:
    target = settings_path or SETTINGS_FILE
    if not target.exists():
        return AgentConfig()
    try:
        raw: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
        raw.pop("api_key", None)
        return AgentConfig(**{k: v for k, v in raw.items() if k in AgentConfig.model_fields})
    except (OSError, ValueError, TypeError):
        return AgentConfig()


def save_user_settings(config: AgentConfig, settings_path: Path | None = None) -> Path:
    target = settings_path or SETTINGS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    data = config.model_dump()
    target.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return target
