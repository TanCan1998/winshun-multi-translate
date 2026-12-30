# -*- coding: utf-8 -*-
import os
import sys
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugin"))

import dictionary
from dictionary import Definition, Example, FreeDictEntry, Phrase, YoudaoEntry
from sources import SourceError


YOUDAO_APPLE = {
    "ec": {
        "word": [
            {
                "return-phrase": {"l": {"i": "apple"}},
                "ukphone": "ˈæpl",
                "usphone": "ˈæpl",
                "wfs": [{"wf": {"name": "复数", "value": "apples"}}],
                "trs": [
                    {"tr": [{"l": {"i": "n. 苹果；苹果树"}}]},
                    {"tr": [{"l": {"i": "vi. 开花"}}]},
                ],
            }
        ]
    },
    "ee": {
        "word": {
            "trs": [
                {"pos": "n.", "tr": [{"l": {"i": "fruit with red or yellow skin"}}]},
            ]
        }
    },
    "phrs": {
        "phrs": [
            {
                "phr": {
                    "headword": {"l": {"i": "apple pie"}},
                    "trs": [
                        {"tr": {"l": {"i": "苹果派"}}},
                        {"tr": {"l": {"i": "苹果馅饼"}}},
                    ],
                }
            }
        ]
    },
    "blng_sents_part": {
        "sentence-pair": [
            {"sentence": "He ate the apple.", "sentence-translation": "他吃了苹果。"},
        ]
    },
}

YOUDAO_CE = {
    "ce": {
        "word": [
            {
                "trs": [
                    {"tr": [{"l": {"i": "hello", "#tran": "你好"}}]},
                    {"tr": [{"l": {"i": "hi", "#tran": "嗨"}}]},
                ]
            }
        ]
    },
    "simple": {"word": [{"phone": "nǐ hǎo"}]},
}

FREEDICT_HELLO = [
    {
        "word": "hello",
        "phonetic": "həˈləʊ",
        "meanings": [
            {
                "partOfSpeech": "noun",
                "definitions": [{"definition": "A greeting.", "example": "Hello there."}],
            },
            {
                "partOfSpeech": "verb",
                "definitions": [{"definition": "To greet."}],
            },
        ],
    }
]


class ParseTests(unittest.TestCase):
    def test_split_pos(self):
        self.assertEqual(dictionary.split_pos("n. 苹果；苹果树"), ("n.", "苹果；苹果树"))
        self.assertEqual(dictionary.split_pos("vt. & vi. 唱"), ("vt. & vi.", "唱"))
        self.assertEqual(dictionary.split_pos("just text"), ("", "just text"))
        self.assertEqual(dictionary.split_pos(""), ("", ""))

    def test_speech_label(self):
        self.assertEqual(dictionary.speech_label("noun"), "n.")
        self.assertEqual(dictionary.speech_label("verb"), "v.")
        self.assertEqual(dictionary.speech_label("adjective"), "adj.")
        self.assertEqual(dictionary.speech_label("n."), "n.")

    def test_parse_youdao_ec_ee_phrases_examples(self):
        entry = dictionary.parse_youdao(YOUDAO_APPLE)
        self.assertTrue(entry.found)
        self.assertEqual(entry.phonetic, "/ˈæpl/")
        self.assertEqual(entry.forms, ["复数 apples"])
        self.assertEqual([(d.pos, d.text, d.source) for d in entry.definitions],
                         [("n.", "苹果；苹果树", "ec"), ("vi.", "开花", "ec")])
        self.assertEqual([(d.pos, d.text) for d in entry.english_defs],
                         [("n.", "fruit with red or yellow skin")])
        self.assertEqual([(p.text, p.translation) for p in entry.phrases],
                         [("apple pie", "苹果派；苹果馅饼")])
        self.assertEqual([(e.text, e.translation) for e in entry.examples],
                         [("He ate the apple.", "他吃了苹果。")])

    def test_parse_youdao_different_uk_us(self):
        data = {"ec": {"word": [{"ukphone": "həˈləʊ", "usphone": "həˈloʊ", "trs": [{"tr": [{"l": {"i": "int. 你好"}}]}]}]}}
        entry = dictionary.parse_youdao(data)
        self.assertEqual(entry.phonetic, "英 /həˈləʊ/ 美 /həˈloʊ/")

    def test_parse_youdao_ce_pinyin_and_note(self):
        entry = dictionary.parse_youdao(YOUDAO_CE)
        self.assertTrue(entry.found)
        self.assertEqual(entry.pinyin, "nǐ hǎo")
        self.assertEqual([(d.text, d.note) for d in entry.definitions],
                         [("hello", "你好"), ("hi", "嗨")])

    def test_parse_youdao_invalid(self):
        for bad in (None, {}, {"ec": {}}, {"result": {"status": 500}}):
            entry = dictionary.parse_youdao(bad)
            self.assertFalse(entry.found)
            self.assertEqual(entry.definitions, [])

    def test_parse_freedict(self):
        entry = dictionary.parse_freedict(FREEDICT_HELLO)
        self.assertTrue(entry.found)
        self.assertEqual(entry.word, "hello")
        self.assertEqual(entry.phonetic, "həˈləʊ")
        self.assertEqual([(d.pos, d.text, d.example) for d in entry.definitions],
                         [("n.", "A greeting.", "Hello there."), ("v.", "To greet.", "")])
        self.assertFalse(dictionary.parse_freedict(None).found)
        self.assertFalse(dictionary.parse_freedict([]).found)


class BuildItemsTests(unittest.TestCase):
    def test_not_found(self):
        rows = dictionary.build_items("asdkjhasd")
        self.assertEqual(len(rows), 1)
        self.assertIn("未找到", rows[0]["title"])
        self.assertIs(rows[0].get("valid"), False)

    def test_both_errors(self):
        rows = dictionary.build_items("apple", yd_error=SourceError("network"), fd_error=SourceError("timeout"))
        self.assertEqual(rows[0]["id"], "dict-error")
        self.assertIs(rows[0].get("valid"), False)
        self.assertIn("网络连接失败", rows[0]["subtitle"])
        self.assertIn("请求超时", rows[0]["subtitle"])

    def test_full_youdao_entry(self):
        yd = dictionary.parse_youdao(YOUDAO_APPLE)
        rows = dictionary.build_items("apple", yd=yd, english_defs=True, locale="zh")
        self.assertEqual(rows[0]["id"], "dict-word")
        self.assertEqual(rows[0]["presentation"], "word")
        self.assertIn("apple", rows[0]["title"])
        self.assertIn("/ˈæpl/", rows[0]["title"])
        self.assertEqual(rows[0]["subtitle"], "复数 apples")
        self.assertEqual(rows[0]["copy"], "apple")

        ids = [r["id"] for r in rows]
        self.assertIn("dict-heading-ec", ids)
        self.assertIn("dict-heading-ee", ids)
        self.assertIn("dict-heading-phrs", ids)
        self.assertIn("dict-heading-examples", ids)

        defs = [r for r in rows if r.get("presentation") == "definition"]
        self.assertTrue(defs)
        for row in defs:
            self.assertIn("partOfSpeech", row)
            self.assertTrue(row.get("copy"))
        self.assertEqual(defs[0]["partOfSpeech"], "n.")
        self.assertEqual(defs[0]["title"], "苹果；苹果树")
        headings = [r for r in rows if r.get("presentation") == "heading"]
        for row in headings:
            self.assertIs(row.get("valid"), False)
        phrase = next(r for r in rows if r["id"] == "dict-phrase-1")
        self.assertEqual(phrase["title"], "apple pie")
        self.assertEqual(phrase["subtitle"], "苹果派；苹果馅饼")
        example = next(r for r in rows if r["id"] == "dict-example-1")
        self.assertEqual(example["presentation"], "example")
        self.assertEqual(example["partOfSpeech"], "例句")

    def test_english_defs_disabled_hides_ee(self):
        yd = dictionary.parse_youdao(YOUDAO_APPLE)
        rows = dictionary.build_items("apple", yd=yd, english_defs=False, locale="zh")
        ids = [r["id"] for r in rows]
        self.assertIn("dict-def-ec-1", ids)
        self.assertNotIn("dict-def-ee-1", ids)
        self.assertNotIn("dict-heading-ee", ids)

    def test_freedict_supplements_missing_ee(self):
        yd = YoudaoEntry(found=True, definitions=[Definition("n.", "苹果", source="ec")])
        fd = dictionary.parse_freedict(FREEDICT_HELLO)
        rows = dictionary.build_items("apple", yd=yd, fd=fd, english_defs=True, locale="en")
        heading = next(r for r in rows if r["id"] == "dict-heading-ee")
        self.assertIn("Free Dictionary", heading["title"])
        self.assertIn("English definitions", heading["title"])
        ee_rows = [r for r in rows if r["id"].startswith("dict-def-ee-")]
        self.assertEqual(ee_rows[0]["title"], "A greeting.")
        self.assertEqual(ee_rows[0]["subtitle"], "e.g. Hello there.")

    def test_freedict_fallback_when_youdao_unavailable(self):
        fd = dictionary.parse_freedict(FREEDICT_HELLO)
        rows = dictionary.build_items("hello", yd=YoudaoEntry(), fd=fd, english_defs=True, locale="zh",
                                      yd_error=SourceError("network"))
        self.assertEqual(rows[0]["presentation"], "word")
        self.assertIn("həˈləʊ", rows[0]["title"])
        self.assertEqual(rows[0]["subtitle"], "Free Dictionary")
        self.assertEqual(rows[1]["title"], "Free Dictionary · 英英")
        self.assertEqual(rows[-1]["id"], "dict-note")
        self.assertIn("有道词典暂时不可用", rows[-1]["title"])

    def test_chinese_entry(self):
        yd = dictionary.parse_youdao(YOUDAO_CE)
        rows = dictionary.build_items("你好", yd=yd, english_defs=True, locale="zh")
        self.assertEqual(rows[0]["presentation"], "word")
        self.assertIn("nǐ hǎo", rows[0]["title"])
        ce_rows = [r for r in rows if r["id"].startswith("dict-def-ce-")]
        self.assertEqual([(r["title"], r["subtitle"]) for r in ce_rows], [("hello", "你好"), ("hi", "嗨")])
        self.assertFalse(any(r["id"].startswith("dict-def-ee") for r in rows))

    def test_english_only_ee_entry(self):
        yd = YoudaoEntry(found=True, english_defs=[Definition("adj.", "fine", source="ee")])
        rows = dictionary.build_items("good", yd=yd, english_defs=False, locale="en")
        self.assertEqual(rows[0]["presentation"], "word")
        self.assertTrue(any(r["id"] == "dict-def-ee-1" for r in rows))

    def test_row_limits(self):
        yd = YoudaoEntry(
            found=True,
            definitions=[Definition("n.", f"ec {i}", source="ec") for i in range(6)]
            + [Definition("", f"ce {i}", source="ce") for i in range(10)],
            english_defs=[Definition("n.", f"ee {i}", source="ee") for i in range(6)],
            phrases=[Phrase(f"p {i}", f"t {i}") for i in range(6)],
            examples=[Example(f"e {i}", f"t {i}") for i in range(4)],
        )
        rows = dictionary.build_items("word", yd=yd, english_defs=True, locale="zh")
        self.assertEqual(len([r for r in rows if r["id"].startswith("dict-def-ec-")]), 4)
        self.assertEqual(len([r for r in rows if r["id"].startswith("dict-def-ce-")]), 8)
        self.assertEqual(len([r for r in rows if r["id"].startswith("dict-def-ee-")]), 4)
        self.assertEqual(len([r for r in rows if r["id"].startswith("dict-phrase-")]), 4)
        self.assertEqual(len([r for r in rows if r["id"].startswith("dict-example-")]), 2)

        fd = FreeDictEntry(found=True, definitions=[Definition("n.", f"fd {i}", source="fd") for i in range(9)])
        rows = dictionary.build_items("word", yd=YoudaoEntry(), fd=fd, english_defs=True, locale="zh")
        self.assertEqual(len([r for r in rows if r["id"].startswith("dict-def-fd-")]), 6)

    def test_long_definition_title_clamped_but_copy_full(self):
        long_text = "a" * 400
        rows = dictionary.build_items("w", yd=YoudaoEntry(found=True, definitions=[Definition("n.", long_text, source="ec")]))
        row = next(r for r in rows if r.get("presentation") == "definition")
        self.assertLessEqual(len(row["title"]), 281)
        self.assertEqual(row["copy"], long_text)
        self.assertEqual(row["preview"]["text"], long_text)


class LookupTests(unittest.TestCase):
    def _stub(self, yd=None, fd=None, yd_exc=None, fd_exc=None):
        calls = []
        lock = threading.Lock()

        def fake_yd(term, timeout=4.0, cancel=None):
            with lock:
                calls.append(("youdao", term))
            if yd_exc:
                raise yd_exc
            return yd

        def fake_fd(term, timeout=4.0, cancel=None):
            with lock:
                calls.append(("freedict", term))
            if fd_exc:
                raise fd_exc
            return fd

        return calls, fake_yd, fake_fd

    def test_english_defs_true_fetches_both(self):
        calls, fake_yd, fake_fd = self._stub(yd=YOUDAO_APPLE, fd=FREEDICT_HELLO)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("apple", english_defs=True, locale="zh")
        self.assertEqual(sorted(name for name, _ in calls), ["freedict", "youdao"])
        self.assertEqual(rows[0]["presentation"], "word")

    def test_english_defs_false_skips_freedict(self):
        calls, fake_yd, fake_fd = self._stub(yd=YOUDAO_APPLE, fd=FREEDICT_HELLO)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("apple", english_defs=False, locale="zh")
        self.assertEqual([name for name, _ in calls], ["youdao"])
        self.assertFalse(any(r["id"].startswith("dict-def-ee") for r in rows))

    def test_chinese_term_does_not_call_freedict(self):
        calls, fake_yd, fake_fd = self._stub(yd=YOUDAO_CE, fd=None)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("你好", english_defs=True, locale="zh")
        self.assertEqual([name for name, _ in calls], ["youdao"])
        self.assertEqual(rows[0]["presentation"], "word")

    def test_youdao_failure_uses_freedict(self):
        calls, fake_yd, fake_fd = self._stub(yd_exc=SourceError("network"), fd=FREEDICT_HELLO)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("hello", english_defs=True, locale="zh")
        self.assertEqual(rows[0]["presentation"], "word")
        self.assertTrue(any(r["id"].startswith("dict-def-fd-") for r in rows))
        self.assertIs(rows[-1].get("valid"), False)

    def test_freedict_404_is_not_an_error(self):
        calls, fake_yd, fake_fd = self._stub(yd=None, fd=None)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("asdkjhasd", english_defs=True, locale="zh")
        self.assertEqual(rows[0]["id"], "dict-not-found")

    def test_not_found_but_youdao_failed_shows_error(self):
        _calls, fake_yd, fake_fd = self._stub(yd_exc=SourceError("timeout"), fd=None)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("hello", english_defs=False, locale="zh")
        self.assertEqual(rows[0]["id"], "dict-error")
        self.assertIn("请求超时", rows[0]["subtitle"])

    def test_youdao_found_without_ee_supplemented_by_fd(self):
        # 有道成功但没有英英释义，Free Dictionary 的结果补进英英分组
        yd = {"ec": {"word": [{"ukphone": "həˈləʊ", "trs": [{"tr": [{"l": {"i": "int. 你好"}}]}]}]}}
        calls, fake_yd, fake_fd = self._stub(yd=yd, fd=FREEDICT_HELLO)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("hello", english_defs=True, locale="en")
        ids = [r["id"] for r in rows]
        self.assertIn("dict-heading-ee", ids)
        heading = next(r for r in rows if r["id"] == "dict-heading-ee")
        self.assertIn("Free Dictionary", heading["title"])
        self.assertTrue(any(r["id"].startswith("dict-def-ee-") for r in rows))

    def test_youdao_failure_while_english_defs_false_falls_back_to_fd(self):
        calls, fake_yd, fake_fd = self._stub(yd_exc=SourceError("network"), fd=FREEDICT_HELLO)
        with mock.patch.object(dictionary, "fetch_youdao", side_effect=fake_yd), \
             mock.patch.object(dictionary, "fetch_freedict", side_effect=fake_fd):
            rows = dictionary.lookup("hello", english_defs=False, locale="zh")
        self.assertEqual([name for name, _ in calls], ["youdao", "freedict"])
        self.assertTrue(any(r["id"].startswith("dict-def-fd-") for r in rows))


if __name__ == "__main__":
    unittest.main()
