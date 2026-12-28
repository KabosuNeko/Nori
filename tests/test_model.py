"""Requests, keys, retries and cost."""

import datetime
import http.client
import io
import json
import os
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from email.message import Message
from unittest import mock

from helpers import BookCase

from nori import model, run
from nori.model import Backend, BackendError, BackendUnusable


def ok(text="ok", **extra):
    return io.BytesIO(json.dumps({"choices": [{"message": {"content": text}}], **extra}).encode())


def http_error(code, message="err", retry_after=None):
    headers = Message()
    if retry_after:
        headers["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError(
        "u", code, "x", headers, io.BytesIO(json.dumps({"error": {"message": message}}).encode())
    )


class TestAsk(unittest.TestCase):
    url = ""

    def ask(self, *answers, provider="openrouter", keys=("k",)):
        """Run one ask() against these answers; self.keys lists the key of each request."""
        self.keys, replies = [], iter(answers)

        def urlopen(request, timeout=None):
            self.keys.append(request.headers["Authorization"].removeprefix("Bearer "))
            self.url = request.full_url
            answer = next(replies)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with (
            mock.patch.object(urllib.request, "urlopen", urlopen),
            mock.patch("time.sleep") as self.sleep,
            mock.patch.object(model, "api_keys", return_value=list(keys)),
            mock.patch.dict(model._next_key, {provider: 0}),
            mock.patch.dict(model.USAGE),
        ):
            return model.ask(Backend(provider), "s", "u")

    def test_each_provider_uses_its_own_address_and_never_the_other(self):
        for provider, host in (("openrouter", "openrouter.ai"), ("deepseek", "api.deepseek.com")):
            self.assertEqual(self.ask(ok(), provider=provider), "ok")
            self.assertIn(host, self.url)
            with self.assertRaises(BackendError):
                self.ask(http_error(503, "down"), provider=provider)
            self.assertIn(host, self.url)
        with self.assertRaises(ValueError):
            Backend("opencode-go")

    def test_rate_limit_waits_as_told_then_succeeds(self):
        self.assertEqual(self.ask(http_error(429, "slow down", retry_after=3), ok()), "ok")
        self.assertIn(mock.call(3), self.sleep.mock_calls)

    def test_finished_key_moves_on_to_the_next(self):
        for error in (http_error(429, "free-models-per day exceeded"), http_error(402, "no credit"), http_error(401)):
            self.assertEqual(self.ask(error, ok(), keys=("a", "b")), "ok")
            self.assertEqual(self.keys, ["a", "b"])

    def test_every_key_finished_or_missing_is_unusable(self):
        with self.assertRaisesRegex(BackendUnusable, "no credit"):
            self.ask(http_error(402, "no credit"), http_error(402, "no credit"), keys=("a", "b"))
        with self.assertRaisesRegex(BackendUnusable, "OPENROUTER_API_KEY"):
            self.ask(keys=())
        self.assertEqual(self.keys, [])

    def test_a_pinned_host_that_is_gone_says_what_to_change(self):
        with self.assertRaises(BackendUnusable) as caught:
            self.ask(http_error(404, "No endpoints found for x"), keys=("a", "b"))
        self.assertEqual(self.keys, ["a"])
        message = str(caught.exception)
        for part in (
            "deepinfra/fp8",
            "deepseek/deepseek-v4.1-flash",
            "No endpoints found",
            "https://openrouter.ai/api/v1/models/deepseek/deepseek-v4.1-flash/endpoints",
        ):
            self.assertIn(part, message)
        self.assertIn("đổi OPENROUTER_HOST ở nori/model.py", message)

    def test_other_failures_are_backend_errors(self):
        for answer in (
            http_error(503, "down"),
            http_error(403, "flagged"),
            urllib.error.URLError("no route"),
            TimeoutError("read timed out"),
            http.client.IncompleteRead(b"{"),
            ok(None),
            io.BytesIO(b"{}"),
            io.BytesIO(b"<html>"),
        ):
            with self.subTest(answer), self.assertRaises(BackendError):
                self.ask(answer)
            self.assertEqual(len(self.keys), 1)

    def test_an_answer_cut_at_the_length_limit_is_not_an_answer(self):
        def answer(reason):
            return io.BytesIO(
                json.dumps(
                    {
                        "choices": [{"message": {"content": "nửa câu"}, "finish_reason": reason}],
                        "usage": {"completion_tokens": 7},
                    }
                ).encode()
            )

        with self.assertRaisesRegex(model.AnswerCut, "cắt"):
            self.ask(answer("length"))
        self.assertEqual(len(self.keys), 1)
        self.assertEqual(self.ask(answer("stop")), "nửa câu")

    def test_nothing_is_sent_once_the_run_is_stopping(self):
        self.addCleanup(model.STOP.clear)
        model.STOP.set()
        with self.assertRaises(BackendUnusable):
            self.ask()

    def test_parallel_calls_never_share_a_key(self):
        """Two threads used to read the same key before either one moved on."""
        seen, both_picked = [], threading.Barrier(2)

        def urlopen(request, timeout=None):
            seen.append(request.headers["Authorization"])
            both_picked.wait(timeout=5)
            return ok()

        with (
            mock.patch.object(model, "api_keys", return_value=["k1", "k2"]),
            mock.patch("time.sleep"),
            mock.patch.object(urllib.request, "urlopen", urlopen),
        ):
            threads = [threading.Thread(target=model.ask, args=(Backend(), "s", "u")) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(sorted(seen), ["Bearer k1", "Bearer k2"])


class TestRequestBody(unittest.TestCase):
    def body(self, *backend, json_mode=False, **options):
        return model.request_body(Backend(*backend, **options), "s", "u", 0.38, 12000, json_mode)

    def test_reasoning_is_off_and_sampling_fixed(self):
        for provider, off in (
            ("openrouter", {"reasoning": {"enabled": False}}),
            ("deepseek", {"thinking": {"type": "disabled"}}),
        ):
            self.assertLessEqual({**off, "top_p": 0.88, "frequency_penalty": 0.05}.items(), self.body(provider).items())

    def test_deepseek_answer_limit_and_default_models(self):
        self.assertEqual((self.body("deepseek")["max_tokens"], self.body("openrouter")["max_tokens"]), (8192, 12000))
        self.assertEqual(
            (self.body("deepseek")["model"], self.body("openrouter")["model"]),
            ("deepseek-flash", "deepseek/deepseek-v4.1-flash"),
        )

    def test_host_is_pinned_unless_asked_not_to(self):
        self.assertEqual(self.body()["provider"], {"order": ["deepinfra/fp8"], "allow_fallbacks": False})
        # Without it the same slug also matches deepinfra/fp8/flex and /priority.
        self.assertEqual(self.body()["service_tier"], "default")
        for other in (self.body(pin_host=False), self.body("deepseek")):
            self.assertFalse({"provider", "service_tier"} & other.keys())

    def test_json_mode(self):
        self.assertEqual(self.body(json_mode=True)["response_format"], {"type": "json_object"})
        self.assertNotIn("response_format", self.body())


class TestCost(unittest.TestCase):
    def setUp(self):
        empty = mock.patch.dict(model.USAGE, dict.fromkeys(model.USAGE, 0))
        empty.start()
        self.addCleanup(empty.stop)

    def test_dollars_when_the_provider_reports_them(self):
        model.account_usage(
            {
                "prompt_tokens": 1000,
                "completion_tokens": 200,
                "cost": 0.0123,
                "prompt_tokens_details": {"cached_tokens": 800},
            }
        )
        self.assertEqual(model.usage_summary(), "Usage: 1 request(s), 1,000 in (800 cached), 200 out, $0.0123")
        model.account_usage({"prompt_tokens": 500, "completion_tokens": 50, "prompt_cache_hit_tokens": 400})
        self.assertEqual(model.USAGE["cached"], 1200)

    def test_garbage_is_ignored(self):
        for bad in (None, "x", 7, {}):
            model.account_usage(bad)
        self.assertEqual(model.usage_summary(), "")

    def test_deepseek_peak_is_a_weekday_morning_in_utc(self):
        for day, hour, peak in (
            (5, 1, True),
            (5, 6, True),
            (5, 4, False),
            (5, 10, False),
            (10, 2, False),
            (11, 7, False),
        ):
            when = datetime.datetime(2026, 10, day, hour, 30, tzinfo=datetime.UTC).timestamp()
            self.assertEqual(model.is_deepseek_peak(when), peak, (day, hour))


class TestKeys(unittest.TestCase):
    def test_env_file_is_not_touched_before_a_request_needs_a_key(self):
        """Commands that never call the model have no business reading the keys."""
        code = "from pathlib import Path; Path.read_text = Path.exists = None; import nori.run"
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_numbered_keys_in_order_and_nothing_else(self):
        env = {
            "OPENROUTER_API_KEY_10": "fourth",
            "OPENROUTER_API_KEY": "first",
            "OPENROUTER_API_KEY_2": "second, third",
            "OPENROUTER_API_KEY_BACKUP": "ignored",
            "OPENROUTER_API_KEYFILE": "ignored",
            "OPENROUTER_API_KEY_3": "",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(model.env_keys("OPENROUTER_API_KEY"), ["first", "second", "third", "fourth"])

    def test_env_file_never_overrides_the_environment(self):
        with (
            mock.patch.dict(os.environ, {"A_KEY": "set"}, clear=True),
            mock.patch("pathlib.Path.exists", return_value=True),
            mock.patch("pathlib.Path.read_text", return_value="# x\nA_KEY=file\nB_KEY = 'quoted'\nbroken\n"),
        ):
            model.load_env()
            self.assertEqual((os.environ["A_KEY"], os.environ["B_KEY"]), ("set", "quoted"))


class TestTextOption(BookCase):
    def test_answer_and_failure(self):
        code, out, _ = self.run_command(run.main, "--text", "hi")
        self.assertEqual((code, out), (0, "[VI] hi\n"))
        with mock.patch.object(model, "api_keys", return_value=[]):
            out = io.StringIO()
            with mock.patch("sys.stderr", out), mock.patch("time.sleep"):
                self.assertEqual(run.main(["--text", "hi"]), 1)
        self.assertIn("OPENROUTER_API_KEY", out.getvalue())


if __name__ == "__main__":
    unittest.main()
