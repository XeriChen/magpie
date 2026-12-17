# 网关操作要点

本页由旧项目管理 Skill 精简而来，只保留 API-key 网关相关原则。字段、动作与边界以当前上游[原生参考](../reference.md)、[路由设计](../subsystems/gateway-routing.md)和对应实现为准。

## 配置与授权

- 操作前确认实例地址和目标资源，不沿用旧项目端口猜测当前运行实例。
- Web 管理通过 `/?k=<key>` 换取 HttpOnly cookie，再请求同源 `/api/*`；客户端模型请求使用 Gateway Key，二者不混用。认证实现见 [web.go](../../internal/gui/web.go)。
- 标准模型入口为 `/v1/chat/completions`、`/v1/responses`、`/v1/messages`、`/v1/models`，采用上游协议转换、规范化、路由与重试语义。
- 使用上游管理 API 或原生 CLI，先读目标对象，保留未编辑字段，写后读回。不要把 HTTP 成功当作操作目标已达成；不直接编辑内部 JSON 作为日常管理路径。
- 配置授权不自动授权收费推理、全量替换、删除、密钥轮换或恢复。依据已有授权和实际影响判断，普通读回不附带测活，不遍历模型探测。
- 凭据只从用户提供的环境或受保护配置读取，不打印、不放命令行参数、不写入普通日志，不整段回显含密钥的 API 响应。

## 原生语义

Gateway Key aliases 属于各自的 Key，目标为 `provider/model` 或 `group/name`，受该 Key 权限约束，见 [access](../../internal/access/access.go)。
Routing Group、权重和 effort 使用上游语义；未知用量、价格和费用保留“未知”，价格单位为 USD/million tokens。

新建自定义供应商由前端固定写入以下默认值；打开已有供应商保留其已保存的值，切换默认不会改写。这些值不改变后端默认行为，也不修改 Go 源码。

| 开关 | 当前处理 |
| --- | --- |
| `passErrors=true` | 新建自定义供应商固定默认；错误直接交给客户端，禁止该策略下的重试与 failover |
| `unredacted=true` | 新建自定义供应商固定默认；请求不做该 Provider 的隐私脱敏 |
| `codexAsSent=true` | 未写入：上游 GUI 保存请求结构不含该字段，需要上游支持后再接入 |

字段说明见 [provider.go](../../internal/provider/provider.go)。不要由这些开关推导出全局禁止协议转换或旧“只改 model/thinking”的行为。

自定义供应商的 New API / Sub2API 支持只是前端把上游类型映射到 Balance URL 路径（New API：`/api/usage/token` 或带 token 时 `/api/user/self`；Sub2API：`/v1/usage` 或带 token 时 `/api/v1/user/profile`），并通过现有 `provider/balance` 与 `usage/quotas/refresh` 查询 Key 与额度；New API 的 User ID 写入现有 `New-Api-User` 请求头。不包含上游令牌增删管理。

## 数据与恢复

- `providers.json` 保存输入的 API Key，以 `0600` 文件权限保护，不是旧项目的 AES-GCM 配置，也不另加加密层。
- 原生手动备份导出支持密码加密；自动本地备份有自己的格式与脱敏规则，不能一概宣称所有备份都已加密。导出路径可能位于服务端，恢复前核对目标、全量/合并影响和备份内容，详见[备份设计](../subsystems/sync-backup.md)。
- 旧数据如需迁入，单独规划显式的一次性转换或原生备份恢复，先在隔离实例验证。旧 Node 历史请求不写进 Magpie usage；迁移完成并读回验证前不删除旧库，删除仍需明确授权。旧迁移工具没有随文档迁入。
- 本机/可信局域网之外使用上游 TLS/mTLS，不以页面隐藏或本地访问替代服务端鉴权，不另造安全协议。

操作完成后说明修改结果和验证范围，保留必要备份并保护其密码。
