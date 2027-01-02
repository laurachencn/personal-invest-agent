# personal-invest-agent

个人投资 Agent（本地优先 · 开源栈）。基于阿里开源的 [ms-agent](https://github.com/modelscope/ms-agent) 搭建，组合穿透体检 + R2/R3 货架筛选 + 单笔持仓换仓建议 + 四渠道（兴银 / 浦发代销 / 兴业代销 / 中银理财）安全系数与综合推荐 + **「问一问」本地对话 Agent（Chatbot）**，交付 **Web 网页** 与 **微信小程序** 两个本地 demo 形态。

> ⚠️ 本项目仅用于个人研究与本地演示，**不构成投资建议**。所有输出均附带固定免责声明；项目不接入任何交易/下单接口；仓库内全部为合成样例数据。

---

## 当前状态：P1「问一问」已合入 main（PR #2）；v0.5.2/v0.5.3 已合入（PR #3/#4）；v0.5.3–v0.5.6（多图对比 + 悬浮入口 + 断线续传/重试 + 换仓候选表 + 按住语音 + 16k 上下文修复）在 PR #5

P0（v0.1–0.4）已完成并合入 main（PR #1）：U1 穿透体检 + 四渠道货架安全系数排名 + 换仓建议双端 + 小程序体验版。P1（v0.5.0–0.5.3）在 Web 与小程序提供本地 `chat-server`（Starlette SSE）+ ms-agent 驱动本地 Ollama，模型只通过 10 个只读 MCP 工具读快照回答；「问一问」入口为右下角固定悬浮小图标（不占 tab）。

- **v0.5.2 增量（分支 `p1/obs`，PR #3）**：SSE 心跳（模型静默时每 5 s 发 `: ping`，修真机 `request:fail interrupted`）+ 本地观测面板 `GET /metrics` / `GET /api/metrics`（每轮耗时、首字、工具、Token、错误码，不含原文）。
- **v0.5.3 增量（PR #5）**：多图上传（最多 9 张，逐张本地 OCR、缩略条可移除）；多产品自动走 `compare_holdings`，服务端以**原生阶段收益对比表**展示「产品｜1个月｜3个月｜6个月｜12个月」（图中产品 vs 推荐候选），正文只留短结论；浦发代销代码可匹配兴银官网同款份额补齐阶段收益；「问一问」改为独立悬浮入口。
- **v0.5.4 增量（同一分支 `feat/p1.1-multi-compare`，PR #5）**：真机实测修复——① **可续传回合**：流式请求带 `turn_id` + `since`，服务端后台独立跑完整轮并缓存带 `seq` 的事件，iOS 微信 `request:fail interrupted` 后自动重连续传、**不重跑模型**；② 错误气泡「重试」按钮 / 输入「重试」重发上一轮（含附件），裸工具调用 JSON（如 `{"name":"get_gaps","parameters":{}}`）被识别为 `bad_reply` 不写历史；③ 非对比回答的 Markdown 竖线表转成原生表格卡（`kind: markdown`）。
- **v0.5.5 增量（同一分支 `feat/p1.1-multi-compare`，PR #5）**：① **换仓替代候选原生表**（`table kind:"advice"`）：每个候选一行（产品 / 年化收益率 / 期限 / 申购状态），年化收益率优先近 1 年、缺失按 3/6/1 月复利折算，**不显示净值与费率**；提示词禁止竖线拼行。② **按住语音输入**（与元宝一致的拇指交互）：按住麦克风说话 → 松手 `POST /api/asr` → 本机 `faster-whisper` 转文字 → 填入输入框（可编辑、不自动发送）；上滑取消 / 快速轻点免提 / 60 s 上限。③ 文档 / 设计图同步守卫测试 + PR 模板。
- **v0.5.6 增量（同一分支 `feat/p1.1-multi-compare`，PR #5）**：修「3 张截图提问只回一行 `invest---screen_products(bucket="R2", limit=10)`」——根因是 Ollama 默认 `num_ctx=4096`，系统提示 + 10 个工具 schema + 3 张截图 OCR ≈ 4660 tokens 被 Ollama 静默截断（`server.log`: `truncating input prompt limit=2050 prompt=4660`），模型丢失工具模板后把工具调用写成了正文。修复：① 新增 `config/Modelfile.llama3.1-16k`（`num_ctx 16384`），`ollama create llama3.1:8b-16k -f config/Modelfile.llama3.1-16k`，`agent.yaml` 默认模型改为 `llama3.1:8b-16k`；② `looks_like_tool_call_only` 同步识别纯文本伪工具调用 → 可重试 `bad_reply` 不写历史；③ 两端收到 `bad_reply` 时丢弃已流式残片，只留提示与重试。
- **文字输入**（主路径）+ **产品截图摄入（U-C1）** + **语音输入（v0.5.5）**：截图在本机 macOS Vision OCR 后回显摘要（代码 / 持有天数 / 金额），单张试换仓体检、多张做阶段收益对比；图片不落盘、不上传。语音在本机 faster-whisper 转写（模型 `local/asr_models/whisper-small`，gitignored），音频不落盘、不上传云端。ms-agent 本身只有 TTS 工具（`ms_agent.tools.audio_generator`，走微软 `edge-tts` 云端），无 ASR / voice agent，故语音输入为自建本机 ASR。
- **服务观测**：`chat-server` 启动后打开 `http://127.0.0.1:8787/metrics`（研究台「问一问」底部「服务观测 →」同入口），看轮次/成功率/延迟 P50·P95/首字/工具/Token/错误码与最近 40 轮。
- 规格、delivery checklist、wire protocol、运行与限制见 **[`docs/03-CHAT-AGENT.md`](docs/03-CHAT-AGENT.md)**。
- 设计图与 UX mock：`docs/design/chat-architecture.{svg,png}`（架构 + 数据流）、`chat-user-flow.{svg,png}`（用户流程）、`chat-ux-mock.html` + `chat-ux-{mock,web,mp}.png`（Web / 小程序 mock）。

已确认的边界与决策：

| 项 | 决策 |
|---|---|
| MVP 场景 | **U1：组合穿透体检 + R2/R3 货架与缺口候选** |
| 投资范围 | 中国大陆可买基金 + 全球公司敞口（银行 / 基金公司 / 支付宝等渠道） |
| 银行理财数据 | **公开渠道拉取**：兴银理财官网（R2/R3 5,524 只）+ 浦发银行官网代销货架（5,876 条，在售 2,131）+ 兴业银行官网代销在售货架（1,686 条）+ 中银理财官网个人产品货架（2,197 条，在售；人民币 1,991）+ **用户截图/脱敏 CSV**（支付宝、银行 App 无公开 API 的渠道） |
| 基金数据 | AkShare 公开榜单（日频刷新，落本地 `local/funds.csv`） |
| LLM | **本地 Ollama**（OpenAI 兼容端点 `http://127.0.0.1:11434/v1`），后续可切换外部模型 |
| 交付形态 | 本地 demo：网页（单文件 HTML）+ 微信小程序（本地开发者工具预览，**不考虑上架**） |
| 数据合规 | 不逆向中国理财网加密接口/验证码、不伪造招行接口签名、不抓支付宝/银行 App；仓库不含真实持仓与真实 AppID |

---

## 快速开始

环境要求：Python 3.12+、[uv](https://github.com/astral-sh/uv)、Node 22+（仅需运行静态检查时）、Ollama（可选，用于 `ask` 问答）。

```bash
# 1. 创建虚拟环境并安装（含 ms-agent、akshare、mcp）
uv venv .venv --python 3.12
uv pip install -e . --python .venv/bin/python
# 可选：语音输入（本机 faster-whisper，约 484 MB 模型另下；不装则语音按钮禁用、文字/截图不受影响）
uv pip install -e ".[voice]" --python .venv/bin/python
# 模型放 local/asr_models/whisper-small/{config.json,tokenizer.json,vocabulary.txt,model.bin}
# （可从 ModelScope Systran/faster-whisper-small 下载，见 docs/03-CHAT-AGENT.md 6.0）

# 2. 用合成样例生成 demo（快照 + 网页 + 小程序数据）
.venv/bin/invest-agent demo
#   → local/demo/snapshot.json
#   → apps/web/index.html
#   → apps/miniprogram/data/snapshot.js

# 3. 打开网页 demo（仓库已含由合成样例预生成的 apps/web/index.html，可直接打开）
open apps/web/index.html
#    「问一问」悬浮入口需要本地对话服务（见下方「与 Agent 对话」）：
#    .venv/bin/invest-agent chat-server --data-dir local/live_demo   →  http://127.0.0.1:8787/

# 4. 运行测试（含小程序 JS 的 node:test；需 Node 18+，无 node 时自动 skip）
.venv/bin/python -m pytest
```

### 微信小程序 demo

1. 微信开发者工具 → 导入项目 → 选择 `apps/miniprogram`（AppID 已配置为 `touristappid` 游客模式）。
   - 需要真实 AppID（预览/真机联调）时，用 `local/mp_live`（已 gitignore，真实 AppID 只写在这里）；不要用真实 AppID 直接打开 `apps/miniprogram`，开发者工具会把 AppID 回写进 `project.config.json`，提交前请确认它仍是 `touristappid`（CI 的 `tests/test_repo_hygiene.py` 会拦）。
2. 已执行 `invest-agent demo` 后会生成 `apps/miniprogram/data/snapshot.js`，直接预览即可。
3. 五个 tab：体检 / R2·R3 候选 / 穿透 / 换仓·推荐 / 口径与来源（顶部 tab 可左右滑动）；「问一问」为右下角固定悬浮小图标（打开后头部「收起」返回）。
4. 「问一问」需先启动 `invest-agent chat-server`；模拟器在 详情 → 本地设置 勾「不校验合法域名…」（服务地址见 `apps/miniprogram/config.js`，默认 `http://127.0.0.1:8787`）。真机预览：手机与 Mac 同一 Wi-Fi，把 `config.js` 的 `chatApiBase` 改为 `http://<Mac 局域网 IP>:8787`，并用 `invest-agent chat-server --host 0.0.0.0` 启动。「截图」可多次选图（最多 9 张）。

### 用真实公开数据（仍为本地运行）

```bash
# 拉取 AkShare 全量公开基金榜单（约 2 万只），写入 local/funds.csv + local/funds_meta.json
.venv/bin/invest-agent refresh-funds

# 拉取兴银理财官网公开 R2/R3 货架（5,524 只；每档补全 12 只近1/3/6/12月收益+费率，约 1'45"）
.venv/bin/invest-agent refresh-wealth --source xingyin --enrich 12

# 用自己的脱敏持仓/银行理财 CSV + 规则文件构建快照（不提交到 git）
# holdings.csv 可加一列 held_days（已持有天数）→ 自动生成「换仓体检」；
# live 模式默认用 local/wealth_xingyin.csv 做产品池，并自动读取 local/wealth_spdb.csv、wealth_cib_onsale.csv、wealth_bocwm.csv 生成安全系数排名
.venv/bin/invest-agent build \
  --mode live \
  --holdings local/holdings.csv \
  --wealth local/wealth_products.csv \
  --rules local/rules.yaml \
  --live-lookthrough \
  --web-out apps/web/index.live.html \
  --mp-out apps/miniprogram/data/snapshot.js
# 可选显式指定：--advice-pool local/wealth_xingyin.csv --spdb-shelf local/wealth_spdb.csv --cib-shelf local/wealth_cib_onsale.csv --bocwm-shelf local/wealth_bocwm.csv
```

#### 四渠道公开货架 + 安全系数排名（兴银 / 浦发代销 / 兴业代销 / 中银理财）

```bash
# 一次拉齐四个渠道的公开货架（浦发 5,876 条 ~19s；兴业 1,686 条；中银 2,197 条 + 类型/币种回填 ~3 分钟；兴银 5,524 只较慢）
.venv/bin/invest-agent refresh-wealth --source all

# 也可单渠道：--source spdb | cib_onsale | bocwm | xingyin
# 产物（均在 local/，已 gitignore）：
#   wealth_xingyin.csv       兴银理财官网 R2/R3（含 1/3/6/12 月收益）
#   wealth_spdb.csv          浦发银行官网货架（自营 + 代销，含发行机构 TAName / 收益率 / 收益口径）
#   wealth_cib_onsale.csv    兴业银行代销在售货架（页面无发行机构、无收益列；排名时按名称回填发行机构）
#   wealth_bocwm.csv         中银理财官网个人产品货架（在售；币种/类型由接口过滤回填，无收益）
#   *_meta.json              行数 / 档位分布 / 抓取时间

# 单独出排名 JSON（不重建快照）
.venv/bin/invest-agent rank-wealth --top 30
#   → local/wealth_ranking.json（channels / issuers / boards / sections / method / disclaimer）
```

**安全系数（0–100，越高越稳，个人规则、非官方评级）**

| 组成 | 取值 |
|---|---|
| 档位基础分 | R1 92 / R2 84 / R3 72 / R4 58 / R5 42（未标注 50） |
| 发行机构层级（`config/wealth_issuers.yaml`） | 国有大行理财子 S +6（工银/农银/中银/建信/交银/中邮）；股份行理财子 A +4（招银/兴银/信银/浦银/光大/民生/华夏/平安等）；城商行·农商行 B +2；合资 C +0；未披露 U +0 |
| 产品类型 | 现金管理类 +4 / 固定收益类 +2 / 混合类 −6 / 权益类 −10 / 未披露 0 |
| 期限流动性 | ≤30 天 0 / ≤180 天 −1 / ≤365 天 −2 / >365 天 −4 |

- 排序：安全系数降序 → 近1年收益分位（仅兴银官网有近1年口径，且同渠道×同档位×同期限档样本 ≥5 才计算）→ 产品代码。
- 跨渠道「综合推荐」：每个 R2/R3 × 期限档，**每个渠道各取最优 1 只**，同名不同份额/不同渠道按基础名去重。
- 浦发收益列 `rate_value` 口径混杂（成立以来年化 / 近1月 / 近3月 / 近半年 / 近1年 / 近七日年化 / 业绩基准），**只展示原口径、不参与打分、不跨口径比较**。
- 兴业代销货架页面不披露发行机构与历史收益 → 排名时用已披露机构的货架（兴银 / 浦发 / 中银）回填：基础名精确匹配 → 名称前缀（8→4 字，≥3 只且 ≥90% 同机构）推断；实测 **978/1,686（58.0%）** 可回填（兴银 450 / 招银 164 / 平安 78 / 华夏 76 / 光大 70 / 浦银 55 / 信银 46 …），其余 708 条保留「以产品说明书为准」按 U 档（+0），不臆造。
- 中银理财货架：列表只有代码/名称/风险/起购；**币种**按名称关键字（美元/港币/欧元/英镑/日元/加元/澳元）判断（CNY 1,991 / 美元 152 / 其他 54，非人民币不参与本币排名）；**产品类型**用接口 `productTypeName` 过滤分页回填（固定收益类 1,413 / 混合类 69 / 权益类 2，其余 713 条未分类按 0 计）；**期限**从名称解析（2,005/2,197 可解析）；无收益。
- 四渠道货架的产品代码**无交集**，去重只能按基础名。

### 单笔持仓：截图 / 代码 → 持有或换仓建议

```bash
# 截图 → 本地 macOS Vision OCR → 解析产品/持有天数/金额 → 规则建议
.venv/bin/invest-agent advise --image fixtures/screenshot_switch_sample.png
# → 9K90055W 持有 60 天：换仓候选（同组 R2/8-30天 近1年分位 0%，近3月 -0.50%）
#   替代候选 9K43086D：近3月 +1.16% / 近1年 +3.21% / 管理费 0.05% / 开放申购

# 直接指定代码（不依赖截图）
.venv/bin/invest-agent advise --code 9K90055W --held-days 60 --amount 30000

# 另一张合成截图：9S65024A 持有 45 天 → 锁定期（最短持有 330 天，还差 285 天）
.venv/bin/invest-agent advise --image fixtures/screenshot_sample.png
```

规则见 `config/action_rules.yaml`；两种截图都是**合成示意图**（`fixtures/screenshot_*.png`）。动作只有：`持有 / 观察 / 换仓候选 / 锁定期 / 到期再配置 / 数据不足`，不是买卖指令。

> 换仓建议同样进入快照（`advice` 区块）与 Web / 小程序第 4 个 tab「换仓 · 推荐」：`holdings.csv` 有 `held_days` 且产品代码能在产品池匹配到，就会生成卡片；未匹配的代码会列在 `advice.skipped` 并说明原因。`ranking` 为四渠道安全系数排名，fixture 模式为 `null`（合成样例不是真实货架）。

### 与 Agent 对话（ms-agent + 本地 Ollama · P1「问一问」）

```bash
# 确保 ollama serve 已运行，且已 pull 基础模型（agent.yaml 默认使用 llama3.1:8b-16k）
ollama pull llama3.1:8b
# 必须派生 16k 上下文模型：默认 num_ctx=4096 会把多截图 / 长对话的提示词静默截断
# （server.log: "truncating input prompt"，表现为只回一行伪工具调用，见 docs/03-CHAT-AGENT.md 5.8）
ollama create llama3.1:8b-16k -f config/Modelfile.llama3.1-16k
ollama ps   # 确认 llama3.1:8b-16k 的 CONTEXT 为 16384（GPU 常驻约 6.9 GB）

# A. 本地对话服务（Web / 小程序「问一问」后端）：SSE 流式
.venv/bin/invest-agent chat-server --port 8787 --data-dir local/live_demo
#    → 浏览器打开 http://127.0.0.1:8787/（服务优先返回 data_dir/index.html；否则 apps/web/index.html）
#    → 换模型：--model qwen2.5:7b-instruct；局域网真机：--host 0.0.0.0（页面/终端有「无鉴权」警示）
#    → 截图：点输入框左侧「截图」按钮，选 1 张试 OCR + 换仓体检（fixtures/screenshot_switch_sample.png），
#      或选多张（最多 9 张，可多次追加）→ 自动生成原生阶段收益对比表（产品｜1/3/6/12 个月 vs 推荐候选）

# B. 终端一次性问答（同引擎，工具日志到 stderr，回答流式到 stdout）
.venv/bin/invest-agent chat "R2 理财里安全系数最高的有哪些？列前 3 只" --data-dir local/live_demo

# C. 旧的一次性 ask（ms-agent 原生 CLI 路径，保留兼容）
.venv/bin/invest-agent ask "我的组合主要缺口是什么？R3 有哪些候选？"
```

说明：
- `chat` / `chat-server` 直接进程内驱动 ms-agent（`AgentLoader` + event sink），**不**走 `ms-agent run --query` 子进程；`session_log` / `compaction` 已关闭，多轮历史由 chat 引擎显式拼 `Message`（最多 6 轮）。
- 后端通过 MCP server（stdio）读快照；`--data-dir <绝对路径>` 会透传给 MCP 子进程（`tools.invest.args` 追加 `--data-dir`，`mcp_server.main()` 解析后设 `INVEST_AGENT_HOME`）。不传时默认 `local/`。
- 可用工具（10 个只读）：`get_portfolio_overview`、`list_holdings`、`get_gaps`、`screen_products`、`lookup_product`、`get_lookthrough`、`advise_holding(product, held_days, amount_cny?)`（也支持浦发代销代码）、**`compare_holdings(products, held_days?, amount_cny?, limit?)`**（多产品阶段收益对比；只比较用户本次提供的产品，不读取也不假设实际持仓）、**`get_holding_advice(product?)`**、**`get_wealth_ranking(risk_level?, tenor?, channel?, limit?)`**。
- 实测 **llama3.1:8b** 工具调用最稳，回答里的数字均来自工具返回；`qwen2.5:7b-instruct` 在复杂长问句下会漏工具调用，仅在简化提问时可用，故默认用 llama3.1 系列的 `llama3.1:8b-16k`（`llama3.1:8b` + `num_ctx 16384` 的派生模型；换其它模型需自带 ≥16k 上下文）。`agent.yaml` 每轮读取，改 `llm.model` 不需要重启 `chat-server`。
- 回答质量仍受 7B 模型限制：结论可能漏掉部分档位或 as_of 行；以网页/小程序与 CLI 的确定性输出为准，模型只做自然语言转述。
- 接口契约（SSE 事件 / 错误码 / 建议问题 / 测试 / 已知限制）全部见 **[`docs/03-CHAT-AGENT.md`](docs/03-CHAT-AGENT.md)**。截图走 `POST /api/screenshot`（base64 → 本机 OCR → `text` + `code_hint` / `held_days` / `amount_cny`）；`POST /api/chat` 支持 `attachments: [{text}]`（最多 9 张、单张 ≤1500 字、合计 ≤9000 字；兼容旧 `attachment_text`），`message` 为空时自动补默认提问，并在提示词侧注入 `[OCR 结构化字段]`；多产品对比返回 `table` 事件（`kind=return_compare`）与 `done.tables`。
- 调试：`INVEST_CHAT_DEBUG=1` 打印 ms-agent 详细日志；超时/忙/错误分别见 SSE `error.code` = `timeout|busy|upstream|empty|bad_request`。

底层等价于：

```bash
OPENAI_API_KEY=ollama .venv/bin/ms-agent run --config agent.yaml --query "..."
```

---

## GitHub 与微信小程序（当前状态）

### 1) GitHub：PR #1–#4 已合并；PR #5（v0.5.3 多图对比 + v0.5.4 断线续传/重试 + v0.5.5 换仓候选表/按住语音）待合入

- `main` 已包含 P0 全部代码（PR #1 合并，merge commit `ad6b28f`）。
- `gh` 认证已修好：`~/.zshrc` 里的 `GITHUB_TOKEN` 改为 `GITHUB_TOKEN_DISABLED`（旧值保留可回滚），重新 `gh auth login --web --scopes workflow`，token 存 keyring（含 `workflow` scope）。**新开终端或 `source ~/.zshrc` 后** `gh auth status` 应显示 `workflow`。
- **PR #2 → main** 已合并：https://github.com/laurachencn/personal-invest-agent/pull/2 （CI workflow、v0.5.0 问一问、v0.5.1 截图摄入 + 设计图、README）。
- 分支 **`p1/obs`**：v0.5.2 SSE 心跳 + 观测面板，见 **PR #3**。
- 分支 **`fix/secret-scan-appid`**：脱敏真实微信 AppID + CI 仓库卫生测试，见 **PR #4**。
- 分支 **`feat/p1.1-multi-compare`**：v0.5.3 多图上传 + 原生阶段收益对比表 + 浦发代销同款份额匹配 + 「问一问」悬浮入口 + v0.5.4 断线续传/重试修复 + v0.5.5 换仓替代候选原生表（年化收益率、无净值）+ 按住语音输入（本机 faster-whisper）+ 文档/设计图同步守卫，见 **PR #5**。
- PR 合并后 CI workflow 进 main，后续 push 到 main 也会自动跑 pytest + `invest-agent demo` smoke。

### 2) 微信小程序：体验版（发给朋友玩）

1. 装「微信开发者工具」→ 导入 `apps/miniprogram` 或 `local/mp_share`（真实 / 分享数据）。
2. 生成数据：合成样例 `.venv/bin/invest-agent demo`；真实数据 `build --mode live ... --mp-out apps/miniprogram/data/snapshot.js`。
3. 模拟器有 5 个 tab（体检 / R2·R3 候选 / 穿透 / 换仓·推荐 / 口径与来源）+ 右下角悬浮「问一问」图标；真机点「预览」。「问一问」需先运行 `chat-server`（见上文/`docs/03-CHAT-AGENT.md`）。真机工程 `local/mp_live` 同步 `apps/miniprogram` 的页面/工具文件后可用 `cli preview` 重新生成预览码（`preview-qr.png` 已 gitignore）。
4. **发给朋友**（朋友不能扫你自己的预览码）：
   - 用 CLI 上传开发版：`/Applications/wechatwebdevtools.app/Contents/MacOS/cli upload --project "$PWD/local/mp_share" -v 0.5.1`（`local/mp_share` = 合成持仓 + 四渠道真实排名，**不含真实持仓**；当前 0.4.0 体验版无「问一问」，如需体验需把新版小程序文件同步进 `local/mp_share` 后重新上传；因为是本地服务，体验版真机还需让手机访问到你的 Mac，默认不建议对外分享此 tab）。
   - 打开 mp.weixin.qq.com → 管理 → 版本管理 → 开发版本里点「选为体验版」；
   - 成员管理 → 体验成员 → 加朋友微信号（个人主体上限 **15 个体验成员**）；
   - 发体验版二维码给朋友扫。
   - 体验成员**不是**自己加自己：要先成为体验成员；非朋友/非成员扫体验版会提示无权限。
   - 不要把 `local/mp_preview` 上传（那份带你的真实持仓）；再说一遍：`apps/miniprogram/project.config.json` 里已写入你的 AppID（本地修改，未入库）。
   - 上架正式版不现实（投资理财属金融类目，个人主体不开放，需资质与备案）；体验版/开发版足够玩。

---
## 已知限制（P0 诚实口径）

1. **R1 货币基金暂无数据**：AkShare `fund_open_fund_rank_em` 只含开放式非货币基金（实测 20,774 只，R1=0 行）。因此 R1 低配时没有候选，页面会明确说明原因；R1 持仓在 live 模式会标为「缺数据」而非补零。
2. **混合型-灵活不映射档位**：约 2,200 只（未映射 2,256 只）没有可靠品类 → R 档映射，保留为「未映射」，不参与 R2/R3 候选。
3. **银行理财只能拿到部分渠道的公开货架**：官方没有面向个人的全市场 API。中国理财网信息披露平台（全市场、最权威）页面公开但请求加密且有文字点选验证码；招行代销查询页接口有前端签名；两者都不绕过，仅人工/低频浏览器访问。目前自动接入的是：**兴银理财官网**（R2 5,191 / R3 333，含收益）、**浦发银行官网货架**（5,876 条，含浦银自营与代销，在售 2,131）、**兴业银行官网代销在售货架**（1,686 条）、**中银理财官网个人产品货架**（2,197 条，在售，人民币 1,991）；其余渠道用**截图 OCR / 导入 CSV**。
4. **穿透为估算**：按基金最近披露报告期的前十大重仓 × 持仓权重计算，披露滞后，非实时；部分基金无披露数据会被跳过并列出。
5. **本地 7B 模型**：偶有啰嗦、漏项或复述指令；工具返回是唯一数字来源，网页/小程序为最终展示口径。
6. **截图 OCR 仅 macOS**：依赖系统 Vision 框架（`tools/ocr.swift`，本地运行、不上传图片）；其他系统请用 `--text` 粘贴文字或 `--name/--code`。截图里的产品名按「代码/登记编码优先、名称模糊匹配兜底」，歧义时会要求确认。
7. **换仓规则是个人规则**：同风险 + 同期限档 + 同币种比较；样本 < 5 只时标注「数据不足」；不包含申赎确认时间、份额确认、税费等交易细节，不构成投资建议。
8. **微信小程序体验版**：已可上传体验版发给朋友（体验成员上限 15）；不涉及上架与资质类目。
9. **安全系数是个人规则、不是官方评级**：四部分加权（档位质量分 + 发行机构层级 + 产品类型 + 期限流动性）由本仓库自定义，仅用于把公开货架排成可比较的顺序；不预测是否保本或实际亏损概率。
10. **四渠道收益口径不统一**：只有兴银官网提供近1年区间收益；浦发的收益率字段口径混杂（成立以来/近1月/近3月/近半年/近1年/近七日年化/业绩基准），只原样展示、不参与排序；兴业代销货架不含收益，发行机构 58% 由名称回填、其余按 U 档（+0）；中银理财货架无收益、类型覆盖 68%、期限覆盖 91%（均按公开页面/接口可得信息保守计分）。跨渠道「综合推荐」= 每个渠道各取安全系数最优 1 只并列展示，不是跨渠道收益对比。
11. **期限档来自渠道给出的期限描述**：浦发 `1-3个月 / 3-6个月 / 6-12个月 / 12个月以上 / 1个月以下 / 随时申赎`，兴业 `最短N天 / 期限N天 / 周期N天 / 随时申赎`，中银从产品名解析（`N天` / `N个月` / `N年` / `日开/日计划`）；区间取上限、`N个月以上` 记 N×30+30 天（保守上限）；描述缺失或无法识别时归入「未知」档，不强行猜测。
12. **「问一问」对话（P1，v0.5.3）**：本地 7B/8B 模型 CPU 上单轮 30–110 秒（超时 150 秒）；工具调用靠提示词对齐，7B 偶有漏工具或啰嗦；服务默认单 worker + 全局锁（同时只有一条生成，等锁 45 秒超 503）；会话历史在内存（≤64 会话 × 6 轮），重启即清空；`chat-server` **无鉴权、默认仅监听 127.0.0.1**，`--host 0.0.0.0` 仅限可信局域网；小程序真机需同局域网 + 关闭合法域名校验（明文 HTTP，正式环境需 HTTPS 域名）。**截图摄入**：仅 macOS 可 OCR（非 macOS 返回 `ocr_unavailable`，改用文字输入）；图片仅写临时文件、OCR 后即删，不落盘不上传；截图回显为只读摘要卡（可移除，不可改字）；多图 ≤9 张（单张 1500 字 / 合计 9000 字），`compare_holdings` 一次 ≤8 个产品；对比表只基于本次用户提供的产品，不代表也不读取用户实际持仓；浦发代销仅当匹配到兴银官网同款份额（名称 + 份额字母一致）时才显示 1/3/6/12 月阶段收益，否则显示「—」；7B 的对比结论句偶有措辞瑕疵（如候选个数说错），表格数字全部来自工具 JSON。换仓替代候选同理由服务端原生表展示（每个候选一行 + 年化收益率，不显示净值 / 费率）。**语音输入（v0.5.5）**：按住说话 → 松手本机 faster-whisper 转文字 → 填输入框（可编辑、不自动发送）；依赖可选包 `.[voice]` 与本地模型 `local/asr_models/whisper-small`（未装则 `features.voice_input=false`、按钮禁用、`/api/asr` 503 `asr_unavailable`）；单段 ≤60 s / ≤8 MB，音频只写临时文件读后即删、不上传云端；CPU int8 实测 4–5 s/句，产品代码等专有名词可能有近似转写，可在输入框直接改。ms-agent 仅有 TTS 工具（`edge-tts` 云端），无 ASR / voice agent，本期不接 TTS。**真机连接**：iOS 微信对长静默的 chunked 响应会掐断（`request:fail interrupted`），服务端每 5 s 发 `: ping` 心跳；即使手机切后台/锁屏断开，服务端也会在后台继续跑完并缓存（v0.5.4），前端自动重连续传取回结果，不重跑模型。**观测**：每轮指标写 `logs/chat_turns.jsonl`（不含问答原文），`/metrics` 面板查看（新增 `attachment_count`、`tables` 计数）；未接入外部 APM/OTel，单进程环形 500 条。详见 `docs/03-CHAT-AGENT.md`。

## 目录结构

```
agent.yaml                  ms-agent 配置（LLM、系统提示、MCP 工具接入）
config/risk_buckets.yaml    基金类型 → R1~R4 参考档位映射（启发式，非官方评级）
config/action_rules.yaml    换仓/持有规则（期限分档、分位/差距阈值、样本下限）
config/wealth_issuers.yaml  银行理财公司层级（S/A/B/C，安全系数加分；个人研究用，非官方评级）
src/invest_agent/
  cli.py                    CLI：refresh-funds / refresh-wealth / rank-wealth / advise / build / demo / render / xray / ask / chat / chat-server
  mcp_server.py             MCP Server：10 个只读工具，供 ms-agent 调用
  chat/engine.py            对话引擎（会话历史、超时、事件归一化、错误归类、多图拼接、建议问题；框架无关）
  chat/tables.py            compare_holdings / advise_holding 结果 → 原生表事件（阶段收益 / 替代候选年化）+ 竖线表剥离 + 短结论收敛
  chat/asr.py               本机语音转写（faster-whisper + PyAV 解码；模型 local/asr_models/whisper-small）
  chat/msagent.py           ms-agent 进程内后端（AgentLoader + event sink；关闭 session_log；透传 --data-dir；白名单转发工具结果）
  chat/server.py            Starlette HTTP + SSE 服务（/api/chat /api/screenshot /api/asr /api/suggestions /api/metrics /api/health /api/session/{id} /metrics /）
  chat/telemetry.py         每轮指标（耗时/首字/工具/Token/错误码，不含原文）：内存环形 + logs/chat_turns.jsonl
  chat/intake.py            截图摄入：base64 校验、临时文件即删、本地 OCR、截断与字段提示
  ocr.py                    本地截图 OCR（调用 tools/ocr.swift）
  snapshot.py               数据契约 snapshot.json 的构建与校验（含 advice / ranking）
  render.py                 网页与小程序快照渲染
  core/portfolio.py         组合体检（渠道/品类/档位/收益/缺口/提示）
  core/screener.py          R2/R3 候选筛选（收益窗口、申购状态过滤）
  core/resolver.py          截图/文本 → 产品解析（代码优先、名称模糊、多行/多图提取、多行拼接）
  data/shelf_match.py       浦发代销产品 → 兴银官网同款份额匹配（short_name 精确 / 基础名+份额字母，不猜）
  core/advisor.py           单笔持仓动作引擎（持有/观察/换仓候选/锁定期/到期再配置）
  core/ranking.py           四渠道统一打分：安全系数 + 各渠道推荐板 + 跨渠道综合推荐
  data/funds.py             AkShare 基金榜单拉取与标准化
  data/wealth.py            银行理财 CSV 导入校验
  data/xingyin.py           兴银理财官网公开数据适配器（R2/R3 全量 + 详情 + 阶段收益）
  data/spdb.py              浦发银行官网公开理财货架适配器（POST /api/search，含代销与发行机构）
  data/cib_onsale.py        兴业银行官网公开代销在售货架适配器（静态 HTML 表格 + 发行机构名称回填）
  data/bocwm.py             中银理财官网公开个人产品货架适配器（queryStaticProducts，类型/币种过滤回填）
  data/lookthrough.py       基金前十大重仓穿透（缓存到 local/fund_holdings）
  risk.py                   档位映射
fixtures/                   全合成样例（基金 / 银行理财 / 持仓 / 规则 / 穿透 / 合成截图）
tools/ocr.swift             macOS Vision OCR 助手（本地，中英文）
apps/web/template.html      单文件网页模板（浅/深色，移动端自适应；含「问一问」悬浮入口 + 原生对比表）
apps/miniprogram/           微信小程序原生工程（WXML/WXSS/JS；config.js 配 chatApiBase、utils/chat.js 为纯函数 SSE/UTF-8 解析）
docs/00-PROPOSAL.md         方案与分期（v3，已锁定决策）
docs/02-WEALTH-SOURCES.md   银行理财公开数据源实测 + 两种 Agent 协作模式
docs/03-CHAT-AGENT.md       P1「问一问」：use case、delivery checklist、wire protocol、心跳与观测、运行、测试、限制
docs/design/                设计图与 UX mock（架构+数据流 svg/png、用户流程 svg/png、chat-ux-mock.html + png）
tests/                      pytest 用例（test_chat.py / test_tables.py / test_compare.py / test_mcp.py / test_miniprogram_chat.py / test_repo_hygiene.py + tests/js/*.test.mjs，node:test）
.github/PULL_REQUEST_TEMPLATE.md  PR 模板：含文档与设计图同步 checklist（功能 PR 必须更新 arch / design 文档）
```

---

## 数据契约（snapshot.json）

顶层字段：`schema_version`、`meta`、`portfolio`、`candidates`、`gap_candidates`、`lookthrough`、`advice`、`ranking`、`data_sources`。

- `advice`：`{items[], skipped[], note}`。每项 = 换仓建议引擎结果（action / reasons / peer_stats / alternatives / disclaimer）+ `holding{channel, risk_bucket, amount_cny}`。
- `ranking`：真实货架存在时为 `{as_of, method, channels, issuers, boards, sections, disclaimer}`；fixture 模式为 `null`。

- 所有数值来自本地真实计算；**缺失即留空/标注缺数据，不编造**。
- `meta.mode` 区分 `fixture`（合成样例）与 `live`（真实公开数据）。
- `meta.disclaimer` 为固定免责声明，Web 与小程序顶部均常驻展示。

## 合规与安全

- 不构成投资建议；不提供交易执行；候选清单仅为按用户自定义规则的机械筛选结果。
- `chat-server` 只监听 `127.0.0.1`（默认）、无鉴权、不记录对话内容、无遥测；`--host 0.0.0.0` 仅限可信局域网并会在终端/页面提示。
- 对话只走只读 MCP 工具与本地 Ollama；不向任何外部服务发送问题或持仓数据。
- `local/` 已被 `.gitignore` 忽略：真实持仓、真实理财 CSV、拉取缓存均只留在本机。
- 仓库只包含合成样例数据与 `touristappid`，不含任何真实账号/密钥。
- 未逆向任何需要签名/验证码的金融机构接口。

## License

MIT © 2027 laurachencn
