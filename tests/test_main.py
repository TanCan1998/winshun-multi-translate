# -*- coding: utf-8 -*-
import json
import os
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugin"))

import main
import sources
from sources import SourceError, TranslationResult


def make_q(text, command="tr", keyword="tf"):
    return SimpleNamespace(text=text, command=command, keyword=keyword, raw=text, query_id=1, trigger="keyword", limit=200)


def make_plugin(settings=None, locale="zh"):
    base = {"source": "auto", "target": "auto", "englishDefs": True}
    if settings:
        base.update(settings)
    return SimpleNamespace(settings=base, locale=locale)


class TimedFetcher:
    def __init__(self, outcomes=None, delay=0.0):
        self.outcomes = outcomes or {}
        self.delay = delay
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, source_id, text, target, cancel):
        with self.lock:
            self.calls.append((source_id, text, target))
        if self.delay:
            time.sleep(self.delay)
        outcome = self.outcomes.get(source_id)
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            return outcome(source_id, text, target, cancel)
        if outcome is not None:
            return outcome
        return TranslationResult(source=source_id, text=f"{source_id}|{text}|{target}", detected="en", target=target)


class SettingsTests(unittest.TestCase):
    def test_merged_settings_defaults_and_validation(self):
        self.assertEqual(main.merged_settings(None), {"source": "auto", "target": "auto", "englishDefs": True})
        self.assertEqual(main.merged_settings({"source": "microsoft", "target": "zh-CN", "englishDefs": "false"}),
                         {"source": "microsoft", "target": "zh", "englishDefs": False})
        self.assertEqual(main.merged_settings({"source": "bogus", "target": "klingon", "englishDefs": "yes"}),
                         {"source": "auto", "target": "auto", "englishDefs": True})
        self.assertEqual(main.merged_settings({"englishDefs": 0})["englishDefs"], False)

    def test_cooldown_durations(self):
        self.assertGreaterEqual(main._cooldown_seconds(SourceError("rate_limit")), 600)
        self.assertGreaterEqual(main._cooldown_seconds(SourceError("quota")), 1800)
        self.assertEqual(main._cooldown_seconds(SourceError("timeout")), 20)
        self.assertEqual(main._cooldown_seconds(SourceError("cancelled")), 60)

    def test_cache_eviction_and_expiry(self):
        main.reset_state()
        try:
            for i in range(main.CACHE_MAX + 5):
                main._cache_put("microsoft", "zh", f"t{i}", TranslationResult("microsoft", str(i), "en", "zh"), 100.0)
            self.assertIsNone(main._cache_get("microsoft", "zh", "t0", 100.0))
            self.assertIsNotNone(main._cache_get("microsoft", "zh", f"t{main.CACHE_MAX + 4}", 100.0))
            self.assertIsNotNone(main._cache_get("microsoft", "zh", f"t{main.CACHE_MAX + 4}", 100.0 + main.CACHE_TTL - 1))
            self.assertIsNone(main._cache_get("microsoft", "zh", f"t{main.CACHE_MAX + 4}", 100.0 + main.CACHE_TTL + 1))
        finally:
            main.reset_state()

    def test_cooldown_set_get_expiry_and_skip_cancelled(self):
        main.reset_state()
        try:
            main._cooldown_set("google", "zh", SourceError("rate_limit"), 100.0)
            self.assertEqual(main._cooldown_get("google", "zh", 200.0).code, "rate_limit")
            self.assertIsNone(main._cooldown_get("google", "zh", 800.0))
            main._cooldown_set("yandex", "zh", SourceError("cancelled"), 100.0)
            self.assertIsNone(main._cooldown_get("yandex", "zh", 100.0))
        finally:
            main.reset_state()


class HintAndPrefixTests(unittest.TestCase):
    def setUp(self):
        main.reset_state()

    def tearDown(self):
        main.reset_state()

    def test_empty_translate_hints(self):
        rows = main.query_translate(make_q(""), make_plugin(), fetcher=TimedFetcher())
        self.assertGreaterEqual(len(rows), 3)
        self.assertTrue(all(r.get("valid") is False for r in rows))
        self.assertTrue(any("tf" in r["title"] or "翻译" in r["title"] for r in rows))
        rows_en = main.query_translate(make_q("   "), make_plugin(locale="en"), fetcher=TimedFetcher())
        self.assertTrue(any("Translate" in r["title"] for r in rows_en))

    def test_prefix_sets_target_and_strips_prefix(self):
        fetcher = TimedFetcher()
        plugin = make_plugin({"source": "microsoft"})
        rows = main.query_translate(make_q(":ja 你好"), plugin, fetcher=fetcher)
        self.assertEqual(fetcher.calls, [("microsoft", "你好", "ja")])
        self.assertEqual(rows[0]["copy"], "microsoft|你好|ja")
        self.assertIn("微软翻译", rows[0]["subtitle"])
        self.assertIn("日语", rows[0]["subtitle"])

    def test_prefix_traditional_and_case_insensitive(self):
        fetcher = TimedFetcher()
        plugin = make_plugin({"source": "microsoft"})
        main.query_translate(make_q(":zh-TW 你好"), plugin, fetcher=fetcher)
        main.query_translate(make_q(":EN 你好"), plugin, fetcher=fetcher)
        self.assertEqual(fetcher.calls, [("microsoft", "你好", "zh-TW"), ("microsoft", "你好", "en")])

    def test_unknown_prefix(self):
        fetcher = TimedFetcher()
        rows = main.query_translate(make_q(":xx hello"), make_plugin(), fetcher=fetcher)
        self.assertEqual(len(rows), 1)
        self.assertIs(rows[0].get("valid"), False)
        self.assertIn("不认识", rows[0]["title"])
        self.assertEqual(fetcher.calls, [])

    def test_prefix_without_text(self):
        fetcher = TimedFetcher()
        rows = main.query_translate(make_q(":en"), make_plugin(), fetcher=fetcher)
        self.assertEqual(len(rows), 1)
        self.assertIn("后面输入", rows[0]["title"])
        self.assertEqual(fetcher.calls, [])

    def test_colon_without_language_is_text(self):
        fetcher = TimedFetcher()
        main.query_translate(make_q(":) hello"), make_plugin({"source": "microsoft"}), fetcher=fetcher)
        self.assertEqual(fetcher.calls, [("microsoft", ":) hello", "zh")])

    def test_text_too_long(self):
        fetcher = TimedFetcher()
        rows = main.query_translate(make_q("a" * (main.MAX_TEXT + 1)), make_plugin(), fetcher=fetcher)
        self.assertEqual(len(rows), 1)
        self.assertIs(rows[0].get("valid"), False)
        self.assertIn("太长", rows[0]["title"])
        self.assertEqual(fetcher.calls, [])

    def test_auto_target_direction(self):
        fetcher = TimedFetcher()
        plugin = make_plugin({"source": "microsoft"})
        main.query_translate(make_q("你好世界"), plugin, fetcher=fetcher)
        main.query_translate(make_q("Hello world"), plugin, fetcher=fetcher)
        self.assertEqual([c[2] for c in fetcher.calls], ["en", "zh"])

    def test_default_target_setting_and_prefix_override(self):
        fetcher = TimedFetcher()
        plugin = make_plugin({"source": "microsoft", "target": "ja"})
        main.query_translate(make_q("Hello world"), plugin, fetcher=fetcher)
        main.query_translate(make_q(":de Hello world"), plugin, fetcher=fetcher)
        self.assertEqual([c[2] for c in fetcher.calls], ["ja", "de"])

    def test_result_row_copy_and_locale(self):
        res = TranslationResult("yandex", "你好", "en", "zh")
        row_zh = main._result_row("yandex", res, "zh", "zh")
        row_en = main._result_row("yandex", res, "zh", "en")
        self.assertEqual(row_zh["copy"], "你好")
        self.assertEqual(row_zh["title"], "你好")
        self.assertEqual(row_zh["subtitle"], "Yandex 翻译 · 英语 → 简体中文")
        self.assertEqual(row_en["subtitle"], "Yandex Translate · English → Chinese (Simplified)")

    def test_result_row_without_detected(self):
        res = TranslationResult("google", "你好", "", "zh")
        row = main._result_row("google", res, "zh", "zh")
        self.assertEqual(row["subtitle"], "Google 翻译 · 简体中文")


class AutoModeTests(unittest.TestCase):
    def setUp(self):
        main.reset_state()

    def tearDown(self):
        main.reset_state()

    def test_all_sources_queried_and_successes_ordered(self):
        outcomes = {
            "yandex": SourceError("timeout"),
            "duckduckgo": TranslationResult("duckduckgo", "DD", "en", "zh"),
            "google": TranslationResult("google", "GG", "en", "zh"),
            "mymemory": SourceError("network"),
        }
        fetcher = TimedFetcher(outcomes)
        rows = main.query_translate(make_q("hello"), make_plugin(), fetcher=fetcher)
        self.assertEqual(sorted(c[0] for c in fetcher.calls), sorted(sources.SOURCE_ORDER))
        self.assertEqual([r["id"] for r in rows], ["tr-microsoft", "tr-duckduckgo", "tr-google"])
        self.assertEqual([r["copy"] for r in rows], ["microsoft|hello|zh", "DD", "GG"])
        self.assertFalse(any(r.get("valid") is False for r in rows))

    def test_all_failed_lists_reasons_per_source(self):
        outcomes = {
            "microsoft": SourceError("timeout"),
            "yandex": SourceError("rate_limit"),
            "duckduckgo": SourceError("network"),
            "google": SourceError("rate_limit"),
            "mymemory": SourceError("quota"),
        }
        rows = main.query_translate(make_q("hello"), make_plugin(), fetcher=TimedFetcher(outcomes))
        ids = [r["id"] for r in rows]
        self.assertEqual(ids[0], "tr-error")
        for source_id in sources.SOURCE_ORDER:
            self.assertIn(f"tr-error-{source_id}", ids)
        self.assertTrue(all(r.get("valid") is False for r in rows))
        text = " ".join(r["title"] + " " + r.get("subtitle", "") for r in rows)
        self.assertIn("请求超时", text)
        self.assertIn("请求过多", text)
        self.assertIn("免费额度已用完", text)

    def test_auto_waits_for_slow_sources_until_deadline(self):
        cancel_flags = {}
        started = {}
        release = threading.Event()

        def fetcher(source_id, text, target, cancel):
            cancel_flags[source_id] = cancel
            started[source_id] = True
            if source_id == "microsoft":
                return TranslationResult("microsoft", "你好", "en", "zh")
            release.wait(3.0)
            if cancel.is_set():
                raise sources.Cancelled()
            return TranslationResult(source_id, "late", "en", "zh")

        begin = time.monotonic()
        rows = main._translate_auto("hello", "zh", "zh", fetcher, main._now, deadline=0.3)
        elapsed = time.monotonic() - begin
        cancel_set_after_return = [ev.is_set() for ev in cancel_flags.values()]
        release.set()
        self.assertGreaterEqual(elapsed, 0.2)
        self.assertLess(elapsed, 1.0)
        self.assertEqual([r["id"] for r in rows], ["tr-microsoft"])
        self.assertEqual(set(started), set(sources.SOURCE_ORDER))
        self.assertTrue(all(cancel_set_after_return))

    def test_auto_collects_multiple_results_before_returning(self):
        calls = []

        def fetcher(source_id, text, target, cancel):
            calls.append(source_id)
            if source_id == "microsoft":
                return TranslationResult("microsoft", "你好", "en", "zh")
            if source_id == "yandex":
                time.sleep(0.1)
                return TranslationResult("yandex", "YA", "en", "zh")
            if source_id == "duckduckgo":
                time.sleep(0.15)
                return TranslationResult("duckduckgo", "DD", "en", "zh")
            if source_id == "google":
                time.sleep(0.18)
                raise SourceError("rate_limit")
            return TranslationResult("mymemory", "MM", "en", "zh")

        begin = time.monotonic()
        rows = main._translate_auto("hello", "zh", "zh", fetcher, main._now, deadline=1.0)
        elapsed = time.monotonic() - begin
        self.assertGreaterEqual(elapsed, 0.15)
        self.assertLess(elapsed, 1.0)
        self.assertEqual([r["id"] for r in rows],
                         ["tr-microsoft", "tr-yandex", "tr-duckduckgo", "tr-mymemory"])
        self.assertEqual(len(calls), len(sources.SOURCE_ORDER))

    def test_auto_returns_after_grace_when_two_results_ready(self):
        cancel_flags = {}
        release = threading.Event()

        def fetcher(source_id, text, target, cancel):
            cancel_flags[source_id] = cancel
            if source_id in ("microsoft", "yandex"):
                return TranslationResult(source_id, source_id, "en", "zh")
            release.wait(3.0)
            if cancel.is_set():
                raise sources.Cancelled()
            return TranslationResult(source_id, "late", "en", "zh")

        begin = time.monotonic()
        rows = main._translate_auto("hello", "zh", "zh", fetcher, main._now, deadline=2.0, multi_grace=0.2)
        elapsed = time.monotonic() - begin
        cancel_set_after_return = [ev.is_set() for ev in cancel_flags.values()]
        release.set()
        self.assertGreaterEqual(elapsed, 0.15)
        self.assertLess(elapsed, 1.0)
        self.assertEqual([r["id"] for r in rows], ["tr-microsoft", "tr-yandex"])
        self.assertTrue(all(cancel_set_after_return))

    def test_auto_deadline_all_slow_reports_timeouts(self):
        def fetcher(source_id, text, target, cancel):
            cancel.wait(2.0)
            if cancel.is_set():
                raise sources.Cancelled()
            return TranslationResult(source_id, "late", "en", "zh")

        begin = time.monotonic()
        rows = main._translate_auto("hello", "zh", "zh", fetcher, main._now, deadline=0.15)
        self.assertLess(time.monotonic() - begin, 1.0)
        self.assertEqual(rows[0]["id"], "tr-error")
        for source_id in sources.SOURCE_ORDER:
            row = next(r for r in rows if r["id"] == f"tr-error-{source_id}")
            self.assertIn("请求超时", row["title"])

    def test_unexpected_exception_is_contained(self):
        outcomes = {
            "microsoft": RuntimeError("boom"),
            "yandex": TranslationResult("yandex", "YA", "en", "zh"),
        }
        rows = main.query_translate(make_q("hello"), make_plugin(), fetcher=TimedFetcher(outcomes))
        ids = [r["id"] for r in rows]
        self.assertNotIn("tr-microsoft", ids)
        self.assertIn("tr-yandex", ids)
        self.assertEqual(len(ids), 4)

    def test_cache_prevents_repeat_requests_and_expires(self):
        clock = [100.0]
        fetcher = TimedFetcher()
        plugin = make_plugin()
        rows1 = main.query_translate(make_q("hello"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        count1 = len(fetcher.calls)
        self.assertEqual(count1, 5)
        self.assertEqual(len(rows1), 5)

        rows2 = main.query_translate(make_q("hello"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual(len(fetcher.calls), count1)
        self.assertEqual([r["id"] for r in rows2], [r["id"] for r in rows1])

        main.query_translate(make_q(":ja hello"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual(len(fetcher.calls), count1 + 5)

        clock[0] += main.CACHE_TTL + 1
        main.query_translate(make_q("hello"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual(len(fetcher.calls), count1 + 10)

    def test_cooldown_skips_failed_source_then_recovers(self):
        clock = [100.0]
        outcomes = {"yandex": SourceError("timeout")}
        fetcher = TimedFetcher(outcomes)
        plugin = make_plugin()
        rows1 = main.query_translate(make_q("hello"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual(len(rows1), 4)
        self.assertEqual([c[0] for c in fetcher.calls].count("yandex"), 1)

        rows2 = main.query_translate(make_q("hello2"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual([c[0] for c in fetcher.calls].count("yandex"), 1)
        self.assertEqual(len(rows2), 4)

        clock[0] += 100.0  # 超过 timeout 的 20 秒冷却
        main.query_translate(make_q("hello3"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual([c[0] for c in fetcher.calls].count("yandex"), 2)

    def test_cached_success_survives_cooldown_of_other_sources(self):
        clock = [100.0]
        outcomes = all_error = {s: SourceError("network") for s in sources.SOURCE_ORDER}
        fetcher = TimedFetcher(outcomes)
        plugin = make_plugin()
        main.query_translate(make_q("hello"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual(len(fetcher.calls), 5)
        rows = main.query_translate(make_q("hello"), plugin, fetcher=fetcher, now_fn=lambda: clock[0])
        self.assertEqual(len(fetcher.calls), 5)
        self.assertIs(rows[0].get("valid"), False)
        self.assertEqual(rows[0]["id"], "tr-error")


class SingleSourceTests(unittest.TestCase):
    def setUp(self):
        main.reset_state()

    def tearDown(self):
        main.reset_state()

    def test_only_selected_source_is_called(self):
        fetcher = TimedFetcher()
        plugin = make_plugin({"source": "yandex"})
        rows = main.query_translate(make_q("hello"), plugin, fetcher=fetcher)
        self.assertEqual(fetcher.calls, [("yandex", "hello", "zh")])
        self.assertEqual([r["id"] for r in rows], ["tr-yandex"])

    def test_single_error_row_and_cooldown(self):
        fetcher = TimedFetcher({"google": SourceError("rate_limit")})
        plugin = make_plugin({"source": "google"})
        rows = main.query_translate(make_q("hello"), plugin, fetcher=fetcher)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "tr-error")
        self.assertIs(rows[0].get("valid"), False)
        self.assertIn("Google 翻译暂时不可用", rows[0]["title"])
        self.assertIn("请求过多", rows[0]["title"])
        second = main.query_translate(make_q("hello"), plugin, fetcher=fetcher)
        self.assertEqual(len(fetcher.calls), 1)
        self.assertEqual(second[0]["id"], "tr-error")

    def test_single_cancelled_and_unexpected_exception(self):
        def cancelled_fetcher(source_id, text, target, cancel):
            raise sources.Cancelled()

        rows = main.query_translate(make_q("hello"), make_plugin({"source": "microsoft"}), fetcher=cancelled_fetcher)
        self.assertEqual(rows[0]["id"], "tr-error")

        def boom(source_id, text, target, cancel):
            raise RuntimeError("boom")

        rows = main.query_translate(make_q("hello"), make_plugin({"source": "microsoft"}), fetcher=boom)
        self.assertEqual(rows[0]["id"], "tr-error")
        self.assertIn("返回内容无法解析", rows[0]["title"])


class DictionaryQueryTests(unittest.TestCase):
    def setUp(self):
        main.reset_state()

    def test_empty_hints(self):
        rows = main.query_dict(make_q("", command="dict", keyword="dict"), make_plugin())
        self.assertGreaterEqual(len(rows), 3)
        self.assertTrue(all(r.get("valid") is False for r in rows))

    def test_long_or_multiline_rejected_before_lookup(self):
        with mock.patch.object(main.dictionary, "lookup", side_effect=AssertionError("should not lookup")):
            for text in ("a" * 81, "one two three four five six seven eight nine", "hello\nworld"):
                rows = main.query_dict(make_q(text, command="dict"), make_plugin())
                self.assertEqual(len(rows), 1)
                self.assertIs(rows[0].get("valid"), False)
                self.assertIn("单词或短语", rows[0]["title"])

    def test_lookup_receives_settings(self):
        captured = {}

        def fake_lookup(term, english_defs=True, locale="zh"):
            captured.update(term=term, english_defs=english_defs, locale=locale)
            return [{"id": "dict-word", "title": "apple"}]

        with mock.patch.object(main.dictionary, "lookup", side_effect=fake_lookup):
            rows = main.query_dict(make_q(" apple ", command="dict"), make_plugin({"englishDefs": False}, locale="en"))
        self.assertEqual(rows, [{"id": "dict-word", "title": "apple"}])
        self.assertEqual(captured, {"term": "apple", "english_defs": False, "locale": "en"})

    def test_lookup_exception_returns_error_row(self):
        with mock.patch.object(main.dictionary, "lookup", side_effect=RuntimeError("x")):
            rows = main.query_dict(make_q("apple", command="dict"), make_plugin())
        self.assertEqual(rows[0]["id"], "dict-error")
        self.assertIs(rows[0].get("valid"), False)

    def test_command_routing(self):
        with mock.patch.object(main, "query_dict", return_value=[{"id": "d"}]) as qd, \
             mock.patch.object(main, "query_translate", return_value=[{"id": "t"}]) as qt:
            self.assertEqual(main.on_query(make_q("x", command="dict", keyword="tf"), make_plugin()), [{"id": "d"}])
            self.assertEqual(main.on_query(make_q("x", command="tr", keyword="dict"), make_plugin()), [{"id": "t"}])
            self.assertEqual(main.on_query(make_q("x", command="", keyword="dict"), make_plugin()), [{"id": "d"}])
            self.assertEqual(main.on_query(make_q("x", command="", keyword="tf"), make_plugin()), [{"id": "t"}])
        self.assertEqual((qd.call_count, qt.call_count), (2, 2))


class ManifestTests(unittest.TestCase):
    def test_manifest_contract(self):
        path = os.path.join(ROOT, "plugin", "plugin.json")
        with open(path, encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(manifest["manifest"], 1)
        self.assertEqual(manifest["id"], "tancan.free-translate")
        self.assertEqual(manifest["name"]["zh"], "多源翻译（免key）")
        self.assertEqual(manifest["version"], "1.0.1")
        self.assertEqual(manifest["author"], "TanCan1998")
        self.assertEqual(manifest["license"], "MIT")
        self.assertEqual(manifest["permissions"], ["network"])
        self.assertEqual(manifest["runtime"]["mode"], "resident")
        self.assertEqual(manifest["runtime"]["program"], "python")
        self.assertEqual(manifest["runtime"]["script"], "main.py")
        self.assertLessEqual(manifest["runtime"]["timeoutMs"], 10000)
        self.assertGreaterEqual(manifest["runtime"]["timeoutMs"], 4000)
        self.assertEqual(manifest["translate"], "tr")
        commands = {c["id"]: c for c in manifest["commands"]}
        self.assertEqual(set(commands), {"tr", "dict"})
        self.assertIn(manifest["translate"], commands)
        self.assertIn("tf", commands["tr"]["keyword"])
        self.assertTrue(commands["tr"]["shortcutTakesSelection"])
        self.assertTrue(commands["dict"]["wordLookup"])
        settings = {s["key"]: s for s in manifest["settings"]}
        self.assertEqual(settings["source"]["default"], "auto")
        self.assertEqual(settings["target"]["default"], "auto")
        self.assertEqual(settings["englishDefs"]["default"], True)
        source_values = {o["value"] for o in settings["source"]["options"]}
        self.assertEqual(source_values, {"auto", *sources.SOURCE_ORDER})


if __name__ == "__main__":
    unittest.main()
