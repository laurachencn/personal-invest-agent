# personal-invest-agent

个人投资 Agent（本地优先 · 开源栈）。基于阿里开源的 [ms-agent](https://github.com/modelscope/ms-agent) 搭建，组合穿透体检 + R2/R3 货架筛选，交付 **Web 网页** 与 **微信小程序** 两个本地 demo 形态。

> ⚠️ 本项目仅用于个人研究与本地演示，**不构成投资建议**。所有输出均附带固定免责声明；项目不接入任何交易/下单接口；仓库内全部为合成样例数据。

---

## 当前状态：P0 本地 demo 可运行（MVP 聚焦 U1 穿透体检）

已确认的边界与决策：

| 项 | 决策 |
|---|---|
| MVP 场景 | **U1：组合穿透体检 + R2/R3 货架与缺口候选** |
| 投资范围 | 中国大陆可买基金 + 全球公司敞口（银行 / 基金公司 / 支付宝等渠道） |
| 用户输入 | 银行理财等无公开 API 渠道：**脱敏 CSV 手动导入** |
| 基金数据 | AkShare 公开榜单（日频刷新，落本地 `local/funds.csv`） |
| LLM | **本地 Ollama**（OpenAI 兼容端点 `http://127.0.0.1:11434/v1`），后续可切换外部模型 |
| 交付形态 | 本地 demo：网页（单文件 HTML）+ 微信小程序（本地开发者工具预览，**不考虑上架**） |
| 数据合规 | 不逆向中国理财网加密接口、不抓支付宝/银行 App；仓库不含真实持仓与真实 AppID |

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

### 用真实公开基金数据（仍为本地运行）

```bash
# 拉取 AkShare 全量公开基金榜单（约 2 万只），写入 local/funds.csv + local/funds_meta.json
.venv/bin/invest-agent refresh-funds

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

### 与 Agent 对话（ms-agent + 本地 Ollama）

```bash
# 确保 ollama serve 已运行，且已 pull 模型（默认 agent.yaml 使用 llama3.1:8b）
ollama pull llama3.1:8b
.venv/bin/invest-agent ask "我的组合主要缺口是什么？R3 有哪些候选？请列出每个候选的品类和近1/3/6/12个月收益。"
```

说明：
- `ask` 会通过 ms-agent 拉起 MCP server（`invest-agent-mcp` 同款，stdio），只读本地 `local/snapshot.json`。请先 `build` 或 `demo` 生成快照；MCP server 默认读取仓库下 `local/`（可用环境变量 `INVEST_AGENT_HOME` 指定其他目录，CLI 模式同样生效）。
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
3. **银行理财无公开 API**：R2/R3 产品表只能用户从支付宝/银行 App 抄录或导出 CSV；不抓取、不逆向签名与验证码。
4. **穿透为估算**：按基金最近披露报告期的前十大重仓 × 持仓权重计算，披露滞后，非实时；部分基金无披露数据会被跳过并列出。
5. **本地 7B 模型**：偶有啰嗦、漏项或复述指令；工具返回是唯一数字来源，网页/小程序为最终展示口径。
6. **微信小程序仅本地预览**：需在微信开发者工具中手动导入 `apps/miniprogram`（AppID 为 `touristappid` 游客模式）；不涉及上架与资质类目。

## 目录结构

```
agent.yaml                  ms-agent 配置（LLM、系统提示、MCP 工具接入）
config/risk_buckets.yaml    基金类型 → R1~R4 参考档位映射（启发式，非官方评级）
src/invest_agent/
  cli.py                    CLI：refresh-funds / build / demo / render / xray / ask
  mcp_server.py             MCP Server：6 个只读工具，供 ms-agent 调用
  snapshot.py               数据契约 snapshot.json 的构建与校验
  render.py                 网页与小程序快照渲染
  core/portfolio.py         组合体检（渠道/品类/档位/收益/缺口/提示）
  core/screener.py          R2/R3 候选筛选（收益窗口、申购状态过滤）
  data/funds.py             AkShare 基金榜单拉取与标准化
  data/wealth.py            银行理财 CSV 导入校验
  data/lookthrough.py       基金前十大重仓穿透（缓存到 local/fund_holdings）
  risk.py                   档位映射
fixtures/                   全合成样例（基金 / 银行理财 / 持仓 / 规则 / 穿透）
apps/web/template.html      单文件网页模板（浅/深色，移动端自适应）
apps/miniprogram/           微信小程序原生工程（WXML/WXSS/JS）
docs/00-PROPOSAL.md         方案与分期（v3，已锁定决策）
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
