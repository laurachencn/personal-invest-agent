# Changelog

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
