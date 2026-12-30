# -*- coding: utf-8 -*-
"""Win顺插件「免费翻译」：多源网页翻译 + 免费词典查询。

只有两个命令：tr（翻译）和 dict（词典）。所有网络请求都在查询时发出，
不写任何文件；失败时给出简短原因，并在短时间内跳过出错的源。
"""

from __future__ import annotations

import collections
import re
import threading
import time
from typing import Callable, Optional

import winshun
import sources
import dictionary

DEFAULTS = {
    "source": "auto",
    "target": "auto",
    "englishDefs": True,
}

AUTO_DEADLINE = 5.0       # 自动模式最多等这么久，等所有源返回或到点一起给出结果
MULTI_RESULT_GRACE = 0.6  # 已经拿到至少 2 个结果后，再给其余源这么久就返回
PROVIDER_TIMEOUT = 4.5    # 单个源一次 HTTP 的超时
SINGLE_TIMEOUT = 5.0      # 指定单个源时同步等待的超时
MAX_TEXT = 4000           # 与快捷键取选中文字的上限一致
CACHE_TTL = 1800.0
CACHE_MAX = 300

_PREFIX_RE = re.compile(r"^[:：]([A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff_-]{0,15})(?:\s+|$)([\s\S]*)$")


# ---------------------------------------------------------------------------
# 设置与本地化
# ---------------------------------------------------------------------------

def _zh(locale: str) -> bool:
    return str(locale or "zh").lower().startswith("zh")


def _t(locale: str, zh: str, en: str) -> str:
    return zh if _zh(locale) else en


def _coerce_bool(value, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def merged_settings(raw: Optional[dict]) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    source = str(raw.get("source", DEFAULTS["source"]) or "auto").strip().lower()
    if source != "auto" and source not in sources.SOURCE_ORDER:
        source = "auto"
    target_raw = str(raw.get("target", DEFAULTS["target"]) or "auto").strip()
    if target_raw.lower() == "auto":
        target = "auto"
    else:
        lang = sources.resolve_lang(target_raw)
        target = lang.code if lang else "auto"
    return {
        "source": source,
        "target": target,
        "englishDefs": _coerce_bool(raw.get("englishDefs", DEFAULTS["englishDefs"])),
    }


class _PluginView:
    """让测试可以直接传 (settings, locale) 或任意带属性的对象。"""

    def __init__(self, settings=None, locale="zh"):
        self.settings = settings if isinstance(settings, dict) else {}
        self.locale = locale or "zh"


def _plugin_settings(plugin) -> dict:
    return merged_settings(getattr(plugin, "settings", None))


def _plugin_locale(plugin) -> str:
    return str(getattr(plugin, "locale", "zh") or "zh")


# ---------------------------------------------------------------------------
# 缓存与冷却
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_CACHE: "collections.OrderedDict[tuple, tuple[float, sources.TranslationResult]]" = collections.OrderedDict()
_COOLDOWN: dict[tuple, tuple[float, sources.SourceError]] = {}


def _now() -> float:
    return time.monotonic()


def reset_state() -> None:
    """测试用：清空缓存和冷却状态。"""
    with _LOCK:
        _CACHE.clear()
        _COOLDOWN.clear()


def _cache_get(source: str, target: str, text: str, now: float):
    key = (source, target, text)
    with _LOCK:
        item = _CACHE.get(key)
        if item is None:
            return None
        expires, result = item
        if expires <= now:
            _CACHE.pop(key, None)
            return None
        _CACHE.move_to_end(key)
        return result


def _cache_put(source: str, target: str, text: str, result: sources.TranslationResult, now: float) -> None:
    key = (source, target, text)
    with _LOCK:
        _CACHE[key] = (now + CACHE_TTL, result)
        _CACHE.move_to_end(key)
        while len(_CACHE) > CACHE_MAX:
            _CACHE.popitem(last=False)


def _cooldown_seconds(error: sources.SourceError) -> float:
    return {
        "rate_limit": 600.0,
        "quota": 1800.0,
        "timeout": 20.0,
        "network": 20.0,
        "http": 90.0,
        "bad_response": 90.0,
        "empty": 60.0,
        "unsupported": 3600.0,
    }.get(error.code, 60.0)


def _cooldown_get(source: str, target: str, now: float):
    key = (source, target)
    with _LOCK:
        item = _COOLDOWN.get(key)
        if item is None:
            return None
        until, error = item
        if until <= now:
            _COOLDOWN.pop(key, None)
            return None
        return error


def _cooldown_set(source: str, target: str, error: sources.SourceError, now: float) -> None:
    if error.code in ("cancelled", "too_long"):
        return
    key = (source, target)
    with _LOCK:
        _COOLDOWN[key] = (now + _cooldown_seconds(error), error)


# ---------------------------------------------------------------------------
# 行格式
# ---------------------------------------------------------------------------

def _result_row(source_id: str, result: sources.TranslationResult, target_code: str, locale: str) -> dict:
    name = sources.source_name(source_id, locale)
    target_name = sources.lang_name(target_code, locale)
    detected = sources.canonical_lang(result.detected) if result.detected else ""
    if detected:
        subtitle = f"{name} · {sources.lang_name(detected, locale)} → {target_name}"
    else:
        subtitle = f"{name} · {target_name}"
    return winshun.item(f"tr-{source_id}", result.text, subtitle, icon="ph:translate", copy=result.text)


def _single_error_row(source_id: str, error: sources.SourceError, locale: str) -> dict:
    name = sources.source_name(source_id, locale)
    title = _t(locale, f"{name}暂时不可用：{sources.describe_error(error, locale)}",
               f"{name} unavailable: {sources.describe_error(error, locale)}")
    subtitle = _t(locale, "稍后再试，或到插件设置里改用「自动」", "Try again later, or switch the source to Auto in plugin settings")
    return winshun.item("tr-error", title, subtitle, icon="ph:warning", valid=False)


def _all_failed_rows(errors: dict, locale: str) -> list[dict]:
    rows = [winshun.item("tr-error", _t(locale, "翻译失败：所有免费翻译源都没有结果", "Translation failed: no free source returned a result"),
                         _t(locale, "各来源的原因见下面", "Reasons for each source are below"),
                         icon="ph:warning", valid=False)]
    for source_id in sources.SOURCE_ORDER:
        error = errors.get(source_id)
        if error is None:
            continue
        name = sources.source_name(source_id, locale)
        reason = sources.describe_error(error, locale)
        rows.append(winshun.item(f"tr-error-{source_id}", f"{name}：{reason}", None,
                                 icon="ph:warning", valid=False))
    rows.append(winshun.item("tr-error-hint",
                             _t(locale, "稍后再试，或在插件设置里指定一个翻译源", "Try again later, or pick one source in plugin settings"),
                             _t(locale, "指定单个源不会再等待其他源", "A single source skips waiting for the others"),
                             icon="ph:info", valid=False))
    return rows


def _translate_hints(locale: str) -> list[dict]:
    rows = [
        winshun.item("tr-hint-usage",
                     _t(locale, "翻译：输入文字后按 Enter 复制译文", "Translate: type text and press Enter to copy the translation"),
                     _t(locale, "例：tf hello world · tf :ja 你好 · tf :en 你好",
                        "e.g. tf hello world · tf :ja 你好 · tf :en 你好"),
                     icon="ph:translate", valid=False),
        winshun.item("tr-hint-sources",
                     _t(locale, "免费翻译源：微软翻译、Yandex、DuckDuckGo、Google、MyMemory",
                        "Free sources: Microsoft, Yandex, DuckDuckGo, Google, MyMemory"),
                     _t(locale, "自动模式同时请求，全部失败时才逐个说明原因",
                        "Auto mode queries them together; reasons appear only if all fail"),
                     icon="ph:info", valid=False),
        winshun.item("tr-hint-lang",
                     _t(locale, "用 :语言代码 指定目标语言", "Use :code to pick the target language"),
                     ":zh  :zh-TW  :en  :ja  :ko  :fr  :de  :es  :ru  :it  :pt  :ar  :th  :vi  :id  :tr  :nl  :pl  :uk …",
                     icon="ph:info", valid=False),
    ]
    return rows


def _dict_hints(locale: str) -> list[dict]:
    return [
        winshun.item("dict-hint-usage",
                     _t(locale, "词典：输入英语或中文的单词、短语", "Dictionary: type an English or Chinese word or phrase"),
                     _t(locale, "例：dict apple · dict 你好 · dict take off",
                        "e.g. dict apple · dict 你好 · dict take off"),
                     icon="ph:book-open-text", valid=False),
        winshun.item("dict-hint-source",
                     _t(locale, "释义来自有道词典和 Free Dictionary", "Definitions come from Youdao and Free Dictionary"),
                     _t(locale, "有道词典不可用时自动改用 Free Dictionary", "Falls back to Free Dictionary when Youdao is unavailable"),
                     icon="ph:info", valid=False),
        winshun.item("dict-hint-sentence",
                     _t(locale, "整句翻译请用：tf 文字", "For sentences use: tf <text>"),
                     None, icon="ph:translate", valid=False),
    ]


# ---------------------------------------------------------------------------
# 翻译
# ---------------------------------------------------------------------------

def _default_fetch(source_id: str, text: str, target: str, cancel, timeout: float = PROVIDER_TIMEOUT):
    return sources.translate(source_id, text, target, cancel=cancel, timeout=timeout)


def _translate_auto(text: str, target: str, locale: str, fetcher, now_fn, deadline: float = AUTO_DEADLINE,
                    multi_grace: float = MULTI_RESULT_GRACE) -> list[dict]:
    cancel = threading.Event()
    now = now_fn()
    results: dict[str, sources.TranslationResult] = {}
    errors: dict[str, sources.SourceError] = {}
    pending: list[str] = []

    for source_id in sources.SOURCE_ORDER:
        cached = _cache_get(source_id, target, text, now)
        if cached is not None:
            results[source_id] = cached
            continue
        cooled = _cooldown_get(source_id, target, now)
        if cooled is not None:
            errors[source_id] = cooled
            continue
        pending.append(source_id)

    if pending:
        cond = threading.Condition()

        def worker(source_id: str) -> None:
            result = None
            error = None
            try:
                result = fetcher(source_id, text, target, cancel)
            except sources.Cancelled:
                error = sources.SourceError("cancelled")
            except sources.SourceError as exc:
                error = exc
            except Exception as exc:  # 一个源出意外不能拖垮其他源
                error = sources.SourceError("bad_response", type(exc).__name__)

            finished = now_fn()
            if result is not None:
                _cache_put(source_id, target, text, result, finished)
                with cond:
                    results[source_id] = result
                    cond.notify_all()
            else:
                if error is None:
                    error = sources.SourceError("bad_response")
                if error.code != "cancelled":
                    _cooldown_set(source_id, target, error, finished)
                with cond:
                    errors[source_id] = error
                    cond.notify_all()

        threads = [threading.Thread(target=worker, args=(source_id,), daemon=True, name=f"translate-{source_id}")
                   for source_id in pending]
        for thread in threads:
            thread.start()

        end = time.monotonic() + max(0.05, deadline)
        multi_since: Optional[float] = None
        with cond:
            while len(results) + len(errors) < len(sources.SOURCE_ORDER):
                now_m = time.monotonic()
                if len(results) >= 2:
                    # 已经有多个结果：再等一小会儿收集同时到达的源，不让慢的一直拖住
                    if multi_since is None:
                        multi_since = now_m
                    wait_until = min(end, multi_since + max(0.0, multi_grace))
                else:
                    # 0 或 1 个结果：继续等，尽量凑到多个结果
                    wait_until = end
                remaining = wait_until - now_m
                if remaining <= 0:
                    break
                cond.wait(remaining)
            missing = [source_id for source_id in pending if source_id not in results and source_id not in errors]
            if missing:
                # 到点了：取消还在跑的请求；有结果就只显示结果，没结果才把超时原因列出来
                cancel.set()
                for source_id in missing:
                    errors[source_id] = sources.SourceError("timeout")
            snapshot_results = dict(results)
            snapshot_errors = dict(errors)
    else:
        snapshot_results = dict(results)
        snapshot_errors = dict(errors)

    rows = [
        _result_row(source_id, snapshot_results[source_id], target, locale)
        for source_id in sources.SOURCE_ORDER
        if source_id in snapshot_results
    ]
    if rows:
        return rows
    return _all_failed_rows(snapshot_errors, locale)


def _translate_single(source_id: str, text: str, target: str, locale: str, fetcher, now_fn) -> list[dict]:
    now = now_fn()
    cached = _cache_get(source_id, target, text, now)
    if cached is not None:
        return [_result_row(source_id, cached, target, locale)]
    cooled = _cooldown_get(source_id, target, now)
    if cooled is not None:
        return [_single_error_row(source_id, cooled, locale)]

    cancel = threading.Event()
    try:
        result = fetcher(source_id, text, target, cancel)
        if result is None:
            raise sources.SourceError("empty")
    except sources.Cancelled:
        return [_single_error_row(source_id, sources.SourceError("cancelled"), locale)]
    except sources.SourceError as exc:
        _cooldown_set(source_id, target, exc, now_fn())
        return [_single_error_row(source_id, exc, locale)]
    except Exception as exc:
        error = sources.SourceError("bad_response", type(exc).__name__)
        _cooldown_set(source_id, target, error, now_fn())
        return [_single_error_row(source_id, error, locale)]

    _cache_put(source_id, target, text, result, now_fn())
    return [_result_row(source_id, result, target, locale)]


def query_translate(q, plugin, fetcher: Optional[Callable] = None, now_fn: Optional[Callable] = None) -> list[dict]:
    locale = _plugin_locale(plugin)
    cfg = _plugin_settings(plugin)
    raw = str(getattr(q, "text", "") or "").strip()
    if not raw:
        return _translate_hints(locale)

    target_code: Optional[str] = None
    text = raw
    match = _PREFIX_RE.match(raw)
    if match:
        code_token = match.group(1)
        rest = match.group(2).strip()
        lang = sources.resolve_lang(code_token)
        if lang is None:
            return [winshun.item("tr-error", _t(locale, f"不认识的目标语言「{code_token}」", f"Unknown target language “{code_token}”"),
                                 _t(locale, "例：:en、:ja、:zh-TW；不加前缀则自动判断", "e.g. :en, :ja, :zh-TW; omit the prefix to detect automatically"),
                                 icon="ph:warning", valid=False)]
        if not rest:
            return [winshun.item("tr-error", _t(locale, f"请在 :{lang.code} 后面输入要翻译的文字", f"Type the text to translate after :{lang.code}"),
                                 _t(locale, "例：:en 你好", "e.g. :en 你好"),
                                 icon="ph:info", valid=False)]
        target_code = lang.code
        text = rest

    if len(text) > MAX_TEXT:
        return [winshun.item("tr-error", _t(locale, f"文字太长，最多 {MAX_TEXT} 字", f"Text is too long (max {MAX_TEXT} characters)"),
                             _t(locale, f"当前 {len(text)} 字", f"Got {len(text)} characters"),
                             icon="ph:warning", valid=False)]

    if target_code is None:
        target_code = sources.choose_target(text, cfg["target"])

    actual_fetcher = fetcher or _default_fetch
    use_now = now_fn or _now
    if cfg["source"] == "auto":
        return _translate_auto(text, target_code, locale, actual_fetcher, use_now)
    return _translate_single(cfg["source"], text, target_code, locale, actual_fetcher, use_now)


# ---------------------------------------------------------------------------
# 词典
# ---------------------------------------------------------------------------

def query_dict(q, plugin) -> list[dict]:
    locale = _plugin_locale(plugin)
    cfg = _plugin_settings(plugin)
    raw = str(getattr(q, "text", "") or "").strip()
    if not raw:
        return _dict_hints(locale)
    if "\n" in raw or "\r" in raw or len(raw) > 80 or len(raw.split()) > 8:
        return [winshun.item("dict-hint-long",
                             _t(locale, "词典只查单词或短语", "Dictionary looks up single words or short phrases"),
                             _t(locale, "整句翻译请用：tf 文字", "For sentences use: tf <text>"),
                             icon="ph:book-open-text", valid=False)]
    try:
        return dictionary.lookup(raw, english_defs=cfg["englishDefs"], locale=locale)
    except Exception as exc:  # 最外层兜底，保证插件进程不退出
        return [winshun.item("dict-error", _t(locale, "词典查询失败", "Dictionary lookup failed"),
                             type(exc).__name__, icon="ph:warning", valid=False)]


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def _command(q) -> str:
    command = str(getattr(q, "command", "") or "").strip().lower()
    if command:
        return command
    keyword = str(getattr(q, "keyword", "") or "").strip().lower()
    if keyword in ("dict", "dic", "词典", "字典", "dictionary"):
        return "dict"
    return "tr"


def on_query(q, plugin):
    if _command(q) == "dict":
        return query_dict(q, plugin)
    return query_translate(q, plugin)


def main() -> None:
    winshun.serve(on_query, name="free-translate")


if __name__ == "__main__":
    main()
