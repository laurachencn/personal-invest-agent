# 03 · 对话 Agent（P1「问一问」）

> 版本：v0.5.6（P1 + U-C1 截图摄入 + SSE 心跳 + 本地观测 + 多图上传 / 阶段收益对比表 / 悬浮入口 + 可续传回合、错误重试、管道表转原生表格 + 换仓替代候选原生表（年化收益率）、按住语音输入（本机 faster-whisper）、文档 / 设计图同步守卫 + **修复 Ollama 4k 上下文截断：默认模型换 16k、伪工具调用文本拦截**）· 状态：**PR #2 / #3 / #4 已合入 main；PR #5（v0.5.3–v0.5.6）待合入**
> 范围：Web 网页与微信小程序提供右下角**悬浮「问一问」入口**，接本地 `chat-server`，由 ms-agent 驱动本地 Ollama 7B/8B 模型，**只通过只读 MCP 工具**读取本地快照数据后回答。输入通道：**文字**（主路径）+ **产品截图**（最多 9 张；本机 macOS Vision OCR → 摘要回显 → 随消息发送；多图对比输出**原生阶段收益对比表**）+ **语音**（v0.5.5：按住说话 → 松手 `POST /api/asr` 本机 faster-whisper 转文字 → 填回输入框可编辑；不上传音频）。换仓候选输出**原生替代候选表**（每产品一行 + 年化收益率，无净值）。
> 设计图：`docs/design/chat-architecture.{svg,png}`（架构 + 数据流）、`chat-user-flow.{svg,png}`（用户流程）、`chat-ux-mock.html` + `chat-ux-{mock,web,mp}.png`（Web / 小程序 UX mock）。
> 边界：仅本地 demo，不上架、不接交易下单、不构成投资建议；不新增任何外部数据源；仓库内全部为合成样例数据，真实持仓/真实 AppID 不入库。

---

## 1. Use case

**一句话**：在已有的体检 / 候选 / 换仓 / 排名页面旁边，给用户一个能直接用中文提问的入口——不用记 tab、不用自己翻表，问「我的 R2 理财哪些快到期了」「我持有的 9K90055W 该不该换」「R2 里安全系数最高的前 3 只」就能拿到**基于本地快照、带工具调用证据、带免责声明**的回答。

### 1.1 用户故事（按优先级）

| # | 用户说法 | Agent 应该做什么 | 依赖工具 |
|---|---|---|---|
| U-C1a | 「我的组合概况？」「我持仓里有哪些银行理财？近 1 年收益如何？」（文字输入） | 调组合概览 / 持仓明细，按渠道/档位/收益口径复述 | `get_portfolio_overview` / `list_holdings` |
| U-C1b | 「（上传一张银行 / 理财 App 的持仓截图）这张要不要换？」 | 前端先调 `/api/screenshot` 本地 OCR → 回显缩略图 + 摘要（代码 / 持有天数 / 金额 / 识别字数）→ 用户确认或移除后随 `/api/chat` 的 `attachments` 发送；模型按 OCR 结构化字段调换仓体检 | `/api/screenshot` + `advise_holding` / `get_holding_advice` |
| U-C1c | 「（上传多张产品截图，如 2–9 张）对比一下这些产品过去 1 / 3 / 6 / 12 个月的收益，并推荐同类更好的产品」 | 逐张 OCR 回显缩略图条（可移除）；随消息发送 `attachments: [{text}…]`；模型**必须**调一次 `compare_holdings`，服务端以原生表格渲染「图中产品 + 推荐候选」的 1/3/6/12 月收益对比，正文只写短结论 | `/api/screenshot`×N + `compare_holdings` |
| U-C2 | 「我的组合有哪些档位缺口？该补什么候选？」 | 调缺口 + 候选筛选，给 2–3 个候选并带风险提示 | `get_gaps` / `screen_products` |
| U-C3 | 「我持有 9K90055W 已经 60 天，要不要换？」 | 调换仓体检（持有天数、动作、理由、替代品） | `get_holding_advice` / `advise_holding` |
| U-C4 | 「R2 理财里安全系数最高的有哪些？列前 3 只」 | 调四渠道排名，按安全分降序列 top 3，附「个人规则评分、非官方评级」 | `get_wealth_ranking` |
| U-C5 | 「某产品的重仓股是什么？」 | 调穿透证据（公开披露 + 缓存） | `get_lookthrough` |
| U-C6 | 多轮追问（「那第二只呢？」「换成 R2 呢？」） | 同一 `session_id` 内保留最近 6 轮上下文 | 会话历史（内存） |
| U-C7 | 按住麦克风说：「我持有 9K90055W 已经 60 天，要不要换？」 | 本机转写为文字 → 填回输入框（可编辑）→ 用户点发送后走与文字完全相同的路径 | `/api/asr` + 同 U-C3 |

### 1.2 非目标（本期明确不做）

- 不做垂直领域之外的通用聊天（不联网、不算宏观行情、不写文章）
- 不做交易/下单/申赎/支付；不保存用户新增的持仓（只读快照）
- 不做多用户鉴权、不做公网部署（默认只监听 `127.0.0.1`，无 token）
- 不做持久化会话（重启即清空；ms-agent 的 `session_log` / `compaction` 已在 chat 路径关闭，避免旧记忆污染）
- 不做小程序上架/审核（仍为本地开发者工具 demo；真机需同局域网 + 关闭合法域名校验）
- 不引入向量库 / RAG（数据都是结构化小快照，9 个工具足够）
- 不做云端 ASR / 实时双工语音对话 / 语音回复（TTS）：语音只做「按住说话 → 本机 faster-whisper 转文字 → 填输入框」，不自动发送、不上传音频；ms-agent 自带能力仅有 TTS（`ms_agent.tools.audio_generator`，走微软 `edge-tts` 云端），本期不接入
- 不上传、不落盘截图原图（本地 OCR 后临时文件立即删除；只保留截断后的 OCR 文本随会话内存保存）

---

## 2. Delivery checklist（本轮交付）

| # | 交付项 | 状态 | 位置 / 验证 |
|---|---|---|---|
| 1 | Use case 与边界（本文第 1 节） | ✅ | `docs/03-CHAT-AGENT.md` |
| 2 | 对话引擎（框架无关：会话历史、超时、事件流、错误归类、建议问题） | ✅ | `src/invest_agent/chat/engine.py` |
| 3 | ms-agent 进程内驱动（不另起 CLI 进程；event sink → 统一事件；MCP 子进程 data_dir；关会话持久化） | ✅ | `src/invest_agent/chat/msagent.py` |
| 4 | HTTP + SSE 本地服务（Starlette/uvicorn；`/api/health` `/api/suggestions` `/api/chat` `/api/screenshot` `/api/session/{id}` `/`） | ✅ | `src/invest_agent/chat/server.py` |
| 5 | CLI 入口：`invest-agent chat`（终端一次性问答）与 `invest-agent chat-server` | ✅ | `src/invest_agent/cli.py` |
| 6 | 两个新 MCP 工具：`get_holding_advice`、`get_wealth_ranking`（含 7B 输入归一化、输出按过滤条件裁剪、去空字段） | ✅ | `src/invest_agent/mcp_server.py` |
| 7 | `agent.yaml` 提示词更新（工具清单、截图 OCR 规则、排名/换仓规则、纯文本输出约束、字数与措辞、免责声明） | ✅ | `agent.yaml` |
| 8 | Web 端「问一问」tab（fetch 流式 SSE、工具 chip、建议问题、清空会话、断线提示、**截图按钮 + OCR 文本回显/移除**） | ✅ | `apps/web/template.html` → 重生成 `apps/web/index.html` |
| 9 | 小程序「问一问」tab（第 6 个 tab，可横滑；`wx.request enableChunked` + 增量 UTF-8 + SSE 解析；**`wx.chooseMedia` 选图 → OCR 回显**；空状态/错误提示/清空） | ✅ | `apps/miniprogram/pages/index/*`、`utils/chat.js`、`config.js` |
| 10 | 小程序纯函数模块（Node 可测，不依赖 `wx.*`） | ✅ | `apps/miniprogram/utils/chat.js` |
| 11 | U-C1 截图摄入：`intake.py`（base64 校验 ≤4 MB、png/jpg/jpeg/bmp/heic/tif、临时文件即删、本地 Vision OCR、截断 1500 字、字段提示）+ `attachment_text` 入 `chat` 消息、`[OCR 结构化字段]` 注入 | ✅ | `src/invest_agent/chat/intake.py`、`engine.py`、`server.py` |
| 12 | 设计图与 UX mock：架构+数据流、用户流程、Web/小程序 mock 与语音状态 E 设计稿 | ✅ | `docs/design/`（见第 3.1 节） |
| 13 | 评价/测试：pytest + node:test 全绿 | ✅ 188 passed（含 58 个 chat 服务/引擎/截图/心跳/观测/多图/表格/续传用例、8 个 `test_tables.py`、6 个 `test_compare.py`、15 个 MCP 用例 + 17 个 node:test 子用例） | 见第 7 节命令 |
| 14 | 真实端到端验证（真模型 + 真 MCP + 真快照，SSE 流式 + 真实截图 OCR） | ✅ 见第 6.3 节 | 手动 / `curl -N` |
| 15 | 文档：README、CHANGELOG 0.5.1、本文件 | ✅ | 仓库根目录 + `docs/` |
| 16 | CI：GitHub Actions（pytest + demo smoke），随本分支一起提交 | ✅ | `.github/workflows/ci.yml` |
| 17 | 第二个 PR（`p1/chat → main`） | ✅ 已 merge | GitHub PR #2 |
| 18 | SSE 心跳：模型静默时每 5 s 发 `: ping` 注释帧（修 iOS 微信真机 `request:fail interrupted`） | ✅ 实测静默期收到 3 次 ping | `server.py` `stream_with_heartbeat` |
| 19 | 本地观测：每轮指标（耗时 / 首字 / 工具 / Token / 错误码；不含问答原文）→ `GET /api/metrics` + `GET /metrics` 面板 + `logs/chat_turns.jsonl` | ✅ 实测一轮：52.5 s / 首字 19.6 s / `get_gaps` ok / 5738+439 tokens | `telemetry.py`、`apps/web/metrics.html` |
| 20 | 第三个 PR（`p1/obs → main`） | ✅ 随本轮推送创建 | GitHub PR #3 |
| 21 | 多图截图上传（≤9 张，单张 ≤1500 字 / 合计 ≤9000 字）：`attachments` 数组 + `[图 i/N]` 分块 + 逐图 `held_days` | ✅ | `engine.py`、`server.py`、两端上传 UI |
| 22 | 原生阶段收益对比表：`compare_holdings` 工具 + `table` SSE 事件 + 两端原生渲染（产品｜1个月｜3个月｜6个月｜12个月）；正文剥竖线表并收敛 ≤320 字 | ✅ 实测 3 图 → 3 组 / 行数 1·4·1 | `mcp_server.py`、`chat/tables.py`、`engine.py`、WXML / Web DOM |
| 23 | 浦发代销 → 兴银官网同款份额匹配（补 1/3/6/12 月收益与同类候选；份额字母不一致不猜） | ✅ 截图 3 只全部命中 9K20928A / 9K41074G / 9K20912A | `data/shelf_match.py`、`mcp_server.py` |
| 24 | 「问一问」独立悬浮入口（两端右下角小图标；面板头部「收起」） | ✅ Web Playwright 无头验证通过 | 小程序 `.chat-fab`、Web `#chatFab` |
| 25 | 第五个 PR（`feat/p1.1-multi-compare → main`） | ✅ 随本轮推送创建（分支同时含 PR #4 的合并提交） | GitHub |
| 26 | 可续传回合（v0.5.4）：`POST /api/chat` 流式请求带 `turn_id` + `since`；服务端后台任务跑完整轮并缓存带 `seq` 的事件，断线重连只补发缺失事件、不重跑模型 | ✅ 实测：连接 2 s 中断后后台跑完（30.4 s `done`），`since=1` 续传 0.03 s 取回 `seq 2..310`，遥测仅 1 轮 | `server.py` `TurnJob/TurnRegistry/job_events/_run_turn` |
| 27 | 断线自动重连 + 错误气泡「重试」：两端自动重连 3 次（500/1500/3000 ms 退避）；单独发「重试/再试一次/retry」重发上一轮（含附件）；裸工具 JSON 识别为 `bad_reply` 不写历史 | ✅ Playwright：错误→重试→截断流自动续传→原生 markdown 表，无 console 报错 | `pages/index/index.{js,wxml,wxss}`、`utils/chat.js`、`apps/web/template.html` |
| 28 | 非对比回答的管道表 → 原生 `table`（`kind: "markdown"`）：`extract_markdown_tables` 解析并剥离开正文；首列取表头标签、不套红绿涨跌色 | ✅ `test_tables.py` / `test_chat.py` 覆盖 | `chat/tables.py`、`engine.py`、两端渲染 |
| 29 | 换仓替代候选原生表（v0.5.5）：`advise_holding` / `get_holding_advice` 成功结果 → `build_advice_table` → `table(kind: "advice")`；**每个候选一行**（产品 / 年化收益率 / 期限 / 申购状态），年化收益率优先近 1 年、缺失时按近 6/3/1 月复利折算，**不输出净值、费率与 1/3/6/12 月原始数字**；提示词同步禁止竖线拼行与 `latest_nav` | ✅ | `chat/tables.py`、`chat/engine.py`、`agent.yaml`、`tests/test_tables.py` |
| 30 | 语音输入（v0.5.5）：两端按住麦克风说话 → 松手 `POST /api/asr` → 本机 `faster-whisper`（ctranslate2 CPU int8，模型放 `local/asr_models/whisper-small`，gitignored）转文字 → 追加到输入框（可编辑、不自动发送）；上滑取消 / 快速轻点切换免提 / 60 s 上限 / 权限被拒引导；未安装时可从 `features.voice_input` 得知并禁用按钮 | ✅ 实测「我持有9K90055W已经60天要不要换。」≈ 4.4 s | `chat/asr.py`、`chat/server.py`、`apps/web/template.html`、`apps/miniprogram/pages/index/*` |
| 31 | ms-agent voice 能力调研：仅 TTS 工具（`ms_agent.tools.audio_generator.AudioGenerator` / `EdgeTTSGenerator`，依赖 `edge-tts` 云端），**无 ASR / voice agent / 实时语音** → 语音输入自建本机 ASR | ✅ | 见 5.7 |
| 32 | 文档与设计图同步守卫 + PR 模板（v0.5.5）：`test_docs_and_design_sync_with_current_version` 校验 pyproject/`__version__`、CHANGELOG 当前版本、03 文档版本、设计资产齐全、server 路由与 `features` 标志均出现在文档与架构图、PR 模板含设计图文件名；`.github/PULL_REQUEST_TEMPLATE.md` 内嵌同步 checklist | ✅ | `tests/test_repo_hygiene.py`、`.github/PULL_REQUEST_TEMPLATE.md` |
| 33 | 修多截图提问只回一行伪工具调用文本（v0.5.6）：默认模型改 `llama3.1:8b-16k`（`config/Modelfile.llama3.1-16k`，`num_ctx 16384`，避免 Ollama 静默截断 + 4k 提示）；`looks_like_tool_call_only` 同步识别纯文本伪调用（`invest---screen_products(...)` 等）；两端 `bad_reply` 丢弃已流式残片 | ✅ 见 5.8；`ollama ps` = `CONTEXT 16384`、`server.log` 无 truncating | `agent.yaml`、`config/Modelfile.llama3.1-16k`、`chat/engine.py`、两端渲染 |

---

## 3. 架构

```
小程序「问一问」悬浮入口（右下角）             Web「问一问」悬浮入口（#chatFab，http://127.0.0.1:8787/ 或 file://）
  wx.request {enableChunked, SSE}          fetch + ReadableStream + TextDecoder
        │ 允许跨域（CORS *；小程序需勾「不校验合法域名」）          │
        └──────────────────────┬─────────────────────────────┘
                               ▼
     POST /api/chat  (message, session_id?, stream?, attachments?: [{text}]，兼容 attachment_text；turn_id + since 用于断线续传)
POST /api/screenshot (image_base64, filename?) → 本地 OCR 文本 + 字段提示（多张逐张串行调用）
POST /api/asr        (audio_base64, format?, language?) → 本机 faster-whisper 转写文本（未安装 → 503 asr_unavailable）
                 GET  /api/suggestions, /api/health, /api/metrics, DELETE /api/session/{id}
                               │
                 ┌─────────────▼──────────────┐
                 │ Starlette  (server.py)      │  全局 asyncio.Lock（同一时刻只生成一条）
                 │  校验 message / session_id  │  45s 等锁超时 → 503 busy
                 └─────────────┬──────────────┘
                               ▼
                 ChatEngine (engine.py)  —— 内存 SessionStore（≤64 会话 × 6 轮）
                   · asyncio.timeout(150s)
                   · 归一化 backend 事件 → wire 事件
                   · compare_holdings → build_compare_table → table(return_compare)
                   · advise_holding / get_holding_advice → build_advice_table → table(advice)
                   · 其余竖线表 → extract_markdown_tables → table(markdown)
                   · 有表时剥离竖线表 + 正文收敛为短结论
                   · 成功才写历史；error/timeout/取消不写
                               │  ChatBackend.stream(history, message)
                               ▼
                 MsAgentBackend (msagent.py)
                   · AgentLoader.build(agent.yaml, config=覆盖, event_sink=_QueueSink)
                   · Message: [system] + history + [user]；stream=True
                   · 覆盖：session_log.enabled=false, compaction.enabled=false,
                           tools.invest.args 追加 `--data-dir <home>`
                               │
                               ▼
                 ms-agent 1.7 LLMAgent ── Ollama（OpenAI 兼容，默认 llama3.1:8b-16k，num_ctx 16384）
                               │ stdio MCP
                               ▼
                 invest_agent.mcp_server（只读 10 工具）── local/<data_dir>/snapshot.json
```

事件类型（backend 内部，`MsAgentBackend.stream` 产出）：

| 内部类型 | 字段 | 来源（ms-agent event type） |
|---|---|---|
| `tool` + `phase=start` | `name`（末段短名）、`label`、`arguments`（dict，值字符串化截 80 字符、≤8 键） | `tool_call_started` |
| `tool` + `phase=done` | `name`、`label`、`ok`（`event.error` 存在 / result 为含 `error` 的 JSON / `execute tool call error…` 参数校验失败 → false）、`result`（仅白名单工具 `compare_holdings` 成功时转发解析后的 dict） | `tool_call_completed` |
| `delta` | `text` | `content_delta` |
| `table` | 原生表格事件（见 4.2）：`return_compare` / `advice` / `markdown` | `tool done` 的白名单 `result`（`RESULT_FORWARD_TOOLS`）或回合末尾的竖线表解析 |
| `error` | `code`、`message` | 后端异常 / Ollama 不可达 / MCP 启动失败 |

### 3.1 设计图与 UX mock（`docs/design/`）

| 文件 | 内容 |
|---|---|
| `chat-architecture.svg` / `.png` | 架构 + 数据流（v0.5.5）：两端 → `/api/chat`、`/api/screenshot`、`/api/asr` → ChatEngine → MsAgentBackend → ms-agent → Ollama + 只读 MCP → 快照；含截图 OCR（读后即删）与语音 faster-whisper 本机转写（`local/asr_models/whisper-small`）分支；原生表 `return_compare` / `advice` / `markdown` |
| `chat-user-flow.svg` / `.png` | 用户流程（v0.5.5）：打开面板 → 看建议 / 语音可用性 → 文字 / 截图 / 语音三条输入路径（均已实现）→ 同一 `/api/chat` 主干 → 工具 chip + 流式回答 + 原生表 → 追问 / 清空；含离线、OCR 失败、语音失败、模型不可达、超时、忙 / 空回复 / 裸工具 6 类降级分支 |
| `chat-ux-mock.html` | 可交互的 UX 设计稿（未接真服务，静态示例数据）：Web 端三态（含替代候选表按年化收益率）+ 小程序三屏 + 状态 E 语音（v0.5.5 已实现）+ 设计决策说明 |
| `chat-ux-mock.png` / `chat-ux-web.png` / `chat-ux-mp.png` | 上述 mock 的导出图（整页 / Web 端 / 小程序端） |

> 设计稿里的截图回显、工具 chip、建议问题、语音状态、替代候选表与实现一致（同步由 `tests/test_repo_hygiene.py` 守卫）。

---

## 4. Wire protocol（v1，稳定给两端用）

### 4.1 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/` | 返回 Web 单文件页（优先 `<data_dir>/index.html`，否则 `apps/web/index.html`） |
| `GET` | `/api/health` | `{ok, service, backend{...}, snapshot{...}, limits{max_message_chars,max_attachment_chars,max_attachments,max_total_attachment_chars,voice_max_bytes,timeout_s,history_turns}, features{screenshot_ocr,screenshot_max_bytes,multi_screenshot,native_tables,voice_input,asr_model,resumable_turns,sse_heartbeat_s,metrics_endpoint}}`；`voice_input` = 是否已安装 `faster-whisper`，`asr_model` = 当前模型名（如 `small`） |
| `GET` | `/api/suggestions` | `{suggestions[], snapshot{...}}`；按快照生成，最多 5 条，**不含真实金额** |
| `POST` | `/api/chat` | body `{message, session_id?, stream?, attachments?: [{text}] \| [string], attachment_text?, turn_id?, since?}`；`message` 为空时必须带 `attachments`（或旧 `attachment_text`）；`attachments` ≤9 张、单张 ≤1500 字、合计 ≤9000 字；`attachment_text` 非空时并入 `attachments` 最前（去重）。流式请求传 `turn_id` + `since`（上次收到的最大 `seq`）即可续传：服务端存在该 `turn_id` 的缓存回合时只重放 `seq > since` 的事件并继续跟随，不存在时以该 `turn_id` 启动新一轮（忽略 `since`） |
| `POST` | `/api/screenshot` | body `{image_base64, filename?}` → `{ok:true, text, chars, truncated, held_days, amount_cny, code_hint}`；本地 OCR，不返回图片、不落盘 |
| `POST` | `/api/asr` | body `{audio_base64, format?, language?}`（≤8 MB；`format` ∈ wav/mp3/m4a/webm/ogg/oga/aac/mp4/aiff/aif/caf/flac，缺省 `webm`；`language` 缺省 `zh`）→ `{ok:true, text, chars, model}`；本机 faster-whisper 转写，临时音频读后即删、不落盘。错误码：`bad_request`(400，非法 base64 / 不支持的格式) / `too_short`(400，音频过短) / `too_large`(413，>8 MB) / `no_speech`(422，识别为空) / `asr_unavailable`(503，未安装 faster-whisper) / `timeout`(504，>120 s) / `asr_failed`(502) |
| `DELETE` | `/api/session/{session_id}` | 清空该会话历史，`{ok:true, session_id}` |
| `GET` | `/api/metrics` | `?limit=40` → `{ok, summary{turns,latency_ms,first_token_ms,tools,errors,tokens,reply_chars,models,timeline}, records[]}`；**不含问题/回答原文** |
| `GET` | `/metrics` | 本地观测面板（`apps/web/metrics.html`，每 3 s 拉 `/api/metrics`） |

### 4.2 SSE 事件序列（`stream: true`，`Content-Type: text/event-stream`）

每帧 `data: <compact JSON>\n\n`。正常序列：

```
{"type":"start","session_id":"..."}
{"type":"tool","phase":"start","name":"compare_holdings","label":"对比阶段收益","arguments":{"products":"[2301222149, 2301252832, 2301222309]"}}
{"type":"tool","phase":"done","name":"compare_holdings","label":"对比阶段收益","ok":true}
{"type":"table","id":"t1","kind":"return_compare","as_of":"2027-01-02",
 "title":"阶段收益对比（1个月 / 3个月 / 6个月 / 12个月）",
 "columns":[{"key":"name","label":"产品"},{"key":"m1","label":"1个月"},{"key":"m3","label":"3个月"},{"key":"m6","label":"6个月"},{"key":"m12","label":"12个月"}],
 "groups":[{"title":"稳添利周盈74号G（2301252832）","subtitle":"R2 · 1个月以下 · 浦发银行代销 · 对应兴银理财官网 9K41074G（…）",
   "rows":[{"role":"图中产品","name":"稳添利周盈74号G","code":"2301252832","m1":"+0.11%","m3":"+0.24%","m6":"+0.64%","m12":"+1.35%","highlight":true,"note":"停售"},
           {"role":"推荐候选","name":"稳添利周盈82号A","code":"9K41082A","m1":"+0.14%","m3":"+0.75%","m6":"+1.25%","m12":"+2.71%","highlight":false,"note":"开放申购"}],
   "note":"","footnote":"浦发页面披露：近三月年化 0.97%（口径不同，未并入对比）"}],
 "footnote":"单位：区间涨跌幅 %（非年化）· 缺失「—」· …不构成投资建议 … · 对比仅基于你本次提供的产品，不代表你的实际持仓"}
{"type":"delta","text":"安全"}  // 有表格时正文已被剥离竖线表并收敛为短结论
...（多次 delta）
{"type":"done","session_id":"...","reply":"<短结论>","tools":[{"name":"compare_holdings","label":"对比阶段收益","ok":true}],"tables":[<与上面相同的 table 事件>],"meta":{...},"usage":{...}}
```

- `table` 事件在 `compare_holdings` 成功返回后、后续 `delta` 之前发出；未匹配的产品也有一个 `rows: []` 的分组，`note` 写「未收录：…」/「浦发代销货架未匹配到…」等。
- `advise_holding` / `get_holding_advice` 成功返回后发 `table(kind: "advice")`（v0.5.5），每个替代候选**一行**、只给**年化收益率**（不给净值 / 费率）：

```
{"type":"table","id":"t1","kind":"advice","as_of":"2027-01-02",
 "title":"替代候选（同风险同期限 · 按年化收益率）",
 "columns":[{"key":"name","label":"产品"},{"key":"annual","label":"年化收益率"},{"key":"tenor","label":"期限"},{"key":"status","label":"申购状态"}],
 "groups":[{"title":"兴银理财稳添利双周盈5号（9K90055W）","subtitle":"换仓候选 · 持有 60 天",
   "rows":[{"role":"替代候选","name":"兴银理财稳添利月盈86号（9K43086D）","code":"9K43086D","annual":"+3.21%","tenor":"1个月","status":"开放申购","highlight":false}],
   "note":"","footnote":"年化收益率：优先取近1年区间涨跌幅，缺失时按近6/3/1月区间涨跌幅折算；历史业绩不代表未来，不含净值 · …"}],
 "footnote":"…不构成投资建议 …"}
```

  `annualized_pct(product)`：优先 `ret_12m`；否则取最长可用窗口 `ret_6m / ret_3m / ret_1m` 以 `(1 + r/100)^(12/months) - 1` 复利折算；**绝不使用 `latest_nav`**。无 `alternatives` 的分组跳过；全部为空返回 `None`（不发 `table`，正文走兜底文案）。
- 没有 `compare_holdings` 表格时，正文里的 Markdown 管道表（如 `get_gaps` 的缺口表 / 候选表）由 `extract_markdown_tables` 在回合末尾转成 `{"type":"table","kind":"markdown","id":"m1","title":"缺口","columns":[{"key":"name","label":"目标%"},…],"groups":[{"rows":[{"name":"25.0","c1":"9.76",…}]}]}` 事件并从正文剥离；首列标签取表头第一列（两端 `nameLabel`），单元格不套红绿涨跌色、无 `role` 徽标。
- 表格单元格里的百分比是**区间涨跌幅**（非年化），缺失写 `—`；正数红、负数绿（沿用持仓表配色，仅 `return_compare`）。
- `build_compare_table` 不接受模型输出，只从工具 JSON 生成，避免 7B 编造或错列。
- 每个 SSE 事件都带连续递增的 `seq`（从 1 开始，v0.5.4）；`done` / `error` 也带 `seq`。

失败时以 `{"type":"error","code":"...","message":"..."}` 结束，不发送 `done`，且**本轮不写入会话历史**。`code` 取值：`bad_request` / `timeout` / `upstream` / `empty` / `busy` / `bad_reply`（整条回复只是一个裸工具调用 JSON，如 `{"name": "get_gaps", "parameters": {}}`，通常因问题太短或缺上下文，提示用户把问题问具体后重试）。

**可续传回合（v0.5.4）**：流式请求在服务端由后台任务 `_run_turn` 把引擎事件写入 `TurnJob`（带 `seq`），与 HTTP 连接解耦；`TurnRegistry` 缓存最近 12 轮（TTL 300 s，进程内）。客户端断线不会取消生成，也不会写 `cancelled`，而是照常跑完并记录真实状态；用同一 `turn_id` + `since` 重连即可拿到 `seq > since` 的缺失事件（包括已完成的整轮缓存，实测 0.03 s 返回）。新建 `turn_id` 时忽略 `since`，从 `seq=1` 开始。两端（小程序/Web）在传输中断时自动重连 3 次（500 / 1500 / 3000 ms 退避，沿用同一 `turn_id` + `since`），仍失败则在错误气泡显示「重试」按钮；服务端错误（`error` 事件）结束后下次重试会用新 `turn_id` 重新生成。

`done` 里另有 `usage: {prompt_tokens, completion_tokens}`（后端按 LLM 步累加，Ollama 流式下实测非零；无用量时为 0）、`tables: [table…]`（无表格时为空数组）；非流式 JSON 响应同样带 `tables`。

**心跳帧**：服务端在两次事件之间若静默超过 `HEARTBEAT_S = 5` 秒，会插入 `: ping\n\n`（SSE 注释，不是 `data:`）。两端解析器只取 `data:` 行，注释块自动忽略；作用是让长静默的 chunked 响应持续有字节流动，避免 iOS 微信在模型思考期（实测最长静默 42 s）把连接掐掉并报 `request:fail interrupted`。

`code` 取值与 HTTP 映射（非流式 JSON）：

| code | 触发 | HTTP |
|---|---|---|
| `bad_request` | message 非字符串 / 空 / 超 500 字符；body 非 JSON 对象 | 400 |
| `timeout` | 单轮超过 150 s | 504 |
| `upstream` | 后端异常 / 模型或 MCP 不可用 | 502 |
| `empty` | 模型没有产出任何文本 | 502 |
| `busy` | 等全局锁超过 45 s（同一时刻仅一条生成） | 503 |
| `too_large` | 截图 base64 解码后 > 4 MB（或编码串超长） | 413 |
| `ocr_unavailable` | 非 macOS / 缺 `swift` / OCR 进程失败 | 503 |
| `no_text` | 截图里没识别到文字 | 422 |
| `timeout` | `/api/screenshot` OCR 超过 90 s | 504 |
| `too_large` | `/api/asr` 音频解码后 > 8 MB（或 base64 串超长） | 413 |
| `too_short` | `/api/asr` 解码后音频 < 240 字节 | 400 |
| `no_speech` | `/api/asr` 转写结果为空 | 422 |
| `asr_unavailable` | `/api/asr` 未安装 `faster-whisper`（`.[voice]`） | 503 |
| `asr_failed` | `/api/asr` 解码 / 转写失败（含模型加载失败） | 502 |

`attachments` 规则（v0.5.3；旧 `attachment_text` 仍兼容）：最多 9 张；每项为 `{"text": "..."}` 或字符串；去空白后单张 ≤1500 字、合计 ≤9000 字，超限 400 `bad_request`。`message` 为空时自动补默认提问（单张沿用 v0.5.1 文案；多张为「我发了 N 张产品截图，请识别并对比它们的阶段收益。」）；消息里附 `[用户上传了产品截图，以下为本地 OCR 识别文本（可能有识别误差）]（共 N 张）` 与 `[图 i/N]` 分块，再附 `[OCR 结构化字段]`：
- `product_codes=a,b,…`（按图片顺序去重，来自每张图的 `code_hint` + `extract_products` 补全）
- 多张时 `held_days` / `amount_cny` **仅当每一张都给同一值**才输出（避免把某一张图的 60 天套到全部产品）；单张沿用 `product_code=…；held_days=…；amount_cny=…`
- `attachment_count=N`

会话：`session_id` 经 `^[A-Za-z0-9_-]{1,64}$` 校验，非法则服务端新生成并回传（`start`/`done` 里）；历史最多 6 轮（12 条消息）、最多 64 个会话（按插入序淘汰最旧）；纯内存，进程重启即清空。

### 4.3 工具中文标签（`TOOL_LABELS`）

`get_portfolio_overview` 查组合概览 · `list_holdings` 查持仓明细 · `get_gaps` 查档位缺口 · `screen_products` 筛候选产品 · `lookup_product` 查产品 · `get_lookthrough` 查重仓股穿透 · `advise_holding` 单品换仓体检 · `compare_holdings` 对比阶段收益 · `get_holding_advice` 查持仓换仓建议 · `get_wealth_ranking` 查四渠道安全系数排名

---

## 5. 关键实现要点（为什么这么做）

### 5.1 ms-agent 三类坑与解法（都在 `msagent.py`）

1. **持久化记忆污染**：ms-agent 默认把每轮对话写进 `.ms_agent/memory/Agent-default.*`，7B 模型会把旧回答当上下文复述（曾复现一个快照里不存在的「92.5 分」）。→ chat 路径强制覆盖 `session_log.enabled: false`、`compaction.enabled: false`，历史完全由 `SessionStore` 显式拼成 `Message` 列表。
2. **MCP 子进程拿不到数据目录**：ms-agent 的 stdio 子进程 env 是白名单透传，`INVEST_AGENT_HOME` 传不进去；在覆盖里给 `tools.invest.env` 传 OmegaConf DictConfig 又会触发 `'DictConfig' object is not a mapping`。→ 改为在 `tools.invest.args` 里追加 `--data-dir <绝对路径>`，`mcp_server.main()` 用 `parse_known_args` 读取并设置 `INVEST_AGENT_HOME`。注意 `merge_tool_settings` 对 args 是整表替换，必须给全 `["-m","invest_agent.mcp_server","--data-dir",...]`。
3. **7B 工具调用不稳**：早期一次真实提问里模型自行乱传 `tenor="1年以上"`、`channel="R2"`，并同时要了全部 `sections+boards`，导致超时与答非所问。→ 工具侧做输入归一化（只认 R1..R5 / 8 个期限桶 / 渠道别名），未知过滤条件忽略并回 `ignored_filters`；输出按是否带过滤条件裁剪（见 5.2）；`_rank_item` 去掉 `None`/空字段，避免模型把 `null` 说出口。提示词侧限定「只传用户明确说的条件」、默认列前 3、≤220 字、无收益写「无收益披露」。

日志：非 `INVEST_CHAT_DEBUG` 时把 `LOG_LEVEL=WARNING`（ms-agent 每次 `get_logger()` 重读），避免工具 payload 刷屏；调试时 `INVEST_CHAT_DEBUG=1 invest-agent chat "..."`。

### 5.2 MCP 工具输出形状

- `get_wealth_ranking(risk_level?, tenor?, channel?, limit=3)`
  - 始终有 `top`（safety 降序 → 近 1 年收益降序，去重，≤5）：`{product_code, product_name, issuer, channel, tenor, risk_level, safety, ...}` 仅保留有值字段。
  - 给 `channel` → `boards`（该渠道各期限档分组）；未给 channel 但给 `tenor` → `sections`（跨渠道综合推荐）；无过滤 → `by_tenor`（各期限最佳）。
  - 始终带 `available`、`channels`、`issuers_top`（给 channel 时）、`ranking_rule`、`disclaimer`、`filters`；有未知输入时带 `ignored_filters` 与 `note`。
- `get_holding_advice(product="")`：按代码/名称大小写不敏感子串过滤 `advice.items` 取前 5，返回 `action/action_label/reasons/notes/peer_stats/alternatives`（最多 3 个，含费用差异字段）、免责声明；无匹配给 `skipped` 与 `hint`。
- `advise_holding`（已有）：单品体检，入参 `product`、`held_days`、`amount_cny?`。v0.5.3 起 `product` 也接受**浦发银行代销代码**：`data/shelf_match.py` 把浦发 `product_name` 匹配到兴银官网 `short_name`（精确 / 去括号 / 基础名+份额字母；份额字母必须一致，不猜），命中则用兴银同款份额的 1/3/6/12 月收益与同类候选计算建议，产品展示字段仍用浦发（代码/名称/风险/期限/状态/渠道），附 `matched_xingyin_code`、`match_note`、`rate_value`、`rate_basis`，`notes` 注明「阶段收益按兴银官网同款份额计算，浦发页面披露口径不同，未混用」；未命中返回 `error` 说明缺阶段收益，不编造。
- `compare_holdings(products, held_days?, amount_cny?, limit=3)`
  - `products`：1–8 个产品代码或名称；接受数组、逗号/顿号/分号/换行分隔字符串、JSON 数组串、带方括号的字符串、**整数列表**（7B 会把 `2301222149` 当 JSON number 传）、字典列表（取 `code/product_code/name`）；按同款份额去重（浦发代码命中同一兴银份额视为同一产品）。
  - 返回 `{as_of, held_days_known, groups[], disclaimer, scope_note}`；`scope_note = "对比对象仅来自本次用户提供的产品；工具不读取、也不假设用户的实际持仓。"`
  - 每组：`{query, matched, held_days_known, held_days, product{product_code, product_name, risk_level, term, channel, ret_1m/3m/6m/12m, matched_xingyin_code, match_note, rate_value, rate_basis, purchase_status…}, alternatives[≤limit，含 short_name/product_code/ret_1..12m/purchase_status/费用], peer_stats, action, action_label, notes, missing}`；未匹配 `matched:false` + `missing`（未收录 / 浦发无双胞胎 / 需确认候选）。
  - 推荐候选来自 `advise_holding` 同款规则（同风险同期限、收益更高且开放申购）；没有满足阈值时 `alternatives=[]` 并在 `missing` 写原因（表格 `note` 展示）。

### 5.3 错误友好化（`_friendly_error`）

异常文本含 `11434`/`connection`/`ollama` → 「本地模型（Ollama）不可达：请确认已运行 `ollama serve` 且已下载模型（agent.yaml 中的 llm.model）」；含 `mcp` → 「本地数据工具（MCP）启动失败：请确认已执行 `uv pip install -e .` 且 local/snapshot.json 存在」。

### 5.4 截图摄入（U-C1，`intake.py` + 两端 + 提示词）

1. **为什么两步（先 OCR 回显、再聊天）**：7B 模型看不到图，也容易把截图里的数字认错。先 `/api/screenshot` 在**本机**跑 macOS Vision OCR（与 `invest-agent advise --image` 同一套 `ocr.py` / `tools/ocr.swift`），把文本与结构化提示（代码 / 持有天数 / 金额）回显成附件摘要卡（缩略图 + 字段 + OCR 前 42 字，可移除），用户确认后再随 `/api/chat` 的 `attachment_text` 发送。这样隐私（图片不出本机）、准确度（识别错了可以不用，或直接改用文字）都顾到。
2. **隐私**：图片 base64 → 校验大小/后缀 → 写临时文件（`chat_shot_*`）→ `ocr_image` 读 → `finally` 里 `os.unlink`；**不保存图片、不打印图片、不发给模型**。仅 OCR 文本进内存会话历史（与文字同生命周期，重启即清空）。
3. **降级**：非 macOS / 无 swift → `/api/screenshot` 返回 503 `ocr_unavailable`，前端提示「当前环境无法识别截图，可直接输入文字」，文字输入不受影响；`/api/health` 的 `features.screenshot_ocr` 让前端提前禁用按钮。
4. **提示词配合**（`agent.yaml` 规则 8/9）：遇到 OCR 标记必须直接调用 `advise_holding(product=product_code 或产品名, held_days=held_days, amount_cny=amount_cny)`，开头写「识别到：产品名(代码)｜持有 N 天｜金额」，数字只能来自 OCR，不得编造；工具返回 `error`/`need_confirm` 或空结果时照实说明，不要套模板占位符。
5. **`advise_holding` 在 live data-dir 的兼容**：`local/live_demo` 只有 `snapshot.json` 不含 `wealth_xingyin.csv`；`mcp_server` 在 `meta.mode == "live"` 且 data-dir 无产品池时回退到仓库 `local/wealth_xingyin.csv`，非 live 仍回退合成样例，避免误用真实数据。
6. **实测**（`local/live_demo`，`llama3.1:8b`，`fixtures/screenshot_switch_sample.png`）：`/api/screenshot` 返回 `code_hint=9K90055W, held_days=60, amount_cny=30000.0, chars≈159`；随后 `/api/chat`（仅 `attachment_text`，不写 `message`）调用 `advise_holding`（ok）并输出「识别到：兴银理财稳添利双周盈5号…｜持有 60 天｜金额 30,000.00元」+ 结论/理由/同类对比/替代候选/声明，耗时约 83 秒。已知小模型瑕疵：替代候选会把工具返回的多个列表字段拼成一行（数值正确但可读性差），属 7B 能力边界，记录在限制里。

### 5.5 心跳与观测（v0.5.2）

1. **为什么加心跳**：真机实测（iPhone 微信，`preview` 版，HTTP 局域网）点「我的组合有哪些档位缺口？」时，已收到 `start` 与 `get_gaps` 工具 chip，随后报 `request:fail interrupted`。Mac 侧同请求复现：`start` 0.05 s、`tool` 11.7 s、**首个 delta 53.6 s ⇒ 41.9 s 零字节静默**；服务端此时既没完成也没报错，是客户端/传输层掐断。修法：`stream_with_heartbeat` 用「生产者任务 + 队列 + 5 s 超时」在静默期吐出 `: ping` 注释帧。不改变事件契约（`data:` 帧不变），两端解析器本来就忽略注释。小程序 `networkHint` 同时把 `interrupted/timeout` 文案改成「连接被中断，请保持前台/屏幕常亮后重试」。
2. **为什么加观测**（`telemetry.py`）：每轮 `instrument_turn` 包一层，记录 `status(done|error|cancelled)`、`error_code`、`elapsed_ms`、`first_event_ms`、`first_token_ms`、`tool_calls[{name, ok, ms}]`、`reply_chars`、`prompt/completion_tokens`、`model`、`stream`、`message_chars`、`has_attachment`、`attachment_count`、`tables`（v0.5.3 起）；**不记录问题和回答文本**。客户端断开（`GeneratorExit`）记 `cancelled`，用来统计真机断流率。
3. **存储**：进程内环形 500 条 + 追加 `<data_dir>/logs/chat_turns.jsonl`（重启后从文件回填，路径 `local/live_demo/logs/` 已在 `.gitignore` 的 `local/` 下）。`/api/metrics` 汇总：`turns`（total/done/error/cancelled/success_rate）、`latency_ms`（p50/p90/p95/max）、`first_token_ms`、`tools{by_name}`、`errors`、`tokens`、`models`、`timeline`（30 个 60 s 桶）。
4. **面板**：`apps/web/metrics.html`（`GET /metrics`）——6 张 KPI 卡、30 桶柱状图（失败段红色）、错误码分布、模型 chips、工具成功率条形、最近 40 轮表（时间/会话/状态/耗时/首字/工具/回复字数/Token/模型）；3 s 自动刷新，标签页隐藏时暂停。研究台「问一问」底部有「服务观测 →」入口（`file://` 下也会指向 `http://127.0.0.1:8787/metrics`）。截图：`docs/design/metrics-dashboard.png`。
5. **关于 ms-agent 自带能力**：`ms-agent` 自带的 `ms-agent ui`（`ms_agent/webui`，已随 wheel 安装）是**通用对话工作台**（项目/会话/工具调用/模型配置，需 `[webui]` 扩展 + Node ≥ 22.22 + pnpm 首次联网装前端依赖），不是指标面板；它另有 `--emit-events <file>` 把 `AgentEvent`（`turn_started`/`tool_call_*`/`content_delta`/`turn_completed{usage}`，即我们 `msagent.py` 的 event sink 同一套契约）写成 JSONL，`SessionLog` 落 `~/.ms_agent/projects/`（本项目已设 `session_log.enabled: false` 关掉）。所以**没另起 `ms-agent ui`**：我们的场景要的是「本地 7B、几条指标、离线可看」，用 200 行 `telemetry.py` + 单文件面板更轻；`usage` 正是从 `turn_completed` 取到并透出的。

### 5.6 多图对比与原生表格（v0.5.3）

1. **为什么表格由服务端生成**：7B 模型排版竖线表极易错列，小程序 `<text>` 又会把 `|` 原样显示成乱码。因此 `compare_holdings` 返回结构化 JSON → `chat/tables.py:build_compare_table` 转成 `table` 事件（字段见 4.2），两端原生渲染；`done.reply` 只保留 2–4 句结论（`trim_reply_for_table`：去掉项目符号/编号行并截到 ≤320 字；剥掉竖线表后若为空用「对比结果见下方表格。」）。
2. **逐图持有天数**：工具只有一个全局 `held_days`，而多张截图可能只有部分写了持有天数。服务端 `_attachment_held_days(attachments)` 从每张图的 OCR 解析 `{产品代码: 持有天数}`，`build_compare_table(..., held_days_by_code=…)` 只给匹配到的产品显示「图中持有 N 天」；无附件时才退回工具返回值。
3. **7B 参数容错**：实测 7B 会把 `products` 传成 `"[2301222149, 2301252832, 2301222309]"`（字符串）或 `[2301222149, 2301252832]`（JSON 数字列表，被 MCP schema 校验拒绝）。修法：`compare_holdings.products` 注解放宽为 `Any` + `_coerce_product_list` 统一清洗（去 `[](){}""''、「」` 与空白；JSON 数组串尝试 `json.loads`；数字转字符串；字典取 code/name）。同时 `_QueueSink` 用 `event.error` 与 `execute tool call error…` 前缀判定失败，避免参数校验失败还显示成功 chip。
4. **浦发代销数据扩展**：浦发货架 `local/wealth_spdb.csv` 的 `product_name` 与兴银官网 `short_name` 同款（如 `稳利恒盈6号X款 9个月A` ↔ `9K20928A`、`稳添利周盈74号G` ↔ `9K41074G`、`稳利恒盈6号H款 9个月A` ↔ `9K20912A`），因此浦发截图产品也能拿到 1/3/6/12 月区间收益与同类候选；浦发页面只有单一收益口径（如「近半年年化 0.87%」），只作脚注、不并入对比。实测 `2301222149`（60 天）→ `locked`（9 个月封闭/定开，无满足阈值的候选）；`2301252832` → 候选 `9K41082A/B/C`（稳添利周盈82号 A/B/C）；`2301222309` 无候选。
5. **独立入口**：两端都把「问一问」从 tab 栏移出，改为右下角固定悬浮小图标（小程序 `.chat-fab` + `openChat()`；Web `#chatFab` + `activateTab('chat')`），面板头部「收起」回到体检页（小程序 `data-tab="overview"`、Web `#chatBack`）。
6. **真机/浏览器实测（v0.5.3）**：`POST /api/chat` 带 3 条 `attachments`（session `e2e-multi-5`）：`tool start compare_holdings(products="[2301222149, 2301252832, 2301222309]", held_days="60")` → `ok:true` → `table t1`（3 组；推荐候选行数 1/4/1；仅第一组显示「图中持有 60 天」）→ `done`（`tables` 长度 1、`reply` 55 字、无 `|`）。Playwright（390px）：悬浮入口可见/打开后隐藏、缩略条 3/9 可移除再补回、请求携带 3 条 attachments、`.cmp-card` 3 组无横向溢出、无 console 报错。
7. **已知限制**：推荐候选集合为 0 时表格只有「图中产品」一行（属规则阈值结果，不是漏数据）；7B 结论句仍可能出现措辞瑕疵（如把 3 个候选说成 2 个），但表格数字全部来自工具 JSON。
8. **真机实测问题与修复（v0.5.4，2027-01-02 20:03）**：① 断线——服务端心跳实测正常（`start` 0.01 s、`ping` 5.01 s、`tool` 5.7 s/10.2 s），但手机会话在约 9.9 s 被 iOS 微信中断（遥测 `cancelled`，`tables: 0`），旧实现连接一断整轮生成即被取消 → 改为后台回合 + `turn_id/since` 续传；② 手动输入「重试」被当新问题发给模型（无上下文）→ 7B 输出裸工具 JSON `{"name": "get_gaps", "parameters": {}}` 并写入历史 → 服务端 `bad_reply` 拦截 + 两端「重试」按钮/重试词映射重发上一轮（含附件）；③ 非对比问题的 Markdown 竖线表（`get_gaps` 的缺口/候选表）原样显示 → 转成原生 `table(kind=markdown)`。实测续传：首连接 2 s 中断，后台 30.4 s 跑完 `get_gaps`，同 `turn_id` + `since=1` 0.03 s 取回 `seq 2..310`，仅 1 条遥测记录。

### 5.7 换仓候选原生表与语音输入（v0.5.5）

1. **为什么替代候选也改原生表**：v0.5.4 实测截图换仓时，7B 把工具返回的候选字段用竖线拼成一行（`名称 | 挡位 | 期限档 | 1M | 3M | 6M | 12M | 状态 | 管理/销售/赎回费`），还带出 `latest_nav`（单位净值），既不符合「产品列表按行、只看年化收益率」的使用习惯，也和用户要看的「年化利率」口径不一致。修法：
   - `msagent.py` 的 `RESULT_FORWARD_TOOLS` 加入 `advise_holding`、`get_holding_advice`，`engine.py` 用 `TABLE_BUILDERS` 按工具名路由构表（`compare_holdings → build_compare_table`；两个换仓工具 → `build_advice_table`）。
   - `build_advice_table` 对每个替代候选产出一行：`产品（名称 + 代码）/ 年化收益率 / 期限 / 申购状态`；年化收益率由 `annualized_pct` 计算（见 4.2），脚注写明口径与「不含净值」。
   - 提示词（`agent.yaml` 规则 0 / 2 / 5 / 6 / 7）：全局禁止用 `|` 拼字段、禁止输出单位净值，收益只写年化收益率；单品 / 组合换仓的替代候选由系统渲染表格，正文最多一句说明或照抄 `notes`/`missing`。`strip_pipe_tables(strip_rows=True)` 在已有原生表时会把正文中所有含 `|` 的行剥掉，作为兜底。
2. **语音输入（与元宝一致的拇指交互）**：
   - 交互：输入区右侧麦克风按钮**按住说话 → 松手结束并转写**；按住期间**上滑 > 50–56 px 取消**；**快速轻点（< 400–420 ms）切换免提**（免提中再点结束）；60 s 自动结束；转写期间按钮禁用；结果**追加到输入框**（可编辑、不自动发送），用户自行点发送。
   - 上传：Web `MediaRecorder`（优先 `audio/webm;codecs=opus`，Safari 走 `audio/mp4`）→ base64 → `POST /api/asr`；小程序 `wx.getRecorderManager()`（mp3 / 16 kHz / 单声道 / 48 kbps）→ `wx.getFileSystemManager().readFile` base64 → 同端点。追加逻辑 `appendVoiceText`（两端同语义：去空白、去重、空格拼接）。
   - 本机 ASR 选型：先试 macOS `SFSpeechRecognizer`，实测因 TCC（Info.plist 使用说明对脚本 / 未签名二进制不生效）直接 SIGABRT，且不能跨平台；改用 `faster-whisper`（可选依赖 `.[voice]`，ctranslate2 CPU int8）+ `Systran/faster-whisper-small` 模型。模型放 `local/asr_models/whisper-small/`（`model.bin`≈484 MB，gitignored；`INVEST_ASR_MODEL` / `INVEST_ASR_MODEL_DIR` 可换），缺失时才尝试 `HF_ENDPOINT`（默认 `https://hf-mirror.com`）下载。国内直连 HF 不可用 / 极慢，实际从 ModelScope 下载后本地加载。
   - 解码兼容：`faster-whisper 1.2.1` 内置解码器与 `av 19.2` 不兼容（`open() got an unexpected keyword argument 'metadata_errors'`），改为 `asr.py:_decode_audio_f32` 自行用 PyAV（`AudioFifo` + `AudioResampler(format="s16", layout="mono", rate=16000)`）把任意输入音频解码为 16 kHz 单声道 float32 numpy 数组，再传给 `model.transcribe(pcm, …)`；`vad_filter=True`、`beam_size=5`、中文金融先验 `ZH_PROMPT`。
   - 隐私与降级：音频只写临时文件、`finally` 删除，不落盘、不上传云端；未安装 faster-whisper → `/api/health.features.voice_input=false`（前端禁用麦克风并提示 `uv pip install -e ".[voice]"`），端点返回 503 `asr_unavailable`；转写失败 502 `asr_failed`、空结果 422 `no_speech`，均为可读提示且不影响文字 / 截图输入。
   - 实测（2027-01-02，faster-whisper-small，CPU int8）：`say -v Tingting` 合成「我持有九K九零零五五W已经六十天要不要换」16 kHz 单声道 wav（178 KB）→ `我持有9K90055W已经60天要不要换。`，含模型加载总耗时 ≈ 4.4 s。
3. **ms-agent voice 能力调研结论**：`ms-agent 1.7.x` 只有 **TTS 工具** `ms_agent.tools.audio_generator`（`AudioGenerator` / `EdgeTTSGenerator.generate_audio(text)`，需装 `edge-tts` 并访问微软云端，默认音色 `zh-CN-YunjianNeural`），**没有 ASR、没有 voice agent、没有实时语音对话 / 语音输入**（其 webui 前端只有音频图标 SVG）。因此「语音输入」只能自建（即本节第 2 项，本机转写、不引入云端）；若后续要做「语音播报回答」，可即时接入的是 `AudioGenerator`（但会把回答文本发到微软 TTS，需单独开关与明示）。

### 5.8 Ollama 上下文截断与伪工具调用文本（v0.5.6）

**现象**：3 张产品截图 + 「你帮我看一下这几个产品按照他们的最近 3-6 个月的年化收益排序」→ 助手气泡只显示

```
```
invest---screen_products(bucket="R2", limit=10)
```
```

没有工具 chip、没有对比表、没有正文。服务端与 Ollama 都「在跑」，问题不在服务健康度。

**定位**（2027-01-02 21:07 这一轮）：

- `~/.ollama/logs/server.log` 中该轮请求只有 1 次 `POST /v1/chat/completions`（200，25.6 s，其中 10.9 s 是模型重新加载），前面紧跟一条 WARN：
  `truncating input prompt limit=2050 prompt=4660 keep=4 new=2050`。llama-server 以 `-c 4096` 启动（Ollama 默认 `num_ctx`），本轮输入 ≈ 4660 tokens（系统提示 + 10 个工具 schema + 3 张截图 OCR + 历史）超出 4096，被 Ollama 静默截断到 2050（`keep=4`：只留开头 4 个 token + 尾部），输出上限参数占掉其余预算。
- 截断后模型看不到完整的系统提示与工具模板 → 没有发出结构化 tool call，只生成 17 tokens 的纯文本伪调用（`invest---screen_products(...)` 正是 ms-agent 注册的 `server---tool` 全名形态）；同时 `screen_products` 本身也不是多截图场景该调的工具（规则 8 要求 `compare_holdings`）。
- 客户端守卫 `looks_like_tool_call_only` 当时只识别「整段回复是裸工具 JSON」（`{"name": ..., "parameters": ...}`），不识别这种 `名字(参数)` 文本形态 → 伪调用被当作正常 `done.reply` 回显并写入会话历史。日志显示「多图 + 较长提示」在 18:33、18:36、18:39、18:41、20:02、20:05 多次也发生过截断，说明不是偶发。

**修复**（三层）：

1. **根因 · 放大上下文**：新增 `config/Modelfile.llama3.1-16k`（`FROM llama3.1:8b` + `PARAMETER num_ctx 16384`），`ollama create llama3.1:8b-16k -f config/Modelfile.llama3.1-16k`，`agent.yaml` 的 `llm.model` 默认改为 `llama3.1:8b-16k`。`ollama ps` 确认 `CONTEXT 16384`、GPU 常驻 ≈ 6.9 GB（本机 16 GB 内存 / 10.2 GiB 可用 Metal）。注：Ollama `/v1/chat/completions` 会忽略请求里的 `options.num_ctx`（已实测，`ollama ps` 仍显示 4096），所以不能用 `generation_config.extra_body` 传，必须换派生模型；`agent.yaml` 每轮读取，换模型名无需重启 `chat-server`。
2. **守卫 · 识别纯文本伪调用**：`engine.looks_like_tool_call_only` 在裸 JSON 之外新增 `_PSEUDO_CALL_RE`：整段（去代码围栏后）形如 `[命名空间---]已知工具名(参数...)` 即判 `True`（仅限 `TOOL_LABELS` 中的 10 个工具名，`not_a_tool(...)` 或正文里的提及不误伤）→ 与裸 JSON 一样返回可重试 `bad_reply`，不写会话历史。
3. **UX · 丢掉残片**：`bad_reply` 是在流式 delta 之后才判定的，两端收到该错误码时先清空已显示的伪调用残片，再渲染「⚠ 提示 + 重试」；其它错误码（`timeout` 等）仍保留已生成的半截文本。

**回归测试**：`test_chat.py` 新增 `test_looks_like_tool_call_only` 文本伪调用断言 + `test_engine_pseudo_text_tool_call_is_retryable_error_and_not_saved`；`tests/js/chat_utils.test.mjs` 新增 `bad_reply` 清空残片、其它错误保留残片的用例。

---

## 6. 本地运行

### 6.0 一次性准备

```bash
uv venv .venv --python 3.12 && uv pip install -e . --python .venv/bin/python
# 可选：语音输入（本机 faster-whisper；不装则 /api/health.features.voice_input=false，麦克风按钮禁用）
uv pip install -e ".[voice]" --python .venv/bin/python
# 语音模型（一次性，≈484 MB，放 local/asr_models/whisper-small/；目录已 gitignored）
mkdir -p local/asr_models/whisper-small
for f in config.json tokenizer.json vocabulary.txt model.bin; do
  curl -L -o "local/asr_models/whisper-small/$f" \
    "https://www.modelscope.cn/models/Systran/faster-whisper-small/resolve/master/$f"
done
# 本地模型（默认 agent.yaml 用 llama3.1:8b-16k；--model 可覆盖）
ollama pull llama3.1:8b
# 必须派生 16k 上下文模型：默认 4096 会在多截图 / 长对话时被 Ollama 静默截断（见 5.8）
ollama create llama3.1:8b-16k -f config/Modelfile.llama3.1-16k
ollama ps   # 确认 CONTEXT 16384
ollama serve
```

### 6.1 Demo A · Web 端（推荐演示路径）

```bash
# 真实数据目录（合成持仓 + 真实货架快照；本地跑，不入库）
.venv/bin/invest-agent build --mode live \
  --holdings local/live_demo/holdings.csv \
  --wealth local/wealth_xingyin.csv \
  --rules local/live_demo/rules.yaml \
  --out local/snapshot.json \
  --web-out local/live_demo/index.html \
  --mp-out local/live_demo/snapshot.js
cp local/snapshot.json local/live_demo/snapshot.json

.venv/bin/invest-agent chat-server --port 8787 --data-dir local/live_demo
# 浏览器打开 http://127.0.0.1:8787/ → 点右下角悬浮「问一问」图标（面板头部「收起」返回体检页）
# （直接双击 local/live_demo/index.html 也可以：file:// 下页面会去连 http://127.0.0.1:8787）
# 截图：点输入框左侧「截图」按钮选一张或多张产品截图（可多次追加，最多 9 张）→ 本机逐张 OCR 后回显缩略条 + 摘要 → 发送
#      单张试换仓体检（fixtures/screenshot_switch_sample.png）；多张自动走 compare_holdings + 原生对比表
# 语音：点输入框右侧麦克风「按住说话」→ 松开转写 → 文字填入输入框（可编辑）→ 点发送；上滑取消，快速轻点切换免提
```

> `--data-dir` 决定读哪份 `snapshot.json`；服务根路径优先返回该目录下的 `index.html`，所以首页与对话数据一致。不加 `--data-dir` 时默认 `local/`。
> 首次回答 7B 模型在 CPU 上通常 30–110 秒（最多等 150 秒），页面会先显示工具 chip 再流式出字。

### 6.2 Demo B · 微信小程序

1. 微信开发者工具 → 导入 `apps/miniprogram`（`touristappid` 游客模式）。真机联调改用 `local/mp_live`（已 gitignore，真实 AppID 只写在那里）；仓库内 `project.config.json` 保持 `touristappid`，勿把真实 AppID 提交回来（CI 的仓库卫生测试会拦）。
2. 进入页面后点右下角悬浮的「问一问」小图标（不再占 tab 栏）；打开后面板头部「收起」返回体检页。
3. 模拟器：详情 → 本地设置 → 勾「不校验合法域名…」；`config.js` 里 `chatApiBase` 默认 `http://127.0.0.1:8787`（模拟器可用）。
4. 真机预览：手机与 Mac 同一 Wi-Fi，`config.js` 改成 `http://<Mac 局域网 IP>:8787`，服务用 `invest-agent chat-server --host 0.0.0.0` 启动（页面会提示该模式无鉴权、仅可信网络）。同步真机工程（`local/mp_live`，已 gitignore）后重新生成预览码：`/Applications/wechatwebdevtools.app/Contents/MacOS/cli preview --project "$PWD/local/mp_live" --qr-format image --qr-output "$PWD/local/mp_live/preview-qr.png"`。
5. 「截图」按钮调 `wx.chooseMedia({count: 9 - 已有张数})`，可多次追加；缩略图条可逐个移除；识别逐张串行（单张失败不阻塞并提示原因），发送时带 `attachments: [{text}]`。多张识别完成后自动走原生对比表（客户端 `applyChatEvent` 处理 `table` 事件 → `msg.tables`）。
6. 离线时打开入口会显示未连接提示 + 兜底建议问题（只填进输入框，不发起请求）。

### 6.3 Demo C · 终端一次性问答

```bash
.venv/bin/invest-agent chat "R2 理财里安全系数最高的有哪些？列前 3 只，带安全分、渠道和近1年收益。" --data-dir local/live_demo
# [工具] 查四渠道安全系数排名 (get_wealth_ranking) 打印到 stderr；回答流式打印到 stdout
```

**已实测**（v0.5.1，`local/live_demo`，`llama3.1:8b`）：
`POST /api/chat` 流式结果 `start → tool(start: get_wealth_ranking, arguments {risk_level:"R2", limit:"3"}) → tool(done, ok:true) → delta×N → done`，回答列出 3 只 92.0 分产品（中邮理财 灵活·鸿运日开7号A `PWM2401AO007A`、中银理财 ESG优享稳健日开 `ESGYXWJRKA`、农银匠心·灵动7天第4期 `LNYNYJXLDYX74E`），不再出现 `null`，并附「安全系数是按个人规则的评分，不是官方评级」与免责声明。耗时约 1–2 分钟（CPU 推理）。

### 6.4 直接调 API（冒烟）

```bash
curl -s http://127.0.0.1:8787/api/health
curl -s http://127.0.0.1:8787/api/suggestions
curl -sN -X POST http://127.0.0.1:8787/api/chat \
  -H 'Content-Type: application/json' -H 'Accept: text/event-stream' \
  -d '{"message":"R2 理财里安全系数最高的有哪些？列前 3 只","session_id":"smoke1","stream":true}'
curl -s -X POST http://127.0.0.1:8787/api/chat -H 'Content-Type: application/json' \
  -d '{"message":"我的组合有哪些档位缺口？","stream":false}'
curl -s -X DELETE http://127.0.0.1:8787/api/session/smoke1

# 截图 OCR 冒烟（合成截图 18 KB；返回 text + code_hint/held_days/amount_cny）
python3 - <<'PY' > /tmp/shot.json
import base64, json, urllib.request
b64 = base64.b64encode(open("fixtures/screenshot_switch_sample.png", "rb").read()).decode()
req = urllib.request.Request("http://127.0.0.1:8787/api/screenshot",
    data=json.dumps({"image_base64": b64, "filename": "shot.png"}).encode(),
    headers={"Content-Type": "application/json"})
print(json.dumps(json.load(urllib.request.urlopen(req, timeout=60)), ensure_ascii=False))
PY
cat /tmp/shot.json   # {"ok": true, "text": "...", "chars": 159, "truncated": false, "code_hint": "9K90055W", "held_days": 60, "amount_cny": 30000.0}

# 语音转写冒烟（任意 wav/mp3/m4a/webm 音频 ≤8 MB；返回 {ok, text, chars, model}）
python3 - <<'PYEOF' > /tmp/asr.json
import base64, json, urllib.request
b64 = base64.b64encode(open("/tmp/asr_test.wav", "rb").read()).decode()
req = urllib.request.Request("http://127.0.0.1:8787/api/asr",
    data=json.dumps({"audio_base64": b64, "format": "wav"}).encode(),
    headers={"Content-Type": "application/json"})
print(json.dumps(json.load(urllib.request.urlopen(req, timeout=120)), ensure_ascii=False))
PYEOF
cat /tmp/asr.json   # {"ok": true, "text": "我持有9K90055W已经60天要不要换。", "chars": 21, "model": "small"}

# 带 OCR 文本提问（message 可省略，由服务端补默认问题）
curl -s -X POST http://127.0.0.1:8787/api/chat -H 'Content-Type: application/json' \
  -d "{\"message\":\"\",\"attachment_text\":$(python3 -c 'import json;print(json.dumps(json.load(open("/tmp/shot.json"))["text"]))'),\"stream\":false}"

# 多图对比（v0.5.3）：attachments 最多 9 条；文本可直接来自 /api/screenshot 的 text
curl -sN -X POST http://127.0.0.1:8787/api/chat -H 'Content-Type: application/json' \
  -d '{"message":"对比一下这些产品的阶段收益并推荐","stream":true,"attachments":[
        {"text":"产品名称 稳利恒盈6号X款 9个月A\n产品代码 2301222149\n持有天数 60 天"},
        {"text":"产品名称 稳添利周盈74号G\n产品代码 2301252832"},
        {"text":"产品名称 稳利恒盈6号H款 9个月A\n产品代码 2301222309"}]}'
# 预期事件：start → tool(start: compare_holdings) → tool(done, ok:true) → table(kind=return_compare) → delta×N → done(tables:[…])
```

---

## 7. 测试

```bash
# 全量：201 tests（含 node:test 子进程；无 node 时对应 3 个用例 skip）
TMPDIR=$(mktemp -d) .venv/bin/python -m pytest -q

# 只跑对话相关
.venv/bin/python -m pytest -q tests/test_chat.py tests/test_tables.py tests/test_compare.py tests/test_mcp.py tests/test_miniprogram_chat.py
node --test tests/js/chat_utils.test.mjs
```

| 测试文件 | 覆盖 |
|---|---|
| `tests/test_chat.py`（67） | 原 25 项 + 截图 + 心跳 + 观测 + 多图与表格（v0.5.3）+ **v0.5.4 稳健性**（裸工具 JSON → `bad_reply`、管道表 → `markdown`、`seq` 连续、`turn_id`+`since` 续传、`TurnJob` 断开后跑完）+ **v0.5.5**：换仓工具结果 → `advice` 表且正文竖线拼行被剥、`advice` 兜底文案、`RESULT_FORWARD_TOOLS` 转发、`/api/asr` 成功 / 参数校验 / 错误映射（`too_large`/`too_short`/`no_speech`/`asr_unavailable`/`timeout`/`asr_failed`）、`/api/health` 的 `voice_input`/`asr_model`/`voice_max_bytes`、`asr.py` 辅助函数、Web 模板语音与替代候选表接线 + **v0.5.6**：纯文本伪工具调用（`invest---screen_products(bucket="R2", limit=10)` / `compare_holdings(...)`）→ `bad_reply` 且不写历史 |
| `tests/test_tables.py`（11） | `fmt_pct`；`build_compare_table` 行/列/脚注/缺失 `—`/`need_confirm`/空输入；`held_days_by_code` 逐图覆盖；`trim_reply_for_table` 项目符号清理与截断；`strip_pipe_tables`；`extract_markdown_tables`（缺口/候选两表、无外框管道、短行补 `—`、标题提取）；**v0.5.5**：`annualized_pct`（优先近 1 年、否则 3/6/1 月复利折算、绝不读 `latest_nav`）、`build_advice_table` 每候选一行 + 年化列 + 无净值脚注 + 空 alternatives 跳过、`get_holding_advice` 的 `items[]` 兼容 |
| `tests/test_compare.py`（6） | 份额基础名/字母辅助函数；`match_xingyin_row`（精确/份额字母不猜/基础名+份额）；`compare_holdings` 浦发→兴银映射与未匹配/未收录；逗号字符串与去重；7B 风格参数容错（方括号串/JSON 数组/整数列表/字典列表）；`advise_holding` 浦发回退与缺失报错 |
| `tests/test_mcp.py`（15） | 原 6 工具 + `get_holding_advice` 过滤与空结果 + `get_wealth_ranking` 的 top/limit 边界/`ignored_filters`/`by_tenor`/channel `boards`/tenor `sections`/无 ranking 报错/无 advice 报错/去空字段 |
| `tests/test_miniprogram_chat.py`（3） | 用 `node --test` 跑 JS 单测；检查 WXML/JS/WXSS：悬浮 `chat-fab`/`openChat`（无 `data-tab="chat"`）、`chatAttachments`、`ocrOneFile`/`appendAttachments`、`normalizeTableEvent`/`cmp-table`、`/api/screenshot`、`enableChunked`；**v0.5.5**：语音接线（`startVoice`/`moveVoice`/`endVoice`/`cancelVoice`/`finishVoiceTap`、`getRecorderManager`、`/api/asr`、`audio_base64`、`appendVoiceText`、`chatRecording`/`chatAsrBusy`/`chatVoiceReady`/`voiceHandsfree`/`voiceCancelArmed`、`.voice-bar` 样式）；`node --check` 4 个 JS 文件 |
| `tests/js/chat_utils.test.mjs`（19 node:test 子用例） | 原 11 项 + 多附件 `buildChatPayload`（`attachments: [{text}]`）、`appendAttachments`/`attachmentsSummary`/`MAX_ATTACHMENTS`、`applyChatEvent` 的 `table` 事件归一化 + v0.5.4：`newTurnId`/`isRetryText`、`error` 标记 `retryable` 且 `done` 清除、`kind=markdown` 表格的 `nameLabel` 与中性色 + v0.5.5：`appendVoiceText`（去空白 / 去重 / 空格拼接）+ v0.5.6：`bad_reply` 清空已流式残片、其它错误保留残片 |
| `tests/test_repo_hygiene.py` | 仓库卫生（无真实 AppID 等）+ **v0.5.5** `test_docs_and_design_sync_with_current_version`：版本号一致、CHANGELOG 当前版本、03 文档含当前版本、8 个设计资产存在、`server.py` 所有 `/api/...` 路由与 `features` 标志均出现在文档与 `chat-architecture.svg`、PR 模板含设计图文件名 |

无头浏览器检查（可选，开发机，v0.5.3 已实测）：Playwright Chromium 打开 `http://127.0.0.1:8787/`（390px 视口，mock `/api/screenshot` 与 `/api/chat` 回放真实 e2e 的 `table` 事件）→ 悬浮 `#chatFab` 可见、点击打开后隐藏、多图缩略条 3/9 可移除再补回、请求带 3 条 `attachments`、`.cmp-card` 3 组 5 列无横向溢出、`#chatBack` 回到体检且悬浮图标恢复、无 console/page 报错（截图在本地 `.tmp/shots/web_*.png`，不入库）。

---

## 8. 边界、已知限制与后续

**边界（必须保留）**

- 回答只来自本地快照 + 只读工具；快照过期或缺失时，`/api/health` 的 `snapshot.ready` 为 false，提示词要求模型不得编造数据。
- 所有排名类回答必须带「安全系数按个人规则评分，不是官方评级」；所有回答带固定免责声明。
- 不记录、不上传对话内容：问题与回答原文不落盘、不外发；仅**本地指标**（耗时/工具/Token/状态码等元数据，无原文）写 `logs/chat_turns.jsonl` 供 `/metrics` 面板查看。除本机 Ollama 外无外部调用。
- `chat-server` 无鉴权，**只监听 127.0.0.1**；`--host 0.0.0.0` 仅限可信局域网且页面/README 有警示。

**已知限制**

- 7B 模型在 CPU 上慢（30–110 s），且偶发不稳定；换 `--model qwen2.5:7b-instruct` 可对比（未做系统评测）。模型名以 `agent.yaml` 的 `llm.model` 为准，`--model` 覆盖。
- 上下文窗口（v0.5.6）：默认模型 `llama3.1:8b-16k` 是 `llama3.1:8b` 的 16k `num_ctx` 派生模型（`config/Modelfile.llama3.1-16k`，GPU 常驻 ≈ 6.9 GB）；若换回默认 `num_ctx=4096` 的模型，多截图 / 长历史会被 Ollama 静默截断（`server.log` 的 `truncating input prompt`），表现为只回一行伪工具调用或答非所问。`--model qwen2.5:7b-instruct` 等其它模型需自行确认其上下文 ≥ 16k（或同样派生）。仓库不提供模型权重；`agent.yaml` 每轮读取，改模型名无需重启 `chat-server`。
- 工具调用对齐是启发式提示词，没有 function-calling 强约束；换更强模型效果应更好。
- 会话与并发都是进程内内存/单锁：不支持多 worker（`--workers 1`），重启即失忆。
- 单轮 500 字、历史 6 轮为经验值，未做长度自适应。
- 小程序真机需要同局域网 + 明文 HTTP，微信正式环境要求 HTTPS 域名（本期不做）。
- 撤回/中断（客户端断开）：v0.5.4 起流式回合在后台继续跑完并缓存（`TurnRegistry`，12 轮 / 300 s），客户端用 `turn_id` + `since` 续传不会重跑模型；仍没有「停止生成」按钮（刷新即断，重新提问会等锁释放；后台任务超过 TTL 或服务重启后缓存丢失，重试会重新生成）。
- 截图 OCR 仅 macOS（Vision 框架）；非 macOS 返回 `ocr_unavailable`，可用文字输入。截图回显为只读摘要卡（可移除，不可在卡片内改字）。
- 多图对比（v0.5.3）：最多 9 张 / 单张 1500 字 / 合计 9000 字；`compare_holdings` 一次最多 8 个产品；`held_days` 为单值参数（逐图持有天数仅用于表格展示）；浦发代销仅当 `product_name` 与兴银官网 `short_name` 同款（份额字母一致）时才有 1/3/6/12 月收益，其余只显示「—」与口径脚注；对比表仅在 `compare_holdings` 成功返回时渲染，7B 偶尔把推荐候选个数说错（表格数字不受影响）；有表格时正文任何含 `|` 的行都按竖线表行剥掉（`strip_rows=true`），若模型用 `|` 写别的也会被误删（有表格场景可接受）。
- 语音输入（v0.5.5）：只做「按住说话 → 本机 faster-whisper 转文字 → 填输入框可编辑」，不自动发送、不做语音回复（TTS）；依赖可选包 `.[voice]` 与本地模型 `local/asr_models/whisper-small`（≈484 MB，gitignored），未安装时 `/api/health.features.voice_input=false` 且端点 503 `asr_unavailable`；单段 ≤60 s / ≤8 MB；CPU int8 实测 4–5 s/句（含首次模型加载，模型常驻内存后续更快），中文金融专有名词（产品代码）可能写成 `9K90055W` 这类近似串，转写完可在输入框直接改；音频只在本机临时文件读取后即删、不上传云端。
- 观测：单进程内存 + 每 data-dir 一个 JSONL，环形 500 条；不支持多 worker 聚合、无外部存储/告警；真实手机切后台/锁屏时 iOS 仍会断开请求，但 v0.5.4 起后台继续生成并记录真实状态（`done`），前端自动重连续传。

**后续（P1 剩余 / P2，按优先级）**

1. 评测集：20 条真实问题 + 期望工具/关键字段，做离线回归（先固定 fake 事件，再跑真模型 smoke）。
2. 「停止生成」按钮 + 可取消（前端 `AbortController` / `RequestTask.abort`）。
3. 流式输出节流（当前逐 token 推，低端机可合并 50ms 批量）。
4. 会话持久化（可选本地 SQLite，仍不上传）与多模型切换 UI。
5. 其余 U4/U5（简报、新标的初筛）按原提案节奏进入后续版本。

---

## 9. Review 入口

- 设计/清单：本文件第 1–5 节
- 设计图与 UX mock：`docs/design/`（`chat-architecture.{svg,png}`、`chat-user-flow.{svg,png}`、`chat-ux-mock.html` + `chat-ux-{mock,web,mp}.png`）
- 后端：`src/invest_agent/chat/{engine,msagent,server,intake,asr,telemetry,tables}.py`、`src/invest_agent/data/shelf_match.py`、`src/invest_agent/core/resolver.py`、`src/invest_agent/cli.py`、`src/invest_agent/mcp_server.py`、`agent.yaml`
- 前端：`apps/web/template.html`（及重生成的 `apps/web/index.html`）、`apps/web/metrics.html`（观测面板）、`apps/miniprogram/{config.js,utils/chat.js,pages/index/index.{js,wxml,wxss}}`
- 测试：`tests/test_chat.py`、`tests/test_tables.py`、`tests/test_compare.py`、`tests/test_mcp.py`、`tests/test_miniprogram_chat.py`、`tests/test_repo_hygiene.py`、`tests/js/chat_utils.test.mjs`
- CI：`.github/workflows/ci.yml`（随 PR #2 进 main）；PR 模板：`.github/PULL_REQUEST_TEMPLATE.md`（含文档 / 设计图同步 checklist）
- 一句话运行：`.venv/bin/invest-agent chat-server --data-dir local/live_demo` → `http://127.0.0.1:8787/`（观测页 `/metrics`）

> PR #2 已 merge；PR #3（`p1/obs → main`：SSE 心跳 + 观测面板）、PR #4（`fix/secret-scan-appid`：脱敏真实 AppID + CI 卫生测试）、PR #5（`feat/p1.1-multi-compare → main`：多图 / 原生对比表 / 浦发同款匹配 / 悬浮入口 / 换仓替代候选表 / 按住语音输入 / 文档同步守卫 / 16k 上下文与伪工具调用拦截；分支内含 #4 的合并提交；依赖 #3 的心跳与观测代码）见 GitHub。
