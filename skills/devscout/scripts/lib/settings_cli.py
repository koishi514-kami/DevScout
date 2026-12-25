"""Headless CLI handlers for ``devscout.py settings`` and ``devscout.py config``.

Enables Codex, Claude Code, Gemini CLI, Cursor, OpenClaw, and terminal users to:
  - Launch the local Web Settings UI (`settings`, non-blocking by default via --detach)
  - Inspect/toggle channels, apply presets, and update/clear settings cleanly
    over CLI without touching browser cookies or printing raw secrets.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import Any

from . import settings_store


def _format_channels_table(snapshot: dict[str, Any]) -> str:
    groups = (
        ("core_dev", "核心 12 核开发者渠道（默认开启）"),
        ("optional_free", "免费拓展与本地 CLI 渠道"),
        ("conditional", "条件驱动渠道（API Key / Token / 本地服务）"),
    )
    lines: list[str] = [
        f"配置文件：{snapshot['config_file']}",
        f"渠道状态：{snapshot['summary']['active_channels']} 已就绪 / {snapshot['summary']['total_channels']} 总计",
        "",
    ]
    for group_id, title in groups:
        lines.append(f"## {title}")
        for ch in snapshot["channels"]:
            if ch["group"] != group_id:
                continue
            mark = "ON " if ch["enabled"] else "OFF"
            detail = " / ".join(ch["ready_via"]) if ch["conditions_met"] else "；".join(ch["missing_reasons"])
            lines.append(f"  [{mark}] {ch['id']:<13} {ch['name']} ({ch['status_label']}) — {detail}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _format_summary_text(snapshot: dict[str, Any]) -> str:
    s = snapshot["summary"]
    lines = [
        f"DevScout 配置概览 ({snapshot['config_file']})",
        f"- 渠道状态: {s['active_channels']}/{s['total_channels']} 已就绪 (缺条件 {s['needs_condition_channels']}, 已禁用 {s['disabled_channels']})",
        f"- 开发者 12 核默认矩阵: {'开启' if s['dev_defaults_on'] else '关闭'}",
        f"- 默认时间顺序权重: {s['time_weight_raw']} ({s['time_weight_numeric']})",
        f"- 默认回溯窗口: {s['default_days']} 天",
        f"- 默认检索深度: {s['default_depth']}",
        f"- 默认报告风格: {s['default_register']}",
        f"- 显式开启 (INCLUDE_SOURCES): {', '.join(s['include_sources']) or '(无)'}",
        f"- 显式禁用 (EXCLUDE_SOURCES): {', '.join(s['exclude_sources']) or '(无)'}",
        "",
        "已配置的凭据（脱敏）：",
    ]
    configured_secrets = [
        item for item in snapshot["settings"]
        if item["is_secret"] and item["has_value"]
    ]
    if configured_secrets:
        for item in configured_secrets:
            lines.append(f"  - {item['key']}: {item['masked']} ({item['source']})")
    else:
        lines.append("  - (暂无已配置的付费/条件 API 凭据)")
    lines.extend([
        "",
        "常用命令：",
        "  devscout.py settings                   打开可视化 Web 设置页",
        "  devscout.py config channels            查看全部搜索渠道与前置条件",
        "  devscout.py config enable x,youtube    开启渠道",
        "  devscout.py config disable csdn        禁用渠道",
        "  devscout.py config preset dev_fast     一键应用场景预设",
        "  devscout.py config set KEY=VALUE ...   修改配置项",
        "  devscout.py config unset KEY ...       清除配置项或密钥",
    ])
    return "\n".join(lines)


def run_settings_command(extra_argv: list[str], *, emit_json: bool = False) -> int:
    """Handle ``devscout.py settings [flags]``."""
    scripts_dir = Path(__file__).resolve().parent.parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import settings_server  # noqa: E402

    foreground = False
    no_open = False
    no_reuse = False
    stop = False
    as_json = emit_json
    port = 0
    timeout = settings_server._DEFAULT_IDLE_TIMEOUT

    i = 0
    while i < len(extra_argv):
        arg = extra_argv[i]
        if arg == "--foreground":
            foreground = True
        elif arg == "--no-open":
            no_open = True
        elif arg == "--no-reuse":
            no_reuse = True
        elif arg == "--stop":
            stop = True
        elif arg == "--json":
            as_json = True
        elif arg == "--port" and i + 1 < len(extra_argv):
            port = int(extra_argv[i + 1])
            i += 1
        elif arg.startswith("--port="):
            port = int(arg.split("=", 1)[1])
        elif arg == "--timeout" and i + 1 < len(extra_argv):
            timeout = int(extra_argv[i + 1])
            i += 1
        elif arg.startswith("--timeout="):
            timeout = int(arg.split("=", 1)[1])
        else:
            sys.stderr.write(f"[devscout] unsupported settings flag: {arg}\n")
            return 2
        i += 1

    if stop:
        stopped = settings_server.stop_running_instance()
        if as_json:
            print(json.dumps({"ok": True, "stopped": stopped}, ensure_ascii=False))
        else:
            print("已关闭本地设置服务。" if stopped else "当前没有运行中的本地设置服务。")
        return 0

    if foreground:
        return settings_server.serve_forever(
            mode="standalone",
            port=port,
            open_browser=not no_open,
            idle_timeout=timeout,
            reuse_existing=not no_reuse,
        )

    try:
        info = settings_server.launch_detached(
            port=port,
            open_browser=not no_open,
            idle_timeout=timeout,
            reuse_existing=not no_reuse,
        )
    except RuntimeError as exc:
        sys.stderr.write(f"[devscout] {exc}\n")
        return 1

    if as_json:
        print(json.dumps(info, ensure_ascii=False))
    else:
        verb = "复用已运行的" if info["reused"] else "已启动"
        print(f"DevScout 可视化设置页（{verb}本地服务）：{info['url']}")
        print("提示：支持在浏览器中配置搜索渠道、条件渠道凭据与排序策略；可用 `devscout.py settings --stop` 关闭服务。")
    return 0


def run_config_command(
    raw_subcommand: str,
    extra_argv: list[str],
    *,
    emit_json: bool = False,
    env_path: Path | None = None,
) -> int:
    """Handle ``devscout.py config [subcommand] [args...]``."""
    as_json = emit_json or ("--json" in extra_argv)
    tokens = shlex.split(raw_subcommand) if raw_subcommand.strip() else []
    action = tokens[0].lower() if tokens else "show"
    rest = tokens[1:]

    try:
        if action in {"show", "status"}:
            snap = settings_store.build_settings_snapshot(env_path=env_path)
            if as_json:
                print(json.dumps(snap, ensure_ascii=False, indent=2))
            else:
                print(_format_summary_text(snap))
            return 0

        if action == "channels":
            snap = settings_store.build_settings_snapshot(env_path=env_path)
            if as_json:
                print(json.dumps(snap["channels"], ensure_ascii=False, indent=2))
            else:
                print(_format_channels_table(snap))
            return 0

        if action == "presets":
            if as_json:
                print(json.dumps(list(settings_store.PRESETS), ensure_ascii=False, indent=2))
            else:
                for p in settings_store.PRESETS:
                    print(f"- {p['id']:<16} {p['name']} — {p['description']}")
            return 0

        if action == "preset":
            if not rest:
                sys.stderr.write("[devscout] config preset requires a preset ID (run `config presets` to list).\n")
                return 2
            res = settings_store.apply_settings_patch({"preset": rest[0]}, env_path=env_path)
            if as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"已应用预设 {rest[0]}，配置已保存至 {res['config_file']}")
            return 0

        if action in {"enable", "disable"}:
            if not rest:
                sys.stderr.write(f"[devscout] config {action} requires comma-separated channel IDs.\n")
                return 2
            desired = action == "enable"
            toggles: dict[str, bool] = {}
            for chunk in rest:
                for cid in chunk.split(","):
                    cid_clean = cid.strip().lower()
                    if cid_clean:
                        toggles[cid_clean] = desired
            res = settings_store.apply_settings_patch({"channels": toggles}, env_path=env_path)
            if as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                verb = "已启用" if desired else "已禁用"
                print(f"{verb}渠道：{', '.join(toggles.keys())}（已写入 {res['config_file']}）")
            return 0

        if action == "get":
            if not rest:
                sys.stderr.write("[devscout] config get requires a setting KEY.\n")
                return 2
            key = rest[0].strip()
            snap = settings_store.build_settings_snapshot(env_path=env_path)
            found = next((s for s in snap["settings"] if s["key"] == key), None)
            if not found:
                sys.stderr.write(f"[devscout] unknown config key: {key}\n")
                return 2
            if as_json:
                print(json.dumps(found, ensure_ascii=False, indent=2))
            else:
                val = found["masked"] if found["is_secret"] else found["value"]
                print(f"{key}={val or '(未设置)'}  [{found['source']}]")
            return 0

        if action == "set":
            if not rest:
                sys.stderr.write("[devscout] config set requires KEY=VALUE pairs.\n")
                return 2
            pairs: dict[str, str] = {}
            for item in rest:
                if "=" not in item:
                    sys.stderr.write(f"[devscout] expected KEY=VALUE, got {item!r}\n")
                    return 2
                k, v = item.split("=", 1)
                pairs[k.strip()] = v
            res = settings_store.apply_settings_patch({"settings": pairs}, env_path=env_path)
            if as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"已更新配置项：{', '.join(res['updated_keys'])}（写入 {res['config_file']}）")
            return 0

        if action == "unset":
            if not rest:
                sys.stderr.write("[devscout] config unset requires one or more KEY names.\n")
                return 2
            clear_map: dict[str, Any] = {k.strip(): None for k in rest if k.strip()}
            res = settings_store.apply_settings_patch(
                {"settings": clear_map, "clear_secrets": list(clear_map.keys())},
                env_path=env_path,
            )
            if as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"已清除配置项：{', '.join(clear_map.keys())}（更新 {res['config_file']}）")
            return 0

        if action == "export":
            exported = settings_store.export_sanitized_preferences(env_path=env_path)
            print(json.dumps(exported, ensure_ascii=False, indent=2))
            return 0

        if action == "reset":
            res = settings_store.reset_non_secret_defaults(env_path=env_path)
            if as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"已将渠道与策略恢复为开发者默认值（已保留 API 密钥）：{res['config_file']}")
            return 0

        sys.stderr.write(
            f"[devscout] unknown config subcommand: {action!r}. "
            "Supported: show, channels, presets, preset, enable, disable, get, set, unset, export, reset.\n"
        )
        return 2
    except ValueError as exc:
        sys.stderr.write(f"[devscout] {exc}\n")
        return 2
