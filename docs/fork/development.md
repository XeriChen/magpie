# 开发与上游同步

## 工作约定

- 先读[范围](README.md)，再按任务读上游[子系统文档](../subsystems/README.md)、[代码规范](../code-standards.md)；改代码前读 [LESSONS.md](../../LESSONS.md)。后端问题只定位和报告，不在 fork 中修复。
- 在同一仓库的 `dev` 开发，不用 worktree 或功能分支；`main` 不直接提交，只通过审阅后的 `git merge --no-ff dev` 集成。此工作流替代上游要求独立 worktree 的约定。
- 用户已明确的目标和授权持续有效；常规实现、可逆修正和验证继续推进。提交、推送、部署按本任务已有授权执行，推送不等于部署。
- 不使用 `git reset --hard`、`git checkout --` 或强推覆盖用户改动。只提交本任务文件，不做全仓清理。
- 临时日志、截图、trace 和隔离数据放入已忽略的 `data/debug/`；凭据和备份不入库、不回显。

## 上游同步

`origin` 为 `XeriChen/magpie`，`upstream` 为 `yetone/magpie`。本机 HTTPS 拉取已用仓库级 `gh-proxy` 加速，推送用 SSH；代理设置不属于源码，不假定其他机器已配置，也不向下载代理发送凭据。
当前为浅克隆，仅跟踪 `main`，按需获取目标发布标签，不默认下载全部历史或标签。

同步每日版时，先读取 `https://usemagpie.ai/api/latest?channel=daily` 的 `version`，
只获取并合入对应的 `v<version>` 标签；`upstream/main` 可能包含每日版之后的提交。
例如本次每日版为 `0.1.5225` 时：

```sh
git fetch --no-tags upstream main refs/tags/v0.1.5225:refs/tags/v0.1.5225
git merge-base HEAD v0.1.5225 &&
  git merge --no-ff v0.1.5225
```

更新到上游主线时才使用下面的 `upstream/main` 流程。

先完成或妥善保存本地改动，在干净 `dev` 上同步：

```sh
git switch dev
git fetch --no-tags upstream main
git merge-base HEAD upstream/main &&
  git merge --no-ff upstream/main
```

`merge-base` 必须找到共同祖先后才继续合并。若浅历史不足，按需执行
`git fetch --deepen=100 --no-tags upstream main` 后重新检查；不要用 `--allow-unrelated-histories` 绕过，也不默认 `--unshallow`。
解决前端和文档冲突时保留上游的新字段与能力；后端文件应与本次合入的上游完全一致。后端出现本地差异时先查明来源，不能靠手工改后端来完成合并。

合并后审阅差异并完成适用验证。有合入和推送授权时，再从干净工作树执行：

```sh
git switch main
git merge --no-ff dev
git push origin main
git switch dev
```

每次审阅都检查相对本次同步目标（每日版标签或 `upstream/main`）的本地改动只包含前端、对应浏览器测试、文档和必要的仓库说明；不要改 Go module 路径或后端依赖。
有前端定制时，不通过 `magpie update` 或上游安装器替换自建二进制，否则定制会被覆盖。
当前运行代码与上游一致，按用户选择使用官方发行版更新，见[免编译更新脚本](update.md)。
脚本是 fork 的运维工具，不修改后端或上游构建逻辑。

## 前端入口与构建

| 内容 | 入口 |
| --- | --- |
| 页面与交互 | [index.html](../../internal/gui/assets/index.html)、[app.js](../../internal/gui/assets/app.js)及同目录模块 |
| 视觉与主题 | [app.css](../../internal/gui/assets/app.css)及现有共享样式 |
| 文案与翻译 | [i18n.js](../../internal/gui/assets/i18n.js)及上游语言包 |
| 浏览器回归 | [internal/gui/tests](../../internal/gui/tests/README.md) |
| 构建 | [Makefile](../../Makefile)、[go.mod](../../go.mod) |

从仓库根目录运行 `make cli`，使用上游现有 `nogui` 构建，将前端嵌入根目录 `magpie`。
Go 版本以 `go.mod` 为准；这里没有旧项目的 `pnpm build:web`、Vite 服务或 `data/bin` 构建链。
复用上游颜色变量、主题、组件和 `t()` 翻译体系。视觉变化先说明意图，再改共享样式和受影响页面，避免增加一套独立设计系统。

## 隔离与验证

旧项目的网关和内存采样 systemd 服务已于 2026-11-28 停用并移除，清理时 `3000`、`3013`、`3430`、`5173` 均已释放。每次启动测试或预览仍需预检端口，不能假定持续空闲。
隔离 HOME、USERPROFILE、XDG 和数据目录，清除指向真实 Agent 配置的环境覆盖；使用合成 Web/Gateway Key、模拟上游，并设置 `MAGPIE_NO_ACCOUNTS=1`、`DO_NOT_TRACK=1`。
测试不得读取真实 `~/.config/magpie` 或其他 Agent 凭据，不启动账号发现、桌面 Agent 或客户端进程。Go 检查在切换 HOME 前固定构建与模块缓存路径，沿用上游测试隔离方式。

运行真实测试进程时，把二进制复制到隔离目录后再启动：仓库根目录已有 `data/`，
从根目录执行 `./magpie` 会触发上游 portable 模式，使 HOME/XDG 隔离失效。
Chromium 的 Unix socket 路径有长度限制，运行时临时目录应使用较短路径。
有些源码守卫会递归扫描被 Git 忽略的目录；`data/debug/` 中的旧源码或 Go 临时文件
可能污染检查。可用 `git write-tree` 和 `git archive` 导出当前索引的完整源码快照到
`data/debug/<任务>/source/` 验证，记录树哈希，并在提交前确认运行代码仍与该快照一致。
这只是验证用快照，开发与合并仍在本仓库 `dev` 完成。

| 改动 | 必要验证 |
| --- | --- |
| 纯文档、规则 | 核对链接、命令、路径、当前行为和敏感信息；`git diff --check`，无需应用测试 |
| fork 更新脚本 | `python3 -B scripts/test_update_daily.py`；在隔离实例验证实际 API 链路，真实部署只做只读检查；不需要 Go 构建 |
| 局部前端 | `make cli`；受影响浏览器用例在 Chromium/WebKit 通过，覆盖适用语言；修复缺陷需有能复现行为的回归验证 |
| 布局、主题、共享组件 | 上述检查，加深/浅主题 × 桌面 1440/移动 390 截图、键盘与减少动效检查；共享影响时运行完整 UI 套件 |
| 同步上游、前端管理 API 交互 | 适用上游构建、Go 测试/vet 与 UI 检查；用隔离的真实 Magpie 进程验证受影响链路，不能只凭 mock 或编译宣称通过 |

UI 套件入口是 `make test-ui`，WebKit 使用 `BROWSER=webkit make test-ui`；具体依赖、用例和语言覆盖见[测试说明](../../internal/gui/tests/README.md)。
源码相同且已通过的检查可复用；新增变化、失败或疑点才扩大重跑。结束前审阅 diff，报告实际通过、未运行、失败或受阻的检查，清理本任务临时进程。

## 本机部署

本机已部署用户级 `magpie-web.service`，启动命令为
`/home/xfz/.local/share/magpie-web/bin/magpie serve --web=0.0.0.0:3430`，
网关监听 `127.0.0.1:3425`。服务的数据与 HOME/XDG 目录隔离在
`/home/xfz/.local/share/magpie-web/`；受保护的环境文件是
`/home/xfz/.config/magpie-web/service.env`。这些是本机路径，不是通用安装约定。

日常更新优先执行[更新脚本](update.md)，同步 Daily 源码、合并提交并推送 `main`，
随后使用官方更新接口更新服务，不运行 `make cli`。当前源码构建版首次使用时会切换到
签名验证通过的官方 CLI 二进制；之后由原生接口下载、等待空闲并重启。
自动检查和自动下载保持关闭，避免运行版本在源码同步之外自行变化。

已有前端定制、需要重新构建且获得重建部署授权后，从干净 `main` 执行 `make cli`，备份正在使用的二进制和数据，
将构建结果原子替换到服务的 `bin/magpie`，再运行
`systemctl --user restart magpie-web.service`。更新前检查正在处理的请求；更新后检查
服务状态、实际运行二进制的版本与哈希、Web 鉴权、管理 API 和网关端口。
保留备份，不输出密钥。服务的 `noAutoUpdate`、`noAutoDownload` 保持开启。
有定制时更新脚本会拒绝官方替换，继续使用构建流程。完成后返回 `dev`。

旧项目部署脚本和服务依赖不能套用到这里；文档迁移、构建和推送均不授权接管旧服务。
