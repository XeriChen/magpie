# Daily 更新脚本

在仓库根目录使用 [scripts/update_daily.py](../../scripts/update_daily.py)：

```sh
# 只读检查：Daily 签名、当前源码、运行版本及鉴权
python3 scripts/update_daily.py

# 同步源码、创建合并提交、推送 main，并更新本机服务
python3 scripts/update_daily.py --apply

# 需要网络代理时；同时为服务保存专用更新代理 updateProxy
python3 scripts/update_daily.py --apply --proxy http://127.0.0.1:7897
```

默认只检查；`--apply` 才写 Git、推送和更新部署。脚本不编译 Go，不安装依赖，
不打印 `MAGPIE_WEB_KEY`；凭据从本机 systemd 进程读取，使用官方 cookie 登录。
本机管理 API 只允许 `127.0.0.1`，不经过下载代理。

## 执行顺序

1. 要求干净的 `dev`，相对已同步发布标签只有文档、仓库说明和本更新脚本的差异。
   有前端定制或其他运行代码差异就停止，防止官方二进制覆盖定制。
2. 读取官方 Daily feed 并验证 Ed25519 签名，获取对应标签；不会把 `upstream/main`
   尚未进入 Daily 的源码合进来。浅历史最多逐次深化 300 个提交，找不到共同祖先就停止。
3. 检查该标签对应提交的上游 `Test` CI 已成功。合入 `dev`，确认运行代码完全等于
   标签，运行脚本回归测试，再通过 `git merge --no-ff dev` 集成到 `main`，推送并读回确认。
   不做本地编译，运行代码验证复用该提交的上游 CI；这不代表本机重新跑过完整 Go/UI 套件。
4. 导出含密钥、使用记录的原生加密备份，保存旧二进制和更新前的设置。
   账号发现已关闭时不读取登录；否则备份包含登录。
   读取当前完整设置，仅改 `updateChannel=daily`（传入 `--proxy` 时另改 `updateProxy`）。
   `noAutoUpdate`、`noAutoDownload` 必须保持 `true`，显式更新仍然可用。
5. 调用 `POST /api/update/check`、`POST /api/update/install`，轮询下载与重启状态。
   等待网关空闲，绝不发送强制重启参数。超时尝试取消已请求的等待重启，下载可能继续。
6. 验证实际 `/api/settings` 版本、运行文件的签名哈希、Web 鉴权、网关健康和
   Provider/Key ID，写本机 `deployment.json`。HTTP 200 或下载完成不算部署成功。
   源码和服务必须是本次选定的同一 Daily；通道在过程中变化则停止，重新运行即可。

默认目标是 `magpie-web.service`、`~/.local/share/magpie-web`、Web `127.0.0.1:3430`、
Gateway `127.0.0.1:3425`，可用 `--service`、`--root`、`--web`、`--gateway` 指定。
默认等待上限 900 秒，用 `--timeout` 调整；单次 HTTP、Git、下载另有有限超时。
依赖 Python 3.9+、Git、curl、OpenSSL 3、用户级 systemd。首次切换还需要支持
`gh attestation verify` 的 GitHub CLI；仅支持 Linux amd64/arm64 本机部署。

## 源码构建版的首次切换

当前部署的版本形如 `v0.1.5225-4-g2d4e2ffd`。
上游 [`Released`](../../internal/update/update.go) 将它认定为源码构建，
[`/api/update`](../../internal/gui/update.go) 检查后返回 `source`，无法直接自更新。
`magpie update --force` 也不能绕过此限制。

第一次 `--apply` 会下载当前 Daily 的官方 CLI 二进制，核对上游
[Ed25519 签名](../../internal/update/signed.go)、SHA-256 和
[构建证明](../../internal/update/attest.go)，再备份、等待空闲、停止服务并原子替换、启动。
构建证明通过 `gh attestation verify` 和仓库内上游可信根验证，无法验证就停止，
不回退到不校验下载。后续官方版本全部走原生更新接口，由上游实现处理签名和构建证明。

官方发行版包含上游前端。将来本 fork 开始定制前端后，应回到
[源码构建部署](development.md#本机部署)，不能用本脚本覆盖定制。

## 失败与恢复

备份保存在 `~/.local/share/magpie-web-backups/<时间>-<随机后缀>/`：
`settings.magpie-backup`、`restore-password`、`magpie.previous`、
`settings-before.json`、`before.json`。目录权限为 `0700`，文件仅当前用户可访问；
设置快照可能含凭据，密码也在同一受保护目录，不应把整个目录公开或提交。
这是原生配置/使用记录导出加旧二进制，不是整个服务目录的文件系统快照，
不包含其他 Agent 的配置文件。本机设置了 `MAGPIE_NO_ACCOUNTS=1`，上游拒绝导出登录，
因此备份不含订阅账号登录；此事实记录在 `before.json`，不会为了备份开启账号发现。

推送失败就不开始部署。部署失败时已经完成的源码提交和推送仍保留；不会回滚 Git、
重置用户改动、自动恢复数据或在可能已迁移数据后自动降级二进制。
再次执行会复用已同步版本。合并冲突保留现场，用 `git status` 检查并处理后重试。
服务启动失败时先检查 `systemctl --user status magpie-web.service`，恢复前核对备份和数据兼容性。

回归验证：`python3 -B scripts/test_update_daily.py`。
测试使用临时 Git 仓库、本机模拟 HTTP 服务和合成密钥，不更新真实部署。

2026-12-01 验证记录：14 项离线回归通过；隔离的真实 `serve --web` 实例完成
`v0.1.5225-4-g2d4e2ffd` → 官方 `0.1.5225` 首次切换，以及官方 `0.1.5224` →
`0.1.5225` 的原生 API 下载、重启。两条路径都验证了原生备份、无关设置保留、
Provider/Key ID、Web 鉴权、网关和最终官方二进制哈希。测试进程已停止，未替换真实服务。
