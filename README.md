# 多源翻译（免key） · Multi-source Translate

[![release](https://github.com/TanCan1998/winshun-multi-translate/actions/workflows/release.yml/badge.svg)](https://github.com/TanCan1998/winshun-multi-translate/actions/workflows/release.yml)
[![tests](https://github.com/TanCan1998/winshun-multi-translate/actions/workflows/test.yml/badge.svg)](https://github.com/TanCan1998/winshun-multi-translate/actions/workflows/test.yml)
[![GitHub release](https://img.shields.io/github/v/release/TanCan1998/winshun-multi-translate?label=release&sort=semver)](https://github.com/TanCan1998/winshun-multi-translate/releases)
[![license](https://img.shields.io/github/license/TanCan1998/winshun-multi-translate)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![WinShun](https://img.shields.io/badge/WinShun-%E2%89%A50.97.0-0F766E)](https://github.com/LingCore/WinShun)
[![platform](https://img.shields.io/badge/Windows-10%2F11-0078D4?logo=windows&logoColor=white)](https://www.microsoft.com/windows)

Win顺（WinShun）插件：**多源免费网页翻译 + 词典查询**，不需要任何 API Key，也不需要填写账号。插件只用 Python 标准库实现，随插件附带 `winshun.py` SDK。

- 仓库：[TanCan1998/winshun-multi-translate](https://github.com/TanCan1998/winshun-multi-translate)
- 插件 id：`tancan.free-translate`
- 作者：TanCan1998
- 许可证：MIT（见 [LICENSE](LICENSE)）
- 最低 Win顺版本：`0.97.0`
- 运行方式：常驻（`resident`），Python 脚本 `main.py`
- 插件库：Win顺插件市场（[LingCore/WinShun-plugins](https://github.com/LingCore/WinShun-plugins)）条目 `plugins/tancan.free-translate.json`

## 用途与关键词

| 命令 | 关键词 | 做什么 |
|---|---|---|
| 翻译 `tr` | `tf`、`translate` | 把输入文字同时交给多个免费网页翻译源，按 Enter 复制译文 |
| 词典 `dict` | `dict`、`dic`、`字典` | 查询英语或中文单词、短语的音标/拼音、释义、词性、短语和双语例句 |

翻译命令支持**快捷键取选中文字**（`shortcutTakesSelection: true`）：在别的程序里选中文字后按命令快捷键，文字会自动填进搜索框。词典命令声明了 `wordLookup: true`，截图等插件的 `translate_text(dictionary: true)` 会用翻译后的词查询它。

### 关联关键词与标签

- 中文关键词：多源翻译、免费翻译、免 key 翻译、在线翻译、词典查询、查词、英汉词典、汉英词典、音标、例句
- English keywords: multi-source translation, free translation, no API key, online translator, dictionary, word lookup, English-Chinese dictionary, WinShun plugin
- GitHub topics：`winshun`、`winshun-plugin`、`translation`、`translator`、`dictionary`、`free-translation`、`no-api-key`、`python`、`windows`

### 翻译示例

```text
tf hello world
tf :ja 你好，最近好吗？
tf :en 你好
tf 你好，今天天气怎么样？
```

- 不加前缀时：中文自动译成英语，其他语言自动译成简体中文（可在设置里改默认目标语言）。
- 用 `:语言代码` 前缀临时指定目标语言，例如 `:en`、`:ja`、`:ko`、`:fr`、`:de`、`:zh-TW`，大小写和常见别名（如 `:zh-CN`、`:zh-Hans`）都可以；不认识的语言代码会直接提示。
- 最多 4000 字（与快捷键读取选中文字的上限一致）。
- **自动模式**（默认）：五个免费源同时请求，一次性列出全部成功的结果；拿到至少 2 个结果后再等约 0.6 秒收集其余已返回的源就展示，只有 1 个结果时会继续等到最多 5 秒尽量凑到多个。失败或超时的源不影响其他源的结果。每个结果行显示来源和检测到的源语言 → 目标语言，按 Enter 复制该行译文。多行原文会尽量保持**一行对一行**。
- **指定单个源**：在设置里选定某个源后只请求它；成功返回一行，失败给出原因。
- 截图/外部工具调用 `translate_text` 时，第一行的 `copy` 是译文；多行原文按行对齐返回。

### 词典示例

```text
dict apple
dict 你好
dict take off
```

- 第一行是词头（`presentation: "word"`），标题包含单词、音标（英/美）或中文拼音，副标题显示复数等变形。
- 后面按分组列出英汉/汉英/英英释义（`presentation: "definition"`，带 `partOfSpeech` 词性）、短语和双语例句（`presentation: "example"`）。按 Enter 复制释义、短语或例句。
- 英语单词优先查有道词典；英英释义缺失或需要兜底时使用 Free Dictionary API，可用设置 `englishDefs` 关闭补充（有道完全不可用时仍会用 Free Dictionary 兜底）。
- 只查询单词或短语：单行、最多 80 字、最多 8 个以空白分隔的词；整句请用 `tf`。
- 找不到时返回不可选中的提示行，不会污染剪贴板。

## 设置

| 设置项 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `source` | choice | `auto` | 翻译源：`auto`（全部免费源并发）、`microsoft`、`yandex`、`duckduckgo`、`google`、`mymemory` |
| `target` | choice | `auto` | 默认目标语言。`auto` 表示中文→英语、其他→中文；可选简体/繁体中文、英语、日语、韩语、法语、德语、西班牙语、俄语、意大利语、葡萄牙语、阿拉伯语、泰语、越南语、印尼语、土耳其语、荷兰语、波兰语、乌克兰语、印地语等 |
| `englishDefs` | bool | `true` | 英语词典是否补充英英释义（有道缺少时用 Free Dictionary） |

设置由 Win顺 保存在 `WinShun.ini`，插件本身不写配置文件。

## 翻译源与请求目标

| 源 id | 名称 | 请求地址 |
|---|---|---|
| `microsoft` | 微软翻译（Edge 免费接口） | `https://edge.microsoft.com/translate/translatetext`（POST） |
| `yandex` | Yandex 翻译（浏览器接口） | `https://browser.translate.yandex.net/api/v1/tr.json/translate`（POST） |
| `duckduckgo` | DuckDuckGo 翻译（经 Mozhi 公开代理） | `https://mozhi.aryak.me/api/translate` |
| `google` | Google 翻译（gtx 免费接口） | `https://translate.googleapis.com/translate_a/single` |
| `mymemory` | MyMemory | `https://api.mymemory.translated.net/get` |
| 词典主源 | 有道词典 | `https://dict.youdao.com/jsonapi` |
| 词典兜底 | Free Dictionary API | `https://api.dictionaryapi.dev/api/v2/entries/en/<词>` |

**发送的数据**：只发送要翻译/查询的文字、语言代码以及公开接口要求的固定参数（如 `client=gtx`、`engine=duckduckgo`）。不发送账号、密钥、设备标识或本地文件内容；没有 API Key、遥测或统计。HTTP 头里只有常见的浏览器 `User-Agent`、`Accept` 等。

**数据位置**：插件不读取本地文件、不写缓存文件或日志，也不使用 `dataDir`。翻译结果缓存和失败冷却只存在进程内存中，插件进程退出后即清空。Win顺 自身的查询缓存由宿主管理。

> 注意：输入的文字会发送给上述第三方免费服务，翻译/查询内容可能被这些服务记录或限流。不要用它翻译密码、密钥等敏感内容；这些免费接口不是官方 SLA 服务，可能随时限流、变更或停止。

## 失败处理

- **自动模式**：五个源并发请求，不会只取第一个成功的结果。已经拿到至少 2 个成功结果后，再等约 `0.6s` 收集同时返回的其他源就一次性给出全部成功结果；只有 0 或 1 个结果时会继续等到最多 `5s`，尽量拿到多个结果。到点仍未完成的请求会被取消；失败、超时或到点仍未返回的源不显示。如果一个结果都没有，会逐行列出每个源的原因（超时、网络失败、被限流、免费额度用完、HTTP 错误、不支持该语言、返回无法解析等）。
- **指定单个源**：只等该源，最多约 5 秒；失败时显示一行不可选中的错误说明。
- **超时**：每个 HTTP 请求 4.5 秒（指定单源 5 秒；词典每次请求 4 秒，总等待约 4.25 秒）。超时不重试；普通网络错误重试一次。
- **错误归类**：HTTP 429 或 Mozhi 上游 429 → 被限流；HTTP 400 / `Target language code invalid` → 不支持该语言；MyMemory 返回额度警告 → 免费额度用完；HTTP 404 → 没找到；其他 5xx/4xx → HTTP 错误；JSON 无法解析 → 返回内容无法解析。
- **冷却（每个源 + 目标语言独立）**：失败后短时间内跳过该源，避免重复撞限流。超时/网络错误 20 秒，空译文 60 秒，HTTP/解析错误 90 秒，被限流 600 秒，额度用完 1800 秒，不支持语言 3600 秒；主动取消不冷却。冷却只在内存中，重启插件或重开查询可立即恢复。
- **结果缓存**：同一源、目标语言和原文的缓存 30 分钟，最多 300 条（内存 LRU）。缓存命中不发网络请求。
- **多行原文**：微软/Yandex 优先整段翻译，若返回行数与原文不一致则改为逐行重译；Google/DuckDuckGo/MyMemory 逐行并发翻译，保留空行，确保一行对一行。
- **词典兜底**：有道失败或查不到英文词时自动改用 Free Dictionary；`englishDefs` 开启时两者并发（略增等待），关闭时仅在有道失败/无结果时补查。Free Dictionary 的 404 视为“未找到”而不是错误。两个源都失败时才显示“词典查询失败”及各自原因；仅查不到时显示“未找到「词」的词典释义”。
- **不污染翻译/复制**：提示行、分组标题、错误行都设置 `valid: false`，按 Enter 不会执行复制或返回无效内容。

## 权限

清单只声明一项权限：

```json
"permissions": ["network"]
```

- `network`：插件需要联网调用上述免费翻译与词典接口。按 Win顺 的权限说明，Win顺 不能阻止插件联网，卡片上会如实标注；插件代码里仅在查询时发起 HTTPS 请求，没有监听端口、后台轮询或其他网络行为。
- 没有申请 `processes`、`files:read`、`files:write`、`clipboard:read`、`clipboard:write`、`ui`、`elevated`、`notifications` 等权限。
- 复制译文/释义使用 Win顺 的结果行 `copy` 默认动作，由 Win顺 完成，插件不直接操作剪贴板。
- 不写文件、不启动子进程、不弹窗、不开后台定时任务。

## 依赖与安装

- 运行环境：Win顺 0.97.0 及以上；系统 Python 3（建议 3.8+，在 3.13 上测试），只使用标准库（`urllib`、`json`、`threading`、`concurrent.futures` 等），不需要 `pip install` 任何包。
- 插件目录 `plugin/` 内包含 `plugin.json`、`main.py`、`sources.py`、`dictionary.py`、`winshun.py`。
- 从插件市场安装（条目合并后）：打开 Win顺 → 设置 → 插件 → 插件库，搜索“多源翻译”，点安装即可；后续版本由插件市场自动更新。
- 手动安装：从 [Releases](https://github.com/TanCan1998/winshun-multi-translate/releases) 下载 `tancan.free-translate-<version>.wsplugin`，在 Win顺 插件设置里从压缩包安装；也可以把 `plugin/` 作为插件文件夹安装/加载。
- 发布：仓库的 `.github/workflows/release.yml` 在推送 `v*` 标签时调用 Win顺 插件库打包工作流（`folder: plugin`），生成并上传 `<id>-<version>.wsplugin` 到对应 Release：

```bash
git tag v1.0.1
git push origin v1.0.1
```

## 目录结构

```text
.
├─ plugin/                 # 打包进 .wsplugin 的插件文件夹
│  ├─ plugin.json          # 清单（命令、设置、权限、translate/wordLookup）
│  ├─ main.py              # 常驻 JSON-RPC 入口、查询路由、缓存/冷却/并发
│  ├─ sources.py           # 五个免费翻译源、语言表、分块与逐行对齐
│  ├─ dictionary.py        # 有道 + Free Dictionary 词典解析与结果行
│  ├─ winshun.py           # 随插件附带的 Win顺 SDK（来自官方 SDK）
│  ├─ README.md            # 本说明（随插件包一起分发）
│  └─ LICENSE
├─ tests/                  # 离线单元测试与 JSON-RPC 往返测试
├─ .github/workflows/      # 发布打包与测试工作流
└─ README.md
```

## 测试方法

测试使用 Python 标准库 `unittest`，不需要 pytest，也不访问网络：

```bash
python -m unittest discover -s tests -v
```

共 92 个测试，覆盖：

- `tests/test_sources.py`：语言识别/别名、分块与字节限制、逐行对齐、HTTP 状态码映射与重试、五个翻译源的响应解析、同语言直返等。
- `tests/test_dictionary.py`：有道与 Free Dictionary 数据解析、词性拆分、词典行格式（`word`/`heading`/`definition`/`example`）、英英补充与兜底、数量上限、并发取数分支。
- `tests/test_main.py`：设置校验、`:` 前缀与自动目标语言、并发自动模式（等待全部源、汇总多个结果、超时取消、全部失败）、单源模式、缓存与过期、失败冷却与恢复、词典查询路由、清单契约检查。
- `tests/test_protocol.py`：拉起真实的 `main.py` 常驻进程，通过 stdin/stdout 走一遍 `initialize` → `query` → `settingsChanged` → `shutdown` 的 JSON-RPC 往返。

手动联网冒烟（可选）：启动插件后执行 `tf hello world`、`tf :ja 你好`、`tf`（多行）及 `dict apple`、`dict 你好`、`dict take off` 检查实际返回。

## 源码与构建

- 源码位于本仓库 `main` 分支；每个发布标签 `v<版本>` 对应同版本的源码提交。
- 发布包由 `.github/workflows/release.yml` 在推送版本标签时通过 GitHub Actions 构建：调用 `LingCore/WinShun-plugins/.github/workflows/package.yml@main`，只打包 `plugin/` 目录下提交过的文件。
- 包内全部是文本文件（`plugin.json`、`.py` 源码、`README.md`、`LICENSE`），没有 `.exe`、`.dll`、`.ps1`、`.bat` 或编译产物，构建过程不下载或执行额外程序。

## 许可证

[MIT](LICENSE) © 2026 TanCan1998
