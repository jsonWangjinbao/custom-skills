import argparse
import io
import json
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import setup


def options(target="web-cli", **overrides):
    defaults = dict(target=target, host="codex", profile="Default", mcp_available=False,
                    project_path=".", wechat_cli=None, existing_ide=False,
                    check_only=False, recheck=False)
    return argparse.Namespace(**(defaults | overrides))


class SetupTests(unittest.TestCase):
    def test_run_context_is_unique_across_hosts_and_reused_when_supplied(self):
        def initialize(host):
            output = io.StringIO()
            with patch.object(sys, "argv", ["setup.py", "web-mcp", "--host", host]), \
                 patch.object(sys, "stdout", output), \
                 patch.object(setup, "ensure", return_value={"state": "ready", "cached": True}):
                self.assertEqual(setup.main(), 0)
            return json.loads(output.getvalue())

        with patch.dict(setup.os.environ, {"AUTO_SMOKE_RUN_ID": "", "CODEX_THREAD_ID": ""}):
            first, second = initialize("qoder"), initialize("other")
            self.assertTrue(first["run_id"])
            self.assertNotEqual(first["run_id"], second["run_id"])
            self.assertEqual(Path(first["skill_dir"]), Path(setup.__file__).resolve().parents[1])
            with patch.dict(setup.os.environ, {"AUTO_SMOKE_RUN_ID": first["run_id"]}):
                self.assertEqual(initialize("qoder")["run_id"], first["run_id"])
            with patch.dict(setup.os.environ, {"CODEX_THREAD_ID": "codex-fixture"}):
                self.assertEqual(initialize("codex")["run_id"], "codex-fixture")

    def test_warm_path_bypasses_all_tool_probes_and_only_repairs_requested_target(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            ready = {"state": "ready", "missing": [], "installed": []}
            with patch.object(setup, "prepare", return_value=ready) as prepare:
                self.assertFalse(setup.ensure(options(), data)["cached"])
                self.assertTrue(setup.ensure(options(), data)["cached"])
                prepare.assert_called_once()
                self.assertFalse(setup.ensure(options(recheck=True), data)["cached"])
                self.assertFalse(setup.ensure(options("ios"), data)["cached"])
                self.assertTrue(setup.ensure(options("ios"), data)["cached"])
                self.assertEqual(prepare.call_count, 3)

    def test_automatic_install_and_pending_extension(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            installed = False
            calls = []

            def executable(path):
                if str(path).endswith("node_modules/.bin/playwright-cli") and installed:
                    return str(path)
                return None

            def run(*args, **kwargs):
                nonlocal installed
                calls.append(args)
                if args[0] == "node":
                    return "v22.21.1\n"
                if args[0] == "npm":
                    installed = True
                    return ""
                return "0.1.25\n"

            with patch.object(setup, "chrome_profiles", return_value=data), \
                 patch.object(setup, "chrome_available", return_value=True), \
                 patch.object(setup, "executable", side_effect=executable), \
                 patch.object(setup, "run", side_effect=run), \
                 patch.object(setup.shutil, "which", return_value="/fake/npm"), \
                 patch.dict(setup.os.environ, {"AUTO_SMOKE_PLAYWRIGHT_CLI": ""}):
                first = setup.ensure(options(), data)
                self.assertEqual(first["state"], "needs_setup")
                self.assertEqual(first["missing"], ["playwright-chrome-extension"])
                self.assertEqual(first["installed"], ["@playwright/cli@0.1.25"])

                extension = data / "Default" / "Extensions" / setup.EXTENSION_ID / "1"
                extension.mkdir(parents=True)
                (extension / "manifest.json").write_text("{}")
                self.assertFalse(setup.ensure(options(), data)["cached"])
                self.assertTrue(setup.ensure(options(), data)["cached"])
                installs = [args for args in calls if args[0] == "npm"]
                self.assertEqual(len(installs), 1)
                self.assertEqual(installs[0][3], str(data / "browser-driver"))

    def test_mcp_cache_scoped_to_host_and_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            for profile in ("Default", "Profile 1"):
                extension = data / profile / "Extensions" / setup.EXTENSION_ID / "1"
                extension.mkdir(parents=True)
                (extension / "manifest.json").write_text("{}")
            with patch.object(setup, "chrome_profiles", return_value=data), \
                 patch.object(setup, "chrome_available", return_value=True), \
                 patch.object(setup, "run", side_effect=AssertionError("MCP mode must not install CLI")):
                self.assertEqual(setup.ensure(options("web-mcp"), data)["missing"], ["playwright-mcp"])
                self.assertFalse(setup.ensure(options("web-mcp", mcp_available=True), data)["cached"])
                self.assertTrue(setup.ensure(options("web-mcp"), data)["cached"])
                self.assertEqual(setup.ensure(options("web-mcp", host="qoder"), data)["missing"], ["playwright-mcp"])
                self.assertEqual(setup.ensure(options("web-mcp", profile="Profile 1"), data)["missing"], ["playwright-mcp"])


if __name__ == "__main__":
    unittest.main()
