"""Model provider settings, the short message on a 429, and keeping requests small (with the trimmed
retry after a 413), using fake HTTP responses (no real request).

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
RAW_413 = ("Request too large for model `openai/gpt-oss-120b` in organization `org_x` service tier `on_demand` "
           "on tokens per minute (TPM): Limit 8000, Requested 8143, please reduce your message size and try again.")
TOO_LARGE = (413, {}, {"error": {"message": RAW_413, "type": "tokens", "code": "rate_limit_exceeded"}})
OK = (200, {}, {"id": "x", "object": "chat.completion", "created": 0, "model": "openai/gpt-oss-120b",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "Done."}}]})


def setUpModule():
    patcher = mock.patch("brain.log")  # keep the real action log clean
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def _brain(cfg, status, headers=None, body=None, then=()):
    """A Brain whose requests get this fake answer (then the answers in `then`, one per later request,
    each (status, headers, body)). Returns (brain, requests seen)."""
    seen = []
    answers = [(status, headers or {}, body)] + list(then)

    def answer(request):
        seen.append(request)
        status, headers, body = answers[min(len(seen), len(answers)) - 1]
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


def _step(i, name, result, args="{}"):
    """One step of a task as the agent keeps it: the model's tool call, then the tool's result."""
    call = {"id": f"call_{i}", "type": "function", "function": {"name": name, "arguments": args}}
    return [{"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": f"call_{i}", "content": result}]


def _browser_task():
    """An earlier task, then a browser task of 5 steps, one reading a long page."""
    history = [{"role": "user", "content": "list my files"}, *_step(0, "list_files", "a.txt"),
               {"role": "assistant", "content": "One file."},
               {"role": "user", "content": "find the price"}]
    history += _step(1, "open_url", "Now at: shop", '{"url": "https://shop.example"}')
    history += _step(2, "screenshot", "Screenshot saved: /tmp/1.png")
    history += _step(3, "click", "Clicked.", '{"selector": "text=Prices"}')
    history += _step(4, "get_page_text", "p" * 5000)
    history += _step(5, "screenshot", "Screenshot saved: /tmp/2.png")
    return history


def _sent(request):
    return json.loads(request.content)["messages"]


class RequestSizeTest(unittest.TestCase):
    def test_page_text_over_3000_chars_is_cut(self):
        sent = brain.build_messages(_browser_task())
        page = next(m["content"] for m in sent if m.get("tool_call_id") == "call_4")
        self.assertEqual(page, "p" * 3000 + "\n[truncated]")
        short = brain.build_messages([{"role": "user", "content": "read it"}, *_step(1, "get_page_text", "p" * 3000)])
        self.assertEqual(short[-1]["content"], "p" * 3000)

    def test_browser_task_sends_task_text_and_last_6_messages(self):
        sent = brain.build_messages(_browser_task())
        self.assertEqual(sent[0]["role"], "system")
        self.assertTrue(sent[1]["content"].startswith("find the price"))  # the task text, not the earlier task
        self.assertEqual(len(sent), 2 + 6)
        self.assertEqual([m.get("tool_call_id") for m in sent[2:] if m["role"] == "tool"], ["call_3", "call_4", "call_5"])

    def test_screenshot_result_replaced_after_the_step_that_used_it(self):
        history = _browser_task()
        self.assertEqual(brain.build_messages(history)[-1]["content"], "Screenshot saved: /tmp/2.png")  # not seen yet
        history += _step(6, "get_page_text", "short page")
        sent = brain.build_messages(history)
        self.assertEqual(next(m["content"] for m in sent if m.get("tool_call_id") == "call_5"), "[screenshot taken]")
        self.assertEqual(history[-3]["content"], "Screenshot saved: /tmp/2.png")  # the history itself is unchanged

    def test_other_tasks_keep_their_whole_history(self):
        history = [{"role": "user", "content": "list my files"}, *_step(0, "list_files", "a.txt"),
                   {"role": "assistant", "content": "One file."}, {"role": "user", "content": "and the next folder"}]
        history += [m for i in range(1, 5) for m in _step(i, "list_files", "b.txt")]
        self.assertEqual(brain.build_messages(history)[1:], history)

    def test_413_retries_once_with_trimmed_request(self):
        b, seen = _brain(CFG, *TOO_LARGE, then=[OK])
        msg = b.next(_browser_task())
        self.assertEqual(msg.content, "Done.")
        self.assertEqual(len(seen), 2)
        first, retry = _sent(seen[0]), _sent(seen[1])
        self.assertEqual(len(first), 2 + 6)
        self.assertEqual(len(retry), 2 + 2)  # system prompt, task text, the last step
        self.assertTrue(retry[1]["content"].startswith("find the price"))
        history = _browser_task()[:-2]  # so the long page is the last step
        b, seen = _brain(CFG, *TOO_LARGE, then=[OK])
        b.next(history)
        self.assertEqual(_sent(seen[1])[-1]["content"], "p" * 1000 + "\n[truncated]")

    def test_413_twice_gives_short_message(self):
        b, seen = _brain(CFG, *TOO_LARGE)
        with self.assertRaises(brain.TooLarge) as caught:
            b.next(_browser_task())
        self.assertEqual(len(seen), 2)  # one retry only
        self.assertEqual(str(caught.exception), "Groq says the request is too large for openai/gpt-oss-120b, "
                                                "even after trimming. The limit is 8,000 tokens per minute.")
        ui = mock.Mock()
        b, _seen = _brain(CFG, *TOO_LARGE)
        with mock.patch("agent.log"):
            agent.Agent(ui, b)._run_steps("find the price")
        shown = [c.args[0] for c in ui.post.call_args_list] + [a for c in ui.notify.call_args_list for a in c.args]
        self.assertIn(str(caught.exception), shown)
        for text in shown:
            for raw in ("413", "rate_limit_exceeded", "org_x", "Requested 8143", "Error code"):
                self.assertNotIn(raw, text)

    def test_token_estimate_is_logged(self):
        b, _seen = _brain(CFG, *OK)
        history = [{"role": "user", "content": "x" * 4000}]
        with mock.patch("brain.log") as log:
            b.next(history)
        estimate = brain.estimate_tokens(brain.build_messages(history))
        self.assertGreater(estimate, 1000 + brain.TOOLS_CHARS // 4)
        self.assertEqual(log.call_args.args[3], f"about {estimate:,} tokens, plus up to 100 for the answer")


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
