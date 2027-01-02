# personal-invest-agent

个人投资 Agent（本地优先 · 开源栈）。基于阿里开源的 [ms-agent](https://github.com/modelscope/ms-agent) 搭建，组合穿透体检 + R2/R3 货架筛选 + 单笔持仓换仓建议 + 三渠道（兴银 / 浦发 / 兴业代销）安全系数与综合推荐，交付 **Web 网页** 与 **微信小程序** 两个本地 demo 形态。

> ⚠️ 本项目仅用于个人研究与本地演示，**不构成投资建议**。所有输出均附带固定免责声明；项目不接入任何交易/下单接口；仓库内全部为合成样例数据。

---

## 当前状态：P0.6 本地 demo 可运行（U1 穿透体检 + 三渠道货架安全系数排名 + 换仓建议双端）

已确认的边界与决策：

| 项 | 决策 |
|---|---|
| MVP 场景 | **U1：组合穿透体检 + R2/R3 货架与缺口候选** |
| 投资范围 | 中国大陆可买基金 + 全球公司敞口（银行 / 基金公司 / 支付宝等渠道） |
| 银行理财数据 | **公开渠道拉取**：兴银理财官网（R2/R3 5,524 只）+ 浦发银行官网代销货架（5,876 条，在售 2,131）+ 兴业银行官网代销在售货架（1,686 条）+ **用户截图/脱敏 CSV**（支付宝、银行 App 无公开 API 的渠道） |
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
3. 五个 tab：体检 / R2·R3 候选 / 穿透 / 换仓·推荐 / 口径与来源（顶部 tab 可左右滑动）。

### 用真实公开数据（仍为本地运行）

```bash
# 拉取 AkShare 全量公开基金榜单（约 2 万只），写入 local/funds.csv + local/funds_meta.json
.venv/bin/invest-agent refresh-funds

# 拉取兴银理财官网公开 R2/R3 货架（5,524 只；每档补全 12 只近1/3/6/12月收益+费率，约 1'45"）
.venv/bin/invest-agent refresh-wealth --source xingyin --enrich 12

# 用自己的脱敏持仓/银行理财 CSV + 规则文件构建快照（不提交到 git）
# holdings.csv 可加一列 held_days（已持有天数）→ 自动生成「换仓体检」；
# live 模式默认用 local/wealth_xingyin.csv 做产品池，并自动读取 local/wealth_spdb.csv、local/wealth_cib_onsale.csv 生成安全系数排名
.venv/bin/invest-agent build \
  --mode live \
  --holdings local/holdings.csv \
  --wealth local/wealth_products.csv \
  --rules local/rules.yaml \
  --live-lookthrough \
  --web-out apps/web/index.live.html \
  --mp-out apps/miniprogram/data/snapshot.js
# 可选显式指定：--advice-pool local/wealth_xingyin.csv --spdb-shelf local/wealth_spdb.csv --cib-shelf local/wealth_cib_onsale.csv
```

#### 三渠道公开货架 + 安全系数排名（兴银 / 浦发代销 / 兴业代销）

```bash
# 一次拉齐三个渠道的公开货架（浦发 5,876 条 ~19s；兴业 1,686 条；兴银 5,524 只较慢）
.venv/bin/invest-agent refresh-wealth --source all

# 也可单渠道：--source spdb | cib_onsale | xingyin
# 产物（均在 local/，已 gitignore）：
#   wealth_xingyin.csv       兴银理财官网 R2/R3（含 1/3/6/12 月收益）
#   wealth_spdb.csv          浦发银行官网货架（自营 + 代销，含发行机构 TAName / 收益率 / 收益口径）
#   wealth_cib_onsale.csv    兴业银行代销在售货架（无发行机构、无收益列）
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
- 兴业代销货架页面不披露发行机构与历史收益 → 发行机构按 U 档（+0）保守计分，不臆造。
- 三渠道货架的产品代码**无交集**（兴银∩浦发=0，兴银∩兴业=0，浦发∩兴业=0），去重只能按基础名。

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

> 换仓建议同样进入快照（`advice` 区块）与 Web / 小程序第 4 个 tab「换仓 · 推荐」：`holdings.csv` 有 `held_days` 且产品代码能在产品池匹配到，就会生成卡片；未匹配的代码会列在 `advice.skipped` 并说明原因。`ranking` 为三渠道安全系数排名，fixture 模式为 `null`（合成样例不是真实货架）。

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

## 需要你做的两件事：GitHub token 与微信小程序

### 1) GitHub token（用于推送 CI workflow / 合并 PR）

观察到的现状：`gh auth token` 只有 `repo` scope，**不能推送 `.github/workflows/ci.yml`**（缺 `workflow` scope）。二选一：

| 选项 | 你做什么 | 结果 |
|---|---|---|
| A（推荐） | 终端运行 `gh auth refresh -s workflow`（浏览器点一次授权） | 分支连同 CI workflow 一起推上去，GitHub Actions 自动跑 pytest |
| B | 什么都不做 | 我只推代码（不含 `.github/`），CI 暂时不跑；以后你在 GitHub 网页端补 workflow |

推完后 PR #1 → **Merge（squash）** 即可；之后如要建 release/tag 再告诉我。

### 2) 微信小程序（本地预览，不上架）

1. 安装「微信开发者工具」→ 导入项目 → 目录选 `personal-invest-agent/apps/miniprogram`，AppID 保持 `touristappid`（游客/测试号模式）。
2. 保证 `apps/miniprogram/data/snapshot.js` 最新：合成样例跑 `.venv/bin/invest-agent demo`；真实数据在 `build --mode live ... --mp-out apps/miniprogram/data/snapshot.js` 后把该文件拷贝到 `apps/miniprogram/data/`。
3. 点「编译」即可在模拟器看到 5 个 tab（体检 / R2·R3 候选 / 穿透 / 换仓·推荐 / 口径与来源）；「预览」扫码可在手机真机打开。
4. 不上架 = 不需要注册主体、不需要类目资质、不需要备案域名、不需要服务器（数据全在打包的 `data/snapshot.js` 里）。

---

## 已知限制（P0 诚实口径）

1. **R1 货币基金暂无数据**：AkShare `fund_open_fund_rank_em` 只含开放式非货币基金（实测 20,774 只，R1=0 行）。因此 R1 低配时没有候选，页面会明确说明原因；R1 持仓在 live 模式会标为「缺数据」而非补零。
2. **混合型-灵活不映射档位**：约 2,200 只（未映射 2,256 只）没有可靠品类 → R 档映射，保留为「未映射」，不参与 R2/R3 候选。
3. **银行理财只能拿到部分渠道的公开货架**：官方没有面向个人的全市场 API。中国理财网信息披露平台（全市场、最权威）页面公开但请求加密且有文字点选验证码；招行代销查询页接口有前端签名；两者都不绕过，仅人工/低频浏览器访问。目前自动接入的是：**兴银理财官网**（R2 5,191 / R3 333，含收益）、**浦发银行官网货架**（5,876 条，含浦银自营与代销，在售 2,131）、**兴业银行官网代销在售货架**（1,686 条）；其余渠道用**截图 OCR / 导入 CSV**。
4. **穿透为估算**：按基金最近披露报告期的前十大重仓 × 持仓权重计算，披露滞后，非实时；部分基金无披露数据会被跳过并列出。
5. **本地 7B 模型**：偶有啰嗦、漏项或复述指令；工具返回是唯一数字来源，网页/小程序为最终展示口径。
6. **截图 OCR 仅 macOS**：依赖系统 Vision 框架（`tools/ocr.swift`，本地运行、不上传图片）；其他系统请用 `--text` 粘贴文字或 `--name/--code`。截图里的产品名按「代码/登记编码优先、名称模糊匹配兜底」，歧义时会要求确认。
7. **换仓规则是个人规则**：同风险 + 同期限档 + 同币种比较；样本 < 5 只时标注「数据不足」；不包含申赎确认时间、份额确认、税费等交易细节，不构成投资建议。
8. **微信小程序仅本地预览**：需在微信开发者工具中手动导入 `apps/miniprogram`（AppID 为 `touristappid` 游客模式）；不涉及上架与资质类目。
9. **安全系数是个人规则、不是官方评级**：四部分加权（档位质量分 + 发行机构层级 + 产品类型 + 期限流动性）由本仓库自定义，仅用于把公开货架排成可比较的顺序；不预测是否保本或实际亏损概率。
10. **三渠道收益口径不统一**：只有兴银官网提供近1年区间收益；浦发的收益率字段口径混杂（成立以来/近1月/近3月/近半年/近1年/近七日年化/业绩基准），只原样展示、不参与排序；兴业代销货架不含收益也不含发行机构，按 U 档（+0）保守计分。跨渠道「综合推荐」= 每个渠道各取安全系数最优 1 只并列展示，不是跨渠道收益对比。
11. **期限档来自渠道给出的期限描述**：浦发 `1-3个月 / 3-6个月 / 6-12个月 / 12个月以上 / 1个月以下 / 随时申赎`，兴业 `最短N天 / 期限N天 / 周期N天 / 随时申赎`；区间取上限、`N个月以上` 记 N×30+30 天（保守上限）；描述缺失或无法识别时归入「未知」档，不强行猜测。

## 目录结构

```
agent.yaml                  ms-agent 配置（LLM、系统提示、MCP 工具接入）
config/risk_buckets.yaml    基金类型 → R1~R4 参考档位映射（启发式，非官方评级）
config/action_rules.yaml    换仓/持有规则（期限分档、分位/差距阈值、样本下限）
config/wealth_issuers.yaml  银行理财公司层级（S/A/B/C，安全系数加分；个人研究用，非官方评级）
src/invest_agent/
  cli.py                    CLI：refresh-funds / refresh-wealth / rank-wealth / advise / build / demo / render / xray / ask
  mcp_server.py             MCP Server：7 个只读工具，供 ms-agent 调用
  ocr.py                    本地截图 OCR（调用 tools/ocr.swift）
  snapshot.py               数据契约 snapshot.json 的构建与校验（含 advice / ranking）
  render.py                 网页与小程序快照渲染
  core/portfolio.py         组合体检（渠道/品类/档位/收益/缺口/提示）
  core/screener.py          R2/R3 候选筛选（收益窗口、申购状态过滤）
  core/resolver.py          截图/文本 → 产品解析（代码优先、名称模糊、多行拼接）
  core/advisor.py           单笔持仓动作引擎（持有/观察/换仓候选/锁定期/到期再配置）
  core/ranking.py           三渠道统一打分：安全系数 + 各渠道推荐板 + 跨渠道综合推荐
  data/funds.py             AkShare 基金榜单拉取与标准化
  data/wealth.py            银行理财 CSV 导入校验
  data/xingyin.py           兴银理财官网公开数据适配器（R2/R3 全量 + 详情 + 阶段收益）
  data/spdb.py              浦发银行官网公开理财货架适配器（POST /api/search，含代销与发行机构）
  data/cib_onsale.py        兴业银行官网公开代销在售货架适配器（静态 HTML 表格）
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

顶层字段：`schema_version`、`meta`、`portfolio`、`candidates`、`gap_candidates`、`lookthrough`、`advice`、`ranking`、`data_sources`。

- `advice`：`{items[], skipped[], note}`。每项 = 换仓建议引擎结果（action / reasons / peer_stats / alternatives / disclaimer）+ `holding{channel, risk_bucket, amount_cny}`。
- `ranking`：真实货架存在时为 `{as_of, method, channels, issuers, boards, sections, disclaimer}`；fixture 模式为 `null`。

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
