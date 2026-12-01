#!/usr/bin/env python3
"""Offline regressions: isolated Git repos, HTTP server and synthetic secrets."""

import base64
import contextlib
import copy
import http.server
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import update_daily as update


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="magpie-updater-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_signature_rejects_changed_release_and_hash(self):
        private, public = self.root / "private.pem", self.root / "public.der"
        update.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private)])
        update.run(["openssl", "pkey", "-in", str(private), "-pubout", "-outform", "DER", "-out", str(public)])
        sums = "a" * 64 + "  magpie-cli-linux-amd64\n"
        message = self.root / "to-sign"
        message.write_text("magpie release 0.1.5225\n" + sums)
        signature = self.root / "signed"
        update.run(["openssl", "pkeyutl", "-sign", "-inkey", str(private), "-rawin",
                    "-in", str(message), "-out", str(signature)])
        feed = {"version": "0.1.5225", "channel": "daily", "signed": {
            "sums": sums, "sig": base64.b64encode(signature.read_bytes()).decode()}}
        with patch.object(update, "SIGNING_KEY", base64.b64encode(public.read_bytes()[-32:]).decode()):
            self.assertEqual(update.verify_feed(feed, self.root)[0], "0.1.5225")
            for key, value in [("version", "0.1.5226"), ("channel", "stable")]:
                bad = copy.deepcopy(feed)
                bad[key] = value
                with self.assertRaises(update.Failure):
                    update.verify_feed(bad, self.root)
            feed["signed"]["sums"] = sums.replace("a", "b")
            with self.assertRaises(update.Failure):
                update.verify_feed(feed, self.root)
        for bad in ["../../main", "v0.1.1;id", "0.1.2-dirty", "0.1.2\n"]:
            with self.assertRaises(update.Failure):
                update.version(bad, source=True)

    def test_official_artifact_requires_signed_hash_and_attestation(self):
        feed = {"version": "0.1.5225", "assets": {"magpie-cli-linux-amd64": {"sha256": "a" * 64}}}
        sums = {"magpie-cli-linux-amd64": "b" * 64}
        with patch.object(update.platform, "machine", return_value="x86_64"), \
             patch.object(update.platform, "system", return_value="Linux"), \
             patch.object(update, "download") as download:
            with self.assertRaises(update.Failure):
                update.stage_official(feed, sums, self.root, None)
            download.assert_not_called()
            sums["magpie-cli-linux-amd64"] = "a" * 64
            with patch.object(update, "digest", return_value="c" * 64):
                with self.assertRaises(update.Failure):
                    update.stage_official(feed, sums, self.root, None)
            with patch.object(update, "digest", return_value="a" * 64), \
                 patch.object(update, "run", side_effect=update.Failure("attestation rejected")):
                with self.assertRaisesRegex(update.Failure, "attestation rejected"):
                    update.stage_official(feed, sums, self.root, None)

    def test_cookie_auth_and_secret_redaction(self):
        key = "synthetic-secret-never-in-errors"

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path.startswith("/?k="):
                    self.send_response(303)
                    self.send_header("Set-Cookie", "session=fixture; HttpOnly; Path=/")
                    self.send_header("Location", "/")
                    self.end_headers()
                elif self.path == "/":
                    self.send_response(200)
                    self.end_headers()
                elif self.path == "/api/settings" and self.headers.get("Cookie") == "session=fixture":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"version":"v0.1.5225"}')
                else:
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(key.encode())

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            api = update.API(f"http://127.0.0.1:{server.server_port}", key)
            self.assertEqual(api.call("/api/settings")["version"], "v0.1.5225")
            with self.assertRaises(update.Failure) as error:
                api.call("/failure?key=" + key)
            self.assertNotIn(key, str(error.exception))
            self.assertIsNone(error.exception.__cause__)
        finally:
            server.shutdown()
            worker.join()
            server.server_close()
        with self.assertRaises(update.Failure):
            update.API("http://remote.example:3430", key)

    def test_api_download_restart_and_actual_version(self):
        api = FakeAPI()
        with patch.object(update.time, "sleep"):
            update.install_api(api, "0.1.5225", 10)
        self.assertEqual(api.installs, [{"view": "providers"}, {"view": "providers"}])
        self.assertEqual(api.current, "v0.1.5225")

    def test_already_current_is_idempotent(self):
        api = FakeAPI()
        api.current = "v0.1.5225"
        update.install_api(api, "0.1.5225", 10)
        self.assertEqual(api.installs, [])

    def test_errors_and_changed_daily_never_install(self):
        for state, latest in [("source", "0.1.5225"), ("available", "0.1.5225"),
                              ("blocked", "0.1.5225"), ("error", "0.1.5225"),
                              ("found", "0.1.5226")]:
            with self.subTest(state=state):
                api = FakeAPI(state, latest)
                with self.assertRaises(update.Failure):
                    update.install_api(api, "0.1.5225", 10)
                self.assertEqual(api.installs, [])

    def test_busy_timeout_cancels_without_forcing(self):
        api = FakeAPI("ready", waiting=True)
        with patch.object(update.time, "monotonic", side_effect=[0, 0, 11]), \
             patch.object(update.time, "sleep"):
            with self.assertRaisesRegex(update.Failure, "超时"):
                update.install_api(api, "0.1.5225", 10)
        self.assertEqual(api.installs, [{"view": "providers"}, {"when": "cancel"}])
        self.assertEqual(api.current, "v0.1.5224")

    def test_bootstrap_unknown_busy_does_not_stop_service(self):
        class Gateway:
            def call(self, _):
                return {"requests": 0, "waiting": 0}  # tools unreadable, not idle

        from unittest.mock import Mock
        service = Mock()
        with self.assertRaisesRegex(update.Failure, "未知"):
            update.bootstrap(service, None, Gateway(), None, "0.1.5225", 10)
        service.control.assert_not_called()

    def test_backup_respects_disabled_account_discovery(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        binary = self.root / "magpie"
        binary.write_bytes(b"synthetic old binary")
        service_root = self.root / "service"
        service_root.mkdir()
        home = service_root / "home"
        home.mkdir()
        service = SimpleNamespace(root=service_root, binary=binary, env={"HOME": str(home)})
        for disabled in (False, True):
            exported = home / "export.magpie-backup"
            exported.write_bytes(b"synthetic sealed backup")
            api = Mock()
            api.call.side_effect = [{"noAccountsEnv": disabled}, {"path": str(exported)}]
            with contextlib.redirect_stdout(io.StringIO()):
                directory = update.backup(service, api, "v0.1.5224")
            body = api.call.call_args_list[1].args[1]
            self.assertEqual(body["signIns"], not disabled)
            self.assertTrue(body["keys"])
            self.assertFalse(body["agentFiles"])
            self.assertEqual((directory / "magpie.previous").stat().st_mode & 0o777, 0o600)
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.assertFalse(exported.exists())
            self.assertEqual(json.loads((directory / "before.json").read_text())["signins_included"], not disabled)

    def test_false_success_response_still_times_out(self):
        api = FakeAPI("ready", waiting=True)
        api.waiting = False
        api.ignore_restart = True
        with patch.object(update.time, "monotonic", side_effect=[0, 0, 11]), \
             patch.object(update.time, "sleep"):
            with self.assertRaises(update.Failure):
                update.install_api(api, "0.1.5225", 10)
        self.assertEqual(api.current, "v0.1.5224")


class FakeAPI:
    def __init__(self, state="found", latest="0.1.5225", waiting=False):
        self.state, self.latest, self.waiting = state, latest, waiting
        self.current = "v0.1.5224"
        self.installs = []
        self.ignore_restart = False

    def call(self, path, body=None):
        if path == "/api/settings":
            return {"version": self.current}
        if path == "/api/update/install":
            self.installs.append(body)
            if body.get("when") == "cancel":
                self.waiting = False
            elif self.state == "found":
                self.state = "ready"
            elif not self.waiting and not self.ignore_restart:
                self.current = "v" + self.latest
                self.state = "latest"
        return {"state": self.state, "latest": self.latest, "waiting": self.waiting}


class GitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="magpie-update-git-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
               "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, env).start()
        self.upstream = self.base / "github.com/yetone/magpie.git"
        self.upstream.mkdir(parents=True)
        self.repo = self.base / "fork"
        self.origin = self.base / "origin.git"
        self.command(self.upstream, "init", "-b", "main")
        (self.upstream / "runtime.go").write_text("upstream one\n")
        (self.upstream / "README.md").write_text("upstream docs\n")
        self.command(self.upstream, "add", ".")
        self.command(self.upstream, "commit", "-m", "first")
        self.command(self.upstream, "tag", "v0.1.5224")
        self.command(self.base, "clone", str(self.upstream), str(self.repo))
        self.command(self.repo, "remote", "rename", "origin", "upstream")
        self.command(self.base, "init", "--bare", str(self.origin))
        self.command(self.repo, "remote", "add", "origin", str(self.origin))
        self.command(self.repo, "push", "origin", "main")
        self.command(self.repo, "switch", "-c", "dev")
        (self.repo / "docs/fork").mkdir(parents=True)
        (self.repo / "docs/fork/note.md").write_text("keep fork documentation\n")
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts/test_update_daily.py").write_text("# isolated fixture check\n")
        self.command(self.repo, "add", ".")
        self.command(self.repo, "commit", "-m", "fork docs")
        (self.upstream / "runtime.go").write_text("upstream two\n")
        self.command(self.upstream, "commit", "-am", "second")
        self.command(self.upstream, "tag", "v0.1.5225")
        self.sha = self.command(self.upstream, "rev-parse", "HEAD")
        patch.object(update, "REPO", self.repo).start()
        self.ci = patch.object(update, "fetch_json", return_value={"workflow_runs": [{
            "head_sha": self.sha, "event": "push", "status": "completed", "conclusion": "success",
            "html_url": "https://example.invalid/fixture-ci"}]}).start()

    @staticmethod
    def command(cwd, *args):
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stderr)
        return result.stdout.strip()

    def test_sync_push_preserves_docs_and_returns_to_dev(self):
        update.preflight_repo()
        commit = update.sync_source("0.1.5225", None)
        self.assertEqual(update.git("branch", "--show-current"), "dev")
        self.assertEqual((self.repo / "runtime.go").read_text(), "upstream two\n")
        self.assertEqual((self.repo / "docs/fork/note.md").read_text(), "keep fork documentation\n")
        self.assertEqual(self.command(self.origin, "rev-parse", "main"), commit)
        self.assertEqual(len(update.git("rev-list", "--parents", "-n", "1", "main").split()), 3)
        self.assertEqual(update.sync_source("0.1.5225", None), commit)

    def test_dirty_or_customized_runtime_is_refused(self):
        (self.repo / "runtime.go").write_text("local changes\n")
        with self.assertRaisesRegex(update.Failure, "不干净"):
            update.preflight_repo()
        update.git("commit", "-am", "local runtime")
        with self.assertRaisesRegex(update.Failure, "运行代码"):
            update.preflight_repo()

    def test_failed_ci_does_not_merge_or_push(self):
        original = update.git("rev-parse", "HEAD")
        self.ci.return_value["workflow_runs"][0]["conclusion"] = "failure"
        with self.assertRaisesRegex(update.Failure, "CI"):
            update.sync_source("0.1.5225", None)
        self.assertEqual(update.git("rev-parse", "HEAD"), original)

    def test_conflict_remains_for_review_and_is_not_pushed(self):
        (self.repo / "README.md").write_text("fork line\n")
        update.git("commit", "-am", "fork docs change")
        (self.upstream / "README.md").write_text("upstream changed same line\n")
        self.command(self.upstream, "commit", "-am", "conflict")
        self.command(self.upstream, "tag", "v0.1.5226")
        self.ci.return_value["workflow_runs"][0]["head_sha"] = self.command(self.upstream, "rev-parse", "HEAD")
        before = self.command(self.origin, "rev-parse", "main")
        with self.assertRaises(update.Failure):
            update.sync_source("0.1.5226", None)
        self.assertTrue(update.git("ls-files", "-u"))
        self.assertEqual(self.command(self.origin, "rev-parse", "main"), before)


if __name__ == "__main__":
    # Keep the suite's normal output concise; unittest failures retain tracebacks.
    with contextlib.redirect_stdout(io.StringIO()):
        unittest.main()
