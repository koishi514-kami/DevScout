#!/usr/bin/env python3
"""Dual-mode local Settings Web UI server for DevScout.

Runs in two modes over the exact same HTTP API & UI:
  1. ``--sidecar``: Antigravity Plugin Sidecar mode.
     - Binds 127.0.0.1:$ANTIGRAVITY_SIDECAR_WEB_PORT
     - Validates x-sidecar-token / ?token= against $ANTIGRAVITY_SIDECAR_UI_TOKEN
     - Serves /preload.js from Antigravity's sidecar_sdk if present
  2. Standalone / Cross-Agent mode (default, also launched by ``devscout.py settings``):
     - Works with Codex, Claude Code, Cursor, Gemini CLI, OpenClaw, or raw CLI
     - Binds 127.0.0.1 on an ephemeral or requested port
     - Protects mutating endpoints with a random per-session token
     - Optionally opens the user's default browser and auto-shuts down on idle
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).parent.resolve()
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lib import settings_store, settings_ui, skill_meta  # noqa: E402

_MAX_BODY_BYTES = 128 * 1024
_DEFAULT_IDLE_TIMEOUT = 1800  # 30 minutes for standalone browser mode


def _find_preload_js() -> str:
    """Locate Antigravity's sidecar preload.js when running inside Antigravity."""
    candidates: list[Path] = []
    app_data = os.environ.get("ANTIGRAVITY_APP_DATA_DIR")
    if app_data:
        candidates.append(Path(app_data) / "lib" / "node_modules" / "sidecar_sdk" / "preload.js")
    candidates.append(
        Path.home() / ".gemini" / "antigravity" / "lib" / "node_modules" / "sidecar_sdk" / "preload.js"
    )
    for path in candidates:
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8")
        except OSError:
            continue
    return "// sidecar preload unavailable\n"


def _skill_version() -> str:
    skill_md = SCRIPT_DIR.parent / "SKILL.md"
    return skill_meta.read_skill_version(skill_md) or "1.0.0"


def _state_file_path() -> Path:
    return settings_store.resolve_config_dir() / "settings-server.json"


def _read_running_instance() -> dict[str, Any] | None:
    path = _state_file_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    port = data.get("port")
    url = data.get("url")
    if not isinstance(port, int) or not isinstance(url, str):
        return None
    # Verify the server is genuinely alive via /api/health.
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.6) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8"))
                if payload.get("service") in {"devscout-settings", "devscout-settings"}:
                    return data
    except Exception:
        return None
    return None


def _write_running_instance(port: int, url: str) -> None:
    path = _state_file_path()
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "port": port,
                    "url": url,
                    "started_at": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def _clear_running_instance(port: int) -> None:
    path = _state_file_path()
    try:
        if not path.is_file():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("port") == port and data.get("pid") == os.getpid():
            path.unlink(missing_ok=True)
    except (OSError, json.JSONDecodeError):
        pass


class SettingsHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        mode: str = "standalone",
        auth_token: str = "",
        env_path: Path | None = None,
        idle_timeout: int = 0,
    ) -> None:
        self.mode = mode
        self.auth_token = auth_token
        self.env_path = env_path
        self.idle_timeout = max(0, int(idle_timeout))
        self.last_activity = time.monotonic()
        self.preload_js = _find_preload_js() if mode == "sidecar" else ""
        self.version = _skill_version()
        self._shutdown_requested = threading.Event()
        super().__init__(server_address, _SettingsHandler)

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    def request_shutdown(self) -> None:
        self._shutdown_requested.set()
        threading.Thread(target=self.shutdown, daemon=True).start()


class _SettingsHandler(BaseHTTPRequestHandler):
    server: SettingsHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep stdout/stderr clean for agent hosts.
        return

    def _send_bytes(
        self,
        data: bytes,
        *,
        content_type: str,
        status: int = HTTPStatus.OK,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, obj: Any, *, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, content_type="application/json; charset=utf-8", status=status)

    def _validate_auth(self, parsed: urllib.parse.ParseResult) -> bool:
        expected = self.server.auth_token
        if not expected:
            return True
        qs = urllib.parse.parse_qs(parsed.query)
        provided = (
            self.headers.get("x-sidecar-token")
            or self.headers.get("x-settings-token")
            or (qs.get("token") or [""])[0]
        )
        if not provided:
            return False
        return hmac.compare_digest(str(provided), str(expected))

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        try:
            length = int(raw_len or "0")
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header") from exc
        if length < 0 or length > _MAX_BODY_BYTES:
            raise ValueError("Request payload too large")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object")
        return parsed

    def do_GET(self) -> None:  # noqa: N802
        self.server.touch()
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json(
                {
                    "ok": True,
                    "service": "devscout-settings",
                    "mode": self.server.mode,
                    "version": self.server.version,
                }
            )
            return

        if path == "/preload.js" and self.server.mode == "sidecar":
            self._send_bytes(
                self.server.preload_js.encode("utf-8"),
                content_type="application/javascript; charset=utf-8",
            )
            return

        if path in {"/", "/index.html"}:
            # In standalone mode with auth_token, require ?token=... on initial entry
            # so arbitrary local browser tabs cannot drive the settings API.
            if self.server.mode == "standalone" and not self._validate_auth(parsed):
                self._send_bytes(
                    b"<h1>Unauthorized</h1><p>Please open the URL printed by devscout settings.</p>",
                    content_type="text/html; charset=utf-8",
                    status=HTTPStatus.UNAUTHORIZED,
                )
                return
            html = settings_ui.render_settings_html(
                mode=self.server.mode,
                auth_token=self.server.auth_token,
                version=self.server.version,
            )
            self._send_bytes(html.encode("utf-8"), content_type="text/html; charset=utf-8")
            return

        if path == "/api/settings":
            if self.server.mode == "standalone" and not self._validate_auth(parsed):
                self._send_json({"error": "unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                return
            snap = settings_store.build_settings_snapshot(env_path=self.server.env_path)
            self._send_json(snap)
            return

        if path == "/api/export":
            if self.server.mode == "standalone" and not self._validate_auth(parsed):
                self._send_json({"error": "unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
                return
            self._send_json(settings_store.export_sanitized_preferences(env_path=self.server.env_path))
            return

        self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        self.server.touch()
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if not self._validate_auth(parsed):
            # Drain small unread POST bodies before responding to avoid TCP RST (WinError 10053) on Windows.
            try:
                content_len = int(self.headers.get("Content-Length") or "0")
                if 0 < content_len <= _MAX_BODY_BYTES:
                    self.rfile.read(content_len)
            except (ValueError, OSError):
                pass
            self._send_json({"error": "unauthorized"}, status=HTTPStatus.UNAUTHORIZED)
            return

        try:
            body = self._read_json_body()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        try:
            if path == "/api/settings":
                res = settings_store.apply_settings_patch(body, env_path=self.server.env_path)
                self._send_json(res)
                return
            if path == "/api/diagnose":
                res = settings_store.run_safe_diagnose(env_path=self.server.env_path)
                self._send_json(res)
                return
            if path == "/api/reset":
                res = settings_store.reset_non_secret_defaults(env_path=self.server.env_path)
                self._send_json(res)
                return
            if path == "/api/shutdown":
                if self.server.mode == "sidecar":
                    self._send_json({"error": "sidecar lifecycle is host-managed"}, status=HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"ok": True, "stopping": True})
                self.server.request_shutdown()
                return
        except (ValueError, OSError) as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)


def start_server(
    *,
    mode: str = "standalone",
    port: int = 0,
    auth_token: str | None = None,
    env_path: Path | None = None,
    idle_timeout: int = 0,
) -> tuple[SettingsHTTPServer, str]:
    """Create and bind a SettingsHTTPServer on 127.0.0.1 and return (server, entry_url)."""
    if mode == "sidecar":
        token = os.environ.get("ANTIGRAVITY_SIDECAR_UI_TOKEN", "") if auth_token is None else auth_token
        bind_port = int(os.environ.get("ANTIGRAVITY_SIDECAR_WEB_PORT", str(port or 0)))
    else:
        token = secrets.token_urlsafe(24) if auth_token is None else auth_token
        bind_port = int(port or 0)

    httpd = SettingsHTTPServer(
        ("127.0.0.1", bind_port),
        mode=mode,
        auth_token=token,
        env_path=env_path,
        idle_timeout=idle_timeout,
    )
    actual_port = httpd.server_address[1]
    if mode == "sidecar" or not token:
        url = f"http://127.0.0.1:{actual_port}/"
    else:
        url = f"http://127.0.0.1:{actual_port}/?token={urllib.parse.quote(token)}"
    return httpd, url


def _idle_watchdog(server: SettingsHTTPServer) -> None:
    while not server._shutdown_requested.is_set():
        time.sleep(2.0)
        if server.idle_timeout > 0 and (time.monotonic() - server.last_activity) >= server.idle_timeout:
            server.request_shutdown()
            return


def serve_forever(
    *,
    mode: str = "standalone",
    port: int = 0,
    open_browser: bool = True,
    idle_timeout: int = _DEFAULT_IDLE_TIMEOUT,
    reuse_existing: bool = True,
) -> int:
    """Run the settings server in sidecar or standalone mode."""
    if mode == "standalone" and reuse_existing and port == 0:
        existing = _read_running_instance()
        if existing:
            url = existing["url"]
            print(f"DevScout 设置页已运行：{url}", flush=True)
            if open_browser:
                webbrowser.open(url)
            return 0

    httpd, url = start_server(
        mode=mode,
        port=port,
        idle_timeout=0 if mode == "sidecar" else idle_timeout,
    )
    actual_port = httpd.server_address[1]
    if mode == "sidecar":
        print(f"[sidecar] listening on 127.0.0.1:{actual_port}", flush=True)
    else:
        _write_running_instance(actual_port, url)
        print(f"DevScout 设置页已启动：{url}", flush=True)
        if open_browser:
            webbrowser.open(url)
        if idle_timeout > 0:
            threading.Thread(target=_idle_watchdog, args=(httpd,), daemon=True).start()

    try:
        httpd.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        if mode == "standalone":
            _clear_running_instance(actual_port)
    return 0


def stop_running_instance() -> bool:
    """Ask an existing detached standalone server to shut down cleanly."""
    existing = _read_running_instance()
    if not existing:
        return False
    url = existing.get("url") or ""
    parsed = urllib.parse.urlsplit(url)
    port = existing.get("port")
    qs = urllib.parse.parse_qs(parsed.query)
    token = (qs.get("token") or [""])[0]
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/shutdown",
        data=b"{}",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-settings-token": token,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def launch_detached(
    *,
    port: int = 0,
    open_browser: bool = True,
    idle_timeout: int = _DEFAULT_IDLE_TIMEOUT,
    reuse_existing: bool = True,
) -> dict[str, Any]:
    """Start (or reuse) a detached background settings server and return immediately.

    Ideal for Codex, Claude Code, Cursor, Gemini CLI, and other agents whose
    shell tool calls must return promptly without blocking the conversation.
    """
    if reuse_existing and port == 0:
        existing = _read_running_instance()
        if existing:
            url = existing["url"]
            if open_browser:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            return {
                "ok": True,
                "reused": True,
                "url": url,
                "port": existing["port"],
                "pid": existing.get("pid"),
            }

    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--port",
        str(int(port or 0)),
        "--no-open",
        "--no-reuse",
        "--timeout",
        str(int(idle_timeout)),
    ]
    creationflags = 0
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        popen_kwargs["creationflags"] = creationflags
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)
    deadline = time.monotonic() + 8.0
    state: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        candidate = _read_running_instance()
        if candidate and candidate.get("pid") == proc.pid:
            state = candidate
            break
        if proc.poll() is not None:
            break
        time.sleep(0.12)

    if not state:
        raise RuntimeError("Failed to start detached settings server within 8s")

    url = state["url"]
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    return {
        "ok": True,
        "reused": False,
        "url": url,
        "port": state["port"],
        "pid": state.get("pid"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DevScout local Settings Web UI server")
    parser.add_argument("--sidecar", action="store_true", help="Run in Antigravity Plugin Sidecar mode")
    parser.add_argument("--port", type=int, default=0, help="TCP port on 127.0.0.1 (0 = ephemeral)")
    parser.add_argument("--no-open", action="store_true", help="Do not auto-open the system browser")
    parser.add_argument(
        "--detach",
        action="store_true",
        help="Start in background, print URL, open browser, and exit immediately (ideal for agent hosts)",
    )
    parser.add_argument("--stop", action="store_true", help="Stop an existing detached settings server")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output for --detach/--stop")
    parser.add_argument(
        "--timeout",
        type=int,
        default=_DEFAULT_IDLE_TIMEOUT,
        help="Idle auto-shutdown timeout in seconds for standalone mode (0 disables)",
    )
    parser.add_argument("--no-reuse", action="store_true", help="Always start a fresh standalone instance")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.stop:
        stopped = stop_running_instance()
        if args.json:
            print(json.dumps({"ok": True, "stopped": stopped}, ensure_ascii=False))
        else:
            print("已关闭本地设置服务。" if stopped else "当前没有运行中的本地设置服务。")
        return 0
    if args.detach and not args.sidecar:
        info = launch_detached(
            port=args.port,
            open_browser=not args.no_open,
            idle_timeout=args.timeout,
            reuse_existing=not args.no_reuse,
        )
        if args.json:
            print(json.dumps(info, ensure_ascii=False))
        else:
            verb = "复用已运行的" if info["reused"] else "已启动"
            print(f"DevScout 设置页（{verb}本地服务）：{info['url']}")
        return 0
    mode = "sidecar" if args.sidecar else "standalone"
    return serve_forever(
        mode=mode,
        port=args.port,
        open_browser=not args.no_open,
        idle_timeout=args.timeout,
        reuse_existing=not args.no_reuse,
    )


if __name__ == "__main__":
    raise SystemExit(main())
