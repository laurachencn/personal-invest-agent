## 变更内容

<!-- 一句话说明这个 PR 解决了什么；关联 issue / 真机截图（如有）。 -->

## 功能 / 修复清单

-

## 文档与设计图同步（有 feature 更新时必填）

> 约定：**每次 PR 只要有 feature / 接口 / 交互 / 数据口径变化，就必须同步更新架构与设计文档**（见 `docs/03-CHAT-AGENT.md` 第 9 节）。`tests/test_repo_hygiene.py` 会检查版本号、CHANGELOG、聊天文档与设计图文件是否齐全。

- [ ] `docs/03-CHAT-AGENT.md`：交付清单 / 架构 / wire protocol / 已知限制已更新
- [ ] `docs/design/chat-architecture.svg`（+ `.png`）：架构与数据流已更新（新增端点 / 模块 / 存储）
- [ ] `docs/design/chat-user-flow.svg`（+ `.png`）：用户流程已更新（涉及交互变化时）
- [ ] `docs/design/chat-ux-mock.html`（+ `chat-ux-{mock,web,mp}.png`）：UX 设计稿已更新（涉及界面变化时）
- [ ] `CHANGELOG.md` 新增当前版本条目；`README.md` 当前状态 / 限制已更新
- [ ] `pyproject.toml` 与 `src/invest_agent/__init__.py` 版本号一致

## 测试

- [ ] `.venv/bin/python -m pytest -q`
- [ ] 真机 / 浏览器手测（写明：Web / 小程序 / CLI、模型、数据目录）

## 边界与风险

- [ ] 未提交真实持仓 / 真实 AppID / 密钥（`local/` 与 `.env` 均不入库）
- [ ] 仍符合「本地 demo、只读工具、不构成投资建议、无鉴权不外网暴露」边界
