# Changelog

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
