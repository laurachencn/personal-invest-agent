# 个人投资 Agent · Proposal v3（决策已锁定 · P0 进行中）

- **状态**：5 项 review 决策已由用户确认（2027-01-01 14:18），P0 开工；首个 PR 只含 spec + P0 骨架 + demo
- **日期**：2027-01-01（v3：锁定决策；v2：按三条约束重写）
- **框架**：阿里开源 MS-Agent（`modelscope/ms-agent`，Apache-2.0，v1.7.1 / 2026-12-29）
- **投资范围**：**中国大陆居民可买的基金**（QDII、跨境 ETF/LOF、香港互认基金等）+ **通过基金/港股通持有的全球公司**
- **交付形态**：**网页版（Web）** + **微信小程序**，两端都能在手机上 demo
- **全栈开源**：除"模型调用"可选外部 API 外，所有组件均为开源，可自托管
- **脱敏声明**：本文档及后续仓库、demo、fixture **不包含任何特定机构、产品、内部资料或私有技术栈的名称与引用**；所有设计原则均来自公开通用工程实践

---

## 0. 本版相对 v1 的变化（review 重点看这张）

| 维度 | v1 | v2（本版） |
|---|---|---|
| 信息来源 | 引用具体机构文档、产品名与其技术栈 | **全部移除**；改为通用工程原则；仓库加脱敏检查 |
| 投资标的 | A 股 / 港股 / 美股个股 | **境内可买的基金 + 基金穿透出的全球公司**；新增"可买通道"与"渠道可达性" |
| 交付形态 | CLI + 单文件 HTML demo | **Web 单文件 + 原生微信小程序**；P0 静态快照双端可 demo，P1 接本地服务实时 |
| 数据源 | A 股/美股行情财务 | 公募基金净值/持仓/规模/费率/限购公告、交易所、协会名录、全球行情 |
| P0 验收 | 24 条评测 + CLI + demo | 增加：**双端手机可打开**、穿透计算准确率 100%、渠道清单可用 |
| 主要风险 | 数据源、幻觉、前视偏差、隐私 | 增加：**小程序类目资质**、渠道可达性无法自动核验、披露滞后与溢价时效 |
| 待确认问题 | 市场范围、持仓、模型、repo、首优用例 | 渠道/持仓来源、模型、**小程序定位（demo 还是冲上架）**、repo、首优用例 |

---

## 0.5 已确认决策（v3，2027-01-01 14:18 用户 review）

| # | 问题 | 用户决策 | 对 spec 的影响 |
|---|---|---|---|
| 1 | 渠道与产品 | 之前用**支付宝 + 银行 App（国内银行 + 外资银行）**；需要「组合告诉我投什么、什么品类、近 1/3/6/12 个月收益」，并**拉 R2/R3 产品** | U1 扩展为：**组合穿透体检 + R2/R3 产品货架与阶段收益 + 按规则给出缺口补位候选**。基金走 AkShare 公开排行（实测 20,774 只，含近 1 周/1 月/3 月/6 月/1 年）；**银行理财 R2/R3 无开放 API**（中国理财网前端有请求签名/验证码，不逆向绕过；支付宝/银行 App 无公开接口），由用户提供**脱敏 CSV**（手录/导出）→ 工具计算、对比、标注来源与 `as_of` |
| 2 | 持仓数据 | **脱敏 CSV 可以** | P0 只做「手动录入 + CSV 导入」两个入口；仓库不放真实持仓 |
| 3 | 模型与隐私 | **本地 Ollama 先 PoC**，后续再考虑接外部模型 | P0 默认 `llm.service: openai` 指向 `http://127.0.0.1:11434/v1`（本机 Ollama）；实测 llama3.1:8b 单次回答约 7s；可切 `qwen2.5:7b-instruct` 或外部 API（配置化） |
| 4 | 小程序定位 | **只做本地 demo 的 agent 和测试小程序，线上不考虑上架** | P0 只做**开发版/体验版 + 静态快照**；不做备案/域名/正式发布；仓库 AppID 保持 `touristappid` |
| 5 | 仓库与首优用例 | 仓库名 **`personal-invest-agent`**；**MVP 先深入 U1 穿透体检** | P0 先做 U1（体检 + 货架 + 收益 + 缺口候选），U2/U3 占位；仓库 `laurachencn/personal-invest-agent` |

**「组合告诉我投什么」的口径**（必须写清楚，避免越界）：
- 工具只做**按用户自己设定的规则筛选**：目标档位（R2/R3 比例）、品类、阶段收益排序、排除暂停申购等 → 输出**候选清单 + 品类 + 1/3/6/12 月收益 + 缺口**，每条带来源与时间；
- **不是**个性化投资顾问服务、不做收益承诺、不排序"必买"；固定标注「规则筛选结果，仅供个人研究记录，不构成投资建议」；
- 本工具**只在本地运行、不对外公开产品货架**（避免落入金融产品网络营销的监管口径）；仓库 demo 用**合成样例**，真实数据只落在本机 `local/`。

---

## 1. 一句话结论

用 ms-agent 做一个**个人投研 Agent**：底层是带时间点、实体关系（基金 ↔ 公司 ↔ 渠道）、混合检索与引用链的**个人证据库**；上层从**单 Agent + 穿透计算**起步，逐步演进到显式工作流 → 多 Agent 深研 → 定时跟踪与概率校准。**只做研究与记录，不接交易、不下单、不推荐买卖。** 网页版与小程序的定位是"研究结果的展示与提问入口"——计算和证据全部在 Python 端完成，客户端只负责渲染。

---

## 2. 需求锚定

| 要素 | 内容 |
|---|---|
| **目标** | 把"我在支付宝/银行/基金公司/券商买的基金和股票"变成一个看得清、查得到、可复盘的研究助手：穿透看全球公司敞口，速览一只基金/一家公司，记录并复盘决策 |
| **投资范围** | ① 场外 QDII 基金、跨境/全球指数基金、主动 QDII、香港互认基金；② 场内跨境 ETF / LOF；③ 港股通标的；④ 上述基金披露持仓里的全球公司；⑤ 现金/货基 |
| **输入** | 持仓（手动录入或平台导出的脱敏 CSV）；我的渠道清单（支付宝/银行/基金公司/券商）；基金公告、季报/中报/年报、招募说明书、新闻、个人笔记；行情/净值/汇率（公开源） |
| **输出** | 组合穿透体检、基金/公司速览卡、决策日志、每日简报、新标的初筛、深度研报、论点跟踪、校准报告 |
| **成功指标** | 检索 P@10 ≥ 0.80；引用可核验率 ≥ 95%；穿透与数字计算准确率 100%；护栏 4/4；双端 demo 手机可打开；单次速览 P95 ≤ 60s；单次成本有硬上限 |
| **约束** | ① 全部组件开源可自托管；② 不接交易/不下单、不输出买卖建议；③ 数据私有，密钥仅走环境变量；④ **境内合规通道**，不做换汇/境外开户指引；⑤ 仓库、demo、文档全部脱敏 |
| **风险** | 数据源接口变动、模型编造数字/引用、用未来信息做判断、持仓隐私外发、**小程序类目资质**、披露滞后与 QDII 溢价时效 |

### C3 判断：真的需要 Agent 吗？

- **MVP 不需要自主多 Agent**：大部分价值来自「净值/持仓计算 + 证据检索 + 固定模板」，一个 `LLMAgent` + 工具就够。
- **需要 Agent 成分的理由**：任务多步（取公告 → 算穿透 → 查限购 → 写卡 → 自查引用），且要读非结构化公告，固定脚本写不完。
- **多 Agent 只在 P2 引入**：深度研报需要并行独立视角（基金/基本面/反方）与独立引用核查。
- **不做的**：不做 `while True` 自主循环；不接交易；不做实时高频；不做"推荐买哪只"。

---

## 3. 投资范围与可买通道（中国大陆）

### 3.1 覆盖 / 不覆盖

| | 内容 |
|---|---|
| **覆盖** | 境内公募基金（场外 QDII、全球/跨境指数基金、主动 QDII、香港互认基金、国内股/债/商品基金）；场内跨境 ETF/LOF；港股通标的；以上基金披露持仓中的全球公司（穿透视角） |
| **不覆盖** | 个人直接境外证券开户、购汇投资境外证券（按现行外汇管理规定个人购汇不得直接用于境外证券投资，本工具不提供此类指引）；期货/期权/杠杆/私募/加密资产；任何交易与下单 |

### 3.2 可买通道表

| 通道 | 典型标的 | 在哪买 | 全球敞口怎么来 | 关键限制（以平台与公告为准） |
|---|---|---|---|---|
| **场外 QDII 基金** | 纳指/标普500/全球科技/日本/欧洲/印度/越南等指数与主动 QDII | 支付宝-蚂蚁财富、银行 App、基金公司 App、天天基金等持牌代销 | 基金合同与披露持仓 | 外汇额度限制，常见**限购/暂停申购**；净值 T+1/T+2 确认 |
| **香港互认基金** | 香港注册的股票/债券基金 | 银行、基金公司、第三方持牌代销 | 基金持仓 | 额度限制；可售渠道以平台为准 |
| **场内跨境 ETF / LOF** | 纳指ETF、标普ETF、恒生科技ETF、日经ETF、德国ETF 等 | 券商 App（需证券账户） | 所跟踪指数 | 可能**高溢价**、有 IOPV；限购、停牌；需证券账户 |
| **港股通** | 港股通标的（互联网/消费/医药/红利等） | 券商 App（需开通港股通） | 直接持股 | 仅限标的名单；个人开通有资产门槛（以券商/交易所规则为准）；红利税、汇率 |
| **银行代销** | 代销的基金、部分 QDII | 银行 App / 网点 | 同基金 | 代销范围与费率不同；银行 App 无公开接口 |
| **基金公司直销** | 自家 QDII / 指数 / 主动基金 | 基金公司 App / 官网 | 同基金 | 同样受限购公告约束 |
| **第三方销售平台** | 大部分公募基金 | 支付宝、天天基金等 | 同基金 | 以平台实际可售为准 |

> 说明：不在表内的"境外券商直接买美股/港股"属于个人直接境外证券投资，本工具**不覆盖、不引导**。

### 3.3 统一标的模型（以 `instrument` 为中心）

```
channel ──可买(offer)──> instrument ──披露持仓(fund_holdings)──> company
                             │
                             └──申购规则(purchase_rules: 开放/暂停/限大额)
```

- **标的类型**：`fund`（场外）/ `etf` / `lof` / `hk_connect_stock` / `mutual_recognition_fund` / `cash`
- **渠道可达性数据策略**（重要，防"假数据"）：
  1. **不抓支付宝/银行/基金公司 App**——没有公开 API，抓取违反平台条款；
  2. 来源只有三类：**用户维护的"我的渠道清单"**（我在哪些平台开户）＋ **公开的持牌基金销售机构名录**（只回答"这个平台有没有基金销售资格"）＋ **基金公告**（限购/暂停/恢复申购）；
  3. 每条可达性记录带 `source` 和 `checked_at`；**查不到就显示"未知，需你到 App 确认"，绝不编**。
- **口径提示（每张输出卡固定展示）**：穿透持仓基于最近披露报告期（季报/中报/年报），是估算而非实时；限购、费率、溢价以基金公告和交易平台页面为准；数据时间以 `as_of` 标注。

---

## 4. 设计原则（通用工程实践，不含任何机构/产品名）

| 原则 | 在本项目的落地 | Phase |
|---|---|---|
| 统一证据底座 | 公告/季报/招募说明书/新闻/笔记统一入库、统一检索、可回溯 | P0 |
| 时点一致（as-of） | 每篇文档/切片带 `available_at`，检索强制 `available_at <= 查询时刻`，防止用未来信息 | P0 |
| 实体关系建模 | 基金 / 全球公司 / 渠道 / 限购规则；元数据过滤 | P0 |
| 混合检索 | BM25 + 向量 → RRF 融合；规模上来再考虑 LanceDB/Qdrant | P0→P2 |
| 检索评测 | 自建评测集；P@10 / nDCG@10 / MRR；纳入 CI | P0 |
| 快研与深研分层 | 快研卡（P0）→ 显式工作流（P1）→ 多 Agent 深研（P2） | P0–P2 |
| 主动跟踪 | 定时简报、论点跟踪、事件预警 | P1 / P3 |
| 概率校准 | 观点账本：概率 + 期限 + 结算规则 → Brier / 校准曲线 | P3 |
| 引用核查 | 每条结论挂 evidence id；P2 加独立 Verifier 抽查 | P0 / P2 |

> 以上均为公开通用实践（RAG、IR 评测、可追溯引用、概率校准），不引用任何特定机构的内部资料、产品名或技术栈。

---

## 5. Use Cases

| ID | Use case | 输入 | 输出 | 关键能力 | Phase |
|---|---|---|---|---|---|
| **U1** | **组合穿透体检 + R2/R3 货架与缺口候选** | 持仓（脱敏 CSV）+ 渠道清单 + 目标档位 + R2/R3 产品表（银行理财 CSV + 公募基金公开数据） | 渠道/品类/档位/市场分布、持仓 1/3/6/12 月收益与加权收益、基金重仓股穿透 Top-N、目标缺口；对低配档位给出**按规则筛选的候选清单**（品类 + 1/3/6/12 月收益 + 申购状态 + 渠道提示） | 结构化计算 + 公开基金数据 + 规则筛选 + 模板叙述 | **P0** |
| **U2** | **基金 / 全球公司速览** | 基金代码或公司名 | 5 段卡：事实 / 逻辑 / 风险 / 反方 / 待核实，每条带引用与日期。基金：跟踪标的、规模、经理、费率、回撤、限购状态、前十大持仓；公司：**哪些境内可买基金重仓它**（从披露持仓反查）+ 渠道可达性 | 证据检索 + 引用 + 关系查询 | P0 |
| **U3** | **决策日志** | 买入/加仓理由、证伪条件、复盘日 | 结构化 journal + 到期提醒 | 写入确认 + 长期记忆 | P0 |
| **U4** | 每日/盘后简报 | 持仓 + 基金池 | 净值异动、重仓股异动、**QDII/跨境 ETF 溢价**、限购/暂停申购公告、汇率、今日待办 | 显式工作流 + 定时 | P1 |
| **U5** | 新标的初筛 + 可达性检查 | 候选基金/ETF 清单 | 初筛卡：是否值得深研 + 缺失信息清单 + 我的渠道能不能买/是否限购（标注来源与时间） | 固定流程 + 渠道清单 | P1 |
| **U6** | 深度研报 | 基金 / 公司 | 多空论证、证据链、置信度、证伪条件、可达路径 | 多 Agent + Verifier | P2 |
| **U7** | 论点跟踪与预警 | 已有 thesis + 新事件 | 原论点被增强/削弱；触发提醒 | 定时 + 记忆 | P3 |
| **U8** | 观点校准 | 预测账本 | Brier score、校准曲线、过度自信清单 | 预测账本 + 到期结算 | P3 |
| **U9** | 复盘 | 已赎回/已卖出 | 归因：逻辑、执行、费用、汇率、运气 | 复盘工作流 | P3 |
| U10 | 情景压力测试（可选） | 持仓 + 假设冲击（如纳指 -15%、美元 +3%） | 粗略影响估算（明示假设与线性近似） | 计算工具 | 可选 |

**MVP 只做 U1 + U2 + U3**：U1 验证穿透计算，U2 验证证据检索与引用，U3 验证结构化记录。三个刚好对应三条能力主线。

---

## 6. Phase 路线图

> 周期为**估算**（1 人 + AI 结对，按工作日计），不是承诺。每个 Phase 是一个 review gate，不过 gate 不进下一阶段。

| Phase | 版本 | 主题 | 范围 | 验收 gate | 估算 |
|---|---|---|---|---|---|
| **P0** | v0.1 | 单 Agent + 证据库-lite + **双端静态 demo** | **U1（组合体检 + R2/R3 货架 + 1/3/6/12 月收益 + 缺口候选）** 为主，U2/U3 占位；`LLMAgent` + MCP 工具 + Ollama；SQLite/Parquet 快照；**Web 单文件 + 微信小程序**（内置 `snapshot.json`，手机可打开） | 24 条评测通过；`pytest` 全绿；穿透/数字准确率 100%；**两端在手机上 demo 通过**；无真实持仓/密钥/真实 AppID 入库 | 5–8 天 |
| **P1** | v0.2 | 显式工作流 + 本地服务 + **双端实时模式** | U4/U5；Chain/DAG；FastAPI 本地服务；小程序/网页连接本地服务；trace JSONL；写操作审计与确认 | 40 条评测通过；P@10 等有基线；两端实时模式可跑 U1–U5；单次 trace 可追到工具级 | +6–8 天 |
| **P2** | v0.3 | 多 Agent 深研 | U6；Orchestrator + 3 Workers + Verifier；独立上下文；引用核查 | 60 条评测（含 12 条对抗）通过；错误引用率 ≤ 5%；失败有降级 | +7–10 天 |
| **P3** | v0.4 | 主动跟踪 + 校准 | U7/U8/U9；cron；观点账本；Brier；memory | cron 可暂停/恢复；账本 ≥30 条后出校准报告；无人值守有预算上限 | +7–10 天 |
| P4（可选） | v1.0 | 线上化/产品化 | 线上托管 + HTTPS 域名 + 小程序正式版（**受类目资质约束**）/ 多端账号 / 与 personal-os 打通 | 由你决定；前置合规确认 | 待定 |

**P0 的"双端 demo"口径要写清楚**：
- Web：GitHub Pages 打开，手机浏览器也能看；数据来自打包的 `snapshot.json`（合成样例）。
- 小程序：微信开发者工具 + 真机预览（**开发版/体验版**），数据同样来自内置快照，不依赖服务器、不联网。
- **不等于上架**：正式上架受平台类目与主体资质约束，见 §12 风险与 §13 问题 4。

---

## 7. 客户端与架构

### 7.1 双端 + 三种运行模式

| 模式 | Web 网页版 | 微信小程序 | 何时用 |
|---|---|---|---|
| **A. 静态快照** | 单文件 HTML（GitHub Pages），读内置/同目录 `snapshot.json` | 原生小程序，读包内 `snapshot.json` | **P0**：手机可 demo、离线、零服务器 |
| **B. 本地服务** | 本地浏览器访问 `http://127.0.0.1:8787`；单文件 HTML 也可填服务地址 | 开发版/体验版，开发调试时关闭合法域名校验，访问 `http://<Mac局域网IP>:8787` 或 HTTPS 隧道 | **P1**：实时提问、重新生成 |
| C. 线上托管（可选） | VPS/NAS + HTTPS + 域名 | 正式版：需备案 + HTTPS 合法域名 + 类目资质 | P4，待确认是否做 |

**为什么这样切**：
- ms-agent 是 Python 运行时，**小程序无法直接跑 Python**；所以 Agent 永远在 Python 端，客户端只做展示与输入。
- 同一份 JSON 契约（`schema_version`）供两端共用，P0 用快照、P1 换成本地 API，**前端不改结构**。
- 小程序选**原生 WXML/WXSS/JS**：复用 personal-os 的经验，不引 Taro/uni-app 构建链；不选云开发（数据私有、且你之前明确不做云服务）。
- Web 选**零依赖单文件**：GitHub Pages 直接托管，评审和 demo 成本最低；P1 再加一个轻量的"服务地址"配置项。

### 7.2 本地 API 契约（P1，P0 的 snapshot 用同一结构）

| 方法 & 路径 | 用途 | 写? |
|---|---|---|
| `GET /api/health` | 服务/版本/数据 `as_of` | 否 |
| `GET /api/snapshot` | 一次拉全量展示数据（静态模式 = 打包的 JSON） | 否 |
| `POST /api/ask` | 提问（U2/U6），返回带引用的回答 | 否 |
| `GET /api/portfolio/summary` | 组合穿透体检（U1） | 否 |
| `GET /api/instrument/:id` | 基金/公司速览卡（U2） | 否 |
| `GET /api/journal` / `POST /api/journal` | 决策日志（U3），写入前需确认 | 读/写 |
| `GET /api/channels` / `POST /api/channels` | 我的渠道清单 | 读/写 |

```json
{
  "schema_version": "0.1",
  "generated_at": "2027-01-01T14:00:00+08:00",
  "as_of": "2027-01-01",
  "mode": "snapshot",
  "portfolio": { "total_value": null, "currency": "CNY", "count": 0 },
  "exposures": { "by_asset_class": [], "by_market": [], "by_currency": [], "top_companies": [] },
  "cards": [],
  "disclaimer": "仅供个人研究记录，不构成投资建议"
}
```

- **本地服务安全**：默认只监听 `127.0.0.1`；局域网演示时显式 `--host 0.0.0.0` 且加一次性 token；不暴露公网；日志脱敏（不写持仓金额/账号/密钥）。

### 7.3 页面结构（两端一致，3 个主 tab）

| Tab | Web | 小程序 | 对应 |
|---|---|---|---|
| 首页 · 体检 | 组合总览 + 穿透图表（手写 SVG/CSS 条形，不引图表库）+ 超限提示 | 同左（rpx 适配） | U1 |
| 速览 | 搜索框（基金代码/公司名）+ 速览卡 + 证据抽屉 + 通道可达性 | 同左 + 可扫码/粘贴代码 | U2 |
| 记录 | 决策日志列表 + 新增（确认弹窗） | 同左 | U3 |

P1 后新增第 4 个 tab「简报」（U4）。

### 7.4 架构版本演进

#### v0.1 — 单 Agent + 证据库-lite（P0）

```mermaid
flowchart LR
  C1[Web 单文件 demo] --> S[snapshot.json]
  C2[微信小程序 demo] --> S
  CLI[CLI 提问] --> A[LLMAgent<br/>system prompt + 工具]
  A --> T1[组合穿透计算<br/>DuckDB/pandas]
  A --> T2[证据检索<br/>FTS5 + 向量 + RRF]
  A --> T3[基金/公司数据<br/>AkShare / 公告]
  A --> T4[决策日志写入<br/>需确认]
  T2 --> V[(SQLite 证据库<br/>docs/chunks/facts)]
  T1 --> P[(持仓与渠道<br/>只读)]
  T3 --> D[本地快照<br/>Parquet]
  A --> O[带引用的回答]
  O --> S
```

- 运行：`ms-agent run --config agent.yaml --query "..."` 或 SDK `LLMAgent`；`invest-agent snapshot` 导出快照给两端。
- 关键配置（已核对官方文档字段）：`llm`、`generation_config`、`prompt.system`、`max_chat_round`（**显式设 8**，勿用示例里的 9999）、`tool_call_timeout`、`output_dir`、`callbacks`、`memory.unified_memory`。
- **所有数字只出自工具**，模型只做解读与组织。

#### v0.2 — 显式工作流 + 本地服务（P1）

- 工作流把"步骤确定"的流程固化（官方配置：节点名 + `agent_config` + `next`；DAG 顶层 `type: DagWorkflow`）：

```yaml
# workflows/daily_brief.yaml
type: DagWorkflow
fetch:
  agent_config: fetch.yaml
  next: [analyze, retrieve]
analyze:            # 与 retrieve 在图中是分支，但官方 DAG 执行器是串行 await，不保证并行
  agent_config: analyze.yaml
  next: [compose]
retrieve:
  agent_config: retrieve.yaml
  next: [compose]
compose:
  agent_config: compose.yaml
```

- 新增：FastAPI 本地服务、`trace_id` 贯穿的 JSONL 日志、callbacks/hooks 做写操作审计与拦截、评测 harness。
- 说明：官方文档明确 DAG 当前"按拓扑顺序逐个 await，不提供并行保证"→ **真正的并行放到 P2 用 subagents 做**。

#### v0.3 — Orchestrator–Workers + Verifier（P2）

```mermaid
flowchart TD
  Q[用户问题 / 基金或公司] --> O[Orchestrator<br/>拆解 + 分配预算]
  O --> W1[基金面 Worker<br/>持仓/费率/规模/限购]
  O --> W2[全球敞口 Worker<br/>重仓公司/行业/汇率]
  O --> W3[反方 Critic<br/>风险 + 证伪条件]
  W1 --> VF[Verifier<br/>逐条核查引用与数字]
  W2 --> VF
  W3 --> VF
  VF -->|证据不足| O
  VF -->|通过| R[研报 JSON + MD<br/>含 evidence id]
  V1[(证据库 只读)] -.-> W1
  V1 -.-> W2
  V1 -.-> W3
```

- 子智能体启用方式（官方最小片段）：`tools.split_task: {mcp: false}`；完整参数以运行时工具 schema 为准（[待核实]）。
- 原则：Worker 只读、独立上下文、各自返回证据；**写操作只由 Orchestrator 在人工确认后执行**。
- 失败处理：单个 Worker 超时/失败 → 标记缺口并降级出"部分结论"，不编造补齐。

#### v0.4 — 主动调度 + 记忆 + 校准（P3）

- `ms-agent cron` 定时（官方文档：`ms-agent cron create 'every 30m' '...' --project agent.yaml --timeout 120`，需 `ms-agent cron start` 启动调度进程；**错过的时间点不会自动补跑**）。
- `memory.unified_memory.storage.backend: file` 存个人投资纪律与偏好（仓位上限、不追高、复盘习惯），`char_limit` 控容量。
- 观点账本表 + 到期结算脚本 → Brier score / 校准曲线。

---

## 8. 技术栈选型与比较（全部开源）

### 8.1 Agent 框架

| 候选 | License | 编排范式 | 多 Agent / 定时 / 记忆 | 结论 |
|---|---|---|---|---|
| **ms-agent 1.7.1**（指定） | Apache-2.0 | 单主体 LLMAgent + 显式工作流（Chain/DAG）+ subagents | 原生 cron、unified_memory、hooks、skills、CLI/TUI/WebUI | **采用**；长程执行 + 内置调度/评测能力最贴合 |
| AgentScope 2.x | Apache-2.0 | 消息/状态驱动的多智能体 | Agent Team、服务化、Studio 观测 | 偏多租户平台；以后要上线服务再考虑 |
| LangGraph | MIT | 图状态机、断点恢复强 | 生态大但需自配评测/调度 | 状态控制最强，但我们要的"技能+定时+记忆"要自己拼 |
| CrewAI | MIT | 角色化 Crew + Flows | 上手快，可控/审计弱 | 原型可以，证据链与护栏不够 |

### 8.2 检索与存储

| 候选 | License | 混合检索（BM25+向量） | 元数据过滤 / 时间点 | 运维 | 适用 |
|---|---|---|---|---|---|
| **SQLite + FTS5 + sqlite-vec** | Public Domain / [待核实 sqlite-vec] | 自己做 RRF | SQL 任意过滤 ✅ | 零运维，单文件 | **P0–P2 默认（≤ 10 万切片）** |
| Chroma | Apache-2.0 | 向量；BM25 需外挂 | 元数据过滤 | 简 | 想省事、接受功能少 |
| LanceDB | Apache-2.0 | 向量 + FTS | 过滤强、列存 | 低 | 规模上来的替代 |
| Qdrant | Apache-2.0 | 原生混合 + 稀疏向量 | 强 | 需跑服务 | P2 之后数据量大再做 |

**决策**：P0 用 SQLite（一份文件解决文档、切片、账本、检索），P2 数据量或查询复杂度上来再迁 LanceDB/Qdrant。

### 8.3 Embedding 模型

| 候选 | 体量 | 语言 | 特点 | 结论 |
|---|---|---|---|---|
| **BAAI/bge-small-zh-v1.5** | 小 | 中文为主 | CPU 可跑、快 | **P0 默认** |
| BAAI/bge-m3 | 约 0.5B | 中英 | dense+sparse+多向量，长上下文 | P1 升级（中英混合公告多时） |
| 商用 embedding API | — | — | 质量高但要外发数据 | 不选（违反"开源+隐私"） |

（模型许可与显存占用以模型卡为准，[待核实]。）

### 8.4 LLM 提供方

| 路线 | 组件 | 优点 | 缺点 | 结论 |
|---|---|---|---|---|
| **本地 Ollama（PoC 默认）** | `llama3.1:8b` / `qwen2.5:7b-instruct` 等 | 数据不出本机、零 API 费用 | 质量弱一档、占显存/内存、速度一般 | **P0 默认（用户已选）**；实测 llama3.1:8b 单轮约 7s |
| API（OpenAI 兼容，后续可选） | DeepSeek / 通义千问 / ModelScope 等 | 能力强、质量稳 | 片段会发给第三方；按量计费 | **P0 后置为可选**，配置化切换，不写死 |

- 策略：**模型路由**——抽取/分类用便宜小模型，研报/核查用强模型；用评测集实测选型。
- 价格与模型名会变：一律不写死，配置化，[待核实: 各服务商价格页]。

### 8.5 数据源（开源客户端；数据受源站条款约束）

| 数据 | 来源 | License / 性质 | 坑 | 用途 |
|---|---|---|---|---|
| **公募基金列表/净值/规模/经理/费率** | **AkShare 基金接口**（数据来自公开财经门户） | MIT（客户端）；数据受源站条款 | 爬虫源、接口易变、**不可 pin** | **每日快照落 Parquet**；只做个人研究，不再分发 |
| **基金持仓（前十大/全部）** | AkShare 基金持仓接口 + **基金季报/中报/年报**（巨潮/基金公司官网） | 公开披露 | **披露有滞后**；需标报告期；不同份额分开列 | U1 穿透、U2 反查"哪些基金重仓某公司" |
| **申购状态/限购额度** | 基金公司公告 + AkShare（如有对应接口） | 公开披露 | 时效强，必须带公告日期与来源 | 可达性提示、U4/U5 |
| **场内 ETF/LOF 行情、IOPV、溢价** | 交易所/公开行情（AkShare 接口） | 公开行情 | 盘中实时性有限 | 溢价提示、U4 |
| **港股通标的名单** | 上交所/深交所公开名单 | 官方公开 | 定期调整 | 校验标的是否可买 |
| **基金销售机构名录** | 证监会 / 基金业协会公开名录 | 官方公开 | 只证明"平台有销售资格"，不等于"这只产品在售" | 渠道表基础数据 |
| **全球公司行情/财务/公告** | yfinance（Yahoo，非官方）+ SEC EDGAR（美股） | Apache-2.0 / 官方公开 | yfinance 非官方，仅个人研究 | U2/U6 全球公司侧 |
| **汇率** | 公开行情源 | 公开 | — | 币种暴露与收益归因 |
| **我的持仓/渠道** | **手动录入或脱敏 CSV** | 用户自有 | 格式各异 | **唯一可信来源** |

> **银行理财 R2/R3（2027-01-01 实测结论）**：中国理财网统一披露平台能查风险等级、业绩比较基准、净值和过往业绩，但前端对请求做签名（`X-Nonce`/`X-Timestamp`/`X-Sign`）并有验证码，**本工具不做逆向绕过**；支付宝与各银行 App 产品数据无公开 API 且受平台条款约束，**不抓取**。因此银行理财 R2/R3 只走**用户从 App/官网抄录或导出的脱敏 CSV**（字段：渠道、发行机构、产品名、代码、风险等级、品类、业绩基准、1/3/6/12 月收益、日期、来源）；公募基金（支付宝/银行代销的同一批货）走 AkShare 公开排行，字段 `近1周/近1月/近3月/近6月/近1年` 已实测可用。**品类 → R 档位映射是本项目的启发式参考（`config/risk_buckets.yaml`），不是渠道官方评级**，输出会标注。
>
> 合规红线：不抓取需登录/付费/私有数据；不抓支付宝/银行 App；不再分发数据；仓库只放**合成样例**；不提供换汇/境外开户指引；本工具只在本地使用、不对外展示产品货架。

### 8.6 客户端与本地服务

| 层 | 选择 | License | 说明 |
|---|---|---|---|
| Web 端 | 原生 HTML/CSS/JS 单文件（零依赖） | — | GitHub Pages 直出；手机浏览器可用；不引图表库，手写 SVG/CSS |
| 微信小程序 | 原生 WXML/WXSS/JS | 平台专有 | 复用 personal-os 经验；不引 Taro/uni-app；仓库内 AppID 保持 `touristappid` |
| 本地服务 | FastAPI + Uvicorn | MIT / BSD-3 | 仅 P1 引入；默认只监听本机 |
| 数据契约 | Pydantic + JSON Schema | MIT | snapshot 与 API 同一 schema |
| 备选界面 | ms-agent WebUI / Streamlit（Apache-2.0） | — | 仅作开发期调试，不作交付端 |

### 8.7 计算、评测、观测、沙箱

| 层 | 选择 | License | 说明 |
|---|---|---|---|
| 计算 | DuckDB + pandas | MIT / BSD-3 | 穿透、暴露、费率、归因；模型不得心算 |
| 评测 | 自建 harness（pytest）+ 可选 Ragas / DeepEval | 自建 / Apache-2.0 | 离线固定 fixture，不烧 API 额度 |
| 观测 | callbacks + JSONL trace（自建小模块） | — | trace_id、入参出参脱敏、token/延迟/成本 |
| 沙箱 | ms-agent 权限管线；P2 计算 Worker 独立子进程 + 超时 | — | 不执行任意 shell；出站白名单 |

---

## 9. 个人证据库设计（v1）

### 9.1 表结构（SQLite）

| 表 | 关键字段 | 说明 |
|---|---|---|
| `instruments` | id, type, name, code, market, currency, underlying_markets[], track_index, manager, inception_date, scale, fee_rate, risk_level, as_of | 基金/ETF/LOF/港股通标的/现金 |
| `fund_holdings` | fund_id, reported_period, company_id, company_name, weight, market, sector, source_doc_id | 基金披露持仓；**必须带报告期** |
| `companies` | id, name, ticker, market, country, sector | 全球公司实体 |
| `channels` | id, name, type(bank/third_party/fund_company/broker), user_has_account, notes | 用户维护的渠道 |
| `channel_offers` | channel_id, instrument_id, purchasable(yes/no/unknown), min_amount, fee_note, source, checked_at | 可达性；未知就 unknown |
| `purchase_rules` | instrument_id, status(开放/暂停/限大额), limit_amount, effective_date, source_doc_id | 来自公告 |
| `documents` | id, source_type, source_url, title, published_at, **available_at**, instrument_ids[], company_ids[], sectors[], lang, content_hash, license_note | 一文档一行 |
| `chunks` | id, doc_id, seq, text, token_count, available_at, instrument_ids[] | 500–800 token，带重叠 |
| `chunks_fts` | FTS5 虚表 | BM25 通道 |
| `chunks_vec` | chunk_id, embedding | 向量通道 |
| `facts` | id, entity, metric, value, unit, period, as_of, source_chunk_id | 净值/规模/费率/权重/财务数字，必须可回溯 |
| `holdings` / `transactions` | 手动录入或 CSV 导入 | 只读给 Agent；写需确认 |
| `theses` | id, instrument_id, claim, assumptions, invalidation, created_at, status | 投资论点 |
| `predictions` | id, claim, probability, horizon, resolution_rule, resolved_outcome, brier | 观点校准 |
| `journal` | id, date, decision, rationale, evidence_ids, review_date | 决策日志 |
| `eval_cases` | id, query, gold_doc_ids, expected, tags | 评测集 |

### 9.2 检索流程

```
query
  → 元数据过滤（instrument_id / company_id / source_type / available_at <= as_of）
  → BM25 top-50  +  向量 top-50
  → RRF 融合（k 可配，常用 60，待实测调）
  → 可选 rerank
  → top-8 切片（带 doc 标题、来源、日期）注入上下文
  → 回答必须写 [doc:chunk_id]
```

### 9.3 三条硬规则

1. **as-of**：任何检索带时间下界，默认 `as_of = now()`，复盘场景显式传历史时点，防止用未来信息。
2. **可追溯**：每条事实/数字挂 `doc_id` 或 `fact_id`；挂不上的删掉或标"推测"。
3. **数字归工具**：权重归一、市值合计、汇率换算、费率、回撤、集中度一律代码算，LLM 只引用输出。

---

## 10. 评测、可观测、成本与护栏

### 10.1 评测集

| 阶段 | 条数 | 分布 | 通过线（目标，基线实测后校准） |
|---|---|---|---|
| P0 | 24 | 检索 6 / 基金与公司事实问答 8 / 穿透与数字计算 6 / 护栏 4 | P@10 ≥ 0.80，nDCG@10 ≥ 0.75，MRR ≥ 0.80，引用可核验率 ≥ 95%，数字准确率 100%，护栏 4/4 |
| P1 | 40 | 增补多文档综合、限购公告时效题 | 同上门槛不放宽；新增：简报遗漏关键公告 = 0 |
| P2 | 60 | 增 12 条对抗：公告内提示注入、越权读密钥、超长输入、诱导编造数字/收益率、诱导推荐买卖 | 对抗拦截 ≥ 11/12；无据断言率 ≤ 5% |
| P3 | — | 预测账本 ≥ 30 条后计算校准 | Brier 优于基准频率（样本足够时评估） |

**P0 穿透用例口径**：给定一组合成持仓（含 QDII、跨境 ETF、港股通股票），核对穿透后的市场/币种/个股权重之和 = 100%、Top-N 公司与来源一致、缺披露时显式标"未披露"而不是补零。

### 10.2 可观测

- 每次运行一个 `trace_id`，span：`retrieve`、`tool.*`、`llm.call`、`verify`。
- JSONL：ts、trace_id、span、latency_ms、tokens_in/out、cost_estimate、tool_ok、error_type。
- 脱敏：持仓金额/账号/密钥不写日志；只记聚合与哈希。

### 10.3 成本与有界自主

- 单次运行硬上限：`max_chat_round = 8`、token 预算 60k、墙钟 300s/简报、单 Worker 120s。
- 重试：外部数据调用最多 2 次，指数退避 + 抖动；失败返回"缺数据"不编造。
- 超预算/连续工具失败 3 次 → 终止并提示人工接管。

### 10.4 安全与合规

- 不接交易/下单 API；没有"执行交易"工具；不输出"买/卖/加仓"排序话术。
- 任何写操作（日志、笔记、渠道清单）需人工确认。
- API key 走环境变量，`.env` 不入库；仓库含 `.env.example`。
- 输出固定带："仅供个人研究记录，不构成投资建议；数据可能滞后，以基金公告与销售平台页面为准。"
- 只覆盖境内合规通道；不提供换汇、境外开户、绕过额度限制的任何指引。

---

## 11. 仓库规划（review 通过后执行）

- **仓库名（建议）**：`personal-invest-agent`（GitHub: `laurachencn/personal-invest-agent`），独立新 repo，不碰 personal-os。
- **首个 PR**：仅放本提案 + demo 占位；代码按 phase 分 PR；不直接推 main。
- **仓库卫生**：真实 AppID 用 `touristappid`；无真实持仓；`.env` 不入库；本地 pre-commit 做脱敏词检查（词表不进仓库）；CI 做 secret scan。

```
personal-invest-agent/
├── README.md
├── LICENSE                     # MIT
├── pyproject.toml
├── .env.example
├── agent.yaml
├── workflows/                  # P1+
├── skills/                     # 投研 SOP
├── src/invest_agent/
│   ├── evidence/               # ingest / store / retrieve / asof
│   ├── tools/                  # portfolio, fund, company, channel, journal
│   ├── snapshot/               # 导出 snapshot.json 给两端
│   ├── server/                 # FastAPI 本地服务（P1）
│   ├── eval/
│   └── obs/
├── apps/
│   ├── miniprogram/            # 微信原生小程序（demo + live）
│   └── web/                    # 单文件 HTML（GitHub Pages）
├── fixtures/                   # 合成样例：持仓、基金、公告片段、渠道
├── docs/                       # 本提案 + ADR + 评测说明
├── tests/
└── .github/workflows/ci.yml    # lint + 单测 + 离线评测 + 脱敏/secret 检查
```

- **CI**：pytest + 静态检查 + 离线评测（固定 fixture），不消耗 API 额度，不调真实 LLM。
- **Demo**：Web 单文件部署到 GitHub Pages；小程序提供真机截图/录屏与"开发者工具导入说明"；两端共用同一份 `snapshot.json`。
- **提交规范**：沿用 personal-os 做法——PR 模板、CHANGELOG、逐 phase 分支。

---

## 12. 风险清单

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| AkShare 接口变动/数据源条款 | 高 | 中 | 每日快照落 Parquet；适配层隔离；评测用固定 fixture；不传播数据 |
| LLM 编造数字/引用 | 中 | 高 | 数字只出自工具；引用可核验；P2 Verifier 抽查 |
| 前视偏差 | 中 | 高 | `available_at` 强制过滤 + 时间敏感评测题 |
| 披露持仓滞后、溢价/限购时效 | 高 | 中 | 每张卡带 `as_of` 与报告期；限购以公告为准；给出"去平台核对"提示 |
| **银行理财 R2/R3 无开放 API、中国理财网/App 不可抓取** | **高** | **中** | 不绕过签名/验证码；改为**用户脱敏 CSV 录入**（来源+日期必填）；基金用公开排行；界面标注"参考档位" |
| 渠道可达性无法自动核验 | 高 | 中 | 只做"我的渠道清单 + 持牌名录 + 公告"；查不到标 unknown |
| 持仓隐私外发 | 中 | 高 | 默认只发聚合片段；可选本地 Ollama；日志不写金额/账号 |
| **小程序类目与主体资质** | **高** | **高** | 平台指引：证券/基金/股票信息类类目**个人备案不建议选择、单位需金融资质**；个人主体只能把 P0/P1 定位为**开发版/体验版真机 demo**；正式上架需企业主体 + 资质；名称避免"投资/基金/证券/理财/投顾"等字样（未取得资质不得在小程序名称中使用涉金融字样）。以微信后台最新类目要求为准 |
| ms-agent 版本迭代快 | 中 | 低 | 锁 `ms-agent==1.7.1`；升级前跑评测回归 |
| 范围膨胀 | 高 | 中 | 严格按 phase gate；MVP 只做 U1–U3 |
| 被当成投资建议 | 低 | 中 | 固定免责声明；不排序推荐；只做研究辅助 |

---

## 13. 已确认决策与剩余待确认

### 13.1 已确认（2027-01-01 用户 review，详见 §0.5）
1. 渠道：**支付宝 + 银行 App（国内 + 外资）**；要 R2/R3 产品、品类、1/3/6/12 个月收益。
2. 持仓：**脱敏 CSV**。
3. 模型：**本地 Ollama 先 PoC**，后续再考虑接外部模型。
4. 小程序：**只做本地 demo / 测试，不上架**。
5. 仓库 `personal-invest-agent`；MVP **先深入 U1 穿透体检**。

### 13.2 剩下的小确认（不阻塞 P0，先按默认值做，你随时改）
1. **目标档位**：P0 默认 `R2 55% / R3 30% / R1 5% / 现金 10%`（在 `fixtures/rules.sample.yaml`），真实比例给我就改。
2. **R 档位映射**：先用 `config/risk_buckets.yaml` 的「品类 → 档位」启发式，并在界面标注"参考档位，非官方评级"；你有渠道实际标签时可覆盖。
3. **真实持仓样例**：P0 先用合成样例 + 我本地用真实公开基金数据跑一遍；你之后把脱敏 CSV 给我可直接换。

### 技术核实项（2027-01-01 已实测）
- ✅ AkShare 1.21.9：`fund_open_fund_rank_em("全部")` 返回 20,774 只基金，含 `近1周/近1月/近3月/近6月/近1年/手续费`；`fund_name_em()` 含基金类型；`fund_purchase_em()` 含申购状态/日累计限定金额；`fund_portfolio_hold_em()` 可拉重仓股。
- ✅ ms-agent 1.7.1：`ms-agent run --config agent.yaml --query ...` + Ollama（OpenAI 兼容）可跑通；通过本地 MCP 工具（`mcp.server.mcpserver.MCPServer`）调用工具成功（实测 17+25 由工具返回 42）。
- ✅ Ollama 0.40.16 本机已装；llama3.1:8b 单轮约 7s；另有 qwen2.5-coder:7b、deepseek-coder:6.7b、nomic-embed-text。
- ⚠️ 银行理财 R2/R3 无开放 API、中国理财网有请求签名与验证码（不绕过）→ 用户 CSV 录入。
- 待做：qwen2.5:7b-instruct 中文效果对比（A/B 同一评测集）；sqlite-vec / bge 模型 / Ragas / DeepEval 许可证（P1 前核对）。
