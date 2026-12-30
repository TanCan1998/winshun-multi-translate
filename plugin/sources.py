# -*- coding: utf-8 -*-
"""免密钥的公开网页翻译源（只用 Python 标准库）。

包含：微软 Edge 免费接口、Yandex、DuckDuckGo（经 Mozhi 代理）、Google、
MyMemory。所有函数都只在调用时联网，不写文件、不打印正文。
"""

from __future__ import annotations

import html
import http.client
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Iterable, Optional


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
EDGE_USER_AGENT = USER_AGENT + " Edg/131.0.0.0"
YANDEX_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 YaBrowser/24.1.5.825 Yowser/2.5 Safari/537.36"
)

MAX_RESPONSE_BYTES = 4 * 1024 * 1024


# ---------------------------------------------------------------------------
# 错误
# ---------------------------------------------------------------------------

class Cancelled(Exception):
    """调用方已经不再等待这次查询。"""


class SourceError(Exception):
    """某个翻译源失败；code 用来决定冷却时间和给用户看的说明。"""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = str(detail or "")[:200]
        super().__init__(f"{code}: {self.detail}" if self.detail else code)


def describe_error(error: "SourceError", locale: str = "zh") -> str:
    """把 SourceError 变成一句简短的本地化说明。"""
    zh = str(locale or "zh").lower().startswith("zh")
    code = getattr(error, "code", "")
    detail = getattr(error, "detail", "") or ""
    if code == "timeout":
        return "请求超时" if zh else "timed out"
    if code == "network":
        return "网络连接失败" if zh else "network error"
    if code == "rate_limit":
        return "请求过多，被限流" if zh else "rate limited (HTTP 429)"
    if code == "quota":
        return "免费额度已用完" if zh else "free quota used up"
    if code == "http":
        return f"服务返回 {detail}" if zh else f"service returned {detail}"
    if code == "bad_response":
        return "返回内容无法解析" if zh else "unexpected response"
    if code == "unsupported":
        return "不支持这种语言" if zh else "language not supported"
    if code == "empty":
        return "没有返回译文" if zh else "empty translation"
    if code == "too_long":
        return "文字太长" if zh else "text too long"
    if code == "cancelled":
        return "已取消" if zh else "cancelled"
    return ("请求失败" if zh else "request failed") + (f"（{detail}）" if detail and zh else (f" ({detail})" if detail else ""))


# ---------------------------------------------------------------------------
# 语言表
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Lang:
    code: str       # 本插件用的规范代码
    zh: str         # 中文名
    en: str         # 英文名
    ms: str         # 微软代码
    yandex: str
    google: str
    mozhi: str
    mymemory: str


def _lang(code: str, zh: str, en: str, *, ms: str = "", yandex: str = "", google: str = "",
          mozhi: str = "", mymemory: str = "") -> Lang:
    return Lang(code, zh, en, ms or code, yandex or code, google or code, mozhi or code, mymemory or code)


_LANGS = [
    _lang("zh", "简体中文", "Chinese (Simplified)", ms="zh-Hans", yandex="zh", google="zh-CN", mozhi="zh", mymemory="zh-CN"),
    _lang("zh-TW", "繁体中文", "Chinese (Traditional)", ms="zh-Hant", yandex="zh", google="zh-TW", mozhi="zh", mymemory="zh-TW"),
    _lang("en", "英语", "English"),
    _lang("ja", "日语", "Japanese"),
    _lang("ko", "韩语", "Korean"),
    _lang("fr", "法语", "French"),
    _lang("de", "德语", "German"),
    _lang("es", "西班牙语", "Spanish"),
    _lang("ru", "俄语", "Russian"),
    _lang("it", "意大利语", "Italian"),
    _lang("pt", "葡萄牙语", "Portuguese"),
    _lang("ar", "阿拉伯语", "Arabic"),
    _lang("th", "泰语", "Thai"),
    _lang("vi", "越南语", "Vietnamese"),
    _lang("id", "印尼语", "Indonesian"),
    _lang("tr", "土耳其语", "Turkish"),
    _lang("nl", "荷兰语", "Dutch"),
    _lang("pl", "波兰语", "Polish"),
    _lang("uk", "乌克兰语", "Ukrainian"),
    _lang("hi", "印地语", "Hindi"),
    _lang("sv", "瑞典语", "Swedish"),
    _lang("cs", "捷克语", "Czech"),
    _lang("da", "丹麦语", "Danish"),
    _lang("fi", "芬兰语", "Finnish"),
    _lang("no", "挪威语", "Norwegian"),
    _lang("hu", "匈牙利语", "Hungarian"),
    _lang("ro", "罗马尼亚语", "Romanian"),
    _lang("el", "希腊语", "Greek"),
    _lang("he", "希伯来语", "Hebrew"),
    _lang("ms", "马来语", "Malay"),
    _lang("fa", "波斯语", "Persian"),
    _lang("ur", "乌尔都语", "Urdu"),
    _lang("ta", "泰米尔语", "Tamil"),
    _lang("te", "泰卢固语", "Telugu"),
    _lang("bn", "孟加拉语", "Bengali"),
    _lang("sk", "斯洛伐克语", "Slovak"),
    _lang("bg", "保加利亚语", "Bulgarian"),
    _lang("hr", "克罗地亚语", "Croatian"),
    _lang("sr", "塞尔维亚语", "Serbian"),
    _lang("sl", "斯洛文尼亚语", "Slovenian"),
    _lang("lt", "立陶宛语", "Lithuanian"),
    _lang("lv", "拉脱维亚语", "Latvian"),
    _lang("et", "爱沙尼亚语", "Estonian"),
    _lang("ca", "加泰罗尼亚语", "Catalan"),
]
LANG_BY_CODE = {item.code: item for item in _LANGS}

_ALIASES = {
    "zh": "zh", "zh-cn": "zh", "zh-hans": "zh", "cn": "zh", "chs": "zh", "chinese": "zh", "中文": "zh", "简体中文": "zh",
    "zh-tw": "zh-TW", "zh-hant": "zh-TW", "zh-hk": "zh-TW", "cht": "zh-TW", "繁体中文": "zh-TW", "繁體中文": "zh-TW",
    "en": "en", "en-us": "en", "en-gb": "en", "eng": "en", "english": "en", "英文": "en", "英语": "en",
    "ja": "ja", "jp": "ja", "jpn": "ja", "japanese": "ja", "日语": "ja", "日文": "ja",
    "ko": "ko", "kr": "ko", "kor": "ko", "korean": "ko", "韩语": "ko", "韩文": "ko",
    "fr": "fr", "fra": "fr", "fre": "fr", "french": "fr", "法语": "fr", "法文": "fr",
    "de": "de", "deu": "de", "ger": "de", "german": "de", "德语": "de", "德文": "de",
    "es": "es", "spa": "es", "spanish": "es", "西班牙语": "es", "西语": "es",
    "ru": "ru", "rus": "ru", "russian": "ru", "俄语": "ru", "俄文": "ru",
    "it": "it", "ita": "it", "italian": "it", "意大利语": "it",
    "pt": "pt", "por": "pt", "portuguese": "pt", "葡萄牙语": "pt", "pt-br": "pt", "pt-pt": "pt",
    "ar": "ar", "ara": "ar", "arabic": "ar", "阿拉伯语": "ar",
    "th": "th", "tha": "th", "thai": "th", "泰语": "th",
    "vi": "vi", "vie": "vi", "vietnamese": "vi", "越南语": "vi",
    "id": "id", "ind": "id", "indonesian": "id", "印尼语": "id",
    "tr": "tr", "tur": "tr", "turkish": "tr", "土耳其语": "tr",
    "nl": "nl", "nld": "nl", "dut": "nl", "dutch": "nl", "荷兰语": "nl",
    "pl": "pl", "pol": "pl", "polish": "pl", "波兰语": "pl",
    "uk": "uk", "ukr": "uk", "ukrainian": "uk", "乌克兰语": "uk",
    "hi": "hi", "hin": "hi", "hindi": "hi", "印地语": "hi",
}


def resolve_lang(value: str) -> Optional[Lang]:
    code = _ALIASES.get(str(value or "").strip().lower())
    return LANG_BY_CODE.get(code) if code else None


def canonical_lang(raw: str) -> str:
    """把各家返回的语言代码尽量转成规范代码；不认识的保留原样。"""
    raw = str(raw or "").strip()
    if not raw:
        return ""
    lang = resolve_lang(raw)
    return lang.code if lang else raw


def lang_name(code: str, locale: str = "zh") -> str:
    lang = LANG_BY_CODE.get(code)
    if lang is None:
        return code or ""
    return lang.zh if str(locale or "zh").lower().startswith("zh") else lang.en


# ---------------------------------------------------------------------------
# 粗略的源语言判断
# ---------------------------------------------------------------------------

def _count_script(text: str) -> dict:
    counts = {"kana": 0, "hangul": 0, "han": 0, "cyrillic": 0, "arabic": 0, "thai": 0, "latin": 0}
    for ch in text:
        cp = ord(ch)
        if 0x3040 <= cp <= 0x30FF or 0x31F0 <= cp <= 0x31FF or 0xFF66 <= cp <= 0xFF9D:
            counts["kana"] += 1
        elif 0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF or 0x3130 <= cp <= 0x318F:
            counts["hangul"] += 1
        elif 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF:
            counts["han"] += 1
        elif 0x0400 <= cp <= 0x04FF:
            counts["cyrillic"] += 1
        elif 0x0600 <= cp <= 0x06FF:
            counts["arabic"] += 1
        elif 0x0E00 <= cp <= 0x0E7F:
            counts["thai"] += 1
        elif ("a" <= ch.lower() <= "z") or 0x00C0 <= cp <= 0x024F:
            counts["latin"] += 1
    return counts


def guess_source_lang(text: str) -> str:
    """轻量的语言猜测，只用来给需要显式源语言的翻译源当输入。"""
    counts = _count_script(text)
    if counts["kana"] > 0 and counts["kana"] >= counts["han"] * 0.15:
        return "ja"
    if counts["hangul"] > counts["han"]:
        return "ko"
    if counts["han"] > 0 and counts["han"] >= max(1, counts["latin"] * 0.25):
        return "zh"
    if counts["cyrillic"] > counts["latin"]:
        return "ru"
    if counts["arabic"] > counts["latin"]:
        return "ar"
    if counts["thai"] > counts["latin"]:
        return "th"
    return "en"


def choose_target(text: str, setting: str = "auto") -> str:
    """根据设置或自动判断目标语言（规范代码）。"""
    value = str(setting or "auto").strip()
    if value.lower() != "auto":
        lang = resolve_lang(value)
        if lang is not None:
            return lang.code
    return "en" if guess_source_lang(text) == "zh" else "zh"


# ---------------------------------------------------------------------------
# HTTP 小工具
# ---------------------------------------------------------------------------

def _short_detail(body: bytes) -> str:
    if not body:
        return ""
    text = body[:400].decode("utf-8", "replace")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def http_call(url: str, *, method: str = "GET", headers: Optional[dict] = None,
              data: Optional[bytes] = None, timeout: float = 4.5,
              cancel: Optional[object] = None, network_retries: int = 1) -> tuple[int, bytes]:
    """发一次 HTTP 请求；把各种底层异常统一成 SourceError。"""
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "identity",
    }
    if headers:
        hdrs.update(headers)

    attempt = 0
    while True:
        attempt += 1
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(MAX_RESPONSE_BYTES)
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                return getattr(resp, "status", 200), body
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(65536)
            except Exception:
                body = b""
            text = _short_detail(body)
            if exc.code == 429:
                raise SourceError("rate_limit", "HTTP 429") from None
            if "status code: 429" in text or "Too Many Requests" in text:
                raise SourceError("rate_limit", "HTTP 429") from None
            if "Target language code invalid" in text or "language code invalid" in text.lower():
                raise SourceError("unsupported", "language") from None
            if exc.code == 400:
                raise SourceError("unsupported", "HTTP 400") from None
            if exc.code == 404:
                raise SourceError("http", "HTTP 404") from None
            raise SourceError("http", f"HTTP {exc.code}") from None
        except (socket.timeout, TimeoutError):
            raise SourceError("timeout", "timeout") from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise SourceError("timeout", "timeout") from None
            if attempt <= network_retries:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                continue
            raise SourceError("network", type(reason).__name__ if isinstance(reason, BaseException) else str(reason)) from None
        except (ssl.SSLError, http.client.HTTPException, ConnectionError, OSError) as exc:
            if attempt <= network_retries:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                continue
            raise SourceError("network", type(exc).__name__) from None


def _loads(body: bytes):
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except Exception:
        raise SourceError("bad_response", "JSON") from None


# ---------------------------------------------------------------------------
# 长文本切块（给只能走 GET 的源）
# ---------------------------------------------------------------------------

_UNIT_RE = re.compile(r"[^\n。！？!?；;\.]+[。！？!?；;\.]*[”’\"')\]]*\s*|\n+|\s+")


def _split_chunks(text: str, max_chars: Optional[int] = None, max_bytes: Optional[int] = None) -> list[tuple[str, str]]:
    """把长文本切成不超过限制的块，返回 [(正文, 末尾空白)]；短文本原样一块。"""
    def size(s: str) -> int:
        return len(s.encode("utf-8")) if max_bytes is not None else len(s)

    def fits(s: str) -> bool:
        limit = max_bytes if max_bytes is not None else max_chars
        return True if limit is None else size(s) <= limit

    if fits(text):
        stripped = text.rstrip()
        return [(stripped, text[len(stripped):])]

    raw_units = _UNIT_RE.findall(text)
    if "".join(raw_units) != text:  # 兜底：正则没覆盖全就逐字切
        raw_units = list(text)

    units: list[str] = []
    for unit in raw_units:
        if fits(unit) or not unit:
            units.append(unit)
            continue
        buf = ""
        for ch in unit:
            if buf and not fits(buf + ch):
                units.append(buf)
                buf = ""
            buf += ch
            if max_bytes is not None and size(buf) > max_bytes:  # 单个字符超过字节限制
                units.append(buf)
                buf = ""
        if buf:
            units.append(buf)

    chunks: list[str] = []
    current = ""
    for unit in units:
        if current and not fits(current + unit):
            chunks.append(current)
            current = ""
        if fits(unit):
            current += unit
        else:  # 理论上已经切开了；保险
            if current:
                chunks.append(current)
                current = ""
            chunks.append(unit)
    if current:
        chunks.append(current)

    result: list[tuple[str, str]] = []
    for chunk in chunks:
        stripped = chunk.rstrip()
        tail = chunk[len(stripped):]
        if stripped:
            result.append((stripped, tail))
        elif result:
            result[-1] = (result[-1][0], result[-1][1] + chunk)
        else:
            result.append(("", chunk))
    return result


def _translate_chunked(text: str, call: Callable[[str], str], *, max_chars: Optional[int] = None,
                       max_bytes: Optional[int] = None) -> str:
    chunks = _split_chunks(text, max_chars=max_chars, max_bytes=max_bytes)
    if len(chunks) == 1 and chunks[0][1] == "":
        return call(chunks[0][0]) if chunks[0][0] else ""
    out: list[str] = []
    for content, tail in chunks:
        if content:
            out.append(call(content))
            out.append(tail)
        elif tail:
            out.append(tail)
    return "".join(out)


def _translate_lines(text: str, call: Callable[[str], str]) -> str:
    """逐行翻译并保留空行，保证多行原文一行对一行交回。"""
    lines = text.split("\n")
    indexes = [i for i, line in enumerate(lines) if line.strip()]
    if not indexes:
        return text
    if len(indexes) == 1:
        lines[indexes[0]] = call(lines[indexes[0]])
        return "\n".join(lines)
    if len(indexes) > 1:
        workers = min(4, len(indexes))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="tr-line") as pool:
            translated = list(pool.map(call, [lines[i] for i in indexes]))
        for index, value in zip(indexes, translated):
            lines[index] = value
    return "\n".join(lines)


def _translate_multiline(text: str, full_call: Callable[[str], str], line_call: Callable[[str], str]) -> str:
    """单行直接翻译；多行时优先整段翻译，行数对不上再逐行重译。"""
    if "\n" not in text:
        return full_call(text)
    result = full_call(text)
    if result.count("\n") == text.count("\n"):
        return result
    return _translate_lines(text, line_call)


# ---------------------------------------------------------------------------
# 各翻译源
# ---------------------------------------------------------------------------

@dataclass
class TranslationResult:
    source: str
    text: str
    detected: str
    target: str


def _microsoft(text: str, lang: Lang, cancel, timeout: float) -> tuple[str, str]:
    url = ("https://edge.microsoft.com/translate/translatetext?"
           + urllib.parse.urlencode({"isEnterpriseClient": "false", "to": lang.ms}))
    body = json.dumps([text], ensure_ascii=False).encode("utf-8")
    _, raw = http_call(url, method="POST",
                       headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": EDGE_USER_AGENT},
                       data=body, timeout=timeout, cancel=cancel)
    data = _loads(raw)
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise SourceError("bad_response", "microsoft")
    first = data[0]
    translations = first.get("translations")
    if not isinstance(translations, list) or not translations or not isinstance(translations[0], dict):
        raise SourceError("empty", "microsoft")
    out = str(translations[0].get("text") or "")
    if not out.strip():
        raise SourceError("empty", "microsoft")
    if "\n" in text and out.count("\n") != text.count("\n"):
        out = _translate_lines(text, lambda line: _microsoft(line, lang, cancel, timeout)[0])
    detected = canonical_lang(str((first.get("detectedLanguage") or {}).get("language") or ""))
    return out, detected


def _yandex(text: str, lang: Lang, cancel, timeout: float) -> tuple[str, str]:
    src = guess_source_lang(text)
    src_lang = LANG_BY_CODE.get(src) or LANG_BY_CODE["en"]
    if src_lang.yandex == lang.yandex:
        return text, src
    url = ("https://browser.translate.yandex.net/api/v1/tr.json/translate?"
           + urllib.parse.urlencode({"srv": "browser_video_translation"}))
    form = urllib.parse.urlencode({
        "text": text,
        "lang": f"{src_lang.yandex}-{lang.yandex}",
        "maxRetryCount": 2,
        "fetchAbortTimeout": 500,
    }).encode("utf-8")
    _, raw = http_call(url, method="POST",
                       headers={"Content-Type": "application/x-www-form-urlencoded",
                                "User-Agent": YANDEX_USER_AGENT, "Referer": "https://translate.yandex.ru/"},
                       data=form, timeout=timeout, cancel=cancel)
    data = _loads(raw)
    if not isinstance(data, dict):
        raise SourceError("bad_response", "yandex")
    code = data.get("code")
    if code == 429:
        raise SourceError("rate_limit", "Yandex 429")
    if code != 200:
        if code in (400, 413):
            raise SourceError("unsupported", f"Yandex {code}")
        raise SourceError("http", f"Yandex {code}")
    texts = data.get("text")
    if isinstance(texts, str):
        out = texts
    elif isinstance(texts, list):
        out = "".join(str(x) for x in texts if isinstance(x, str))
    else:
        out = ""
    if not out.strip():
        raise SourceError("empty", "yandex")
    if "\n" in text and out.count("\n") != text.count("\n"):
        out = _translate_lines(text, lambda line: _yandex(line, lang, cancel, timeout)[0])
    return out, src


def _google(text: str, lang: Lang, cancel, timeout: float) -> tuple[str, str]:
    detected = ""

    def one(chunk: str) -> str:
        nonlocal detected
        url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode({
            "client": "gtx", "sl": "auto", "tl": lang.google, "dt": "t", "q": chunk,
        })
        _, raw = http_call(url, timeout=timeout, cancel=cancel)
        data = _loads(raw)
        if not isinstance(data, list) or not data or not isinstance(data[0], list):
            raise SourceError("bad_response", "google")
        pieces = []
        for seg in data[0]:
            if isinstance(seg, list) and seg and isinstance(seg[0], str):
                pieces.append(seg[0])
        out = "".join(pieces)
        if not out.strip():
            raise SourceError("empty", "google")
        if len(data) > 2 and isinstance(data[2], str) and data[2]:
            detected = canonical_lang(data[2])
        return out

    if "\n" in text:
        result = _translate_lines(text, lambda line: _translate_chunked(line, one, max_chars=1200))
    else:
        result = _translate_chunked(text, one, max_chars=1200)
    return result, detected or guess_source_lang(text)


def _mozhi_duckduckgo(text: str, lang: Lang, cancel, timeout: float) -> tuple[str, str]:
    src = guess_source_lang(text)
    src_lang = LANG_BY_CODE.get(src) or LANG_BY_CODE["en"]
    if src_lang.mozhi == lang.mozhi:
        return text, src

    def one(chunk: str) -> str:
        url = "https://mozhi.aryak.me/api/translate?" + urllib.parse.urlencode({
            "engine": "duckduckgo", "from": src_lang.mozhi, "to": lang.mozhi, "text": chunk,
        })
        _, raw = http_call(url, headers={"Accept": "application/json"}, timeout=timeout, cancel=cancel)
        data = _loads(raw)
        if not isinstance(data, dict):
            raise SourceError("bad_response", "mozhi")
        out = data.get("translated-text")
        if not isinstance(out, str) or not out.strip():
            raise SourceError("empty", "mozhi")
        return out

    if "\n" in text:
        result = _translate_lines(text, lambda line: _translate_chunked(line, one, max_chars=1000))
    else:
        result = _translate_chunked(text, one, max_chars=1000)
    return result, src


def _mymemory(text: str, lang: Lang, cancel, timeout: float) -> tuple[str, str]:
    src = guess_source_lang(text)
    src_lang = LANG_BY_CODE.get(src) or LANG_BY_CODE["en"]
    if src_lang.mymemory == lang.mymemory:
        return text, src

    def one(chunk: str) -> str:
        url = "https://api.mymemory.translated.net/get?" + urllib.parse.urlencode({
            "q": chunk, "langpair": f"{src_lang.mymemory}|{lang.mymemory}",
        })
        _, raw = http_call(url, timeout=timeout, cancel=cancel)
        data = _loads(raw)
        if not isinstance(data, dict):
            raise SourceError("bad_response", "mymemory")
        translated = (data.get("responseData") or {}).get("translatedText") or ""
        translated = html.unescape(str(translated)).strip()
        status = str(data.get("responseStatus") or "")
        if "MYMEMORY WARNING" in translated.upper() or "USED ALL AVAILABLE FREE TRANSLATIONS" in translated.upper():
            raise SourceError("quota", "MyMemory quota")
        if status == "429":
            raise SourceError("rate_limit", "MyMemory 429")
        if status and status != "200":
            raise SourceError("http", f"MyMemory {status}")
        if not translated:
            raise SourceError("empty", "mymemory")
        return translated

    if "\n" in text:
        result = _translate_lines(text, lambda line: _translate_chunked(line, one, max_bytes=450))
    else:
        result = _translate_chunked(text, one, max_bytes=450)
    return result, src


PROVIDERS: dict[str, Callable[[str, Lang, object, float], tuple[str, str]]] = {
    "microsoft": _microsoft,
    "yandex": _yandex,
    "duckduckgo": _mozhi_duckduckgo,
    "google": _google,
    "mymemory": _mymemory,
}

SOURCE_ORDER: tuple[str, ...] = ("microsoft", "yandex", "duckduckgo", "google", "mymemory")

_SOURCE_NAMES = {
    "microsoft": ("微软翻译", "Microsoft Translator"),
    "yandex": ("Yandex 翻译", "Yandex Translate"),
    "duckduckgo": ("DuckDuckGo 翻译", "DuckDuckGo (Mozhi)"),
    "google": ("Google 翻译", "Google Translate"),
    "mymemory": ("MyMemory", "MyMemory"),
}


def source_name(source_id: str, locale: str = "zh") -> str:
    pair = _SOURCE_NAMES.get(source_id)
    if not pair:
        return source_id
    return pair[0] if str(locale or "zh").lower().startswith("zh") else pair[1]


def translate(source_id: str, text: str, target_code: str, *, cancel: Optional[object] = None,
              timeout: float = 4.5) -> TranslationResult:
    """用指定的一个源翻译；失败时抛 SourceError。"""
    fn = PROVIDERS.get(source_id)
    if fn is None:
        raise SourceError("unsupported", f"unknown source {source_id}")
    lang = LANG_BY_CODE.get(target_code)
    if lang is None:
        raise SourceError("unsupported", f"unknown language {target_code}")
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out, detected = fn(text, lang, cancel, timeout)
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if not out or not out.strip():
        raise SourceError("empty", source_id)
    return TranslationResult(source=source_id, text=out, detected=detected, target=lang.code)
