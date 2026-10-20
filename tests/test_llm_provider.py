"""Model provider settings, and the short message on a 429, using a fake HTTP response (no real request).

Run: .venv/bin/python -m unittest tests.test_llm_provider
"""
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import httpx
from openai import OpenAI

import agent
import brain
import config

NOW = 1_800_000_000.0  # a fixed clock, so the reset time is known
CFG = {"llm_provider": "groq", "llm_model": "openai/gpt-oss-120b", "max_tokens": 100,
       "fallback_models": ["some/other-model"]}
RAW = "Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x`: Limit 30, Used 30"


def _brain(cfg, status, headers, body):
    """A Brain whose requests get this fake answer. Returns (brain, requests seen)."""
    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(status, headers=headers, json=body)

    with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-groq", "OPENROUTER_API_KEY": "test-or"}), \
            mock.patch("config.load_dotenv"):
        b = brain.Brain(cfg)
    b.client = OpenAI(api_key=b.client.api_key, base_url=b.client.base_url, max_retries=0,
                      http_client=httpx.Client(transport=httpx.MockTransport(answer)))
    return b, seen


def _groq_429():
    return _brain(CFG, 429,
                  {"retry-after": "42", "x-ratelimit-remaining-requests": "0",
                   "x-ratelimit-reset-requests": "42s"},
                  {"error": {"message": RAW, "type": "requests", "code": "rate_limit_exceeded"}})


@mock.patch("brain.time.time", return_value=NOW)
class RateLimitTest(unittest.TestCase):
    def test_groq_429_gives_provider_and_reset_time(self, _):
        b, seen = _groq_429()
        with self.assertRaises(brain.RateLimited) as caught:
            b.next([{"role": "user", "content": "hello"}])
        reset = datetime.fromtimestamp(NOW + 42).strftime("%H:%M:%S")
        self.assertEqual(str(caught.exception), f"Groq rate limit reached. It resets at {reset} (in 42 seconds).")
        # It went to Groq with the Groq key, and without OpenRouter's fallback list.
        self.assertEqual(str(seen[0].url), "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(seen[0].headers["authorization"], "Bearer test-groq")
        self.assertNotIn("models", json.loads(seen[0].content))

    def test_openrouter_reset_from_error_body(self, _):
        reset_ms = int((NOW + 600) * 1000)
        b, seen = _brain({**CFG, "llm_provider": "openrouter"}, 429, {},
                         {"error": {"message": "Rate limit exceeded: free-models-per-min", "code": 429,
                                    "metadata": {"headers": {"X-RateLimit-Remaining": "0",
                                                             "X-RateLimit-Reset": str(reset_ms)}}}})
        with self.assertRaises(brain.RateLimited) as caught:
            b.next([{"role": "user", "content": "hello"}])
        reset = datetime.fromtimestamp(NOW + 600).strftime("%H:%M:%S")
        self.assertEqual(str(caught.exception),
                         f"OpenRouter rate limit reached. It resets at {reset} (in 10 minutes).")
        self.assertEqual(str(seen[0].url), "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(json.loads(seen[0].content)["models"], ["some/other-model"])

    def test_no_reset_time_given(self, _):
        b, _seen = _brain(CFG, 429, {}, {"error": {"message": RAW}})
        with self.assertRaises(brain.RateLimited) as caught:
            b.next([{"role": "user", "content": "hello"}])
        self.assertEqual(str(caught.exception),
                         "Groq rate limit reached. It didn't say when the limit resets; try again in a minute.")

    def test_agent_shows_short_message_not_raw_error(self, _):
        b, _seen = _groq_429()
        ui = mock.Mock()
        with mock.patch("agent.log"):  # keep the real action log clean
            agent.Agent(ui, b)._run_steps("hello")
        shown = [c.args[0] for c in ui.post.call_args_list] + [a for c in ui.notify.call_args_list for a in c.args]
        self.assertIn(f"Groq rate limit reached. It resets at "
                      f"{datetime.fromtimestamp(NOW + 42):%H:%M:%S} (in 42 seconds).", shown)
        for text in shown:
            for raw in ("rate_limit_exceeded", "Error code", "429", "org_x", "Limit 30"):
                self.assertNotIn(raw, text)


class ConfigTest(unittest.TestCase):
    def _load(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            if data is not None:
                path.write_text(json.dumps(data), encoding="utf-8")
            with mock.patch.object(config, "CONFIG_PATH", path):
                return config.load_config()

    def test_new_config_defaults_to_groq(self):
        cfg = self._load(None)
        self.assertEqual((cfg["llm_provider"], cfg["llm_model"]), ("groq", "openai/gpt-oss-120b"))

    def test_old_config_keeps_its_openrouter_model(self):
        cfg = self._load({"base_url": "https://openrouter.ai/api/v1", "model": "deepseek/deepseek-chat"})
        self.assertEqual((cfg["llm_provider"], cfg["llm_model"]), ("openrouter", "deepseek/deepseek-chat"))

    def test_unknown_provider(self):
        with self.assertRaises(ValueError):
            config.llm_provider({"llm_provider": "openai"})

    def test_each_key_from_its_own_variable(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "g", "OPENROUTER_API_KEY": "o"}), \
                mock.patch("config.load_dotenv"):
            self.assertEqual((config.api_key("groq"), config.api_key("openrouter")), ("g", "o"))


if __name__ == "__main__":
    unittest.main()
