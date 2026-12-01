#!/usr/bin/env python3
"""Sync this fork and update its local systemd deployment without compiling."""

import argparse
import base64
import fcntl
import hashlib
import http.client
import http.cookiejar
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


REPO = Path(__file__).resolve().parents[1]
SITE = "https://usemagpie.ai"
SIGNING_KEY = "3XuYQEohIRDF+zxGQry1iXGZ1cfKYFX3vsST6GSSbYQ="
LOCAL_FILES = {".gitignore", "AGENTS.md", "CLAUDE.md", "README.md", "README.zh-CN.md",
               "scripts/update_daily.py", "scripts/test_update_daily.py"}


class Failure(Exception):
    pass


class Unavailable(Failure):
    pass


def require(ok, message):
    if not ok:
        raise Failure(message)


def run(args, *, cwd=None, env=None, timeout=180):
    # Output can contain credentials (HTTP errors, systemd, git remote URLs).
    result = subprocess.run(args, cwd=REPO if cwd is None else cwd, env=env, capture_output=True,
                            text=True, timeout=timeout)
    require(result.returncode == 0, f"{args[0]} {args[1]} 失败；已停止，未跳过检查。")
    return result.stdout.strip()


def git(*args):
    return run(["git", *args])


def ancestor(a, b):
    result = subprocess.run(["git", "merge-base", "--is-ancestor", a, b], cwd=REPO,
                            capture_output=True)
    require(result.returncode in (0, 1), "无法读取 Git 祖先关系。")
    return result.returncode == 0


def version(value, *, source=False):
    pattern = r"v?(\d+\.\d+\.\d+)(?:-\d+-g[0-9a-f]+)?" if source else r"v?(\d+\.\d+\.\d+)"
    match = re.fullmatch(pattern, value or "")
    require(match, "版本格式未知；拒绝猜测发布标签或降级。")
    return match[1]


def digest(path):
    with open(path, "rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def download(url, path, proxy=None):
    args = ["curl", "--fail", "--silent", "--show-error", "--location",
            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "15",
            "--max-time", "600", "--output", str(path)]
    if proxy:
        args += ["--proxy", proxy]
    run([*args, url], timeout=620)


def fetch_json(url, proxy=None):
    with tempfile.TemporaryDirectory(prefix="magpie-feed-") as directory:
        path = Path(directory) / "response.json"
        download(url, path, proxy)
        return json.loads(path.read_bytes())


def verify_feed(feed, directory):
    """Same signed message/key as internal/update/signed.go, via OpenSSL 3."""
    target = version(feed["version"])
    require(feed.get("channel") == "daily", "发布源没有返回 Daily 通道。")
    signed = feed["signed"]
    directory = Path(directory)
    pub, sig, message = [directory / name for name in ("public.der", "signature", "message")]
    pub.write_bytes(bytes.fromhex("302a300506032b6570032100") + base64.b64decode(SIGNING_KEY, validate=True))
    sig.write_bytes(base64.b64decode(signed["sig"].strip(), validate=True))
    message.write_bytes(("magpie release " + feed["version"] + "\n" + signed["sums"]).encode())
    run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pub), "-keyform", "DER",
         "-rawin", "-in", str(message), "-sigfile", str(sig)])
    sums = {}
    for line in signed["sums"].splitlines():
        fields = line.split()
        if len(fields) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", fields[0]):
            name = fields[1].removeprefix("*")
            require(name not in sums, "签名校验表存在重复文件。")
            sums[name] = fields[0].lower()
    return target, sums


def guard_runtime(tag, ref="HEAD"):
    changed = git("diff", "--name-only", tag, ref, "--").splitlines()
    bad = [name for name in changed if name not in LOCAL_FILES and not name.startswith("docs/")]
    require(not bad, "存在上游之外的运行代码或未审核文件，官方二进制会覆盖定制：" + ", ".join(bad[:8]))


def preflight_repo():
    require(git("branch", "--show-current") == "dev", "请在此 checkout 的 dev 分支运行。")
    require(not git("status", "--porcelain"), "工作区不干净；请先处理本地改动，脚本不会自动收走它们。")
    baseline = git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*")
    version(baseline)
    guard_runtime(baseline)
    main_baseline = git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", "main")
    version(main_baseline)
    guard_runtime(main_baseline, "main")
    return baseline


def sync_source(target, proxy):
    tag = "v" + target
    require("github.com/yetone/magpie" in git("remote", "get-url", "upstream"),
            "upstream 不是 yetone/magpie；请检查远端。")
    git("fetch", "--no-tags", "origin", "main")
    require(ancestor("origin/main", "main"), "origin/main 已前进或分叉；请先审阅并同步本地分支。")
    git("fetch", "--no-tags", "upstream", "main", f"refs/tags/{tag}:refs/tags/{tag}")
    for attempt in range(4):
        result = subprocess.run(["git", "merge-base", "HEAD", tag], cwd=REPO, capture_output=True)
        if result.returncode == 0:
            break
        require(result.returncode == 1 and attempt < 3, "浅历史没有共同祖先；请手动深化历史后重试。")
        git("fetch", "--deepen=100", "--no-tags", "upstream", "main", f"refs/tags/{tag}")
    sha = git("rev-parse", tag + "^{commit}")
    ci = fetch_json("https://api.github.com/repos/yetone/magpie/actions/workflows/test.yml/runs?"
                    + urllib.parse.urlencode({"head_sha": sha, "per_page": 10}), proxy)
    runs = [r for r in ci["workflow_runs"] if r["head_sha"] == sha and r["event"] == "push"]
    require(runs and runs[0]["status"] == "completed" and runs[0]["conclusion"] == "success",
            "目标提交没有成功完成的上游 Test CI；停止自动集成。")
    evidence = runs[0]["html_url"]
    print("复用目标提交的上游 CI：" + evidence)
    if not ancestor("main", "HEAD"):
        git("merge", "--no-ff", "main", "-m", "sync: carry main integration into dev")
    if not ancestor(tag, "HEAD"):
        git("merge", "--no-ff", tag, "-m", f"sync: merge upstream Daily {tag}",
            "-m", f"Official Daily source; runtime must match {tag}.\nUpstream Test CI: {evidence}")
    guard_runtime(tag)
    git("diff", "--check")
    run([sys.executable, "-B", "scripts/test_update_daily.py"], timeout=180)
    try:
        git("switch", "main")
        git("merge", "--no-ff", "dev", "-m", f"sync: integrate reviewed Daily {tag}",
            "-m", "Runtime matches the official tag. Updater regression tests passed.\n"
            + f"Upstream Test CI: {evidence}")
        # This checkout's GitHub SSH port 22 is blocked; honor a user override.
        env = os.environ.copy()
        push_url = git("remote", "get-url", "--push", "origin")
        if push_url.startswith("git@github.com:"):
            env.setdefault("GIT_SSH_COMMAND", "ssh -p 443 -o Hostname=ssh.github.com -o BatchMode=yes -o ConnectTimeout=15")
        run(["git", "push", "origin", "main"], env=env)
        require(git("ls-remote", "origin", "refs/heads/main").split()[0] == git("rev-parse", "main"),
                "远端 main 读回与本地不同；停止部署。")
    finally:
        # Leave a conflicted merge in place for review; never discard changes.
        if not git("ls-files", "-u"):
            git("switch", "dev")
    git("merge", "--ff-only", "main")
    return git("rev-parse", "main")


class LocalRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        before, after = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (before.scheme, before.netloc) != (after.scheme, after.netloc):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class API:
    def __init__(self, base, key=None):
        parsed = urllib.parse.urlsplit(base)
        require(parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and
                not parsed.username and not parsed.password and parsed.path in ("", "/") and
                not parsed.query and not parsed.fragment, "管理地址必须是本机 http://127.0.0.1:<port>。")
        self.base = base.rstrip("/")
        self.cookies = http.cookiejar.CookieJar()
        self.client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                      urllib.request.HTTPCookieProcessor(self.cookies), LocalRedirect())
        if key:
            try:
                self.call("/api/settings")
            except Failure as error:
                require(str(error) == "本机 API 返回 HTTP 401。", "无法确认 Web 鉴权。")
            else:
                raise Failure("管理接口未要求鉴权；停止更新。")
            self.call("/?" + urllib.parse.urlencode({"k": key}), raw=True)
            require(any(cookie.has_nonstandard_attr("HttpOnly") for cookie in self.cookies),
                    "Web 登录没有返回 HttpOnly cookie。")

    def call(self, path, body=None, *, raw=False):
        request = urllib.request.Request(self.base + path,
                  data=json.dumps(body).encode() if body is not None else None,
                  headers={"Content-Type": "application/json", "Origin": self.base})
        try:
            with self.client.open(request, timeout=30) as response:
                data = response.read()
                return data if raw else (json.loads(data) if data else {})
        except urllib.error.HTTPError as error:
            error.close()
            raise Failure(f"本机 API 返回 HTTP {error.code}。") from None
        except (OSError, urllib.error.URLError, http.client.HTTPException):
            raise Unavailable("本机 API 暂时不可达。") from None


class Service:
    def __init__(self, name, root):
        self.name, self.root = name, root.resolve()
        self.binary = self.root / "bin/magpie"
        pid = self.pid()
        require(Path(f"/proc/{pid}/exe").resolve() == self.binary, "运行服务与目标二进制路径不一致。")
        self.env = dict(entry.split("=", 1) for entry in Path(f"/proc/{pid}/environ").read_text().split("\0") if "=" in entry)
        require(self.env.get("MAGPIE_WEB_KEY"), "运行服务没有 MAGPIE_WEB_KEY。")
        require(not self.env.get("MAGPIE_UPDATE_FEED"), "运行服务设置了测试更新源；停止。")
        require(digest(f"/proc/{pid}/exe") == digest(self.binary), "磁盘二进制与运行进程不一致。")

    def control(self, action):
        return run(["systemctl", "--user", action, self.name], timeout=120)

    def pid(self):
        pid = int(run(["systemctl", "--user", "show", self.name, "-p", "MainPID", "--value"]))
        require(pid > 0, "systemd 服务没有运行。")
        return pid


def identities(api):
    return {name: sorted(item["id"] for item in api.call(path)[field]) for name, path, field in
            [("providers", "/api/providers", "providers"), ("keys", "/api/caller-keys", "keys")]}


def backup(service, api, current):
    parent = service.root.parent / (service.root.name + "-backups")
    parent.mkdir(mode=0o700, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=parent))
    password = secrets.token_urlsafe(32)
    (directory / "restore-password").write_text(password + "\n")
    settings = api.call("/api/settings")
    signins = not (settings.get("noAccountsEnv", False) or settings.get("noAccountDiscovery", False))
    exported = api.call("/api/backup/export", {"pass": password, "keys": True,
                        "signIns": signins, "usage": True, "agentFiles": False})
    name = exported["path"]
    home = Path(service.env["HOME"])
    path = home / name[2:] if name.startswith("~/") else Path(name)
    require(path.resolve().is_relative_to(home.resolve()), "备份导出到了服务 HOME 之外；请检查。")
    shutil.move(str(path), directory / ("settings" + path.suffix))
    shutil.copy2(service.binary, directory / "magpie.previous")
    (directory / "magpie.previous").chmod(0o600)
    # Native exports exclude machine-specific settings; keep their exact values too.
    (directory / "settings-before.json").write_text(json.dumps(settings))
    (directory / "before.json").write_text(json.dumps({"version": current, "sha256": digest(service.binary),
                                                     "signins_included": signins}))
    print("更新前备份：" + str(directory))
    return directory


def stage_official(feed, sums, directory, proxy):
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    require(platform.system() == "Linux" and arch, "首次切换仅支持 Linux amd64/arm64。")
    name = f"magpie-cli-linux-{arch}"
    expected = sums.get(name)
    require(expected and feed["assets"][name].get("sha256", "").lower() == expected,
            "发行文件缺少签名哈希或 feed 哈希不一致。")
    base = SITE + "/files/v" + version(feed["version"]) + "/"
    binary = directory / name
    download(base + name, binary, proxy)
    require(digest(binary) == expected, "发行二进制哈希校验失败。")
    bundle = directory / "attestations.jsonl"
    download(base + bundle.name, bundle, proxy)
    run(["gh", "attestation", "verify", str(binary), "--repo", "yetone/magpie-releases",
         "--bundle", str(bundle), "--custom-trusted-root", str(REPO / "internal/update/attest_root.json"),
         "--cert-identity-regex", r"^https://github\.com/yetone/magpie-releases/\.github/workflows/release\.yml@refs/(heads/main|tags/v[0-9A-Za-z.+-]+)$"], timeout=120)
    return binary


def wait_idle(gateway, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        busy = gateway.call("/v1/magpie/concurrency")
        counts = [busy.get(name) for name in ("requests", "waiting", "tools")]
        require(all(type(n) is int and n >= 0 for n in counts), "网关忙闲状态未知；不重启。")
        if all(n == 0 for n in counts):
            return
        time.sleep(2)
    raise Failure("网关仍有请求，等待超时；未强制重启。")


def await_version(api, target, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if api.call("/api/settings")["version"].removeprefix("v") == target:
                return
        except Unavailable:
            pass
        time.sleep(2)
    raise Failure("实际运行版本未达到目标；请查看服务和备份，不能认定更新成功。")


def bootstrap(service, api, gateway, binary, target, timeout):
    wait_idle(gateway, timeout)
    staged = service.binary.with_name(".magpie-official-new")
    shutil.copyfile(binary, staged)
    staged.chmod(0o755)
    try:
        service.control("stop")
        os.replace(staged, service.binary)
    finally:
        service.control("start")
        staged.unlink(missing_ok=True)
    await_version(api, target, timeout)


def install_api(api, target, timeout):
    deadline = time.monotonic() + timeout
    requested = False
    downloaded = False
    previous = None
    try:
        status = api.call("/api/update/check", {})
        while time.monotonic() < deadline:
            try:
                if api.call("/api/settings")["version"].removeprefix("v") == target:
                    return
            except Unavailable:
                if not requested:
                    raise
                await_version(api, target, max(0, deadline - time.monotonic()))
                return
            state = status["state"]
            if state != previous:
                print("官方更新接口：" + state)
                previous = state
            require(state in {"checking", "downloading", "found", "ready", "latest"},
                    "官方更新接口未能安装（状态 " + state + "）；请查看 Web 更新页面。")
            if state in {"found", "ready", "latest"}:
                require(version(status.get("latest")) == target,
                        "Daily 已变化或更新通道不一致；停止安装，请重新运行以同步同一版本。")
            require(not status.get("gaveUp"), "官方接口等待网关空闲超时。")
            if state == "found" and not downloaded:
                api.call("/api/update/install", {"view": "providers"})
                downloaded = True
            elif state == "ready" and not requested:
                requested = True
                try:
                    api.call("/api/update/install", {"view": "providers"})
                except Unavailable:
                    pass  # Re-exec may close the response; only the running version proves success.
            time.sleep(2)
            try:
                status = api.call("/api/update")
            except Unavailable:
                if not requested:
                    raise
                await_version(api, target, max(0, deadline - time.monotonic()))
                return
        raise Failure("更新等待超时；未确认新版本运行。下载可能仍在继续。")
    except BaseException:
        if requested:
            try:
                api.call("/api/update/install", {"when": "cancel"})
            except Failure:
                print("无法确认取消等待，请在 Web 更新页面检查；不要强制重启。", file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description="检查 Daily；--apply 同步源码、提交推送并更新本机服务（不编译）。")
    parser.add_argument("--apply", action="store_true", help="执行更新；默认只读检查")
    parser.add_argument("--proxy", help="下载代理，同时保存为 Magpie updateProxy；本机 API 永不走代理")
    parser.add_argument("--timeout", type=int, default=900, help="下载/等待更新或空闲的秒数（默认 900）")
    parser.add_argument("--service", default="magpie-web.service")
    parser.add_argument("--root", type=Path, default=Path.home() / ".local/share/magpie-web")
    parser.add_argument("--web", default="http://127.0.0.1:3430")
    parser.add_argument("--gateway", default="http://127.0.0.1:3425")
    args = parser.parse_args()
    require(args.timeout > 0, "timeout 必须大于零。")
    os.umask(0o077)
    lock_path = Path(git("rev-parse", "--absolute-git-dir")) / "update-daily.lock"
    with lock_path.open("w") as lock, tempfile.TemporaryDirectory(prefix="magpie-update-") as tmp:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure("已有更新脚本在运行。") from None
        baseline = preflight_repo()
        service = Service(args.service, args.root)
        api = API(args.web, service.env["MAGPIE_WEB_KEY"])
        gateway = API(args.gateway)
        settings = api.call("/api/settings")
        require(settings.get("gateway", "").rstrip("/") == args.gateway.rstrip("/"),
                "Web 管理实例对应的网关与目标地址不一致。")
        current = settings["version"]
        feed = fetch_json(SITE + "/api/latest?channel=daily", args.proxy)
        target, sums = verify_feed(feed, Path(tmp))
        current_base = version(current, source=True)
        require(tuple(map(int, current_base.split("."))) <= tuple(map(int, target.split("."))),
                "当前服务高于 Daily；脚本不降级。")
        require(settings.get("noAutoUpdate") is True and settings.get("noAutoDownload") is True,
                "请先在设置中关闭自动检查和自动下载，以便源码与部署保持一致。")
        initial = api.call("/api/update")
        require(not initial.get("waiting") and not initial.get("updating") and
                initial["state"] not in {"checking", "downloading"}, "已有更新进行中，请完成后重试。")
        source = current.removeprefix("v") != current_base
        if source:
            deployed_commit = current.rsplit("-g", 1)[1]
            guard_runtime("v" + current_base, deployed_commit)
        print(f"源码基线 {baseline}；运行 {current}；官方 Daily v{target}（签名有效）。")
        print("计划：同步标签 → 校验运行源码与上游一致及 CI → 合并 main 并推送 → "
              + ("首次换用官方二进制" if source else "调用官方更新接口"))
        if not args.apply:
            print("只读检查完成；执行更新：python3 scripts/update_daily.py --apply")
            return
        staged = stage_official(feed, sums, Path(tmp), args.proxy) if source else None
        commit = sync_source(target, args.proxy)
        before = identities(api)
        saved = backup(service, api, current)
        settings = api.call("/api/settings")
        settings["updateChannel"] = "daily"
        if args.proxy:
            settings["updateProxy"] = args.proxy
        api.call("/api/settings", settings)
        readback = api.call("/api/settings")
        require(readback["updateChannel"] == "daily" and readback["noAutoUpdate"] and readback["noAutoDownload"],
                "更新设置读回不一致。")
        if source:
            bootstrap(service, api, gateway, staged, target, args.timeout)
        else:
            install_api(api, target, args.timeout)
        require(identities(api) == before, "更新后的 Provider/Key ID 与更新前不同；请检查备份。")
        health = gateway.call("/")
        require(health.get("name") == "magpie" and health.get("version", "").removeprefix("v") == target,
                "网关名称或运行版本检查失败。")
        final_service = Service(args.service, args.root)
        final_api = API(args.web, final_service.env["MAGPIE_WEB_KEY"])
        require(final_service.env["MAGPIE_WEB_KEY"] == service.env["MAGPIE_WEB_KEY"], "Web Key 发生变化。")
        final = final_api.call("/api/settings")
        require(final["version"].removeprefix("v") == target and final["updateChannel"] == "daily"
                and final["noAutoUpdate"] and final["noAutoDownload"], "最终版本或更新偏好不一致。")
        arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
        actual = digest(f"/proc/{final_service.pid()}/exe")
        require(actual == sums.get(f"magpie-cli-linux-{arch}"), "实际运行文件与官方签名哈希不符。")
        record = {"version": final["version"], "binary_sha256": actual, "commit": commit,
                  "upstream_daily": "v" + target, "mode": "official-release", "backup": str(saved),
                  "deployed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        (service.root / "deployment.json").write_text(json.dumps(record, indent=2) + "\n")
        print(f"完成：源码已推送，服务运行 v{target}；版本、哈希、鉴权、网关及 Provider/Key ID 检查通过。")


if __name__ == "__main__":
    try:
        main()
    except Failure as error:
        print("停止：" + str(error), file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        print("停止：文件、响应格式或命令超时异常；未跳过检查。请检查服务/网络及 git status。", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("已中断；请检查 git status 和 Web 更新状态后重试。", file=sys.stderr)
        sys.exit(130)
