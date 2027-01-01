"""Claude sul PC al posto di Groq/Gemini (01/01/2027): interruttore, smistamento delle chiamate, giorni da fare."""
import os
import tempfile
import unittest
from unittest import mock

from src import llm


class TestSwitch(unittest.TestCase):
    def test_skip_only_on_github_when_pc(self):
        with mock.patch.object(llm, "WHERE", "pc"):
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
                self.assertTrue(llm.skip_here())
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
                self.assertFalse(llm.skip_here())
        with mock.patch.object(llm, "WHERE", "github"), mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertFalse(llm.skip_here())

    def test_claude_provider_available(self):
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "claude"}):
            self.assertEqual(llm.available(), ["claude"])
            self.assertTrue(llm.has_gemini())
            from src.brief import news_score
            self.assertEqual(news_score._rotation(), [f"claude:{llm.CLAUDE_MODELS['large']}"])


class TestRouting(unittest.TestCase):
    def _call(self, **kw):
        calls = []

        def fake(messages, model, effort, timeout):
            calls.append(model)
            return 'ok {"a": 1} fine', {"total_tokens": 10}, f"claude-{model}"
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "claude"}), mock.patch.object(llm, "_claude", fake):
            meta = {}
            res = llm.chat_json([{"role": "user", "content": "x"}], meta=meta, **kw)
        return res, calls, meta

    def test_writer_gets_opus_and_json_is_parsed(self):
        res, calls, meta = self._call(tier="large")
        self.assertEqual(res, {"a": 1})
        self.assertEqual(calls, [llm.CLAUDE_MODELS["large"]])
        self.assertEqual(meta["usage"]["total_tokens"], 10)
        self.assertTrue(meta["model"].startswith("claude:"))

    def test_reviewer_asking_gemini_gets_sonnet(self):
        _, calls, _ = self._call(tier="large", model=llm.GEMINI_CHECK)
        self.assertEqual(calls, [llm.CLAUDE_MODELS["check"]])

    def test_groq_model_request_also_goes_to_claude(self):
        _, calls, _ = self._call(tier="large", model="groq:openai/gpt-oss-120b")
        self.assertEqual(calls, [llm.CLAUDE_MODELS["large"]])

    def test_failure_returns_none_after_retries(self):
        def boom(*a, **k):
            raise RuntimeError("down")
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "claude"}), mock.patch.object(llm, "_claude", boom), \
                mock.patch.object(llm.time, "sleep"):
            self.assertIsNone(llm.chat_json([{"role": "user", "content": "x"}], tries=1, log=False))
            self.assertIn("down", llm.LAST_ERROR)


class TestUsageLog(unittest.TestCase):
    def test_calls_are_logged_and_summarised_by_step(self):
        from src.orchestrate import pc_llm
        replies = iter([RuntimeError("rate limited"), ('{"a": 1}', {"prompt_tokens": 100, "completion_tokens": 20}, "claude-opus-x")])

        def fake(*a, **k):
            r = next(replies)
            if isinstance(r, Exception):
                raise r
            return r
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "u.jsonl")
            with mock.patch.dict(os.environ, {"LLM_PROVIDER": "claude", "LLM_USAGE_LOG": log, "LLM_STEP": "Brief X"}), \
                    mock.patch.object(llm, "_claude", fake), mock.patch.object(llm.time, "sleep"):
                self.assertEqual(llm.chat_json([{"role": "user", "content": "x"}], log=False), {"a": 1})
            s = pc_llm.usage_summary(log)
        self.assertEqual((s["calls"], s["failed"], s["tokens_in"], s["tokens_out"]), (2, 1, 100, 20))
        self.assertEqual(s["steps"]["Brief X"]["calls"], 2)
        self.assertIn("rate limited", s["failures"][0]["error"])

    def test_no_log_without_env(self):
        from src.orchestrate import pc_llm
        self.assertEqual(pc_llm.usage_summary(os.path.join(tempfile.gettempdir(), "non_esiste_xyz.jsonl"))["calls"], 0)


class TestDays(unittest.TestCase):
    def test_days_without_brief(self):
        import datetime as dt
        from src.orchestrate import pc_llm
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "web", "daily"))
            os.makedirs(os.path.join(d, "data", "briefs"))
            for day in ("2026-12-20", "2026-12-30", "2026-12-31", "2027-01-01"):
                open(os.path.join(d, "web", "daily", f"{day}.json"), "w").close()
            open(os.path.join(d, "data", "briefs", "2026-12-31.json"), "w").close()
            with mock.patch.object(pc_llm, "ROOT_DIR", d):
                self.assertEqual(pc_llm.days_without_brief(dt.date(2027, 1, 1)), ["2026-12-30", "2027-01-01"])


class TestMainRun(unittest.TestCase):
    def test_main_run_done_reads_todays_status(self):
        import datetime as dt
        import json
        from src.orchestrate import pc_llm
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "web"))
            p = os.path.join(d, "web", "data_status.json")
            with mock.patch.object(pc_llm, "STORE", d):
                self.assertFalse(pc_llm.main_run_done())                 # file assente
                json.dump({"generated": "2020-01-01T04:20:00Z"}, open(p, "w"))
                self.assertFalse(pc_llm.main_run_done())
                today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
                json.dump({"generated": f"{today}T04:20:00Z"}, open(p, "w"))
                self.assertTrue(pc_llm.main_run_done())


if __name__ == "__main__":
    unittest.main()
