<div align="center">

# DevScout

**A developer-focused AI Agent research skill that scouts fresh tech tutorials, mature open-source solutions, and real-world engineering pitfalls across 12 CN & global sources.**

**English** | [简体中文](README.zh-CN.md)

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20pip%20deps-15803D)](#requirements)
[![License: MIT](https://img.shields.io/badge/License-MIT-2563EB)](LICENSE)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Claude%20%7C%20Antigravity%20%7C%20Codex%20%7C%20Cursor%20%7C%20Gemini-6F42C1)](#installation)

</div>

> **Zero API Keys Required · Zero Third-Party Python Dependencies · 12 High-Signal CN & Global Dev Sources · Nonlinear Recency-First Ranking · Built-In Cross-Agent Visual Settings Console**
>
> **Developers**: **[koishi514-kami](https://github.com/koishi514-kami) & Antigravity** · MIT License

---

## Why DevScout?

Generic web searches often bury fresh solutions under SEO spam, copy-pasted articles, and outdated SDK tutorials from months or years ago, making it hard to tell which open-source projects are actively maintained and which workarounds apply to the latest release.

**DevScout is engineered around five core developer research needs:**

1. **12 High-Signal CN & Global Tech Sources Out of the Box (Keyless & Zero Deps)**
   - Runs purely on the **Python 3.12+ standard library** (`pip install` not needed) with non-engineering noise stripped by default.
2. **Deep Coverage of Chinese Video & Article Tutorials (`bilibili` & `douyin`)**
   - **Bilibili**: Automatically fetches and caches anonymous `buvid3/buvid4` fingerprints to avoid `HTTP 412` blocks; concurrently queries **latest (`pubdate`) + top-ranked (`totalrank`) video tutorials** and **Bilibili tech articles (`bilibili.com/read/cv...`)**, extracting views, likes, danmaku, **favorites (`favorites`)**, and top comments.
   - **Douyin**: Supports both videos (`/video/`) and **photo/text tutorials (`/note/`)**, short links (`v.douyin.com`), and safe single-hop redirect resolution; decodes exact UTC publish timestamps from the **19-digit Snowflake `aweme_id >> 32`** to filter stale posts; hydrates captions, hashtags, creators, likes, and **saves (`saves`)** without login; integrates seamlessly with host web search via `--douyin-urls`.
3. **Authoritative Global Q&A, Active Open-Source Repos & Engineering Communities**
   - **Global**: `stackoverflow` (latest + recently active + top-voted with `[✓ Accepted Mature Answer]` badges and top answer snippets), `github` (**recently pushed active open-source repositories via `search/repositories`** + real Issues/PRs), `lobsters`, `hackernews` (popularity + `search_by_date` dual merge), `reddit`, and `devto`.
   - **Chinese Ecosystem**: `juejin`, `v2ex` (SOV2EX `created` + `sumup` dual pass), `csdn` (`s=new` + relevance dual pass with canonical URL cleanup and VIP paywall stub downranking), and `segmentfault` (articles & Q&A).
   - **Bilingual Query Routing**: Automatically routes Chinese queries to domestic tutorial sources while extracting English technical keywords to concurrently query global primary sources.
4. **Nonlinear Recency Decay, `--time-weight` Ranking & Mature-Solution Bonuses**
   - Uses a nonlinear `tech_recency_score` curve (days 0–3: `100→93`, days 4–7: `90→82`, days 8–14: `79→62`, days 15–29: rapid decay), raising default recency weight to **`25%` (`latest`)** once topical relevance passes threshold — tunable across 5 presets from `strict` (`35%`) to `evergreen` (`8%`), plus bonuses for **accepted Stack Overflow answers, active GitHub repos, and heavily bookmarked tutorials**.
5. **Built-In Cross-Agent Visual Settings Console (Web UI, Native Sidecar & Headless CLI)**
   - No manual `.env` editing required. Launch a local token-protected settings console on `127.0.0.1` from any agent or terminal to toggle the 12 core channels, configure optional credential-gated channels (X / YouTube / Perplexity / TikTok / Xiaohongshu, etc.), apply presets, and run diagnostics. Antigravity users also get a native sidebar plugin panel.

---

## Installation

Follow standard Agent Skills conventions and choose the method matching your AI coding assistant.

### Requirements

- **Python 3.12+** (Windows / macOS / Linux; zero third-party `pip` packages required)
- Node.js (`npx`) if installing via `npx skills`

---

### Option 1: Universal One-Liner via `npx skills` (Recommended)

Works with **Claude Code, Cursor, Codex, GitHub Copilot, Gemini CLI, Windsurf, Antigravity**, and any Agent Skills-compatible host:

```bash
# Install globally across all projects (recommended)
npx skills add koishi514-kami/DevScout -g

# Or install into the current project only
npx skills add koishi514-kami/DevScout

# Target a specific host (e.g. claude-code, cursor, codex)
npx skills add koishi514-kami/DevScout --skill devscout --agent claude-code
```

Maintenance commands:
```bash
npx skills list      # List installed skills
npx skills update    # Update to the latest version
```

---

### Option 2: Claude Code Plugin Marketplace

Run directly inside **Claude Code**:

```text
/plugin marketplace add koishi514-kami/DevScout
/plugin install devscout
```

Then invoke it anytime with `/devscout <your technical topic>`.

---

### Option 3: Antigravity (with Native Settings Sidecar Panel)

Clone the repository and run the cross-platform installer script to register both the skill and the **Antigravity plugin + native "DevScout 设置" auxiliary panel**:

```bash
git clone https://github.com/koishi514-kami/DevScout.git
cd DevScout

# Install Antigravity plugin (includes native visual settings sidecar)
python scripts/install_plugin.py --antigravity

# Or install/link across Antigravity + Claude Code + Codex + Cursor + ~/.agents/skills
python scripts/install_plugin.py --all
```

> After installation, open **Customizations → Plugins → DevScout** or the right-hand auxiliary panel in Antigravity to manage channels and preferences visually.

---

### Option 4: Codex / Cursor / Gemini CLI / Manual Setup

- **Install selectively with the built-in linker script** (creates Windows junctions or POSIX symlinks so `git pull` updates live):
  ```bash
  git clone https://github.com/koishi514-kami/DevScout.git
  cd DevScout

  python scripts/install_plugin.py --claude    # Link to ~/.claude/skills/devscout
  python scripts/install_plugin.py --codex     # Link to ~/.codex/skills/devscout
  python scripts/install_plugin.py --cursor    # Link to ~/.cursor/skills/devscout
  python scripts/install_plugin.py --agents    # Link to ~/.agents/skills/devscout
  ```
- **Gemini CLI Extension**:
  ```bash
  gemini extensions install https://github.com/koishi514-kami/DevScout
  ```
- **Manual Install**:
  Copy `skills/devscout` into your host's skills directory (e.g. `~/.agents/skills/devscout`, `~/.claude/skills/devscout`, or `<project>/.agents/skills/devscout`).

---

## Quick Start

### 1. In Your AI Agent Chat

Trigger explicitly via slash command or naturally in conversation:

```text
/devscout Godot 4.4 shader latest tutorials and pitfalls
/devscout LangGraph vs CrewAI mature open-source solutions last 30 days
/devscout Claude Code MCP production lessons learned
/devscout settings
```

### 2. Direct CLI Execution

**Check available sources:**
```bash
python3 skills/devscout/scripts/devscout.py --diagnose
```

**Run a developer research query (macOS / Linux):**
```bash
python3 skills/devscout/scripts/devscout.py "Claude Code MCP tutorial" \
  --register dev \
  --time-weight latest \
  --auto-resolve \
  --emit=compact
```

**Run with Douyin URLs + strict recency over the last 14 days (Windows PowerShell):**
```powershell
python skills\devscout\scripts\devscout.py "LangGraph tutorial" `
  --days 14 `
  --time-weight strict `
  --register dev `
  --douyin-urls "https://www.douyin.com/video/7481234567890123456" `
  --auto-resolve `
  --emit=compact
```

---

## Default 12-Channel Developer Matrix

| Channel | ID / `--search` Alias | Keyless | Signals & Capabilities |
|---|---|:---:|---|
| **Bilibili** | `bilibili` (`b站`, `bili`) | ✅ | Latest + top video tutorials, tech articles, favorites & top comments |
| **Douyin** | `douyin` (`抖音`) | ✅ | Video + photo/text tutorials, Snowflake ID timestamp decode, login-free saves/likes hydration |
| **Juejin** | `juejin` (`掘金`) | ✅ | Practical Chinese engineering deep-dives, likes/comments/bookmarks |
| **V2EX** | `v2ex` | ✅ | Latest (`created`) + relevance (`sumup`) real developer feedback & pitfalls |
| **CSDN** | `csdn` | ✅ | Recent 7/30-day + top posts, canonical URL cleanup, VIP stub downranking, bookmarks |
| **SegmentFault** | `segmentfault` (`sf`, `思否`) | ✅ | Chinese technical articles (`/a/`) & Q&A (`/q/`) |
| **GitHub** | `github` (`gh`) | ✅ (`gh` boosts quota) | Recently pushed active open-source repos (Stars + push recency) + real Issues/PRs |
| **Stack Overflow** | `stackoverflow` (`so`) | ✅ | Latest + active + top-voted Q&A, accepted-answer badges & top answer excerpts |
| **Hacker News** | `hackernews` (`hn`) | ✅ | Algolia top + `search_by_date` dual merge + top comments |
| **Lobste.rs** | `lobsters` (`lobste.rs`) | ✅ | Tag-mapped senior systems/language/gamedev discussions |
| **Reddit** | `reddit` | ✅ | Technical subreddits & high-signal comments |
| **dev.to** | `devto` | ✅ | Hands-on international developer tutorials & experience reports |

> Want optional credential-gated sources (**X/Twitter, YouTube, Perplexity, TikTok, Xiaohongshu, Exa, Serper, Brave**)? Toggle and configure them anytime in the Visual Settings Console.

---

## Visual Settings Console & `--time-weight` Presets

All preferences and masked credentials live in `~/.config/devscout/.env` (`0600` permissions) and are shared across every installed agent:

```bash
# Launch the local Web Settings Console in your browser (detached, non-blocking)
python3 skills/devscout/scripts/devscout.py settings

# Headless / SSH configuration commands
python3 skills/devscout/scripts/devscout.py config show
python3 skills/devscout/scripts/devscout.py config channels
python3 skills/devscout/scripts/devscout.py config preset dev_fast
python3 skills/devscout/scripts/devscout.py config enable x,youtube,perplexity
python3 skills/devscout/scripts/devscout.py config set DEVSCOUT_TIME_WEIGHT=strict DEVSCOUT_DEFAULT_DAYS=14
```

### Recency Weight Presets (`--time-weight`)

| Preset | Recency Weight | Suggested `--days` | Best For |
|---|:---:|---|---|
| `strict` | `35%` | `--days 7` / `14` | Fast-moving AI/Agent tools, fresh major SDK releases, breaking-change troubleshooting |
| `latest` (default) | `25%` | `--days 30` | Everyday fresh tutorials, framework patterns, and mature open-source discovery |
| `balanced` | `18%` | `--days 30–45` | Architecture evaluation balancing recency with proven community adoption |
| `legacy` | `10%` | `--days 30` | Classic community-popularity-first ranking |
| `evergreen` | `8%` | `--days 60–90` | Algorithms, rendering math, networking fundamentals, and timeless engineering topics |

---

## Key Modules & Docs

- `skills/devscout/SKILL.md` — Runtime skill specification, 3-step workflow, and structured briefing contract
- `skills/devscout/references/dev-research-runbook.md` — A vs B comparison workflows, batch Douyin URLs, `--time-weight` tuning & diagnostics
- `CONFIGURATION.md` — Complete CLI flags, environment variables, and advanced settings reference
- `scripts/install_plugin.py` — One-click installer for Antigravity, Claude Code, Codex, Cursor, and `~/.agents/skills`
- `skills/devscout/scripts/settings_server.py` & `lib/settings_ui.py` / `settings_store.py` / `settings_cli.py` — Cross-agent Visual Settings Console & headless config CLI
- `skills/devscout/scripts/lib/bilibili.py` / `douyin.py` / `stackoverflow.py` / `csdn.py` / `segmentfault.py` / `lobsters.py` / `github.py` / `juejin.py` / `v2ex.py` — Developer channel fetchers, Snowflake decoder & hydrators
- `skills/devscout/scripts/lib/dates.py` / `signals.py` / `rerank.py` / `fusion.py` / `planner.py` — Nonlinear recency decay, bilingual query routing & maturity scoring
- `tests/test_dev_tech_upgrade.py` & `tests/test_settings_config.py` — Unit tests for developer channels, recency math & settings console

---

## Developers & License

- **Developers**: [koishi514-kami](https://github.com/koishi514-kami) & **Antigravity**
- **License**: Released under the [MIT License](LICENSE). Thanks to the open-source multi-source research community.
