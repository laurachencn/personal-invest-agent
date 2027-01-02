# 03 · 对话 Agent（P1「问一问」）

> 版本：v0.5.2（P1 + U-C1 截图摄入 + SSE 心跳 + 本地观测面板）· 状态：**PR #2 已合入 main；本轮增量为 PR #3**
> 范围：Web 网页 + 微信小程序新增「问一问」tab，接本地 `chat-server`，由 ms-agent 驱动本地 Ollama 7B/8B 模型，**只通过只读 MCP 工具**读取本地快照数据后回答。输入通道：**文字**（主路径）+ **产品截图**（本机 macOS Vision OCR → 摘要回显 → 随消息发送）；语音在 `docs/design/chat-ux-mock.html` 有设计稿，代码属 P1.1。
> 设计图：`docs/design/chat-architecture.{svg,png}`（架构 + 数据流）、`chat-user-flow.{svg,png}`（用户流程）、`chat-ux-mock.html` + `chat-ux-{mock,web,mp}.png`（Web / 小程序 UX mock）。
> 边界：仅本地 demo，不上架、不接交易下单、不构成投资建议；不新增任何外部数据源；仓库内全部为合成样例数据，真实持仓/真实 AppID 不入库。

---

## 1. Use case

**一句话**：在已有的体检 / 候选 / 换仓 / 排名页面旁边，给用户一个能直接用中文提问的入口——不用记 tab、不用自己翻表，问「我的 R2 理财哪些快到期了」「我持有的 9K90055W 该不该换」「R2 里安全系数最高的前 3 只」就能拿到**基于本地快照、带工具调用证据、带免责声明**的回答。

### 1.1 用户故事（按优先级）

| # | 用户说法 | Agent 应该做什么 | 依赖工具 |
|---|---|---|---|
| U-C1a | 「我的组合概况？」「我持仓里有哪些银行理财？近 1 年收益如何？」（文字输入） | 调组合概览 / 持仓明细，按渠道/档位/收益口径复述 | `get_portfolio_overview` / `list_holdings` |
| U-C1b | 「（上传一张银行 / 理财 App 的持仓截图）这张要不要换？」 | 前端先调 `/api/screenshot` 本地 OCR → 回显缩略图 + 摘要（代码 / 持有天数 / 金额 / 识别字数）→ 用户确认或移除后随 `/api/chat` 的 `attachment_text` 发送；模型按 OCR 结构化字段调换仓体检 | `/api/screenshot` + `advise_holding` / `get_holding_advice` |
| U-C2 | 「我的组合有哪些档位缺口？该补什么候选？」 | 调缺口 + 候选筛选，给 2–3 个候选并带风险提示 | `get_gaps` / `screen_products` |
| U-C3 | 「我持有 9K90055W 已经 60 天，要不要换？」 | 调换仓体检（持有天数、动作、理由、替代品） | `get_holding_advice` / `advise_holding` |
| U-C4 | 「R2 理财里安全系数最高的有哪些？列前 3 只」 | 调四渠道排名，按安全分降序列 top 3，附「个人规则评分、非官方评级」 | `get_wealth_ranking` |
| U-C5 | 「某产品的重仓股是什么？」 | 调穿透证据（公开披露 + 缓存） | `get_lookthrough` |
| U-C6 | 多轮追问（「那第二只呢？」「换成 R2 呢？」） | 同一 `session_id` 内保留最近 6 轮上下文 | 会话历史（内存） |

### 1.2 非目标（本期明确不做）

- 不做垂直领域之外的通用聊天（不联网、不算宏观行情、不写文章）
- 不做交易/下单/申赎/支付；不保存用户新增的持仓（只读快照）
- 不做多用户鉴权、不做公网部署（默认只监听 `127.0.0.1`，无 token）
- 不做持久化会话（重启即清空；ms-agent 的 `session_log` / `compaction` 已在 chat 路径关闭，避免旧记忆污染）
- 不做小程序上架/审核（仍为本地开发者工具 demo；真机需同局域网 + 关闭合法域名校验）
- 不引入向量库 / RAG（数据都是结构化小快照，9 个工具足够）
- 不做语音录音消息 / 云端 ASR（一期语音 = 系统听写 / 微信语音转文字落到输入框，走同一条文字路径；录音消息 + 本地 ASR 为 P1.1，设计稿见 `chat-ux-mock.html` 状态 E）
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
| 13 | 评价/测试：pytest + node:test 全绿 | ✅ 157 passed（含 43 个 chat 服务/引擎/截图/心跳/观测用例、15 个 MCP 用例、3 个端到端静态检查 + 11 个 node:test 子用例） | 见第 7 节命令 |
| 14 | 真实端到端验证（真模型 + 真 MCP + 真快照，SSE 流式 + 真实截图 OCR） | ✅ 见第 6.3 节 | 手动 / `curl -N` |
| 15 | 文档：README、CHANGELOG 0.5.1、本文件 | ✅ | 仓库根目录 + `docs/` |
| 16 | CI：GitHub Actions（pytest + demo smoke），随本分支一起提交 | ✅ | `.github/workflows/ci.yml` |
| 17 | 第二个 PR（`p1/chat → main`） | ✅ 已 merge | GitHub PR #2 |
| 18 | SSE 心跳：模型静默时每 5 s 发 `: ping` 注释帧（修 iOS 微信真机 `request:fail interrupted`） | ✅ 实测静默期收到 3 次 ping | `server.py` `stream_with_heartbeat` |
| 19 | 本地观测：每轮指标（耗时 / 首字 / 工具 / Token / 错误码；不含问答原文）→ `GET /api/metrics` + `GET /metrics` 面板 + `logs/chat_turns.jsonl` | ✅ 实测一轮：52.5 s / 首字 19.6 s / `get_gaps` ok / 5738+439 tokens | `telemetry.py`、`apps/web/metrics.html` |
| 20 | 第三个 PR（`p1/obs → main`） | ✅ 随本轮推送创建 | GitHub PR #3 |

---

## 3. 架构

```
微信小程序「问一问」tab                 Web「问一问」tab（http://127.0.0.1:8787/ 或 file://）
  wx.request {enableChunked, SSE}          fetch + ReadableStream + TextDecoder
        │ 允许跨域（CORS *；小程序需勾「不校验合法域名」）          │
        └──────────────────────┬─────────────────────────────┘
                               ▼
                 POST /api/chat  (message, session_id?, stream?, attachment_text?)
POST /api/screenshot (image_base64, filename?) → 本地 OCR 文本 + 字段提示
                 GET  /api/suggestions, /api/health, DELETE /api/session/{id}
                               │
                 ┌─────────────▼──────────────┐
                 │ Starlette  (server.py)      │  全局 asyncio.Lock（同一时刻只生成一条）
                 │  校验 message / session_id  │  45s 等锁超时 → 503 busy
                 └─────────────┬──────────────┘
                               ▼
                 ChatEngine (engine.py)  —— 内存 SessionStore（≤64 会话 × 6 轮）
                   · asyncio.timeout(150s)
                   · 归一化 backend 事件 → wire 事件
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
                 ms-agent 1.7 LLMAgent ── Ollama（OpenAI 兼容，默认 llama3.1:8b）
                               │ stdio MCP
                               ▼
                 invest_agent.mcp_server（只读 9 工具）── local/<data_dir>/snapshot.json
```

事件类型（backend 内部，`MsAgentBackend.stream` 产出）：

| 内部类型 | 字段 | 来源（ms-agent event type） |
|---|---|---|
| `tool` + `phase=start` | `name`（末段短名）、`label`、`arguments`（dict，值字符串化截 80 字符、≤8 键） | `tool_call_started` |
| `tool` + `phase=done` | `name`、`label`、`ok`（result 为含 `error` 的 JSON → false） | `tool_call_completed` |
| `delta` | `text` | `content_delta` |
| `error` | `code`、`message` | 后端异常 / Ollama 不可达 / MCP 启动失败 |

### 3.1 设计图与 UX mock（`docs/design/`）

| 文件 | 内容 |
|---|---|
| `chat-architecture.svg` / `.png` | 架构 + 数据流：两端 → `/api/chat`、`/api/screenshot` → ChatEngine → MsAgentBackend → ms-agent → Ollama + 只读 MCP → 快照；含截图 OCR 临时文件（读后即删）分支 |
| `chat-user-flow.svg` / `.png` | 用户流程：进入 tab → 看建议 → 提问 / 附截图 → 工具 chip + 流式回答 → 追问 / 清空；含离线、错误、超时、空结果分支 |
| `chat-ux-mock.html` | 可交互的 UX 设计稿（未接真服务，静态示例数据）：Web 端三态 + 小程序四屏 + 状态 E 语音（P1.1 设计目标）+ 设计决策说明 |
| `chat-ux-mock.png` / `chat-ux-web.png` / `chat-ux-mp.png` | 上述 mock 的导出图（整页 / Web 端 / 小程序端） |

> 设计稿里的截图回显、工具 chip、建议问题、语音状态与实现一致；语音状态 E 仅设计未实现，一期复用系统听写 / 微信语音转文字（见第 1.2 节）。

---

## 4. Wire protocol（v1，稳定给两端用）

### 4.1 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/` | 返回 Web 单文件页（优先 `<data_dir>/index.html`，否则 `apps/web/index.html`） |
| `GET` | `/api/health` | `{ok, service, backend{backend,model,config,data_home,tools}, snapshot{ready,as_of,mode,has_ranking,has_advice,disclaimer}, limits{max_message_chars,max_attachment_chars,timeout_s,history_turns}, features{screenshot_ocr,screenshot_max_bytes,sse_heartbeat_s,metrics_endpoint}}` |
| `GET` | `/api/suggestions` | `{suggestions[], snapshot{...}}`；按快照生成，最多 5 条，**不含真实金额** |
| `POST` | `/api/chat` | body `{message, session_id?, stream?, attachment_text?}`；`message` 为空时必须带 `attachment_text`；`stream` 缺省时按 `Accept: text/event-stream` 决定 |
| `POST` | `/api/screenshot` | body `{image_base64, filename?}` → `{ok:true, text, chars, truncated, held_days, amount_cny, code_hint}`；本地 OCR，不返回图片、不落盘 |
| `DELETE` | `/api/session/{session_id}` | 清空该会话历史，`{ok:true, session_id}` |
| `GET` | `/api/metrics` | `?limit=40` → `{ok, summary{turns,latency_ms,first_token_ms,tools,errors,tokens,reply_chars,models,timeline}, records[]}`；**不含问题/回答原文** |
| `GET` | `/metrics` | 本地观测面板（`apps/web/metrics.html`，每 3 s 拉 `/api/metrics`） |

### 4.2 SSE 事件序列（`stream: true`，`Content-Type: text/event-stream`）

每帧 `data: <compact JSON>\n\n`。正常序列：

```
{"type":"start","session_id":"..."}
{"type":"tool","phase":"start","name":"get_wealth_ranking","label":"查四渠道安全系数排名","arguments":{"risk_level":"R2","limit":"3"}}
{"type":"tool","phase":"done","name":"get_wealth_ranking","label":"查四渠道安全系数排名","ok":true}
{"type":"delta","text":"安全"}
...（多次 delta）
{"type":"done","session_id":"...","reply":"<全文>","tools":[{"name":"get_wealth_ranking","label":"查四渠道安全系数排名","ok":true}],"meta":{"ready":true,"as_of":"...","mode":"live","has_ranking":true,"has_advice":true,"disclaimer":"..."}}
```

失败时以 `{"type":"error","code":"...","message":"..."}` 结束，不发送 `done`，且**本轮不写入会话历史**。

`done` 里另有 `usage: {prompt_tokens, completion_tokens}`（后端按 LLM 步累加，Ollama 流式下实测非零；无用量时为 0）。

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

`attachment_text` 规则：必须为字符串，去空白后 ≤ 1500 字（超长 400 `bad_request`）；`message` 为空时自动补默认提问「我发了一张产品截图，请识别是什么产品，并结合我的持仓和换仓规则帮我看看。」，并在消息里附上 `[用户上传了产品截图，以下为本地 OCR 识别文本（可能有识别误差）]` 标记；能从 OCR 文本解析出代码/持有天数/金额时再追加 `[OCR 结构化字段] product_code=…；held_days=…；amount_cny=…` 供小模型直接取用。

会话：`session_id` 经 `^[A-Za-z0-9_-]{1,64}$` 校验，非法则服务端新生成并回传（`start`/`done` 里）；历史最多 6 轮（12 条消息）、最多 64 个会话（按插入序淘汰最旧）；纯内存，进程重启即清空。

### 4.3 工具中文标签（`TOOL_LABELS`）

`get_portfolio_overview` 查组合概览 · `list_holdings` 查持仓明细 · `get_gaps` 查档位缺口 · `screen_products` 筛候选产品 · `lookup_product` 查产品 · `get_lookthrough` 查重仓股穿透 · `advise_holding` 单品换仓体检 · `get_holding_advice` 查持仓换仓建议 · `get_wealth_ranking` 查四渠道安全系数排名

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
- `advise_holding`（已有）：单品体检，入参 `product`、`held_days`、`amount_cny?`。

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
2. **为什么加观测**（`telemetry.py`）：每轮 `instrument_turn` 包一层，记录 `status(done|error|cancelled)`、`error_code`、`elapsed_ms`、`first_event_ms`、`first_token_ms`、`tool_calls[{name, ok, ms}]`、`reply_chars`、`prompt/completion_tokens`、`model`、`stream`、`message_chars`、`has_attachment`；**不记录问题和回答文本**。客户端断开（`GeneratorExit`）记 `cancelled`，用来统计真机断流率。
3. **存储**：进程内环形 500 条 + 追加 `<data_dir>/logs/chat_turns.jsonl`（重启后从文件回填，路径 `local/live_demo/logs/` 已在 `.gitignore` 的 `local/` 下）。`/api/metrics` 汇总：`turns`（total/done/error/cancelled/success_rate）、`latency_ms`（p50/p90/p95/max）、`first_token_ms`、`tools{by_name}`、`errors`、`tokens`、`models`、`timeline`（30 个 60 s 桶）。
4. **面板**：`apps/web/metrics.html`（`GET /metrics`）——6 张 KPI 卡、30 桶柱状图（失败段红色）、错误码分布、模型 chips、工具成功率条形、最近 40 轮表（时间/会话/状态/耗时/首字/工具/回复字数/Token/模型）；3 s 自动刷新，标签页隐藏时暂停。研究台「问一问」底部有「服务观测 →」入口（`file://` 下也会指向 `http://127.0.0.1:8787/metrics`）。截图：`docs/design/metrics-dashboard.png`。
5. **关于 ms-agent 自带能力**：`ms-agent` 自带的 `ms-agent ui`（`ms_agent/webui`，已随 wheel 安装）是**通用对话工作台**（项目/会话/工具调用/模型配置，需 `[webui]` 扩展 + Node ≥ 22.22 + pnpm 首次联网装前端依赖），不是指标面板；它另有 `--emit-events <file>` 把 `AgentEvent`（`turn_started`/`tool_call_*`/`content_delta`/`turn_completed{usage}`，即我们 `msagent.py` 的 event sink 同一套契约）写成 JSONL，`SessionLog` 落 `~/.ms_agent/projects/`（本项目已设 `session_log.enabled: false` 关掉）。所以**没另起 `ms-agent ui`**：我们的场景要的是「本地 7B、几条指标、离线可看」，用 200 行 `telemetry.py` + 单文件面板更轻；`usage` 正是从 `turn_completed` 取到并透出的。

---

## 6. 本地运行

### 6.0 一次性准备

```bash
uv venv .venv --python 3.12 && uv pip install -e . --python .venv/bin/python
# 本地模型（任选其一；默认 agent.yaml 用 llama3.1:8b，可用 --model 覆盖）
ollama list && ollama serve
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
# 浏览器打开 http://127.0.0.1:8787/ → 顶部「问一问」tab
# （直接双击 local/live_demo/index.html 也可以：file:// 下页面会去连 http://127.0.0.1:8787）
# 截图：点输入框左侧「截图」按钮选一张产品截图 → 本机 OCR 后回显缩略图 + 摘要 → 发送
#      （用仓库自带合成截图 fixtures/screenshot_switch_sample.png 即可试）
```

> `--data-dir` 决定读哪份 `snapshot.json`；服务根路径优先返回该目录下的 `index.html`，所以首页与对话数据一致。不加 `--data-dir` 时默认 `local/`。
> 首次回答 7B 模型在 CPU 上通常 30–110 秒（最多等 150 秒），页面会先显示工具 chip 再流式出字。

### 6.2 Demo B · 微信小程序

1. 微信开发者工具 → 导入 `apps/miniprogram`（`touristappid` 游客模式）。真机联调改用 `local/mp_live`（已 gitignore，真实 AppID 只写在那里）；仓库内 `project.config.json` 保持 `touristappid`，勿把真实 AppID 提交回来（CI 的仓库卫生测试会拦）。
2. 顶部 tab 横滑到第 6 个「问一问」。
3. 模拟器：详情 → 本地设置 → 勾「不校验合法域名…」；`config.js` 里 `chatApiBase` 默认 `http://127.0.0.1:8787`（模拟器可用）。
4. 真机预览：手机与 Mac 同一 Wi-Fi，`config.js` 改成 `http://<Mac 局域网 IP>:8787`，服务用 `invest-agent chat-server --host 0.0.0.0` 启动（页面会提示该模式无鉴权、仅可信网络）。
5. 离线时点击 tab 会显示未连接提示 + 三条兜底建议问题（只填进输入框，不发起请求）。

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

# 带 OCR 文本提问（message 可省略，由服务端补默认问题）
curl -s -X POST http://127.0.0.1:8787/api/chat -H 'Content-Type: application/json' \
  -d "{\"message\":\"\",\"attachment_text\":$(python3 -c 'import json;print(json.dumps(json.load(open("/tmp/shot.json"))["text"]))'),\"stream\":false}"
```

---

## 7. 测试

```bash
# 全量：157 tests（含 node:test 子进程；无 node 时对应 3 个用例 skip）
TMPDIR=$(mktemp -d) .venv/bin/python -m pytest -q

# 只跑对话相关
.venv/bin/python -m pytest -q tests/test_chat.py tests/test_mcp.py tests/test_miniprogram_chat.py
node --test tests/js/chat_utils.test.mjs
```

| 测试文件 | 覆盖 |
|---|---|
| `tests/test_chat.py`（43） | 原 25 项（`validate_message`/`sanitize_session_id`/`friendly_tool_name`/`sse_encode`；`SessionStore` 裁剪与淘汰；`ChatEngine` 历史透传、工具 start/done 失败标记、后端 error 不入历史、empty/timeout 归类、建议问题随快照变化；HTTP：health/suggestions/SSE 序列/非流式/DELETE/400 参数/502 upstream/503 busy/504 timeout/非法 session_id 替换/`GET /` 返回页面）+ 截图：`validate_attachment`/`compose_user_message`（默认提问、OCR 标记、结构化字段注入）、`ChatEngine` 带附件轮次、health `features/limits`、`/api/chat` 带附件与 400 校验、`/api/screenshot` 成功/截断/空文本/OCR 不可用（503）/4 MB 超限（413）/非法 base64/后缀（400）+ 心跳（静默期出现 `: ping` 且事件序列不变、`stream_with_heartbeat` 单测）+ 观测（`/api/metrics` 成功/失败轮次、工具/Token 统计、不含原文、`limit`、`instrument_turn` 断开记 `cancelled`、`Telemetry` JSONL 往返与百分位、`/metrics` 页面与缺失降级、`usage` 累加） |
| `tests/test_mcp.py`（15） | 原 6 工具 + `get_holding_advice` 过滤与空结果 + `get_wealth_ranking` 的 top/limit 边界/`ignored_filters`/`by_tenor`/channel `boards`/tenor `sections`/无 ranking 报错/无 advice 报错/去空字段 |
| `tests/test_miniprogram_chat.py`（3） | 用 `node --test` 跑 JS 单测；检查 WXML/JS/WXSS 的「问一问」绑定、`enableChunked`/`onChunkReceived`、`/api/chat`、`/api/suggestions`、`/api/screenshot`、`wx.chooseMedia`、`attachment_text`、`chatAttach`；`node --check` 4 个 JS 文件 |
| `tests/js/chat_utils.test.mjs`（11 node:test 子用例） | session id 生成；SSE 解析（跨 chunk、CRLF、多行 data、坏帧、注释）；增量 UTF-8 解码（中文跨字节、flush 悬挂字节）；`applyChatEvent` 全事件链与不可变性；初始状态；`buildChatPayload` 仅在有附件时带 `attachment_text`；`screenshotSummary` 摘要格式 |

无头浏览器检查（可选，开发机）：Playwright Chromium 打开 `http://127.0.0.1:8787/` → 点「问一问」：1280px 与 390px 下 tab 可见、无横向溢出、5 条建议 chip 渲染、无 console 报错（截图见本地 `.tmp/web_chat_*.png`，不入库）。

---

## 8. 边界、已知限制与后续

**边界（必须保留）**

- 回答只来自本地快照 + 只读工具；快照过期或缺失时，`/api/health` 的 `snapshot.ready` 为 false，提示词要求模型不得编造数据。
- 所有排名类回答必须带「安全系数按个人规则评分，不是官方评级」；所有回答带固定免责声明。
- 不记录、不上传对话内容：问题与回答原文不落盘、不外发；仅**本地指标**（耗时/工具/Token/状态码等元数据，无原文）写 `logs/chat_turns.jsonl` 供 `/metrics` 面板查看。除本机 Ollama 外无外部调用。
- `chat-server` 无鉴权，**只监听 127.0.0.1**；`--host 0.0.0.0` 仅限可信局域网且页面/README 有警示。

**已知限制**

- 7B 模型在 CPU 上慢（30–110 s），且偶发不稳定；换 `--model qwen2.5:7b-instruct` 可对比（未做系统评测）。模型名以 `agent.yaml` 的 `llm.model` 为准，`--model` 覆盖。
- 工具调用对齐是启发式提示词，没有 function-calling 强约束；换更强模型效果应更好。
- 会话与并发都是进程内内存/单锁：不支持多 worker（`--workers 1`），重启即失忆。
- 单轮 500 字、历史 6 轮为经验值，未做长度自适应。
- 小程序真机需要同局域网 + 明文 HTTP，微信正式环境要求 HTTPS 域名（本期不做）。
- 撤回/中断（客户端断开）：服务端取消生成、不写历史、释放锁；没有「停止生成」按钮（刷新即断）。
- 截图 OCR 仅 macOS（Vision 框架）；非 macOS 返回 `ocr_unavailable`，可用文字输入。截图回显为只读摘要卡（可移除，不可在卡片内改字）；7B 模型在「替代候选」一段可能把工具返回的多个列表字段拼成一行，数字正确但可读性差（属模型能力，非数据错误）。
- 语音（录音 + 本机 ASR、或微信语音转文字）未实现，仅 `chat-ux-mock.html` 状态 E 有设计稿；一期语音 = 用户自行用系统听写把文字打进输入框。
- 观测：单进程内存 + 每 data-dir 一个 JSONL，环形 500 条；不支持多 worker 聚合、无外部存储/告警；真实手机若切后台或锁屏，iOS 仍会断开请求（记 `cancelled`）。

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
- 后端：`src/invest_agent/chat/{engine,msagent,server,intake,telemetry}.py`、`src/invest_agent/cli.py`、`src/invest_agent/mcp_server.py`、`agent.yaml`
- 前端：`apps/web/template.html`（及重生成的 `apps/web/index.html`）、`apps/web/metrics.html`（观测面板）、`apps/miniprogram/{config.js,utils/chat.js,pages/index/index.{js,wxml,wxss}}`
- 测试：`tests/test_chat.py`、`tests/test_mcp.py`、`tests/test_miniprogram_chat.py`、`tests/js/chat_utils.test.mjs`
- CI：`.github/workflows/ci.yml`（随 PR #2 进 main）
- 一句话运行：`.venv/bin/invest-agent chat-server --data-dir local/live_demo` → `http://127.0.0.1:8787/`（观测页 `/metrics`）

> PR #2 已 merge；PR #3（`p1/obs → main`：SSE 心跳 + 观测面板）见 GitHub。
