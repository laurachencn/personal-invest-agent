# personal-invest-agent

个人投资 Agent（本地优先 · 开源栈）。基于阿里开源的 [ms-agent](https://github.com/modelscope/ms-agent) 搭建，组合穿透体检 + R2/R3 货架筛选 + 单笔持仓换仓建议，交付 **Web 网页** 与 **微信小程序** 两个本地 demo 形态。

> ⚠️ 本项目仅用于个人研究与本地演示，**不构成投资建议**。所有输出均附带固定免责声明；项目不接入任何交易/下单接口；仓库内全部为合成样例数据。

---

## 当前状态：P0.5 本地 demo 可运行（U1 穿透体检 + 银行理财拉取 / 截图换仓建议）

已确认的边界与决策：

| 项 | 决策 |
|---|---|
| MVP 场景 | **U1：组合穿透体检 + R2/R3 货架与缺口候选** |
| 投资范围 | 中国大陆可买基金 + 全球公司敞口（银行 / 基金公司 / 支付宝等渠道） |
| 银行理财数据 | **公开渠道拉取**（已接入兴银理财官网公开接口，R2/R3 全量 5,524 只）+ **用户截图/脱敏 CSV**（支付宝、银行 App 无公开 API 的渠道） |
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

# 2. 用合成样例生成 demo（快照 + 网页 + 小程序数据）
.venv/bin/invest-agent demo
#   → local/demo/snapshot.json
#   → apps/web/index.html
#   → apps/miniprogram/data/snapshot.js

# 3. 打开网页 demo（仓库已含由合成样例预生成的 apps/web/index.html，可直接打开）
open apps/web/index.html

# 4. 运行测试
.venv/bin/python -m pytest
```

### 微信小程序 demo

1. 微信开发者工具 → 导入项目 → 选择 `apps/miniprogram`（AppID 已配置为 `touristappid` 游客模式）。
2. 已执行 `invest-agent demo` 后会生成 `apps/miniprogram/data/snapshot.js`，直接预览即可。
3. 四步操作：体检 / R2·R3 候选 / 穿透 / 口径与来源。

### 用真实公开数据（仍为本地运行）

```bash
# 拉取 AkShare 全量公开基金榜单（约 2 万只），写入 local/funds.csv + local/funds_meta.json
.venv/bin/invest-agent refresh-funds

# 拉取兴银理财官网公开 R2/R3 货架（5,524 只；每档补全 12 只近1/3/6/12月收益+费率，约 1'45"）
.venv/bin/invest-agent refresh-wealth --source xingyin --enrich 12

# 用自己的脱敏持仓/银行理财 CSV + 规则文件构建快照（不提交到 git）
.venv/bin/invest-agent build \
  --mode live \
  --holdings local/holdings.csv \
  --wealth local/wealth_products.csv \
  --rules local/rules.yaml \
  --live-lookthrough \
  --web-out apps/web/index.live.html \
  --mp-out apps/miniprogram/data/snapshot.js
```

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

### 与 Agent 对话（ms-agent + 本地 Ollama）

```bash
# 确保 ollama serve 已运行，且已 pull 模型（默认 agent.yaml 使用 llama3.1:8b）
ollama pull llama3.1:8b
.venv/bin/invest-agent ask "我的组合主要缺口是什么？R3 有哪些候选？请列出每个候选的品类和近1/3/6/12个月收益。"
```

说明：
- `ask` 会通过 ms-agent 拉起 MCP server（`invest-agent-mcp` 同款，stdio），读取本地 `local/snapshot.json` 与 `local/wealth_xingyin.csv`。请先 `build`/`demo` 生成快照；MCP server 默认读取仓库下 `local/`（可用环境变量 `INVEST_AGENT_HOME` 指定其他目录，CLI 模式同样生效）。
- 可用工具：`get_portfolio_overview`、`list_holdings`、`get_gaps`、`screen_products`、`lookup_product`、`get_lookthrough`、`advise_holding(product, held_days, amount_cny?)`。
- 实测 **llama3.1:8b** 工具调用最稳，回答里的数字均来自工具返回；`qwen2.5:7b-instruct` 在复杂长问句下会漏工具调用，仅在简化提问时可用，故默认用 llama3.1:8b。
- 回答质量仍受 7B 模型限制：结论可能漏掉部分档位或 as_of 行；以网页/小程序与 CLI 的确定性输出为准，模型只做自然语言转述。

底层等价于：

```bash
OPENAI_API_KEY=ollama .venv/bin/ms-agent run --config agent.yaml --query "..."
```

---

## 已知限制（P0 诚实口径）

1. **R1 货币基金暂无数据**：AkShare `fund_open_fund_rank_em` 只含开放式非货币基金（实测 20,774 只，R1=0 行）。因此 R1 低配时没有候选，页面会明确说明原因；R1 持仓在 live 模式会标为「缺数据」而非补零。
2. **混合型-灵活不映射档位**：约 2,200 只（未映射 2,256 只）没有可靠品类 → R 档映射，保留为「未映射」，不参与 R2/R3 候选。
3. **银行理财只有部分渠道可自动拉取**：官方没有面向个人的全市场 API。中国理财网信息披露平台（全市场、最权威）页面公开但请求加密且有文字点选验证码；招行代销查询页接口有前端签名；两者都不绕过，仅人工/低频浏览器访问。目前自动接入的是**兴银理财官网公开接口**（R2 5,191 / R3 333）；其余渠道用**截图 OCR / 导入 CSV**。兴银 R3 仅 333 只、且部分产品仅特定代销渠道可买，跨渠道可买性需自行确认。
4. **穿透为估算**：按基金最近披露报告期的前十大重仓 × 持仓权重计算，披露滞后，非实时；部分基金无披露数据会被跳过并列出。
5. **本地 7B 模型**：偶有啰嗦、漏项或复述指令；工具返回是唯一数字来源，网页/小程序为最终展示口径。
6. **截图 OCR 仅 macOS**：依赖系统 Vision 框架（`tools/ocr.swift`，本地运行、不上传图片）；其他系统请用 `--text` 粘贴文字或 `--name/--code`。截图里的产品名按「代码/登记编码优先、名称模糊匹配兜底」，歧义时会要求确认。
7. **换仓规则是个人规则**：同风险 + 同期限档 + 同币种比较；样本 < 5 只时标注「数据不足」；不包含申赎确认时间、份额确认、税费等交易细节，不构成投资建议。
8. **微信小程序仅本地预览**：需在微信开发者工具中手动导入 `apps/miniprogram`（AppID 为 `touristappid` 游客模式）；不涉及上架与资质类目。

## 目录结构

```
agent.yaml                  ms-agent 配置（LLM、系统提示、MCP 工具接入）
config/risk_buckets.yaml    基金类型 → R1~R4 参考档位映射（启发式，非官方评级）
config/action_rules.yaml    换仓/持有规则（期限分档、分位/差距阈值、样本下限）
src/invest_agent/
  cli.py                    CLI：refresh-funds / refresh-wealth / advise / build / demo / render / xray / ask
  mcp_server.py             MCP Server：7 个只读工具，供 ms-agent 调用
  ocr.py                    本地截图 OCR（调用 tools/ocr.swift）
  snapshot.py               数据契约 snapshot.json 的构建与校验
  render.py                 网页与小程序快照渲染
  core/portfolio.py         组合体检（渠道/品类/档位/收益/缺口/提示）
  core/screener.py          R2/R3 候选筛选（收益窗口、申购状态过滤）
  core/resolver.py          截图/文本 → 产品解析（代码优先、名称模糊、多行拼接）
  core/advisor.py           单笔持仓动作引擎（持有/观察/换仓候选/锁定期/到期再配置）
  data/funds.py             AkShare 基金榜单拉取与标准化
  data/wealth.py            银行理财 CSV 导入校验
  data/xingyin.py           兴银理财官网公开数据适配器（R2/R3 全量 + 详情 + 阶段收益）
  data/lookthrough.py       基金前十大重仓穿透（缓存到 local/fund_holdings）
  risk.py                   档位映射
fixtures/                   全合成样例（基金 / 银行理财 / 持仓 / 规则 / 穿透 / 合成截图）
tools/ocr.swift             macOS Vision OCR 助手（本地，中英文）
apps/web/template.html      单文件网页模板（浅/深色，移动端自适应）
apps/miniprogram/           微信小程序原生工程（WXML/WXSS/JS）
docs/00-PROPOSAL.md         方案与分期（v3，已锁定决策）
docs/02-WEALTH-SOURCES.md   银行理财公开数据源实测 + 两种 Agent 协作模式
tests/                      pytest 用例
```

---

## 数据契约（snapshot.json）

顶层字段：`schema_version`、`meta`、`portfolio`、`candidates`、`gap_candidates`、`lookthrough`、`data_sources`。

- 所有数值来自本地真实计算；**缺失即留空/标注缺数据，不编造**。
- `meta.mode` 区分 `fixture`（合成样例）与 `live`（真实公开数据）。
- `meta.disclaimer` 为固定免责声明，Web 与小程序顶部均常驻展示。

## 合规与安全

- 不构成投资建议；不提供交易执行；候选清单仅为按用户自定义规则的机械筛选结果。
- `local/` 已被 `.gitignore` 忽略：真实持仓、真实理财 CSV、拉取缓存均只留在本机。
- 仓库只包含合成样例数据与 `touristappid`，不含任何真实账号/密钥。
- 未逆向任何需要签名/验证码的金融机构接口。

## License

MIT © 2027 laurachencn
