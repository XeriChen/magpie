# Magpie 前端定制 fork

[XeriChen/magpie](https://github.com/XeriChen/magpie) 直接 fork 自
[yetone/magpie](https://github.com/yetone/magpie)，持续合并上游更新，只在原前端上微调。
**后端永远不做本地修改；后端变化只能来自上游同步。**

## 范围与现状

- 本 fork 的定制面向 API-key 网关。账号反代、桌面 Agent、客户端进程托管不做产品定制。
- 前端基于 `internal/gui/assets` 的 HTML、JavaScript、CSS 和现有组件；允许调整页面、导航、展示和交互，并同步浏览器测试、翻译及文档。
- Go 源码（含 GUI API、资源嵌入和后端测试）、Go 依赖、存储、路由、鉴权与后端构建逻辑均跟随上游，不打本地补丁，不通过 overlay、额外代理或兼容层改变后端行为。
- 前端只调用上游已有能力；不能仅靠前端完成的需求，记录限制或反馈上游，不能借机修改后端。
- 当前已落地的前端定制：
  - 自定义供应商主表单只保留名称、Base URL、API Key、上游类型、Access token、Key 与额度、模型；其余字段进入 Advanced，默认折叠。
  - 自定义供应商可选择自动检测 / New API / Sub2API 上游类型，主表单可查询 Key 与额度；只复用现有 `provider/balance` 与 `usage/quotas/refresh`，不管理上游令牌。
  - 新建自定义供应商固定默认 `passErrors=true`、`unredacted=true`；`codexAsSent` 不在上游 GUI 保存请求中，当前无法由前端写入。
  - 移除全部赞助 UI（Partners 区块与入口、赞助徽章、新合作伙伴提示、Plugins 合作伙伴栏）；已添加的供应商及其配置保留。
  - API Key 输入增加 Base64 解码，覆盖主 Key、新增 Key 和更换 Key；标准或 URL-safe 均可，可省略填充。
- API-key 定位不表示上游的其他功能已被移除或禁用。

## 文档入口

| 内容 | 入口 |
| --- | --- |
| 本 fork 开发、验证和同步 | [开发约定](development.md) |
| 同步 Daily、推送和免编译部署 | [更新脚本](update.md) |
| 网关配置、凭据和数据 | [操作要点](gateway.md) |
| Agent 入口 | [AGENTS.md](../../AGENTS.md)；CLAUDE.md 已引用它 |
| 上游架构与行为 | [子系统索引](../subsystems/README.md)、[原生参考](../reference.md)及对应源码 |
| 上游前端与测试 | [GUI 设计](../subsystems/gui-shell.md)、[浏览器测试](../../internal/gui/tests/README.md) |

本目录只记录 fork 的差异和约定；运行行为以当前合入的上游源码与子系统文档为准。
界面行为变化时同步所属文档，保持上游原有文档结构，避免复制整份架构说明。

## 从 LiteRouter Studio 保留的内容

保留 API-key 网关定位、原生协议与路由语义、同仓库 `dev` 工作流、风险分级验证、测试隔离、数据保护和明确授权后操作的原则。
界面复用上游样式、组件与翻译体系；保留深浅主题、窄屏可用、键盘焦点和减少动效的验证要求。

旧 React/Vite/Tailwind/shadcn 前端、Material 3 令牌、五页导航、`pnpm` 命令、固定版本下载器、部署与迁移脚本均未迁入，不能当作本 fork 已有能力或必须实现的界面。
旧文档中的“不得 fork”改为本仓库的前端定制模式；“后端不修改”继续作为硬性边界。
旧项目的三个 Provider 默认开关中，`passErrors=true` 与 `unredacted=true` 已作为新建自定义供应商的前端固定默认值；`codexAsSent=true` 尚无上游 GUI 字段承载，未写入且不修改后端。含义见[操作要点](gateway.md)。

本机旧项目位于 `/home/xfz/literouter-studio`，新项目位于 `/home/xfz/magpie`。
本文由旧项目的 README、ARCHITECTURE、AGENTS、CLAUDE、DESIGN 和管理 Skill 精简而来；旧代码、配置、凭据和运行服务没有随文档迁移。
