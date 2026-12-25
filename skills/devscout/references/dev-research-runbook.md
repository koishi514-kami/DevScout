# 开发者专精检索进阶手册（dev-research-runbook）

本文档为 **DevScout（技术斥候）** 的按需进阶参考，涵盖技术方案对比（A vs B）、批量抖音链接输入、时间权重调优细节、渠道健康自检与导出模式。

---

## 1. 技术选型对比模式（A vs B / 多方案横评）

当用户询问“LangGraph vs CrewAI”、“ Zustand 还是 Jotai”、“Godot vs Unity 2D 着色器生态”等明确选型对比时：

1. **双实体独立检索或 `--competitors` 模式**：
   - 可以针对方案 A 与方案 B 分别构造聚焦各自生态与痛点的 `--plan` 运行，或使用引擎原生对比流：
     ```powershell
     python "$SKILL_DIR\scripts\devscout.py" "LangGraph vs CrewAI" --emit=compact --register dev --time-weight latest --auto-resolve
     ```
2. **技术选型横评输出结构**：
   - **快速选型结论（Quick Verdict）**：按团队规模、生产成熟度、最近 30 天社区活跃度给出明确推荐。
   - **分项近况与版本动态**：各自最近 30 天的发版节奏、GitHub 活跃仓库/Issue 修复速度、最新教程丰富度。
   - **核心维度对比表**：学习曲线、生产稳定性、生态插件、性能开销、国内教程（B站/抖音/掘金）覆盖度。
   - **真实迁移与踩坑反馈**：引用近期从 A 切到 B（或反之）的真实开发者评论（V2EX / Reddit / HN / Lobste.rs）。

---

## 2. 抖音（`douyin`）三层发现与批量输入指南

`lib/douyin.py` 支持三种发现与输入方式，优先级从高到低如下：

1. **显式传入 `--douyin-urls`（推荐，最高召回与零反爬损耗）**：
   - **命令行逗号分隔**：
     ```powershell
     --douyin-urls "https://www.douyin.com/video/7481234567890123456,https://www.douyin.com/note/7482345678901234567"
     ```
   - **文件读取（适合 5 条以上链接或包含 Google Grounding 长重定向 URL）**：
     将每行一条 URL（或 JSON 数组）保存至临时文件（如 `douyin_urls.txt`），传入：
     ```powershell
     --douyin-urls "@f:\path\to\douyin_urls.txt"
     ```
   - **短内容信封 JSON（`--shortform-urls`）**：
     支持标准 `devscout-shortform-urls/1` JSON 文件：`{"schema": "devscout-shortform-urls/1", "topic": "<与本次运行主题一致>", "urls": [{"url": "<抖音链接>"}]}`，抖音链接会自动归入抖音通道。
2. **已配置的联网搜索 API 自动发现**：
   - 若环境中配置了 `EXA_API_KEY`、`SERPER_API_KEY` 或 `BRAVE_API_KEY`，引擎会自动检索 `site:douyin.com/video` 与 `site:douyin.com/note`。
3. **内置免密钥兜底检索**：
   - 未提供上述两者时自动尝试免密钥搜索引擎，若当前网络触发限流则会优雅降级并标记 `rate-limited`，不会阻塞其他 11 个渠道。

**水合与时间校验机制**：
- 引擎会自动对 `v.douyin.com` 与 `vertexaisearch.cloud.google.com/grounding-api-redirect/...` 执行带 SSRF 防护的单跳 `HEAD` 解析，还原真实 19 位 `aweme_id`。
- 通过 `aweme_id >> 32` 直接解码秒级 UTC 发布时间戳，精准过滤超出 `--days` 窗口的陈旧视频；若所有传入链接均早于窗口，引擎会在状态与日志中明确提示最新链接日期与建议放宽 `--days`，绝不静默丢弃。
- 通过 `iesdouyin.com/share/video/<id>/` 免登录补全完整文案、话题标签、真实创作者昵称、点赞、评论、分享与**收藏数（`saves`）**。

---

## 3. 时间顺序权重（`--time-weight`）与窗口调优

引擎在两处强化了时间顺序优先级：
1. **流内初筛（`signals.py`）**：采用 `tech_recency_score` 30 天非线性衰减曲线（0~3 天 `100→93` 分，4~7 天 `90→82` 分，8~14 天 `79→62` 分，15~29 天快速线性衰减至 `10` 分），在主题相关性达标（`local_relevance >= 0.12`）的前提下，将新鲜度权重提升至 `38%`，同时防止今天发布的无关噪音贴刷屏。
2. **全局融合重排（`rerank.py`）**：

| 档位参数 | 时间权重系数 | 适用场景 | 推荐搭配 `--days` |
|---|---|---|---|
| `--time-weight strict` | `0.35`（35%） | 刚发版的 AI 模型/Agent 工具、破坏性 API 更新、紧急报错排查 | `--days 7` 或 `--days 14` |
| `--time-weight latest` | `0.25`（25%，默认） | 日常框架教程、技术实战、最新成熟方案检索 | `--days 30`（默认） |
| `--time-weight balanced` | `0.18`（18%） | 兼顾近一个月更新与高赞沉淀的综合技术调研 | `--days 30` ~ `--days 45` |
| `--time-weight legacy` | `0.10`（10%） | 与上游原版一致的社交热度优先权重 | `--days 30` |
| `--time-weight evergreen` | `0.08`（8%） | 编译原理、图形学数学基础、经典数据结构等长青主题 | `--days 60` ~ `--days 90` |

此外，具备成熟方案特征的条目在相关性达标时会获得最高 `+5.0` 分的**成熟度加成（Mature Solution Bonus）**：
- Stack Overflow 包含**已采纳最佳答案**（`has_accepted_answer`）或高票回答；
- GitHub 近期持续推送且具备社区星标沉淀的**活跃开源仓库**（`is_active_repo`）；
- B站、抖音、掘金、CSDN 中**高收藏数**（`favorites >= 50` 或 `saves >= 50`）的干货教程。

---

## 4. 指定渠道子集、本地语料库与健康诊断

- **仅检索指定渠道（`--search`）**：
  支持全名与中文/缩写别名（如 `bili` / `b站`、`抖音`、`掘金`、`so`、`sf` / `思否`、`hn`）：
  ```powershell
  python "$SKILL_DIR\scripts\devscout.py" "Rust 异步运行时踩坑" --search bilibili,douyin,juejin,v2ex,github,stackoverflow,lobsters --time-weight latest --auto-resolve --emit=compact
  ```
- **结合本地项目文档/笔记（`--corpus`）**：
  ```powershell
  python "$SKILL_DIR\scripts\devscout.py" "着色器管线优化" --corpus "~/docs" --time-weight latest --auto-resolve --emit=compact
  ```
  本地语料仅在本地离线打分，绝不上传至任何外部接口。
- **渠道健康自检（`doctor` / `--diagnose`）**：
  - 查看当前开启的渠道列表：`python "$SKILL_DIR\scripts\devscout.py" --diagnose`
  - 诊断各渠道连通性与上次运行状态：`python "$SKILL_DIR\scripts\devscout.py" doctor`（或 `doctor --postmortem`）
- **机器可读 JSON / HTML 简报导出**：
  - 纯 JSON 输出：`--emit=json`
  - 保存本地可离线阅读的 HTML 报告：`--emit=html --save-dir "<输出目录>"`

---

## 5. 可视化设置中心与跨 Agent 配置管理

引擎内置了零依赖的统一配置中心，所有偏好与脱敏密钥统一读写 `~/.config/devscout/.env`：

- **Antigravity 插件页面 / 侧边栏**：运行 `python scripts/install_plugin.py --all` 安装后，可在 **Customizations → Plugins → DevScout** 插件页面或辅助面板直接打开「DevScout 设置」。
- **Codex / Claude Code / Cursor / Gemini CLI / 任意终端**：
  ```powershell
  python "$SKILL_DIR\scripts\devscout.py" settings            # 后台秒启本地 Web 设置页并打开浏览器
  python "$SKILL_DIR\scripts\devscout.py" settings --no-open  # 仅打印本地访问 URL（适合远程/SSH）
  python "$SKILL_DIR\scripts\devscout.py" settings --stop     # 停止后台设置服务
  ```
- **纯命令行配置（无浏览器场景）**：
  ```powershell
  python "$SKILL_DIR\scripts\devscout.py" config show
  python "$SKILL_DIR\scripts\devscout.py" config channels
  python "$SKILL_DIR\scripts\devscout.py" config preset dev_fast
  python "$SKILL_DIR\scripts\devscout.py" config enable x,perplexity,youtube
  python "$SKILL_DIR\scripts\devscout.py" config disable csdn
  python "$SKILL_DIR\scripts\devscout.py" config set DEVSCOUT_TIME_WEIGHT=strict DEVSCOUT_DEFAULT_DAYS=14 DEVSCOUT_DEFAULT_DEPTH=deep
  python "$SKILL_DIR\scripts\devscout.py" config unset XAI_API_KEY
  ```
