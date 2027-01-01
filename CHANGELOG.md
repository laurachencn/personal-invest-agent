# Changelog

## [0.1.0] - 2027-01-01

### Added
- P0 U1 组合穿透体检：渠道/品类/档位分布、目标缺口、加权 1/3/6/12 月收益（带覆盖率）、集中度与缺数据提示。
- R2/R3 候选筛选：按档位、阶段收益排序，过滤暂停申购/封闭/限大额，支持公募基金 + 用户导入的银行理财 CSV。
- 基金前十大重仓穿透（AkShare 公开披露，带本地缓存）。
- MCP Server（6 个只读工具）+ ms-agent `agent.yaml`，本地 Ollama 可对话。
- 双端本地 demo：单文件网页模板 + 原生微信小程序工程（`touristappid`）。
- 合成样例 fixtures、54 个 pytest 用例（CI workflow 模板见本地 .github/workflows/ci.yml，需 workflow scope 的 token 添加）。
