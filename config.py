"""Configuration loader and persistence for Binance Square Spot Automation."""

import json
import os
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CHARTS_DIR = DATA_DIR / "charts"
DB_PATH = DATA_DIR / "square_bot.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
ENV_PATH = BASE_DIR / ".env"

DATA_DIR.mkdir(parents=True, exist_ok=True)
CHARTS_DIR.mkdir(parents=True, exist_ok=True)


def _load_dotenv() -> None:
    """Load simple KEY=VALUE pairs from local .env without overriding existing env vars."""
    if not ENV_PATH.exists():
        return
    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv()

DEFAULT_SETTINGS: Dict[str, Any] = {
    "binance_square_api_key": os.environ.get("BINANCE_SQUARE_OPENAPI_KEY", ""),
    "interval_minutes": 15,
    "daily_target_posts": 96,
    "daily_hard_limit": 100,
    "daily_upload_limit": 400,
    "spot_signal_ratio": 0.80,
    "attach_chart": True,
    "dry_run_mode": False,
    "spot_only_strict": True,
    "unique_coin_daily": True,
    "coin_cooldown_posts": 80,
    "timeframe": "15m",
    "ai_consensus_mode": "multi_model",
    "ai_providers": {
        "gemini": {
            "enabled": False,
            "api_key": os.environ.get("GEMINI_API_KEY", ""),
            "model": "gemini-2.5-flash",
            "label": "Google Gemini",
        },
        "openai": {
            "enabled": False,
            "api_key": os.environ.get("OPENAI_API_KEY", ""),
            "model": "gpt-4o-mini",
            "label": "OpenAI GPT",
        },
        "anthropic": {
            "enabled": False,
            "api_key": os.environ.get("ANTHROPIC_API_KEY", ""),
            "model": "claude-3-5-haiku-latest",
            "label": "Anthropic Claude",
        },
        "deepseek": {
            "enabled": False,
            "api_key": os.environ.get("DEEPSEEK_API_KEY", ""),
            "model": "deepseek-chat",
            "label": "DeepSeek",
        },
        "groq": {
            "enabled": False,
            "api_key": os.environ.get("GROQ_API_KEY", ""),
            "model": "llama-3.3-70b-versatile",
            "label": "Groq Llama",
        },
        "openrouter": {
            "enabled": False,
            "api_key": os.environ.get("OPENROUTER_API_KEY", ""),
            "model": "google/gemini-2.5-flash",
            "label": "OpenRouter",
        },
    },
    "research_sources": {
        "binance_spot": True,
        "tradingview_15m": True,
        "coinmarketcap": True,
        "moneycontrol": True,
        "binance_square_trends": True,
        "crypto_news_rss": True,
    },
}


def mask_secret(secret: str) -> str:
    """Return masked secret showing at most first 5 and last 4 chars."""
    if not secret:
        return ""
    s = secret.strip()
    if len(s) <= 9:
        return f"{s[:2]}***"
    return f"{s[:5]}...{s[-4:]}"


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def load_settings() -> Dict[str, Any]:
    """Load persisted settings merged with defaults."""
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            merged = _deep_merge(DEFAULT_SETTINGS, saved)
        except Exception:
            merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    else:
        merged = json.loads(json.dumps(DEFAULT_SETTINGS))
        save_settings(merged)

    if not merged.get("binance_square_api_key"):
        merged["binance_square_api_key"] = os.environ.get("BINANCE_SQUARE_OPENAPI_KEY", "")
    return merged


def save_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Persist settings safely to disk with strict bounds on limits."""
    merged = _deep_merge(DEFAULT_SETTINGS, settings)
    merged["interval_minutes"] = max(5, min(120, int(merged.get("interval_minutes", 15))))
    merged["daily_hard_limit"] = max(1, min(100, int(merged.get("daily_hard_limit", 100))))
    merged["daily_target_posts"] = max(
        1, min(merged["daily_hard_limit"], int(merged.get("daily_target_posts", 96)))
    )
    merged["spot_signal_ratio"] = max(0.5, min(1.0, float(merged.get("spot_signal_ratio", 0.80))))
    merged["spot_only_strict"] = True  # Enforce Spot-Only invariant globally

    SETTINGS_PATH.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged


def get_public_settings(settings: Dict[str, Any] = None) -> Dict[str, Any]:
    """Return settings with secrets masked for UI responses."""
    cfg = settings or load_settings()
    safe = json.loads(json.dumps(cfg))
    safe["binance_square_api_key_masked"] = mask_secret(safe.get("binance_square_api_key", ""))
    safe["has_binance_key"] = bool(safe.get("binance_square_api_key", "").strip())
    safe.pop("binance_square_api_key", None)

    for prov, pdata in safe.get("ai_providers", {}).items():
        raw_key = pdata.pop("api_key", "")
        pdata["has_key"] = bool(raw_key.strip())
        pdata["api_key_masked"] = mask_secret(raw_key)
    return safe
