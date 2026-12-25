#!/usr/bin/env python3
"""Install or sync DevScout plugin & skills for Antigravity, Claude Code, Codex, Cursor, and Agent Skills hosts.

Usage:
  python scripts/install_plugin.py                  # Install Antigravity plugin (default)
  python scripts/install_plugin.py --antigravity    # Install/update Antigravity plugin
  python scripts/install_plugin.py --claude         # Link skill into ~/.claude/skills/devscout
  python scripts/install_plugin.py --codex          # Link skill into ~/.codex/skills/devscout
  python scripts/install_plugin.py --cursor         # Link skill into ~/.cursor/skills/devscout
  python scripts/install_plugin.py --agents         # Link skill into ~/.agents/skills/devscout
  python scripts/install_plugin.py --all            # Install for Antigravity, Claude, Codex, Cursor & ~/.agents/skills
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR_NAME = "devscout"
SKILL_SOURCE = REPO_ROOT / "skills" / "devscout"


def _create_dir_link(dest: Path, target: Path) -> str:
    """Create a directory symlink (or Windows junction) pointing dest -> target."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() or dest.is_symlink():
        if dest.is_symlink() or (os.name == "nt" and getattr(os.path, "isjunction", lambda p: False)(dest)):
            if os.name == "nt":
                dest.rmdir()
            else:
                dest.unlink()
        elif dest.is_dir():
            shutil.rmtree(dest)
        else:
            dest.unlink()

    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(dest), str(target)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return "junction"
        shutil.copytree(target, dest)
        return "copy"

    dest.symlink_to(target, target_is_directory=True)
    return "symlink"


def install_antigravity_plugin(python_exe: str | None = None) -> Path:
    """Install the DevScout plugin into ~/.gemini/config/plugins/devscout."""
    plugin_root = Path.home() / ".gemini" / "config" / "plugins" / PLUGIN_DIR_NAME
    plugin_root.mkdir(parents=True, exist_ok=True)

    # Copy plugin manifest & icon (fast, self-contained).
    shutil.copy2(REPO_ROOT / "plugin.json", plugin_root / "plugin.json")
    assets_dst = plugin_root / "assets"
    assets_dst.mkdir(exist_ok=True)
    if (REPO_ROOT / "assets" / "icon.svg").is_file():
        shutil.copy2(REPO_ROOT / "assets" / "icon.svg", assets_dst / "icon.svg")

    # Link skills/devscout so working-tree edits stay live!
    skills_dst = plugin_root / "skills" / "devscout"
    _create_dir_link(skills_dst, SKILL_SOURCE)

    # Write sidecars/settings with absolute Python executable so GUI launch
    # never fails on Windows/macOS even when PATH differs from user shell.
    sidecar_dst = plugin_root / "sidecars" / "settings"
    sidecar_dst.mkdir(parents=True, exist_ok=True)
    sidecar_cfg = json.loads((REPO_ROOT / "sidecars" / "settings" / "sidecar.json").read_text(encoding="utf-8"))
    sidecar_cfg["command"] = python_exe or sys.executable
    (sidecar_dst / "sidecar.json").write_text(
        json.dumps(sidecar_cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    shutil.copy2(REPO_ROOT / "sidecars" / "settings" / "main.py", sidecar_dst / "main.py")
    return plugin_root


def install_skill_link(dest_dir: Path) -> tuple[Path, str]:
    target = dest_dir / PLUGIN_DIR_NAME
    mode = _create_dir_link(target, SKILL_SOURCE)
    return target, mode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install DevScout plugin & cross-agent skills")
    parser.add_argument("--antigravity", action="store_true", help="Install Antigravity plugin (default if no flag)")
    parser.add_argument("--claude", action="store_true", help="Link skill into ~/.claude/skills/devscout")
    parser.add_argument("--codex", action="store_true", help="Link skill into ~/.codex/skills/devscout")
    parser.add_argument("--cursor", action="store_true", help="Link skill into ~/.cursor/skills/devscout")
    parser.add_argument("--agents", action="store_true", help="Link skill into ~/.agents/skills/devscout")
    parser.add_argument("--all", action="store_true", help="Install for Antigravity, Claude, Codex, Cursor & ~/.agents/skills")
    args = parser.parse_args(argv)

    explicit = args.antigravity or args.claude or args.codex or args.cursor or args.agents or args.all
    do_agy = args.antigravity or args.all or not explicit
    do_claude = args.claude or args.all
    do_codex = args.codex or args.all
    do_cursor = args.cursor or args.all
    do_agents = args.agents or args.all

    if do_agy:
        p = install_antigravity_plugin()
        print(f"[Antigravity] DevScout 插件已安装至：{p}")
    if do_claude:
        p, mode = install_skill_link(Path.home() / ".claude" / "skills")
        print(f"[Claude Code] DevScout 技能已同步至：{p} ({mode})")
    if do_codex:
        p, mode = install_skill_link(Path.home() / ".codex" / "skills")
        print(f"[Codex] DevScout 技能已同步至：{p} ({mode})")
    if do_cursor:
        p, mode = install_skill_link(Path.home() / ".cursor" / "skills")
        print(f"[Cursor] DevScout 技能已同步至：{p} ({mode})")
    if do_agents:
        p, mode = install_skill_link(Path.home() / ".agents" / "skills")
        print(f"[Agent Skills] DevScout 技能已同步至：{p} ({mode})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
