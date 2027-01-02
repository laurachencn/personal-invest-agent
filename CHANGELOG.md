# Changelog

## [0.5.6] - 2027-01-02

### Fixed
- **多截图提问只回一行工具调用文本**（现场：3 张产品截图 + 「按最近 3-6 个月年化收益排序」，助手回复 ```` ``` invest---screen_products(bucket="R2", limit=10) ``` ````，没有调用 `compare_holdings`，也没有正文）：
  - 根因：Ollama 默认 `num_ctx=4096`，而本轮请求（系统提示 + 10 个工具 schema + 3 张截图 OCR + 历史）≈ 4660 tokens；Ollama 静默截断输入（`~/.ollama/logs/server.log`：`truncating input prompt limit=2050 prompt=4660 keep=4 new=2050`，`ollama server` 以 `-c 4096` 启动），模型丢失系统提示 / 工具模板，只吐出 17 tokens 的纯文本伪调用，这一个回合只有 1 次 LLM 调用、没有真正的工具事件。
  - 新增 `config/Modelfile.llama3.1-16k`（`FROM llama3.1:8b` + `PARAMETER num_ctx 16384`）；`ollama create llama3.1:8b-16k -f config/Modelfile.llama3.1-16k` 后 `agent.yaml` 默认改用 `llama3.1:8b-16k`（`ollama ps` 确认 `CONTEXT 16384`，GPU 常驻 ≈ 6.9 GB）。`agent.yaml` 每轮读取，改配置无需重启 `chat-server`。
  - `chat/engine.py:looks_like_tool_call_only` 扩展：除裸工具 JSON 外，也识别**纯文本伪工具调用**（`invest---screen_products(bucket="R2", limit=10)`、`compare_holdings(products=[...])`，带不带代码围栏均可，仅限已知工具名）→ 统一 `bad_reply` 可重试错误，不写入会话历史。
  - Web（`apps/web/template.html`）与小程序（`utils/chat.js`）：收到 `bad_reply` 时丢弃已流式显示的伪调用残片，只保留「⚠ 提示 + 重试」；其它错误码仍保留已生成的半截文本。
- 同步：`docs/03-CHAT-AGENT.md`（v0.5.6，新增 5.8 根因与修复、6.0 模型创建命令、测试数）、`README.md`、`docs/design/chat-architecture.svg` + 导出 PNG（默认模型与版本标签）；测试：全量 **201 passed**（`test_chat.py` 67、`js/chat_utils.test.mjs` 19）。

## [0.5.5] - 2027-01-02

### Added
- **换仓替代候选原生表（`table(kind: "advice")`）**：`advise_holding` / `get_holding_advice` 成功结果不再由 7B 用竖线拼行输出，而由 `chat/tables.py:build_advice_table` 原生渲染——**每个替代候选一行**（产品（名称 + 代码）/ 年化收益率 / 期限 / 申购状态）。年化收益率由 `annualized_pct` 计算：优先 `ret_12m`，缺失时取最长可用窗口 `ret_6m / ret_3m / ret_1m` 以 `(1 + r/100)^(12/months) - 1` 复利折算；**绝不使用 `latest_nav`（单位净值）**。脚注写明口径与「不含净值」。`msagent.RESULT_FORWARD_TOOLS` 加入两个换仓工具，`engine.TABLE_BUILDERS` 按工具名路由构表（`compare_holdings→return_compare`、两个换仓工具→`advice`）；无正文时兜底文案为「换仓候选见下方列表（数据来自本地工具，仅作个人研究记录，不构成投资建议）。」
- **按住语音输入（两端，v0.5.5）**：输入区麦克风按钮**按住说话 → 松手转文字**（上滑取消 · 快速轻点切免提 · 60 s 上限 · 权限被拒引导），音频 base64 上传新端点 `POST /api/asr`（≤8 MB，wav/mp3/m4a/webm/ogg…）→ 本机 `faster-whisper`（ctranslate2 CPU int8，模型 `local/asr_models/whisper-small`，gitignored）转写 → 文本**追加到输入框**（可编辑、不自动发送）。Web 用 `MediaRecorder`，小程序用 `wx.getRecorderManager()`（mp3 16 kHz 单声道）。新增 `chat/asr.py`（`transcribe_audio_bytes` / `_decode_audio_f32` PyAV 自行解码为 16 kHz mono float32 以兼容 `av 19.2`、`ZH_PROMPT` 中文金融先验、`asr_available/asr_model_name`），可选依赖 `[project.optional-dependencies].voice = ["faster-whisper>=1.1"]`。`/api/health` 新增 `features.voice_input`、`features.asr_model`、`limits.voice_max_bytes`；错误码 `too_short`(400) / `no_speech`(422) / `asr_unavailable`(503) / `asr_failed`(502) / `timeout`(504)。实测：`say -v Tingting` 合成中文 wav（178 KB）→「我持有9K90055W已经60天要不要换。」，含模型加载 ≈ 4.4 s。
- **提示词去竖线 / 去净值**（`agent.yaml` 规则 0 / 2 / 5 / 6 / 7）：全局禁止用 `|` 拼字段、禁止输出单位净值；收益只写年化收益率；替代候选由系统表格展示，正文不逐项罗列；`strip_pipe_tables(strip_rows=True)` 兜底剥掉正文含 `|` 的行。
- **文档 / 设计图同步守卫 + PR 模板**：`tests/test_repo_hygiene.py:test_docs_and_design_sync_with_current_version` 校验 `pyproject` 与 `__version__` 一致、CHANGELOG 含当前版本、`docs/03-CHAT-AGENT.md` 含当前版本、8 个设计资产存在、`server.py` 所有 `/api/...` 路由与 `features` 标志均出现在文档与 `chat-architecture.svg`、PR 模板列出设计图文件名；新增 `.github/PULL_REQUEST_TEMPLATE.md`（变更内容 / 功能清单 / 文档与设计图同步 checklist / 测试 / 边界与风险）。
- **ms-agent voice 能力调研（结论写入 `docs/03-CHAT-AGENT.md` 5.7）**：ms-agent 1.7.x 仅提供 TTS 工具 `ms_agent.tools.audio_generator`（`AudioGenerator` / `EdgeTTSGenerator.generate_audio(text)`，需 `edge-tts` 包并访问微软云端，默认 `zh-CN-YunjianNeural`），**没有 ASR / voice agent / 实时语音**；故语音输入自建本机 ASR，不引入云端；后续若要语音播报回答可接入 `AudioGenerator`（需单独开关与明示）。
- **设计图 / mock 更新到 v0.5.5**：`chat-architecture.svg`（+ `POST /api/asr`、faster-whisper、`advice` 表、10 个 MCP 工具）、`chat-user-flow.svg`（语音路径改为已实现 + 6 类降级卡含语音失败）、`chat-ux-mock.html`（状态 3 / 小程序 E 语音改为已实现、替代候选按年化收益率、决策 01 更新）及全部导出 PNG 重新生成。

### Changed
- 版本号 0.5.5；`pyproject.toml` 新增可选依赖 `voice = ["faster-whisper>=1.1"]`。
- `apps/web/template.html`：新增 `.chat-mic-btn` / `.voice-bar`（录音 / 识别中 / 取消 状态条）；`apps/miniprogram/pages/index/*`：输入行新增「语音」按住按钮与 `.voice-bar`，`sendChat` / `clearChat` 在录制或识别中禁用 / 取消；`utils/chat.js` 新增 `appendVoiceText`。
- 测试：全量 **200 passed**（新增 `tests/test_tables.py` 3 个、`tests/test_chat.py` 8 个、`tests/test_repo_hygiene.py` 1 个、`tests/js/chat_utils.test.mjs` 1 个；`tests/test_miniprogram_chat.py` 断言语音接线）。

### Fixed
- 换仓回答里替代候选被 7B 拼成一行（`名称 | 挡位 | 期限档 | 1M | 3M | 6M | 12M | 状态 | 管理/销售/赎回费`）且夹带 `latest_nav` → 原生表每个候选一行、只显示年化收益率。
- `faster-whisper 1.2.1` 内置解码器与 `av 19.2` 不兼容（`open() got an unexpected keyword argument 'metadata_errors'`）→ 改用自写 PyAV 解码（`AudioFifo` + `AudioResampler`）后把 numpy 波形传给 `model.transcribe`。
- 国内直连 HuggingFace 无法下载 whisper 模型 → 支持本地目录优先加载（`local/asr_models/whisper-{model}`，`INVEST_ASR_MODEL` / `INVEST_ASR_MODEL_DIR` 可换），缺失时才回退 `hf-mirror`。

## [0.5.4] - 2027-01-02

### Added
- **可续传回合（resumable turns）**：`POST /api/chat` 流式请求新增 `turn_id` 与 `since`（上次收到的最大 `seq`）。服务端把一轮生成放进后台任务、与 HTTP 连接解耦，事件序列带连续 `seq` 缓存在内存（`TurnRegistry`，12 轮 / TTL 300 s）；移动端断线后用同一 `turn_id` + `since` 重连，只补发缺失事件，**不重跑模型**。所有 SSE 事件新增 `seq` 字段；`/api/health.features.resumable_turns`。
- **两端自动重连 + 手动重试**：小程序与网页在传输中断时自动重连 3 次（500 / 1500 / 3000 ms 退避，沿用同一 `turn_id` + `since`）；重连仍失败则在错误气泡显示「重试」按钮（`/api/chat` 仍可用原 payload 续传），输入框单独发送「重试 / 再试一次 / retry」也会映射为重发上一轮（含截图），不再把「重试」两个字交给模型。
- **非对比回答的管道表 → 原生表格**：`chat/tables.py:extract_markdown_tables` 从正文提取 Markdown 管道表（如 `get_gaps` 的缺口表/候选表），转为 `{"type":"table","kind":"markdown",...}` 事件（首列取表头标签，`nameLabel`；数值不套用红绿涨跌色），并从正文剥离；两端渲染器支持通用列数与无 role 行。
- 新增 `features.resumable_turns`；`engine.looks_like_tool_call_only` 检测整条回复为裸工具调用 JSON；`utils/chat.js` 新增 `newTurnId` / `isRetryText`，`applyChatEvent` 错误事件标记 `retryable`。

### Fixed
- **真机「连接被中断（request:fail interrupted）」丢结果**：此前连接一断服务端就把整轮生成取消（遥测 `status: cancelled`、`tables: 0`），用户重试要重新等 60–90 s。现在断线不影响后台继续生成，重连即取回进度与最终表格；遥测记录的是真实完成状态而非 `cancelled`。
- **裸工具调用 JSON 泄漏**：7B 在无上下文短消息（如单独输入「重试」）时会输出 `{"name": "get_gaps", "parameters": {}}` 当作回答并写入会话历史，污染后续对话。现在服务端识别后返回可重试错误 `bad_reply`（提示把问题问具体），不写入历史；前端错误气泡提供「重试」按钮。
- **18:02 真机截图中的原始竖线表**：`get_gaps` 等非 `compare_holdings` 回答不再显示 `| --- |` 文本，而是原生表格卡。
- 版本号 0.5.4；测试：全量 188 passed（新增 `tests/test_tables.py` 2 个、`tests/test_chat.py` 6 个、`tests/js/chat_utils.test.mjs` 3 个）。

## [0.5.3] - 2027-01-02

### Added
- **多图截图上传（最多 9 张）**：`POST /api/chat` 新增 `attachments: [{text}]`（兼容旧 `attachment_text`；单张 ≤1500 字、合计 ≤9000 字，超限 400）。`engine.compose_user_message` 生成 `[图 i/N]` 分块 + `[OCR 结构化字段] product_codes=a,b…；attachment_count=N`；`held_days` / `amount_cny` 仅在**所有图都给同一值**时才进全局字段，避免把某一张图的持有天数套到全部产品。`/api/health` 新增 `limits.max_attachments`、`limits.max_total_attachment_chars`、`features.multi_screenshot`、`features.native_tables`。
- **原生阶段收益对比表**：新增 MCP 工具 `compare_holdings(products, held_days?, amount_cny?, limit=3)`（一次对比 1–8 个产品，输出 1/3/6/12 月收益、同类分位、推荐候选；**只比较用户本次提供的产品，不读取也不假设用户实际持仓**；`scope_note` 明示）。chat server 在 `tool done` 转发白名单工具结果，`chat/tables.py:build_compare_table` 生成 `{"type":"table","kind":"return_compare","id":"t1","columns":[{产品,1个月,3个月,6个月,12个月}],"groups":[…]}` SSE 事件（流式）与 `done.tables`（非流式），回复正文剥掉竖线表并收敛为 ≤320 字短结论（有表时）。金额/百分比格式化、缺失显示「—」、正红负绿、免责声明「对比仅基于你本次提供的产品，不代表你的实际持仓」。
- **浦发代销 → 兴银官网同款份额匹配**：`data/shelf_match.py` 用 `short_name` 精确 / 去括号 / 基础名+份额字母（份额字母必须一致，不静默回退）把浦发代销代码映射到兴银官网同款份额，从而补齐 1/3/6/12 月阶段收益与同类候选；浦发页面披露的单一收益口径（`rate_value/rate_basis`）仅作脚注（「口径不同，未并入对比」）。`advise_holding` 同步支持浦发代码；未匹配同款时显式说明缺阶段收益，不编造数字。
- **小程序**：多图选择（`wx.chooseMedia` 可多次追加、上限 9）、横向缩略图条（可移除）、逐张串行 OCR（单张失败不阻塞）、`utils/chat.js` 新增 `normalizeTableEvent` / `appendAttachments` / `attachmentsSummary` / `MAX_ATTACHMENTS`；WXML flex 行原生表格卡（`cmp-table`，窄屏压缩列宽不横向滚动）；**「问一问」从 tab 栏移出，改为右下角固定悬浮小图标**（打开后头部「收起」返回）。
- **Web**：`<input multiple>` + 多图缩略条（可移除）、`renderChatTable` 纯 DOM 渲染 `table` 事件；**移除顶部「问一问」tab，改为右下角悬浮入口**（`#chatFab`），面板头部「收起」；390px 窄屏下表格压缩列宽自适应。
- **小模型参数容错**：`compare_holdings` 的 `products` 改为宽松类型（`Any`）+ `_coerce_product_list`，接受字符串、逗号/顿号/换行分隔、JSON 数组串、带方括号的字符串、整数列表（7B 会把 `2301222149` 当 JSON number 传）、字典列表；MCP 工具结果被 ms-agent 参数校验拒绝时（`execute tool call error…`）不再误判为成功，前端工具 chip 显示失败。
- 观测：`TurnRecord` 新增 `attachment_count`、`tables`；`instrument_turn` 统计 `table` 事件数。
- 测试：全量 **180 passed**；新增 `tests/test_tables.py`（表格构建 / 逐图持有天数覆盖 / 正文收敛 / 竖线表剥离）、`tests/test_compare.py`（份额匹配、浦发代销对比、参数容错、去重）、`tests/test_chat.py` 多图与 table 事件用例；`tests/js/chat_utils.test.mjs` 14 个用例。

### Fixed
- 多图对比时 7B 曾把 3 张图的 `held_days` 全按第一张的 60 天展示 → 表格改用每张图自身 OCR 的 `held_days`（`_attachment_held_days` + `held_days_by_code`）。
- 7B 在正文输出大段字段罗列（含 `管理费: null`）与竖线表 → 有原生表格时服务端剥表并把正文收敛为短结论。

## [0.5.2] - 2027-01-02

### Added
- **SSE 心跳（修真机 `request:fail interrupted`）**：`server.py` `stream_with_heartbeat` 以「生产者任务 + 队列 + 5 s 超时」在模型静默期向流里插入 `: ping\n\n` 注释帧（`HEARTBEAT_S = 5.0`，`/api/health.features.sse_heartbeat_s` 可查）。事件契约不变（`data:` 帧不变），网页与小程序解析器只取 `data:` 行、自动忽略注释。实测：Mac 侧同请求 `start` 0.05 s → `tool get_gaps` 11.7 s → 首个 delta 53.6 s（静默 41.9 s），iOS 微信在该静默窗口掐断连接；加心跳后静默期每 5 s 收到 ping、整轮正常结束（52.5 s）。
- **本地观测面板**：`src/invest_agent/chat/telemetry.py`（`TurnRecord`、`Telemetry`，进程内环形 500 条 + 追加 `<data_dir>/logs/chat_turns.jsonl`，重启回填；`instrument_turn` 包一层事件流）。每轮记录 `status(done|error|cancelled)`、`error_code`、`elapsed_ms`、`first_event_ms`、`first_token_ms`、`tool_calls[{name,ok,ms}]`、`reply_chars`、`prompt/completion_tokens`、`model`、`stream`、`message_chars`、`has_attachment`；**不保存问题与回答原文**；客户端断开记 `cancelled`。
- 接口：`GET /api/metrics?limit=40` → `{ok, summary{turns,latency_ms(p50/p90/p95/max),first_token_ms,tools{by_name},errors,tokens,reply_chars,models,timeline(30×60s)}, records[]}`；`GET /metrics` → `apps/web/metrics.html` 观测面板（6 张 KPI 卡、30 桶柱状图、错误码分布、模型 chips、工具成功率、最近 40 轮表；3 s 自刷新、隐藏暂停）。
- `done` 事件与非流式响应新增 `usage: {prompt_tokens, completion_tokens}`：`msagent.py` event sink 转发 ms-agent `turn_completed` 的 `UsageInfo`，`engine.turn` 跨 LLM 步累加（实测 `5738/439`，Ollama 流式下非零）。
- 研究台「问一问」底部新增「服务观测 →」入口（`file://` 下同样指向 `http://127.0.0.1:8787/metrics`）；`docs/design/metrics-dashboard.png` 截图。
- 小程序断线文案：`networkHint` 区分 `interrupted/timeout`（「连接被中断：模型可能还在生成，请保持前台与屏幕常亮后重试」）与真正连不上；两端口头提示改为「30–120 秒，期间每 5 秒发心跳」。
- 测试：全量 **157 passed**（`tests/test_chat.py` 43 = 原 36 + 心跳 2 + usage 1 + 观测/metrics 4；其余不变）。

### Fixed
- `create_app` 新增参数曾与路由函数 `metrics_page` 同名导致 `/metrics` 抛 `'PosixPath' object is not callable`（与 P1 的 `web_index` 同类问题）→ 参数改名 `metrics_html`，补回归测试。

## [0.5.1] - 2027-01-02

### Added
- **U-C1 截图摄入（问一问）**：`POST /api/screenshot`（body `{image_base64, filename?}`）→ `src/invest_agent/chat/intake.py`：base64/后缀校验（png/jpg/jpeg/bmp/heic/tif，≤4 MB，413 `too_large`）、写私有临时文件 → 本地 macOS Vision OCR（与 `advise` 同一 `ocr.py`/`tools/ocr.swift`）→ `finally` 立即删除临时文件（不落盘、不上传、不进模型）→ 截断 1500 字并返回 `text/chars/truncated/held_days/amount_cny/code_hint`；非 macOS/OCR 失败 503 `ocr_unavailable`，空文本 422 `no_text`，OCR 超时 90 s 504。
- `POST /api/chat` 新增可选 `attachment_text`（≤1500 字，400 校验）：`message` 可省略，自动补默认提问并附 `[用户上传了产品截图，以下为本地 OCR 识别文本（可能有识别误差）]`；能从 OCR 解析出代码/持有天数/金额时追加 `[OCR 结构化字段] product_code=…；held_days=…；amount_cny=…`。`/api/health` 新增 `limits.max_attachment_chars`、`features.screenshot_ocr`、`features.screenshot_max_bytes`。
- Web「问一问」：输入框左侧「截图」按钮 + 附件摘要卡（缩略图、文件名、`9K90055W · 持有 60 天 · ¥30000 · 识别 159 字`、OCR 前 42 字、移除）；发送时带 `attachment_text`；OCR 不可用/失败内联提示。
- 小程序「问一问」：`wx.chooseMedia` 选图 → `wx.getFileSystemManager().readFile(base64)` → `/api/screenshot` → 附件摘要卡（可移除）；`utils/chat.js` 新增 `buildChatPayload`（仅在有附件时带 `attachment_text`）与 `screenshotSummary`。
- `agent.yaml` 提示词：纯文本输出约束（禁 Markdown 表格/标题/加粗）；规则 8 强化为必须直接调用 `advise_holding(product=product_code, held_days=held_days, amount_cny=amount_cny)` 并先写「识别到：产品名(代码)｜持有 N 天｜金额」；规则 9 工具返回 `error`/空结果时照实说明、不得保留模板占位符。
- `mcp_server.advise_holding`：live data-dir 只有 `snapshot.json` 无 `wealth_xingyin.csv` 时，回退读仓库 `local/wealth_xingyin.csv`（仅 `meta.mode == "live"`）；非 live 仍回退合成样例。
- 设计图与 UX mock（`docs/design/`）：`chat-architecture.{svg,png}`（架构 + 数据流）、`chat-user-flow.{svg,png}`（用户流程）、`chat-ux-mock.html`（Web 三态 + 小程序四屏 + 状态 E 语音 P1.1 设计稿 + 设计决策）及导出 `chat-ux-{mock,web,mp}.png`。
- 测试：全量 **150 passed**（`tests/test_chat.py` 36 = 原 25 + 截图/附件 11；`tests/js/chat_utils.test.mjs` 11 node:test 子用例）；无头浏览器与真实模型截图端到端已实测（见 `docs/03-CHAT-AGENT.md` 第 5.4 / 6.3 节）。

### Fixed
- 截图附件在提问气泡中的 chip 对比度不足（白字+半透明底在浅底日志区不可读）→ 改为 `--accent-soft` 底 + 主色文字 + 边框。

## [0.5.0] - 2027-01-02

### Added
- **P1「问一问」对话 Agent（Web + 小程序 + 本地服务）**，规格/清单/wire protocol 见 `docs/03-CHAT-AGENT.md`。
- `src/invest_agent/chat/`：`engine.py`（框架无关：`SessionStore` 内存会话 ≤64 × 6 轮、150 s 超时、事件归一化、错误归类 `bad_request|timeout|upstream|empty|busy`、快照感知建议问题）；`msagent.py`（进程内 `AgentLoader.build` + 自定义 event sink，把 ms-agent 事件转成 `tool/delta/error`；关闭 `session_log`/`compaction`；`tools.invest.args` 追加 `--data-dir` 透传数据目录）；`server.py`（Starlette + uvicorn；`GET /`、`/api/health`、`/api/suggestions`、`POST /api/chat`（SSE 或非流式 JSON）、`DELETE /api/session/{id}`；CORS `*`；全局 `asyncio.Lock` 串行，等锁 45 s 超时 503；`/` 优先返回 `<data_dir>/index.html`）。
- CLI：`invest-agent chat <query> [--model] [--data-dir]`（终端一次性、工具日志到 stderr、流式 stdout）；`invest-agent chat-server [--host 127.0.0.1] [--port 8787] [--model] [--data-dir]`。
- MCP 新工具（共 9 个只读工具）：
  - `get_holding_advice(product="")`：按代码/名称过滤 `advice.items`（前 5），返回动作、理由、同类分位、替代品与免责声明；无匹配给 `skipped` + `hint`。
  - `get_wealth_ranking(risk_level?, tenor?, channel?, limit=3)`：四渠道安全系数排名；输入归一化（R1..R5 / 8 个期限桶 / 渠道别名，未知过滤条件忽略并记 `ignored_filters`）；输出按过滤条件裁剪（始终 `top`；给 channel → `boards`；给 tenor → `sections`；无过滤 → `by_tenor`）；条目去掉 `None`/空字段。
- `agent.yaml` 提示词重写：9 工具清单、排名/换仓规则（「只传用户明确说的过滤条件」、列 `top`、≤220 字、每项一行、无收益写「无收益披露」不写 null）、「安全系数按个人规则评分，不是官方评级」、`max_chat_round: 8`。
- Web「问一问」tab（`apps/web/template.html` → `apps/web/index.html`）：fetch + ReadableStream 解析 SSE、工具 chip（含失败态）、建议 chips、流式追加、清空会话（DELETE）、未连接提示；页头阶段标识 P0→P1。
- 小程序「问一问」tab：`apps/miniprogram/config.js`（`chatApiBase` 默认 `http://127.0.0.1:8787`）；`utils/chat.js` 纯函数（`newSessionId`、增量 UTF-8 `createUtf8Decoder`、`parseSseBuffer`、`applyChatEvent` 不可变状态更新）；`pages/index/index.*`（第 6 个 tab，`wx.request enableChunked` + `onChunkReceived`，tab 横滑，输入 ≤500 字，错误/离线提示，清空会话）。
- 测试（全量 **139 passed**）：`tests/test_chat.py`（25：引擎/会话/校验/SSE 服务/错误映射/根页面）、`tests/test_mcp.py`（15：含排名与换仓建议工具及边界）、`tests/test_miniprogram_chat.py`（3：node --test + 模板/绑定静态检查 + `node --check`）、`tests/js/chat_utils.test.mjs`（9 node:test 子用例）。
- CI workflow `.github/workflows/ci.yml` 随 `p1/chat` 分支（pytest + `invest-agent demo` smoke；待 review 后随第二个 PR 进 main）。

### Fixed
- 7B 模型调用 `get_wealth_ranking` 时乱传未知过滤条件/要全量数据导致超时或答非所问：输入归一化 + 忽略未知条件 + 输出裁剪。
- 模型输出中出现「近1年收益 null」：`_rank_item` 去空字段 + 提示词要求「无收益披露」。
- ms-agent 持久化记忆把旧回答注入新会话（曾复现快照中不存在的 92.5 分）：chat 路径关闭 `session_log`/`compaction`。
- `GET /` 因 handler 名与参数同名（`web_index` Path 被当 endpoint）返回 500：改名 `index_page` 并新增回归测试。

## [0.4.0] - 2027-01-02

### Added
- 中银理财官网公开个人产品货架适配器（`data/bocwm.py`）：`POST https://www.bocwm.cn/webApi/cms/product/queryStaticProducts`，在售 `productClass=[3,4]` 共 2,197 条（R1 818 / R2 1,287 / R3 90 / R4 2）；接口每页固定 10 条，无登录/无签名；币种与产品类型通过接口 `currency` / `productTypeName` 过滤分页回填（CNY 1,991 / 美元 152 / 其他 54；固定收益类 1,413 / 混合类 69 / 权益类 2 / 未分类 713），期限从产品名解析（2,005/2,197）；无收益率字段，不抓详情页。
- 兴业代销发行机构回填（`cib_onsale.backfill_managers`）：用已披露机构的货架（兴银 / 浦发 / 中银）按基础名精确匹配，前缀回退（8→4 字，≥3 只且 ≥90% 同机构）；实测 **978/1,686（58.0%）** 回填（兴银 450、招银 164、平安 78、华夏 76、光大 70、浦银 55、信银 46…），其余 708 保留「以产品说明书为准」(U 档 +0)。原始 CSV 保持页面原样，回填在排名时计算并在 `method.cib_manager_stats` 记录。
- 排名支持第 4 个渠道「中银理财官网」：`rank_universe(..., bocwm=)`、`build_ranking(..., bocwm=)`、CLI `rank-wealth --bocwm`、`build --bocwm-shelf`、`refresh-wealth --source bocwm|all`；live build 自动读取 `local/wealth_bocwm.csv`。
- 小程序体验版发布指南（README「GitHub 与微信小程序」）：`cli upload` → 公众平台选体验版 → 加体验成员（个人主体上限 15）→ 发体验版二维码；分享用工程 `local/mp_share` 仅含合成持仓 + 真实货架排名。
- 新增测试：`test_bocwm_*`（解析/分页/分类回填）、`test_cib_backfill_managers_*`、`test_rank_universe_includes_bocwm_and_filters_usd`、`test_build_ranking_with_bocwm_channel_meta`、`test_rank_universe_backfills_cib_manager_from_reference`；全量 **106 passed**。

### Fixed
- 中银理财非人民币产品（美元/港币等）不再进入 CNY 排名。
- 兴业代销此前按 U 档（+0）保守计分导致全部偏低；回填后 S 档机构（建信 / 交银 / 中邮 / 农银等）产品可正常进入各期限档推荐。
- 前端「换仓 · 推荐」空排名提示补充中银理财官网。

## [0.3.0] - 2027-01-02

### Added
- 浦发银行官网公开理财货架适配器（`data/spdb.py`）：`POST /api/search` 分页 5,876 条（在售 2,131 / 停售 3,745；R2 5,001 / R1 778 / R3 91），含发行机构 `TAName`、期限描述、收益率与口径、起购金额、状态；写 `local/wealth_spdb.csv` + meta。TLS 需 `OP_LEGACY_SERVER_CONNECT`。
- 兴业银行官网公开代销在售货架适配器（`data/cib_onsale.py`）：静态 HTML 表格 1,686 条（R2 925 / R3 171 / R1 586 / R4 4；固收 1,134 / 现金管理 500 / 混合 52）；页面不含发行机构与历史收益，按「以产品说明书为准」保留，不臆造。
- 安全系数与综合推荐（`core/ranking.py` + `config/wealth_issuers.yaml`）：档位基础分 + 发行机构层级（S/A/B/C/U）+ 产品类型 + 期限流动性；安全系数并列时按同渠道×同档位×同期限档近1年收益分位（仅兴银官网、n≥5）；输出渠道统计 / 机构层级 / 各渠道 top3 推荐板 / 跨渠道综合推荐（每渠道各取最优 1 只、基础名去重）。
- 快照新增 `advice`（持仓 × 产品池换仓体检，holdings 新增可选 `held_days` 列）与 `ranking`（真实货架存在时生成，fixture 为 `null`）。
- CLI：`refresh-wealth --source xingyin|spdb|cib_onsale|all`、`rank-wealth`（输出 `local/wealth_ranking.json`）、`build --advice-pool/--spdb-shelf/--cib-shelf`；live 模式自动读取三个货架 CSV。
- Web 与微信小程序新增「换仓 · 推荐」tab：换仓体检卡片（动作 pill / 理由 / 同类分位 / 替代品 / 跳过原因）+ 安全系数综合推荐（按 R2/R3 × 期限档分组，显示机构层级、渠道、期限档、类型、安全分、近1年或参考收益率、同类分位）。
- 新增 pytest：`test_ranking.py`、`test_shelves.py`、`test_advice_snapshot.py`；全量 98 条通过。

### Notes
- 三渠道货架产品代码无交集；跨渠道去重按去除括号/「份额」/尾字母后的基础名。
- 浦发收益率列口径混杂（成立以来/近1月/近3月/近半年/近1年/近七日年化/业绩基准），只原样展示，不参与打分、不跨口径比较。
- 兴业代销货架未披露发行机构 → 按 U 档（+0）保守计分。
- `snapshot.json` 顶层字段新增 `advice`、`ranking`（schema_version 仍为 0.1，向后兼容：旧消费者忽略新字段即可）。

## [0.2.0] - 2027-01-01

### Added
- 银行理财公开数据适配器：兴银理财官网 R2/R3（5,524 只，其中 R2 5,191 / R3 333），含 1/3/6/12 月区间收益、费率、登记编码、代销渠道、申购状态；`invest-agent refresh-wealth --source xingyin`。
- 单笔持仓建议引擎：`invest-agent advise`（`--code/--name/--text/--image` + `--held-days`），输出 持有/观察/换仓候选/锁定期/到期再配置/数据不足 + 理由 + 同风险同期限同币种替代品；规则见 `config/action_rules.yaml`。
- 截图导入：macOS Vision 本地 OCR（`tools/ocr.swift`）→ 产品名折行合并 / 代码优先匹配 / 持有天数与金额抽取 → 建议；附两张合成示意截图。
- MCP 新工具 `advise_holding(product, held_days, amount_cny?)`；`agent.yaml` 提示词增加单品换仓规则。
- `docs/02-WEALTH-SOURCES.md`：各渠道银行理财公开数据源实测矩阵（中国理财网 / 兴银理财 / 招行代销 / 中银理财 / 光大理财 / 交银理财 / 微众 / 招银理财 / 第三方商业数据）+ 合规边界。
- 新增 pytest：`test_advisor.py`、`test_xingyin.py`、`test_mcp.py::test_advise_holding`。

### Notes
- 中国理财网信息披露平台无公开 API（请求加密 + 文字点选验证码）；招行代销接口有前端签名；均不绕过。
- 兴银理财公开接口按个人研究低频读取（0.12s 间隔、本地缓存、不转售）。

## [0.1.0] - 2027-01-01

### Added
- P0 U1 组合穿透体检：渠道/品类/档位分布、目标缺口、加权 1/3/6/12 月收益（带覆盖率）、集中度与缺数据提示。
- R2/R3 候选筛选：按档位、阶段收益排序，过滤暂停申购/封闭/限大额，支持公募基金 + 用户导入的银行理财 CSV。
- 基金前十大重仓穿透（AkShare 公开披露，带本地缓存）。
- MCP Server（6 个只读工具）+ ms-agent `agent.yaml`，本地 Ollama 可对话。
- 双端本地 demo：单文件网页模板 + 原生微信小程序工程（`touristappid`）。
- 合成样例 fixtures、54 个 pytest 用例（CI workflow 模板见本地 .github/workflows/ci.yml，需 workflow scope 的 token 添加）。
