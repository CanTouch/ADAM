"""Config file, API keys and AgentSandbox folders. The config file and folders are created on first run.

The model provider's key lives only in the environment (GROQ_API_KEY or OPENROUTER_API_KEY),
usually set in a .env file next to this one. config.json holds settings, never secrets.
"""
import json
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_DIR / "config.json"
ENV_PATH = PROJECT_DIR / ".env"

# C:\AgentSandbox on Windows; ~/AgentSandbox elsewhere so the code can be tested off Windows.
SANDBOX = Path(r"C:\AgentSandbox") if os.name == "nt" else Path.home() / "AgentSandbox"
NOTES_DIR = SANDBOX / "notes"
SCREENSHOTS_DIR = SANDBOX / "screenshots"
LOGS_DIR = SANDBOX / "logs"
LOG_FILE = LOGS_DIR / "adam_log.txt"
MEMORY_FILE = SANDBOX / "memory.md"
VOICES_DIR = SANDBOX / "voices"

# Link to the Adam Bridge Chrome extension (extension/ folder).
EXTENSION_DIR = PROJECT_DIR / "extension"
BRIDGE_PORT = 47615
BRIDGE_TOKEN_FILE = SANDBOX / "bridge_token.txt"

# Model providers; both speak the OpenAI-compatible API.
PROVIDERS = {
    "groq": {"name": "Groq", "base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY"},
    "openrouter": {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
                   "key_env": "OPENROUTER_API_KEY"},
}

DEFAULT_CONFIG = {
    "llm_provider": "groq",  # or "openrouter"
    "llm_model": "openai/gpt-oss-120b",  # must support tool calling; see console.groq.com/docs/models
    "obsidian_vault": "",
    "speak_replies": True,
    "max_tokens": 2048,
    "fallback_models": [],
    "browser_backend": "chrome_bridge",  # or "playwright": a separate headless browser
}


def llm_provider(cfg):
    """The provider named by llm_provider in config.json. ValueError if it isn't one Adam knows."""
    name = str(cfg["llm_provider"]).strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"Unknown llm_provider {cfg['llm_provider']!r} in {CONFIG_PATH.name}; "
                         f"use {' or '.join(map(repr, PROVIDERS))}.")
    return name


def api_key(provider):
    """The provider's key from its variable (GROQ_API_KEY, OPENROUTER_API_KEY).
    A variable already set in the environment wins over .env."""
    load_dotenv(ENV_PATH)
    return os.environ.get(PROVIDERS[provider]["key_env"], "").strip()


def ensure_sandbox():
    for d in (NOTES_DIR, SCREENSHOTS_DIR, LOGS_DIR, VOICES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    LOG_FILE.touch(exist_ok=True)


def load_config():
    """Return the config dict, creating config.json with empty fields if it doesn't exist."""
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        return dict(DEFAULT_CONFIG)
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if "llm_provider" not in data and "model" in data:
        # A config.json from before llm_provider (base_url + model): keep using the model it names.
        data["llm_provider"] = "groq" if "groq.com" in data.get("base_url", "") else "openrouter"
        data["llm_model"] = data["model"]
    return {**DEFAULT_CONFIG, **data}


def save_setting(key, value):
    """Change one field in config.json, keeping the rest as the user wrote it."""
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    data[key] = value
    CONFIG_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
