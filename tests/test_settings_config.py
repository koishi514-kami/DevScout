"""Tests for the unified settings store, Web Settings server, sidecar, and CLI config."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "skills" / "devscout" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import settings_server  # noqa: E402
from lib import env, settings_cli, settings_store  # noqa: E402


class SettingsStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.env_path = Path(self._tmp.name) / ".env"
        self._orig_env = {
            k: os.environ.pop(k, None)
            for k in (
                "DEVSCOUT_CONFIG_DIR",
                "DEVSCOUT_DEV_DEFAULTS",
                "DEVSCOUT_TIME_WEIGHT",
                "DEVSCOUT_DEFAULT_DAYS",
                "DEVSCOUT_DEFAULT_DEPTH",
                "INCLUDE_SOURCES",
                "EXCLUDE_SOURCES",
                "XAI_API_KEY",
                "SCRAPECREATORS_API_KEY",
                "GITHUB_TOKEN",
                "DEVSCOUT_MEMORY_DIR",
            )
        }
        os.environ["DEVSCOUT_CONFIG_DIR"] = self._tmp.name

    def tearDown(self) -> None:
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_snapshot_defaults_and_secret_redaction(self) -> None:
        self.env_path.write_text(
            "# user comment should survive\n"
            "CUSTOM_KEEP_ME=hello\n"
            "XAI_API_KEY=dummy-xai-key-1234567890\n",
            encoding="utf-8",
        )
        snap = settings_store.build_settings_snapshot(env_path=self.env_path)
        self.assertEqual(snap["schema_version"], 1)
        self.assertGreaterEqual(snap["summary"]["active_channels"], 12)

        # Raw secret must NEVER appear anywhere in snapshot JSON.
        raw_dump = json.dumps(snap, ensure_ascii=False)
        self.assertNotIn("dummy-xai-key-1234567890", raw_dump)

        xai_field = next(s for s in snap["settings"] if s["key"] == "XAI_API_KEY")
        self.assertTrue(xai_field["has_value"])
        self.assertEqual(xai_field["value"], "")
        self.assertTrue(xai_field["masked"].endswith("7890"))

        x_channel = next(c for c in snap["channels"] if c["id"] == "x")
        self.assertTrue(x_channel["conditions_met"])
        self.assertEqual(x_channel["status"], "active")

    def test_toggle_channels_presets_and_preserve_comments(self) -> None:
        self.env_path.write_text("# my custom note\nUNRELATED_VAR=keep\n", encoding="utf-8")

        res = settings_store.apply_settings_patch(
            {
                "channels": {"csdn": False, "perplexity": True, "zhihu": True},
                "comment_flags": {"youtube_comments": True},
                "settings": {
                    "DEVSCOUT_TIME_WEIGHT": "strict",
                    "DEVSCOUT_DEFAULT_DAYS": "14",
                    "DEVSCOUT_DEFAULT_DEPTH": "quick",
                    "XAI_API_KEY": "dummy-secret-abcdef1234",
                },
            },
            env_path=self.env_path,
        )
        self.assertTrue(res["ok"])
        content = self.env_path.read_text(encoding="utf-8")
        self.assertIn("# my custom note", content)
        self.assertIn("UNRELATED_VAR=keep", content)

        loaded = env.load_env_file(self.env_path)
        self.assertEqual(loaded["DEVSCOUT_TIME_WEIGHT"], "strict")
        self.assertEqual(loaded["DEVSCOUT_DEFAULT_DAYS"], "14")
        self.assertEqual(loaded["DEVSCOUT_DEFAULT_DEPTH"], "quick")
        self.assertIn("csdn", loaded["EXCLUDE_SOURCES"])
        self.assertIn("perplexity", loaded["INCLUDE_SOURCES"])
        self.assertIn("zhihu", loaded["INCLUDE_SOURCES"])
        self.assertIn("youtube_comments", loaded["INCLUDE_SOURCES"])

        # Export must strip secrets completely.
        exported = settings_store.export_sanitized_preferences(env_path=self.env_path)
        self.assertNotIn("XAI_API_KEY", exported["settings"])
        self.assertEqual(exported["settings"]["DEVSCOUT_DEFAULT_DAYS"], "14")

        # Reset must restore defaults while preserving secrets.
        reset_res = settings_store.reset_non_secret_defaults(env_path=self.env_path)
        self.assertTrue(reset_res["ok"])
        loaded_after = env.load_env_file(self.env_path)
        self.assertEqual(loaded_after["XAI_API_KEY"], "dummy-secret-abcdef1234")
        self.assertEqual(loaded_after["DEVSCOUT_DEFAULT_DAYS"], "30")
        self.assertEqual(loaded_after["DEVSCOUT_TIME_WEIGHT"], "latest")

    def test_empty_disable_memory_dir_and_clear_secret(self) -> None:
        settings_store.apply_settings_patch(
            {
                "settings": {
                    "DEVSCOUT_MEMORY_DIR": "",
                    "GITHUB_TOKEN": "dummy-gh-token-99998888",
                }
            },
            env_path=self.env_path,
        )
        loaded = env.load_env_file(self.env_path)
        self.assertIn("DEVSCOUT_MEMORY_DIR", loaded)
        self.assertEqual(loaded["DEVSCOUT_MEMORY_DIR"], "")
        self.assertEqual(loaded["GITHUB_TOKEN"], "dummy-gh-token-99998888")

        # Empty string on a secret keeps it intact; clear_secrets removes it.
        settings_store.apply_settings_patch(
            {"settings": {"GITHUB_TOKEN": ""}},
            env_path=self.env_path,
        )
        self.assertEqual(env.load_env_file(self.env_path)["GITHUB_TOKEN"], "dummy-gh-token-99998888")

        settings_store.apply_settings_patch(
            {"clear_secrets": ["GITHUB_TOKEN"]},
            env_path=self.env_path,
        )
        self.assertNotIn("GITHUB_TOKEN", env.load_env_file(self.env_path))


class SettingsServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.env_path = Path(self._tmp.name) / ".env"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _request(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: dict | None = None,
    ) -> tuple[int, str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req_headers = dict(headers or {})
        if data is not None:
            req_headers.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_standalone_auth_and_roundtrip(self) -> None:
        httpd, entry_url = settings_server.start_server(
            mode="standalone",
            port=0,
            auth_token="test-standalone-tok",
            env_path=self.env_path,
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            # Unauthorized GET / and /api/settings rejected.
            code, _ = self._request(f"{base}/")
            self.assertEqual(code, 401)
            code, _ = self._request(f"{base}/api/settings")
            self.assertEqual(code, 401)

            # Health check is public for instance discovery.
            code, text = self._request(f"{base}/api/health")
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(text)["service"], "devscout-settings")

            # Authorized HTML page loads without sidecar preload.
            code, html = self._request(entry_url)
            self.assertEqual(code, 200)
            self.assertIn("DevScout", html)
            self.assertNotIn("/preload.js", html)

            # POST without token rejected.
            code, _ = self._request(
                f"{base}/api/settings",
                method="POST",
                body={"settings": {"DEVSCOUT_DEFAULT_DAYS": "14"}},
            )
            self.assertEqual(code, 401)

            # POST with token persists settings.
            code, text = self._request(
                f"{base}/api/settings",
                method="POST",
                headers={"x-settings-token": "test-standalone-tok"},
                body={"settings": {"DEVSCOUT_DEFAULT_DAYS": "14"}, "channels": {"zhihu": True}},
            )
            self.assertEqual(code, 200)
            payload = json.loads(text)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["snapshot"]["summary"]["default_days"], 14)

            # Safe diagnose endpoint works.
            code, diag_text = self._request(
                f"{base}/api/diagnose",
                method="POST",
                headers={"x-settings-token": "test-standalone-tok"},
                body={},
            )
            self.assertEqual(code, 200)
            diag_data = json.loads(diag_text)
            self.assertTrue(diag_data["ok"])
            self.assertIn("available_sources", diag_data)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_sidecar_mode_serves_preload_and_validates_sidecar_token(self) -> None:
        httpd, entry_url = settings_server.start_server(
            mode="sidecar",
            port=0,
            auth_token="sidecar-secret-tok",
            env_path=self.env_path,
        )
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            code, html = self._request(entry_url)
            self.assertEqual(code, 200)
            self.assertIn("/preload.js", html)

            code, js = self._request(f"{base}/preload.js")
            self.assertEqual(code, 200)
            self.assertTrue(len(js) > 0)

            # Sidecar POST requires x-sidecar-token.
            code, _ = self._request(
                f"{base}/api/settings",
                method="POST",
                body={"preset": "dev_fast"},
            )
            self.assertEqual(code, 401)

            code, text = self._request(
                f"{base}/api/settings",
                method="POST",
                headers={"x-sidecar-token": "sidecar-secret-tok"},
                body={"preset": "dev_fast"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(text)["snapshot"]["summary"]["default_days"], 14)
        finally:
            httpd.shutdown()
            httpd.server_close()


class SettingsCLIIntegrationTests(unittest.TestCase):
    def test_cli_config_commands_and_plugin_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc_env = os.environ.copy()
            proc_env["DEVSCOUT_CONFIG_DIR"] = tmp
            script = str(SCRIPTS_DIR / "devscout.py")

            p1 = subprocess.run(
                [sys.executable, script, "config", "set", "DEVSCOUT_TIME_WEIGHT=strict", "DEVSCOUT_DEFAULT_DAYS=14", "--json"],
                capture_output=True,
                text=True,
                env=proc_env,
                timeout=20,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)
            d1 = json.loads(p1.stdout)
            self.assertEqual(d1["snapshot"]["summary"]["default_days"], 14)
            self.assertEqual(d1["snapshot"]["summary"]["time_weight_raw"], "strict")

            p2 = subprocess.run(
                [sys.executable, script, "config", "enable", "zhihu,trendshift", "--json"],
                capture_output=True,
                text=True,
                env=proc_env,
                timeout=20,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)
            d2 = json.loads(p2.stdout)
            self.assertIn("zhihu", d2["snapshot"]["summary"]["include_sources"])
            self.assertIn("trendshift", d2["snapshot"]["summary"]["include_sources"])

            p3 = subprocess.run(
                [sys.executable, script, "config", "channels"],
                capture_output=True,
                text=True,
                env=proc_env,
                timeout=20,
            )
            self.assertEqual(p3.returncode, 0, p3.stderr)
            self.assertIn("bilibili", p3.stdout)
            self.assertIn("perplexity", p3.stdout)

        # Verify Antigravity plugin.json & sidecar.json contracts.
        plugin_doc = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        allowed_top = {
            "name", "displayName", "version", "description", "logo",
            "suggestedPrompts", "author", "homepage", "repository", "disabled",
        }
        self.assertTrue(set(plugin_doc.keys()).issubset(allowed_top))
        self.assertEqual(plugin_doc["name"], "devscout")
        self.assertTrue((ROOT / plugin_doc["logo"]).is_file())

        sidecar_doc = json.loads((ROOT / "sidecars" / "settings" / "sidecar.json").read_text(encoding="utf-8"))
        self.assertIs(True, sidecar_doc["has_web_ui"])
        self.assertEqual(
            sidecar_doc["ui_config"]["views"][0]["entrypoint"],
            "SIDECAR_UI_ENTRYPOINT_AUX_PANE",
        )
        self.assertTrue((ROOT / "sidecars" / "settings" / "main.py").is_file())


if __name__ == "__main__":
    unittest.main()
