# -*- coding: utf-8 -*-
import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.parse
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugin"))

import sources


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self, n=-1):
        return self._body if n is None or n < 0 else self._body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class LanguageTests(unittest.TestCase):
    def test_resolve_aliases(self):
        self.assertEqual(sources.resolve_lang("zh-CN").code, "zh")
        self.assertEqual(sources.resolve_lang("zh-Hans").code, "zh")
        self.assertEqual(sources.resolve_lang("zh-TW").code, "zh-TW")
        self.assertEqual(sources.resolve_lang("zh-Hant").code, "zh-TW")
        self.assertEqual(sources.resolve_lang("EN").code, "en")
        self.assertEqual(sources.resolve_lang("日文").code, "ja")
        self.assertEqual(sources.resolve_lang("英文").code, "en")
        self.assertIsNone(sources.resolve_lang("klingon"))

    def test_guess_source_lang(self):
        self.assertEqual(sources.guess_source_lang("你好世界"), "zh")
        self.assertEqual(sources.guess_source_lang("こんにちは世界"), "ja")
        self.assertEqual(sources.guess_source_lang("안녕하세요"), "ko")
        self.assertEqual(sources.guess_source_lang("Hello world"), "en")
        self.assertEqual(sources.guess_source_lang("Привет мир"), "ru")

    def test_choose_target(self):
        self.assertEqual(sources.choose_target("你好", "auto"), "en")
        self.assertEqual(sources.choose_target("Hello", "auto"), "zh")
        self.assertEqual(sources.choose_target("こんにちは", "auto"), "zh")
        self.assertEqual(sources.choose_target("Hello", "ja"), "ja")
        self.assertEqual(sources.choose_target("你好", "zh-TW"), "zh-TW")
        self.assertEqual(sources.choose_target("Hello", "bogus"), "zh")

    def test_canonical_and_name(self):
        self.assertEqual(sources.canonical_lang("zh-Hans"), "zh")
        self.assertEqual(sources.canonical_lang("zh-Hant"), "zh-TW")
        self.assertEqual(sources.canonical_lang("xx-YY"), "xx-YY")
        self.assertEqual(sources.lang_name("ja", "zh"), "日语")
        self.assertEqual(sources.lang_name("ja", "en"), "Japanese")
        self.assertEqual(sources.source_name("microsoft", "zh"), "微软翻译")
        self.assertEqual(sources.source_name("microsoft", "en"), "Microsoft Translator")


class ChunkAndLineTests(unittest.TestCase):
    def test_short_text_single_chunk(self):
        chunks = sources._split_chunks("hello")
        self.assertEqual(chunks, [("hello", "")])

    def test_short_text_trailing_space_kept(self):
        chunks = sources._split_chunks("hello  \n")
        self.assertEqual(chunks, [("hello", "  \n")])

    def test_long_text_reconstructs_and_respects_limit(self):
        text = "第一句。第二句！Third sentence. Fourth one? " * 12
        chunks = sources._split_chunks(text, max_chars=40)
        self.assertGreater(len(chunks), 1)
        self.assertEqual("".join(c + t for c, t in chunks), text)
        for content, _tail in chunks:
            self.assertLessEqual(len(content), 40)
            self.assertTrue(content)

    def test_bytes_limit(self):
        text = "中" * 200
        chunks = sources._split_chunks(text, max_bytes=90)
        self.assertEqual("".join(c + t for c, t in chunks), text)
        for content, _tail in chunks:
            self.assertLessEqual(len(content.encode("utf-8")), 90)

    def test_translate_chunked_joins_with_separators(self):
        seen = []

        def call(chunk):
            seen.append(chunk)
            return "[" + chunk + "]"

        text = "aaaa\nbbbb\ncccc"
        out = sources._translate_chunked(text, call, max_chars=6)
        self.assertEqual(seen, ["aaaa", "bbbb", "cccc"])
        self.assertEqual(out, "[aaaa]\n[bbbb]\n[cccc]")

    def test_translate_lines_preserves_blank_lines(self):
        seen = []

        def call(line):
            seen.append(line)
            return line.upper()

        out = sources._translate_lines("one\n\ntwo\n\n\nthree", call)
        self.assertEqual(out, "ONE\n\nTWO\n\n\nTHREE")
        self.assertEqual(sorted(seen), ["one", "three", "two"])

    def test_translate_multiline_fallback_on_line_mismatch(self):
        calls = []

        def full(text):
            calls.append(("full", text))
            return "merged into one line"

        def line(text):
            calls.append(("line", text))
            return "[[" + text + "]]"

        out = sources._translate_multiline("a\nb", full, line)
        self.assertEqual(out, "[[a]]\n[[b]]")
        self.assertEqual(calls[0], ("full", "a\nb"))

    def test_translate_multiline_keeps_matching_result(self):
        calls = []

        def full(text):
            calls.append("full")
            return "甲\n乙"

        def line(text):
            calls.append("line")
            return text

        self.assertEqual(sources._translate_multiline("a\nb", full, line), "甲\n乙")
        self.assertEqual(calls, ["full"])


class HttpCallTests(unittest.TestCase):
    def test_429_maps_to_rate_limit(self):
        err = urllib.error.HTTPError("https://x", 429, "Too Many", {}, io.BytesIO(b"slow down"))
        with mock.patch.object(sources.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(sources.SourceError) as ctx:
                sources.http_call("https://x", network_retries=0)
        self.assertEqual(ctx.exception.code, "rate_limit")

    def test_400_maps_to_unsupported(self):
        err = urllib.error.HTTPError("https://x", 400, "Bad", {}, io.BytesIO(b"bad lang"))
        with mock.patch.object(sources.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(sources.SourceError) as ctx:
                sources.http_call("https://x", network_retries=0)
        self.assertEqual(ctx.exception.code, "unsupported")

    def test_404_keeps_detail(self):
        err = urllib.error.HTTPError("https://x", 404, "Not Found", {}, io.BytesIO(b""))
        with mock.patch.object(sources.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(sources.SourceError) as ctx:
                sources.http_call("https://x", network_retries=0)
        self.assertEqual((ctx.exception.code, ctx.exception.detail), ("http", "HTTP 404"))

    def test_timeout_not_retried(self):
        with mock.patch.object(sources.urllib.request, "urlopen", side_effect=TimeoutError("t")) as m:
            with self.assertRaises(sources.SourceError) as ctx:
                sources.http_call("https://x", network_retries=2)
        self.assertEqual(ctx.exception.code, "timeout")
        self.assertEqual(m.call_count, 1)

    def test_network_retried(self):
        with mock.patch.object(sources.urllib.request, "urlopen", side_effect=[urllib.error.URLError("reset"), FakeResponse(b"ok")]) as m:
            status, body = sources.http_call("https://x", network_retries=1)
        self.assertEqual((status, body), (200, b"ok"))
        self.assertEqual(m.call_count, 2)

    def test_network_exhausted(self):
        with mock.patch.object(sources.urllib.request, "urlopen", side_effect=urllib.error.URLError("reset")):
            with self.assertRaises(sources.SourceError) as ctx:
                sources.http_call("https://x", network_retries=1)
        self.assertEqual(ctx.exception.code, "network")

    def test_cancel_before_request(self):
        import threading
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(sources.Cancelled):
            sources.http_call("https://x", cancel=cancel)

    def test_describe_error_bilingual(self):
        self.assertEqual(sources.describe_error(sources.SourceError("rate_limit"), "zh"), "请求过多，被限流")
        self.assertEqual(sources.describe_error(sources.SourceError("rate_limit"), "en"), "rate limited (HTTP 429)")
        self.assertEqual(sources.describe_error(sources.SourceError("http", "HTTP 500"), "zh"), "服务返回 HTTP 500")


class ProviderParseTests(unittest.TestCase):
    def test_microsoft(self):
        payload = [{"detectedLanguage": {"language": "en"}, "translations": [{"text": "你好", "to": "zh-Hans"}]}]
        with mock.patch.object(sources, "http_call", return_value=(200, json.dumps(payload).encode())) as call:
            out, detected = sources._microsoft("hello", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual((out, detected), ("你好", "en"))
        url = call.call_args.args[0]
        self.assertIn("edge.microsoft.com", url)
        self.assertIn("to=zh-Hans", url)
        self.assertEqual(call.call_args.kwargs["method"], "POST")

    def test_microsoft_bad_payload(self):
        with mock.patch.object(sources, "http_call", return_value=(200, b"{}")):
            with self.assertRaises(sources.SourceError) as ctx:
                sources._microsoft("hello", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual(ctx.exception.code, "bad_response")

    def test_yandex(self):
        payload = {"code": 200, "text": ["你好"], "lang": "en-zh"}
        with mock.patch.object(sources, "http_call", return_value=(200, json.dumps(payload).encode())) as call:
            out, lang = sources._yandex("hello", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual((out, lang), ("你好", "en"))
        self.assertIn("lang=en-zh", call.call_args.kwargs["data"].decode())

    def test_yandex_rate_limit_code(self):
        with mock.patch.object(sources, "http_call", return_value=(200, json.dumps({"code": 429}).encode())):
            with self.assertRaises(sources.SourceError) as ctx:
                sources._yandex("hello", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual(ctx.exception.code, "rate_limit")

    def test_google(self):
        payload = [[["你好", "hello", None, None, 10]], None, "en"]
        with mock.patch.object(sources, "http_call", return_value=(200, json.dumps(payload).encode())):
            out, detected = sources._google("hello", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual((out, detected), ("你好", "en"))

    def test_google_multiline_per_line(self):
        def fake_http(url, **kwargs):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["q"][0]
            payload = [[[q.upper(), q, None, None, 10]], None, "en"]
            return 200, json.dumps(payload).encode()

        with mock.patch.object(sources, "http_call", side_effect=fake_http) as call:
            out, _detected = sources._google("one\n\ntwo", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual(out, "ONE\n\nTWO")
        self.assertEqual(call.call_count, 2)

    def test_mozhi(self):
        payload = {"translated-text": "你好"}
        with mock.patch.object(sources, "http_call", return_value=(200, json.dumps(payload).encode())) as call:
            out, lang = sources._mozhi_duckduckgo("hello", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual((out, lang), ("你好", "en"))
        self.assertEqual(call.call_args.kwargs["headers"]["Accept"], "application/json")

    def test_mymemory(self):
        payload = {"responseData": {"translatedText": "你好 &amp; 欢迎"}, "responseStatus": 200}
        with mock.patch.object(sources, "http_call", return_value=(200, json.dumps(payload).encode())):
            out, lang = sources._mymemory("hello & welcome", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual((out, lang), ("你好 & 欢迎", "en"))

    def test_mymemory_quota_warning(self):
        payload = {"responseData": {"translatedText": "MYMEMORY WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS FOR TODAY"}, "responseStatus": 200}
        with mock.patch.object(sources, "http_call", return_value=(200, json.dumps(payload).encode())):
            with self.assertRaises(sources.SourceError) as ctx:
                sources._mymemory("hello", sources.LANG_BY_CODE["zh"], None, 4.0)
        self.assertEqual(ctx.exception.code, "quota")

    def test_same_language_echo_without_network(self):
        with mock.patch.object(sources, "http_call", side_effect=AssertionError("network should not be called")):
            result = sources.translate("yandex", "hello", "en")
            result2 = sources.translate("mymemory", "hello", "en")
        self.assertEqual(result.text, "hello")
        self.assertEqual(result2.text, "hello")

    def test_translate_unknown_source_or_language(self):
        with self.assertRaises(sources.SourceError):
            sources.translate("nope", "hello", "zh")
        with self.assertRaises(sources.SourceError):
            sources.translate("microsoft", "hello", "klingon")

    def test_translate_normalizes_crlf(self):
        payload = [{"detectedLanguage": {"language": "en"}, "translations": [{"text": "你好\n你好", "to": "zh-Hans"}]}]
        captured = {}

        def fake_http(url, **kwargs):
            captured["data"] = kwargs["data"]
            return 200, json.dumps(payload).encode()

        with mock.patch.object(sources, "http_call", side_effect=fake_http):
            result = sources.translate("microsoft", "a\r\nb", "zh")
        self.assertEqual(result.text, "你好\n你好")
        self.assertEqual(captured["data"], json.dumps(["a\nb"]).encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
