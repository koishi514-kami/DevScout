# DevScout（技术斥候）

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20pip%20deps-15803D)](#环境要求)
[![License: MIT](https://img.shields.io/badge/License-MIT-2563EB)](LICENSE)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Claude%20%7C%20Antigravity%20%7C%20Codex%20%7C%20Cursor%20%7C%20Gemini-6F42C1)](#安装教程)

**面向开发者的 AI Agent 技术调研技能** —— 替你在全网中英文社区先遣探路，优先呈现**近 30 天最新技术教程、成熟开源方案、版本避坑与一线实战经验**。

> **免 API Key 开箱即用 · 零第三方 Python 依赖 · 12 大海内外高信噪比技术渠道并发 · 非线性时间衰减排序 · 内置跨 Agent 可视化设置中心**
>
> 开发者：**[koishi514-kami](https://github.com/koishi514-kami) & Antigravity** · MIT License

<details>
<summary><b>English Summary & Quick Install</b></summary>

**DevScout** is a developer-focused AI agent skill that researches fresh tech tutorials, mature open-source solutions, and real-world engineering pitfalls across **12 CN & global sources** (Bilibili, Douyin, Juejin, V2EX, CSDN, SegmentFault, GitHub, Stack Overflow, Hacker News, Lobste.rs, Reddit, dev.to) — **zero API keys required, zero pip dependencies** (Python 3.12+ stdlib only), with nonlinear recency-first ranking (`--time-weight`) and a built-in visual Settings Console.

```bash
# Universal install (Cursor, Codex, Claude Code, Copilot, Gemini CLI, Antigravity, etc.)
npx skills add koishi514-kami/DevScout -g

# Or Claude Code Plugin Marketplace
/plugin marketplace add koishi514-kami/DevScout
/plugin install devscout
```

</details>

---

## 为什么做 DevScout？

普通联网搜索容易被过时营销号、搬运水文和半年以上的旧版 SDK 教程淹没，难以快速分辨哪些开源方案还在活跃维护、哪些踩坑经验针对最新版本。

**DevScout 针对程序员日常研发痛点打造了五大核心能力：**

1. **开箱即用 12 大中英文技术与教程渠道（免 Key · 零依赖）**：
   - 默认剥离预测市场等非研发噪音源，仅需 Python 3.12+ 标准库即可并发抓取海内外核心技术社区与视频教程平台。
2. **深度强化国内 B站（`bilibili`）与抖音（`douyin`）实战教程渠道**：
   - **B站**：自动获取并缓存匿名 `buvid3/buvid4` 指纹绕开 `HTTP 412` 拦截；并发检索**最新（`pubdate`）+ 综合高赞（`totalrank`）视频教程**与 **B站技术专栏（`bilibili.com/read/cv...`）**，提取播放、点赞、弹幕、**收藏数（`favorites`）**与热评。
   - **抖音**：同时支持视频（`/video/`）与**图文教程（`/note/`）**、短链（`v.douyin.com`）和重定向链接单跳安全解析；通过 **19 位雪花 `aweme_id >> 32` 反解精确 UTC 发布时间**过滤陈旧内容；免登录水合完整文案、话题标签、创作者与**收藏数（`saves`）**；支持 `--douyin-urls` 与宿主搜索无缝联动。
3. **补齐海内外权威技术问答、活跃开源仓库与工程社区**：
   - **海外**：`stackoverflow`（最新 + 近期更新 + 高票双路，自动标注 `[✓ 已采纳最佳答案]` 并采样高票回答正文）、`github`（新增**近期持续推送的活跃开源仓库 `search/repositories`** + Issues/PRs）、`lobsters`、`hackernews`（热度 + `search_by_date` 最新双路）、`reddit`、`devto`。
   - **国内**：`juejin`（稀土掘金）、`v2ex`（SOV2EX 最新 + 权重双路）、`csdn`（最新 + 综合双路，清洗规范链接并降权残缺 VIP 截断帖）、`segmentfault`（思否文章与问答）。
   - **中英双语智能分流**：中文技术查询自动分流国内渠道，并提取英文技术栈关键词并发检索英文一手社区。
4. **非线性时间衰减 + `--time-weight` 时间顺序高权重 + 成熟方案加分**：
   - 引入 `tech_recency_score` 非线性衰减曲线（0~3 天 `100→93` 分，4~7 天 `90→82` 分，8~14 天 `79→62` 分，15~29 天快速衰减），在相关性达标前提下将默认时间权重提升至 **`25%`（`latest`）**，支持 `strict`（`35%`）到 `evergreen`（`8%`）五档可调；同时为**已采纳最佳答案、活跃开源仓库与高收藏教程**提供成熟度加成。
5. **内置跨 Agent 可视化设置中心（Web UI & 原生侧栏 & 无头 CLI）**：
   - 无需手改 `.env`，一条命令打开本地可视化设置页（仅监听 `127.0.0.1` + 会话令牌保护），支持开关 12 核默认渠道、一键配置可选条件渠道（X / YouTube / Perplexity / TikTok / 小红书等）、应用场景预设与诊断自检；Antigravity 用户还支持插件页原生侧栏视图。

---

## 安装教程

参考主流 Agent Skills 仓库规范，按你使用的 AI 编程工具任选一种方式即可完成安装。

### 环境要求

- **Python 3.12+**（Windows / macOS / Linux 均支持，无需 `pip install` 任何第三方包）
- 如使用 `npx skills` 一键安装，需本机已安装 Node.js（含 `npx`）

---

### 方式一：`npx skills` 通用一键安装（推荐）

适用于 **Claude Code、Cursor、Codex、GitHub Copilot、Gemini CLI、Windsurf、Antigravity** 等所有支持 Agent Skills 规范的宿主：

```bash
# 全局安装（推荐，本机所有项目可用）
npx skills add koishi514-kami/DevScout -g

# 或仅安装到当前项目
npx skills add koishi514-kami/DevScout

# 指定安装到特定宿主（示例：claude-code / cursor / codex）
npx skills add koishi514-kami/DevScout --skill devscout --agent claude-code
```

常用维护命令：
```bash
npx skills list      # 查看已安装技能
npx skills update    # 更新到最新版本
```

---

### 方式二：Claude Code 插件市场安装

在 **Claude Code** 对话框中直接输入：

```text
/plugin marketplace add koishi514-kami/DevScout
/plugin install devscout
```

安装完成后即可直接使用 `/devscout <你的技术主题>` 唤起。

---

### 方式三：Antigravity（含原生侧栏可视化设置面板）

克隆仓库并运行内置跨平台安装脚本，除了挂载技能外，还会一并注册 **Antigravity 插件与「DevScout 设置」原生辅助面板**：

```bash
git clone https://github.com/koishi514-kami/DevScout.git
cd DevScout

# 仅安装 Antigravity 插件（含原生设置侧栏）
python scripts/install_plugin.py --antigravity

# 或一次性同步到 Antigravity + Claude Code + Codex + Cursor + ~/.agents/skills
python scripts/install_plugin.py --all
```

> 安装后可在 Antigravity 的 **Customizations → Plugins → DevScout** 中查看插件，或在右侧辅助面板直接打开「DevScout 设置」。

---

### 方式四：Codex / Cursor / Gemini CLI / 手动安装

- **使用内置脚本按需挂载（Windows 自动创建 Junction，macOS/Linux 自动创建软链接，`git pull` 即刻生效）**：
  ```bash
  git clone https://github.com/koishi514-kami/DevScout.git
  cd DevScout

  python scripts/install_plugin.py --claude    # 挂载至 ~/.claude/skills/devscout
  python scripts/install_plugin.py --codex     # 挂载至 ~/.codex/skills/devscout
  python scripts/install_plugin.py --cursor    # 挂载至 ~/.cursor/skills/devscout
  python scripts/install_plugin.py --agents    # 挂载至 ~/.agents/skills/devscout
  ```
- **Gemini CLI 扩展安装**：
  ```bash
  gemini extensions install https://github.com/koishi514-kami/DevScout
  ```
- **纯手动安装**：
  将本仓库中的 `skills/devscout` 目录复制到你的 Agent 技能目录（如 `~/.agents/skills/devscout`、`~/.claude/skills/devscout` 或项目 `.agents/skills/devscout`）即可。

---

## 快速上手

### 1. 在 AI Agent 对话中使用

安装完成后，直接在对话框用自然语言或斜杠命令触发：

```text
/devscout Godot 4.4 shader 最新实战教程与踩坑
/devscout LangGraph vs CrewAI 近30天成熟方案对比
/devscout Claude Code MCP 开发避坑指南
/devscout settings
```

或者直接自然语言提问（支持隐式触发）：
- 「帮我查一下最近 30 天 Next.js 15 App Router 缓存踩坑和成熟方案」
- 「打开 DevScout 设置面板，我想开启 Perplexity 和 YouTube 渠道」

### 2. 命令行直接运行验证

**查看当前可用渠道诊断：**
```bash
python3 skills/devscout/scripts/devscout.py --diagnose
```

**Windows PowerShell 一键检索：**
```powershell
python skills\devscout\scripts\devscout.py "Claude Code MCP 教程" `
  --register dev `
  --time-weight latest `
  --auto-resolve `
  --emit=compact
```

**结合抖音链接 + 极高时间权重检索近 14 天动态：**
```powershell
python skills\devscout\scripts\devscout.py "LangGraph 实战教程" `
  --days 14 `
  --time-weight strict `
  --register dev `
  --douyin-urls "https://www.douyin.com/video/7481234567890123456" `
  --auto-resolve `
  --emit=compact
```

---

## 默认启用的 12 大技术渠道矩阵

| 渠道 | 标识 / `--search` 别名 | 免 Key 可用 | 核心信号与检索能力 |
|---|---|:---:|---|
| **Bilibili（B站）** | `bilibili` (`b站`, `bili`) | ✅ | 视频教程（最新 + 综合）+ 专栏技术文章 + 收藏数/热评 |
| **抖音（Douyin）** | `douyin` (`抖音`) | ✅ | 视频 + 图文教程 + 雪花 ID 精确时间解码 + 免登录收藏/点赞水合 |
| **稀土掘金** | `juejin` (`掘金`) | ✅ | 实战技术长文、源码解析、点赞/评论/收藏 |
| **V2EX** | `v2ex` | ✅ | 最新（`created`）+ 权重（`sumup`）双路真实开发者排雷 |
| **CSDN** | `csdn` | ✅ | 近 7/30 天最新 + 综合博客、规范 URL 清洗、VIP 残帖降权、收藏数 |
| **思否 SegmentFault** | `segmentfault` (`sf`, `思否`) | ✅ | 中文技术专栏文章（`/a/`）与技术问答（`/q/`） |
| **GitHub** | `github` (`gh`) | ✅（支持 `gh` 提额） | 近期活跃开源仓库（Stars + 近期 Push）+ 真实 Issues / PRs |
| **Stack Overflow** | `stackoverflow` (`so`) | ✅ | 最新 + 近期活跃 + 高票问答、已采纳最佳答案标记与高票正文采样 |
| **Hacker News** | `hackernews` (`hn`) | ✅ | Algolia 热度 + `search_by_date` 最新技术贴双路合并 + 顶层评论 |
| **Lobste.rs** | `lobsters` (`lobste.rs`) | ✅ | 系统/语言/工程/游戏开发标签化资深工程师讨论 |
| **Reddit** | `reddit` | ✅ | 全球垂直技术 Subreddit 讨论与高赞评论 |
| **dev.to** | `devto` | ✅ | 海外开发者手把手实战教程与经验分享 |

> 需要拓展 **X (Twitter)、YouTube、Perplexity、TikTok、小红书、Exa、Serper、Brave** 等可选条件渠道？打开可视化设置中心一键开关即可。

---

## 可视化设置中心与 `--time-weight` 排序档位

所有偏好与脱敏 API 凭据统一存储在 `~/.config/devscout/.env`（`0600` 权限），跨 Agent 实时共享：

```bash
# 打开可视化 Web 设置页（自动后台启动并打开浏览器，不阻塞会话）
python3 skills/devscout/scripts/devscout.py settings

# 远程 / SSH 无头环境纯命令行配置
python3 skills/devscout/scripts/devscout.py config show
python3 skills/devscout/scripts/devscout.py config channels
python3 skills/devscout/scripts/devscout.py config preset dev_fast
python3 skills/devscout/scripts/devscout.py config enable x,youtube,perplexity
python3 skills/devscout/scripts/devscout.py config set DEVSCOUT_TIME_WEIGHT=strict DEVSCOUT_DEFAULT_DAYS=14
```

### 时间顺序权重档位（`--time-weight`）

| 档位 | 时间权重 | 推荐搭配窗口 | 适用场景 |
|---|:---:|---|---|
| `strict` | `35%` | `--days 7` / `14` | 刚发大版本的框架/SDK、AI 工具、破坏性更新排雷 |
| `latest`（默认） | `25%` | `--days 30` | 日常最新技术教程、框架实践与成熟开源方案调研 |
| `balanced` | `18%` | `--days 30~45` | 兼顾新鲜度与高赞沉淀的综合技术选型 |
| `legacy` | `10%` | `--days 30` | 经典社区热度优先排序（低时间权重） |
| `evergreen` | `8%` | `--days 60~90` | 底层算法、图形学、网络协议等经典长青主题 |

---

## 核心模块与文档索引

- `skills/devscout/SKILL.md` — DevScout 运行时技能定义、三步执行流与结构化技术简报规范
- `skills/devscout/references/dev-research-runbook.md` — 选型横评（A vs B）、批量抖音链接、时间权重与诊断进阶手册
- `CONFIGURATION.md` — 全量参数、环境变量与高级配置参考
- `scripts/install_plugin.py` — Antigravity / Claude Code / Codex / Cursor / `~/.agents/skills` 一键安装脚本
- `skills/devscout/scripts/settings_server.py` & `lib/settings_ui.py` / `settings_store.py` / `settings_cli.py` — 跨 Agent 可视化设置中心与无头配置 CLI
- `skills/devscout/scripts/lib/bilibili.py` / `douyin.py` / `stackoverflow.py` / `csdn.py` / `segmentfault.py` / `lobsters.py` / `github.py` / `juejin.py` / `v2ex.py` — 开发者渠道抓取、时间解码与水合模块
- `skills/devscout/scripts/lib/dates.py` / `signals.py` / `rerank.py` / `fusion.py` / `planner.py` — 非线性时间衰减、双语分流与成熟度加分引擎
- `tests/test_dev_tech_upgrade.py` & `tests/test_settings_config.py` — 开发者渠道、时间衰减数学与可视化配置中心单元测试

---

## 开发者与致谢

- **Developers**：[koishi514-kami](https://github.com/koishi514-kami) & **Antigravity**
- **License & Acknowledgments**：本项目遵循 MIT License 开源发布，感谢开源社区与上游多源检索架构的贡献者们。

## 许可证

遵循 [MIT License](LICENSE)。
