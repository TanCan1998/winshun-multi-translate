# -*- coding: utf-8 -*-
"""免费词典查询：有道词典 jsonapi + Free Dictionary API（只用标准库）。

返回的每一行都是 WinShun 的 item 字典，并遵循词典的呈现约定：
第一行 presentation="word"，分组行 presentation="heading"，
释义行 presentation="definition"（带 partOfSpeech），例句行 presentation="example"。
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Optional

import winshun
from sources import SourceError, describe_error, http_call

YOUDAO_URL = "https://dict.youdao.com/jsonapi"
FREEDICT_URL = "https://api.dictionaryapi.dev/api/v2/entries/en/"


def _zh(locale: str) -> bool:
    return str(locale or "zh").lower().startswith("zh")


def _t(locale: str, zh: str, en: str) -> str:
    return zh if _zh(locale) else en


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass
class Definition:
    pos: str
    text: str
    note: str = ""       # 汉英：英文对应词下面的中文解释
    example: str = ""    # 英英例句
    source: str = ""     # ec | ce | ee | fd


@dataclass
class Phrase:
    text: str
    translation: str


@dataclass
class Example:
    text: str
    translation: str


@dataclass
class YoudaoEntry:
    found: bool = False
    phonetic: str = ""       # 已带斜杠；英音美音不同时带“英 /…/ 美 /…/”
    pinyin: str = ""
    forms: list = field(default_factory=list)
    definitions: list = field(default_factory=list)      # 英汉 ec + 汉英 ce
    english_defs: list = field(default_factory=list)     # 英英 ee
    phrases: list = field(default_factory=list)
    examples: list = field(default_factory=list)


@dataclass
class FreeDictEntry:
    found: bool = False
    word: str = ""
    phonetic: str = ""
    definitions: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# 有道词典解析
# ---------------------------------------------------------------------------

def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _first_dict(value) -> Optional[dict]:
    if isinstance(value, dict):
        return value
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                return item
    return None


def _i_text(value) -> str:
    """有道 l.i 可能是字符串、列表或带 #text 的字典。"""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_i_text(x) for x in value)
    if isinstance(value, dict):
        text = value.get("#text")
        return text if isinstance(text, str) else ""
    return ""


def _wrap_phone(value: str) -> str:
    value = str(value or "").strip().strip("/")
    return f"/{value}/" if value else ""


def _format_phones(uk: str, us: str) -> str:
    uk = str(uk or "").strip()
    us = str(us or "").strip()
    if uk and us:
        if uk == us:
            return _wrap_phone(uk)
        return f"英 {_wrap_phone(uk)} 美 {_wrap_phone(us)}"
    return _wrap_phone(uk or us)


_POS_RE = re.compile(r"^([A-Za-z]{1,6}\.(?:\s*&\s*[A-Za-z]{1,6}\.)?)\s*(.*)$", re.S)

# 英英释义的词性全称 -> 缩写（与 Win顺 官方词典一致）
_SPEECH_LABEL = {
    "noun": "n.", "verb": "v.", "adjective": "adj.", "adverb": "adv.",
    "pronoun": "pron.", "preposition": "prep.", "conjunction": "conj.",
    "interjection": "int.", "exclamation": "int.", "determiner": "det.",
    "article": "art.", "numeral": "num.", "number": "num.", "abbreviation": "abbr.",
    "auxiliary verb": "aux.", "modal verb": "modal v.", "particle": "part.",
    "prefix": "prefix", "suffix": "suffix", "contraction": "contraction",
}


def speech_label(pos: str) -> str:
    raw = str(pos or "").strip()
    if not raw:
        return ""
    return _SPEECH_LABEL.get(raw.lower(), raw)


def split_pos(text: str) -> tuple[str, str]:
    """把 "n. 苹果；苹果树" 拆成 ("n.", "苹果；苹果树")。"""
    raw = str(text or "").strip()
    match = _POS_RE.match(raw)
    if match and match.group(2).strip():
        return match.group(1).strip().lower(), match.group(2).strip()
    return "", raw


def _iter_trs(word_obj) -> list[tuple[str, str]]:
    """从 ec.word / ce.word 的词条里取出 (正文, #tran)。"""
    out: list[tuple[str, str]] = []
    if not isinstance(word_obj, dict):
        return out
    for entry in _as_list(word_obj.get("trs")):
        if not isinstance(entry, dict):
            continue
        for tr in _as_list(entry.get("tr")):
            if not isinstance(tr, dict):
                continue
            l = tr.get("l")
            if not isinstance(l, dict):
                continue
            text = _i_text(l.get("i")).strip()
            tran = _i_text(l.get("#tran")).strip() if l.get("#tran") is not None else ""
            if text or tran:
                out.append((text, tran))
    return out


def parse_youdao(data) -> YoudaoEntry:
    entry = YoudaoEntry()
    if not isinstance(data, dict):
        return entry

    # 英汉 / 汉英
    ec_word = _first_dict((data.get("ec") or {}).get("word"))
    if ec_word:
        uk = str(ec_word.get("ukphone") or "").strip()
        us = str(ec_word.get("usphone") or "").strip()
        if uk or us:
            entry.phonetic = _format_phones(uk, us)
        for wf in _as_list(ec_word.get("wfs")):
            if not isinstance(wf, dict):
                continue
            inner = wf.get("wf")
            if isinstance(inner, dict):
                name = str(inner.get("name") or "").strip()
                value = str(inner.get("value") or "").strip()
                if name or value:
                    entry.forms.append(f"{name} {value}".strip())
        for text, _tran in _iter_trs(ec_word):
            pos, body = split_pos(text)
            if body:
                entry.definitions.append(Definition(pos=pos, text=body, source="ec"))

    ce_word = _first_dict((data.get("ce") or {}).get("word"))
    if ce_word:
        for text, tran in _iter_trs(ce_word):
            if not (text or tran):
                continue
            body = text or tran
            note = tran if (text and tran and tran != text) else ""
            entry.definitions.append(Definition(pos="", text=body, note=note, source="ce"))

    # 拼音 / 音标补充
    simple_word = _first_dict((data.get("simple") or {}).get("word"))
    if simple_word:
        if ce_word and not ec_word:
            phone = str(simple_word.get("phone") or "").strip()
            if phone:
                entry.pinyin = phone
        if not entry.phonetic:
            uk = str(simple_word.get("ukphone") or "").strip()
            us = str(simple_word.get("usphone") or "").strip()
            if uk or us:
                entry.phonetic = _format_phones(uk, us)

    # 英英释义
    ee_word = _first_dict((data.get("ee") or {}).get("word"))
    if ee_word:
        for block in _as_list(ee_word.get("trs")):
            if not isinstance(block, dict):
                continue
            pos = speech_label(str(block.get("pos") or "").strip())
            for tr in _as_list(block.get("tr")):
                if not isinstance(tr, dict):
                    continue
                l = tr.get("l")
                if not isinstance(l, dict):
                    continue
                text = _i_text(l.get("i")).strip()
                if text:
                    entry.english_defs.append(Definition(pos=pos, text=text, source="ee"))

    # 短语
    phrs_root = data.get("phrs")
    if isinstance(phrs_root, dict):
        for item in _as_list(phrs_root.get("phrs")):
            if not isinstance(item, dict):
                continue
            phr = item.get("phr")
            if not isinstance(phr, dict):
                continue
            head = phr.get("headword")
            head_l = head.get("l") if isinstance(head, dict) else None
            phrase = _i_text(head_l.get("i") if isinstance(head_l, dict) else "").strip()
            translations: list[str] = []
            for trs in _as_list(phr.get("trs")):
                if not isinstance(trs, dict):
                    continue
                for tr in _as_list(trs.get("tr")):
                    if not isinstance(tr, dict):
                        continue
                    tl = tr.get("l")
                    if isinstance(tl, dict):
                        text = _i_text(tl.get("i")).strip()
                        if text and text not in translations:
                            translations.append(text)
            if phrase and translations:
                entry.phrases.append(Phrase(phrase, "；".join(translations)))

    # 双语例句
    sents = data.get("blng_sents_part")
    if isinstance(sents, dict):
        for pair in _as_list(sents.get("sentence-pair")):
            if not isinstance(pair, dict):
                continue
            sentence = html.unescape(str(pair.get("sentence") or "")).strip()
            translation = html.unescape(str(pair.get("sentence-translation") or "")).strip()
            if sentence:
                entry.examples.append(Example(sentence, translation))

    entry.found = bool(entry.definitions or entry.english_defs)
    return entry


# ---------------------------------------------------------------------------
# Free Dictionary 解析
# ---------------------------------------------------------------------------

def parse_freedict(data) -> FreeDictEntry:
    entry = FreeDictEntry()
    if not isinstance(data, list) or not data:
        return entry
    first = _first_dict(data)
    if not first:
        return entry
    entry.word = str(first.get("word") or "").strip()
    phonetic = str(first.get("phonetic") or "").strip()
    if not phonetic:
        for item in _as_list(first.get("phonetics")):
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                phonetic = str(item["text"]).strip()
                break
    entry.phonetic = phonetic
    for meaning in _as_list(first.get("meanings")):
        if not isinstance(meaning, dict):
            continue
        pos = speech_label(str(meaning.get("partOfSpeech") or "").strip())
        for item in _as_list(meaning.get("definitions")):
            if not isinstance(item, dict):
                continue
            text = str(item.get("definition") or "").strip()
            if not text:
                continue
            example = str(item.get("example") or "").strip()
            entry.definitions.append(Definition(pos=pos, text=text, example=example, source="fd"))
    entry.found = bool(entry.definitions)
    return entry


# ---------------------------------------------------------------------------
# 网络
# ---------------------------------------------------------------------------

def _decode_json(raw: bytes, source: str):
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        raise SourceError("bad_response", source) from None


def fetch_youdao(term: str, timeout: float = 4.0, cancel=None):
    url = YOUDAO_URL + "?" + urllib.parse.urlencode({"q": term})
    _, raw = http_call(url, headers={"Accept": "application/json", "Referer": "https://dict.youdao.com/"}, timeout=timeout, cancel=cancel)
    return _decode_json(raw, "youdao")


def fetch_freedict(term: str, timeout: float = 4.0, cancel=None):
    url = FREEDICT_URL + urllib.parse.quote(term.strip(), safe="")
    try:
        _, raw = http_call(url, headers={"Accept": "application/json"}, timeout=timeout, cancel=cancel)
    except SourceError as exc:
        if exc.code == "http" and exc.detail == "HTTP 404":
            return None
        raise
    return _decode_json(raw, "freedict")


# ---------------------------------------------------------------------------
# 生成 WinShun 行
# ---------------------------------------------------------------------------

_ICON = "ph:book-open-text"


def _heading(row_id: str, title: str) -> dict:
    return winshun.item(row_id, title, icon=_ICON, valid=False, presentation="heading")


def _definition_row(row_id: str, definition: Definition, locale: str) -> dict:
    text = definition.text
    title = text if len(text) <= 280 else text[:279].rstrip() + "…"
    subtitle = ""
    if definition.note:
        subtitle = definition.note
    elif definition.example:
        subtitle = ("例：" if _zh(locale) else "e.g. ") + definition.example
    more = {"presentation": "definition"}
    if definition.pos:
        more["partOfSpeech"] = definition.pos
    return winshun.item(row_id, title, subtitle or None, copy=text, preview=text, **more)


def build_items(term: str, yd: Optional[YoudaoEntry] = None, fd: Optional[FreeDictEntry] = None,
                english_defs: bool = True, locale: str = "zh",
                yd_error: Optional[SourceError] = None, fd_error: Optional[SourceError] = None) -> list[dict]:
    yd = yd or YoudaoEntry()
    fd = fd or FreeDictEntry()
    rows: list[dict] = []

    if not yd.found and not fd.found:
        if yd_error is not None or fd_error is not None:
            reasons: list[str] = []
            if yd_error is not None:
                reasons.append(f"{_t(locale, '有道词典', 'Youdao')}：{describe_error(yd_error, locale)}")
            if fd_error is not None:
                reasons.append(f"Free Dictionary：{describe_error(fd_error, locale)}")
            rows.append(winshun.item("dict-error", _t(locale, "词典查询失败", "Dictionary lookup failed"),
                                     "；".join(reasons), icon="ph:warning", valid=False))
            rows.append(winshun.item("dict-error-hint", _t(locale, "也可以先用 tf 翻译整句", "You can also translate full sentences with tf"),
                                     None, icon="ph:translate", valid=False))
        else:
            rows.append(winshun.item("dict-not-found",
                                     _t(locale, f"未找到「{term}」的词典释义", f"No dictionary entry for “{term}”"),
                                     _t(locale, "词典只收单词和短语；整句翻译请用 tf", "Dictionary covers words and phrases; use tf for sentences"),
                                     icon=_ICON, valid=False))
        return rows

    partial_note = ""
    if yd_error is not None:
        partial_note = _t(locale, f"有道词典暂时不可用：{describe_error(yd_error, locale)}",
                          f"Youdao is unavailable: {describe_error(yd_error, locale)}")
    elif fd_error is not None and yd.found:
        partial_note = _t(locale, f"Free Dictionary 暂时不可用：{describe_error(fd_error, locale)}",
                          f"Free Dictionary is unavailable: {describe_error(fd_error, locale)}")

    if yd.found:
        phonetic = yd.pinyin or yd.phonetic
        if not phonetic and fd.phonetic:
            phonetic = _wrap_phone(fd.phonetic)
        word_title = f"{term}  {phonetic}" if phonetic else term
        subtitle = " · ".join(yd.forms[:3]) if yd.forms else None
        rows.append(winshun.item("dict-word", word_title, subtitle, icon=_ICON, copy=term,
                                 preview=word_title, presentation="word"))

        ec_defs = [d for d in yd.definitions if d.source == "ec"]
        ce_defs = [d for d in yd.definitions if d.source == "ce"]
        if ec_defs:
            rows.append(_heading("dict-heading-ec", _t(locale, "有道词典 · 英汉", "Youdao · English–Chinese")))
            for index, definition in enumerate(ec_defs[:4], 1):
                rows.append(_definition_row(f"dict-def-ec-{index}", definition, locale))
        if ce_defs:
            rows.append(_heading("dict-heading-ce", _t(locale, "有道词典 · 汉英", "Youdao · Chinese–English")))
            for index, definition in enumerate(ce_defs[:8], 1):
                rows.append(_definition_row(f"dict-def-ce-{index}", definition, locale))

        if english_defs or not (ec_defs or ce_defs):
            en_defs = list(yd.english_defs)
            label = _t(locale, "有道词典 · 英英", "Youdao · English definitions")
            if not en_defs and fd.found and fd.definitions:
                en_defs = list(fd.definitions)
                label = "Free Dictionary · " + _t(locale, "英英", "English definitions")
            if en_defs:
                rows.append(_heading("dict-heading-ee", label))
                for index, definition in enumerate(en_defs[:4], 1):
                    rows.append(_definition_row(f"dict-def-ee-{index}", definition, locale))

        if yd.phrases:
            rows.append(_heading("dict-heading-phrs", _t(locale, "短语", "Phrases")))
            for index, phrase in enumerate(yd.phrases[:4], 1):
                rows.append(winshun.item(f"dict-phrase-{index}", phrase.text, phrase.translation, icon="ph:link",
                                         copy=f"{phrase.text} — {phrase.translation}", preview=phrase.translation))
        if yd.examples:
            rows.append(_heading("dict-heading-examples", _t(locale, "例句", "Examples")))
            for index, example in enumerate(yd.examples[:2], 1):
                preview = example.text + (f"\n{example.translation}" if example.translation else "")
                rows.append(winshun.item(f"dict-example-{index}", example.text, example.translation,
                                         icon="ph:quotes", copy=example.text, preview=preview,
                                         presentation="example",
                                         partOfSpeech=_t(locale, "例句", "Example")))
    else:
        # 有道没有结果时，用 Free Dictionary 作为英文条目兜底
        phonetic = _wrap_phone(fd.phonetic) if fd.phonetic else ""
        word_title = f"{term}  {phonetic}" if phonetic else term
        rows.append(winshun.item("dict-word", word_title, "Free Dictionary", icon=_ICON, copy=term,
                                 preview=word_title, presentation="word"))
        rows.append(_heading("dict-heading-fd", "Free Dictionary · " + _t(locale, "英英", "English definitions")))
        for index, definition in enumerate(fd.definitions[:6], 1):
            rows.append(_definition_row(f"dict-def-fd-{index}", definition, locale))

    if partial_note:
        rows.append(winshun.item("dict-note", partial_note, None, icon="ph:warning", valid=False))
    return rows


# ---------------------------------------------------------------------------
# 查询入口
# ---------------------------------------------------------------------------

def _looks_english(term: str) -> bool:
    return bool(re.search(r"[A-Za-z]", term)) and all(ord(ch) < 128 for ch in term)


def lookup(term: str, english_defs: bool = True, locale: str = "zh", timeout: float = 4.0) -> list[dict]:
    """查询词典并返回可直接交给 WinShun 的行列表。"""
    term = term.strip()
    english_like = _looks_english(term)
    want_fd = english_like and english_defs

    yd_data: dict = {}
    yd_error: dict = {}
    fd_data: dict = {}
    fd_error: dict = {}

    def run_youdao():
        try:
            yd_data["value"] = fetch_youdao(term, timeout=timeout)
        except SourceError as exc:
            yd_error["error"] = exc
        except Exception as exc:  # 防止一个源的问题把整个查询打崩
            yd_error["error"] = SourceError("bad_response", type(exc).__name__)

    def run_freedict():
        try:
            fd_data["value"] = fetch_freedict(term, timeout=timeout)
        except SourceError as exc:
            fd_error["error"] = exc
        except Exception as exc:
            fd_error["error"] = SourceError("bad_response", type(exc).__name__)

    def start(fn):
        thread = threading.Thread(target=fn, daemon=True)
        thread.start()
        return thread

    threads = [start(run_youdao)]
    if want_fd:
        threads.append(start(run_freedict))

    deadline = time.monotonic() + timeout + 0.25
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    if threads[0].is_alive():
        yd_error.setdefault("error", SourceError("timeout", "timeout"))
    if want_fd and threads[1].is_alive():
        fd_error.setdefault("error", SourceError("timeout", "timeout"))

    yd = parse_youdao(yd_data.get("value")) if "value" in yd_data else YoudaoEntry()

    # 没有预取 Free Dictionary，但有道失败或没找到时补一次（英文输入）
    if english_like and not want_fd and not yd.found:
        run_freedict()

    fd_raw = fd_data.get("value")
    fd = parse_freedict(fd_raw) if fd_raw is not None else FreeDictEntry()
    return build_items(term, yd, fd, english_defs=english_defs, locale=locale,
                       yd_error=yd_error.get("error"), fd_error=fd_error.get("error"))
