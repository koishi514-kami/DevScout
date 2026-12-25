"""Unified configuration store, channel catalog, and diagnostics for DevScout.

Provides a single source of truth over ``~/.config/devscout/.env`` (respecting
``DEVSCOUT_CONFIG_DIR``) shared by:
  - Antigravity Plugin Settings sidecar UI
  - Cross-agent local Web Settings UI (Codex, Claude Code, Cursor, Gemini CLI, etc.)
  - Headless CLI configuration commands (`devscout.py config ...`)

Security invariants:
  - Secret values are NEVER returned verbatim in snapshots or API responses.
  - Writes preserve unrelated user comments and custom lines, reject symlinks,
    and write atomically with 0o600 permissions via ``private_files``.
  - Reads never scrape browser cookies; browser permissions remain opt-in flags.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import env, private_files, rerank, setup_wizard

# All 12 core developer & tutorial channels enabled out-of-the-box when
# DEVSCOUT_DEV_DEFAULTS is truthy (the default for DevScout).
CORE_DEV_CHANNELS: tuple[str, ...] = (
    "bilibili",
    "douyin",
    "juejin",
    "v2ex",
    "csdn",
    "segmentfault",
    "github",
    "stackoverflow",
    "hackernews",
    "lobsters",
    "reddit",
    "devto",
)

# Opt-in comment enrichment flags stored inside INCLUDE_SOURCES.
COMMENT_FEATURE_FLAGS: tuple[dict[str, str], ...] = (
    {
        "id": "youtube_comments",
        "label": "YouTube 热门评论",
        "description": "抓取 YouTube 视频高赞评论（需 YouTube 渠道就绪）",
    },
    {
        "id": "tiktok_comments",
        "label": "TikTok 热门评论",
        "description": "抓取 TikTok 视频高赞评论（需 ScrapeCreators API Key）",
    },
    {
        "id": "instagram_comments",
        "label": "Instagram 热门评论",
        "description": "抓取 Instagram 帖子高赞评论（需 ScrapeCreators API Key）",
    },
)

SECRET_KEYS: frozenset[str] = frozenset({
    "OPENAI_API_KEY",
    "XAI_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_GENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "SCRAPECREATORS_API_KEY",
    "PERPLEXITY_API_KEY",
    "BRAVE_API_KEY",
    "EXA_API_KEY",
    "SERPER_API_KEY",
    "PARALLEL_API_KEY",
    "GITHUB_TOKEN",
    "X_BEARER_TOKEN",
    "XQUIK_API_KEY",
    "AUTH_TOKEN",
    "CT0",
    "BSKY_APP_PASSWORD",
    "TRUTHSOCIAL_TOKEN",
    "TREG_API_KEY",
    "DEEPLINE_API_KEY",
    "BRIGHTDATA_API_KEY",
    "DATAFORTOK_API_KEY",
    "THREADS_ACCESS_TOKEN",
    "THREADS_APP_TOKEN",
    "FXMACRODATA_API_KEY",
    "GROQ_API_KEY",
    "DEVSCOUT_PUBLISH_PASSWORD",
})

EMPTY_DISABLE_KEYS: frozenset[str] = frozenset({
    "DEVSCOUT_MEMORY_DIR",
    "DEVSCOUT_YT_PLAYER_CLIENT",
})

_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DISALLOWED_VALUE_RE = re.compile(r"[\r\n\x00]")


@dataclass(frozen=True)
class ChannelSpec:
    id: str
    name: str
    en_name: str
    group: str  # "core_dev" | "optional_free" | "conditional"
    category: str
    description: str
    default_on: bool = False
    requires_opt_in: bool = False
    requirement_summary: str = "开箱即用，无需 API Key"
    cli_tools: tuple[str, ...] = ()
    install_hint: str = ""
    credential_keys: tuple[str, ...] = ()
    extra_keys: tuple[str, ...] = ()
    supports_browser_cookie: bool = False


CHANNEL_CATALOG: tuple[ChannelSpec, ...] = (
    # --- Core 12 Developer & Tutorial Channels ---
    ChannelSpec(
        id="bilibili",
        name="B站（视频+专栏）",
        en_name="Bilibili",
        group="core_dev",
        category="国内视频/图文教程",
        description="三路并发检索 B站最新、综合视频教程与技术专栏，采集播放、点赞、弹幕、收藏数与热评。",
        default_on=True,
    ),
    ChannelSpec(
        id="douyin",
        name="抖音（视频+图文）",
        en_name="Douyin",
        group="core_dev",
        category="国内短视频/图文教程",
        description="支持 19 位雪花 ID 精确时间过滤与免登录水合；搭配宿主预检索或联网搜索 API 效果最佳。",
        default_on=True,
        requirement_summary="开箱即用（配 Brave/Exa/Serper 或宿主预检索可大幅提高召回）",
    ),
    ChannelSpec(
        id="juejin",
        name="稀土掘金",
        en_name="Juejin",
        group="core_dev",
        category="国内开发者社区",
        description="国内实战长文、前端/后端/AI 架构分享，按时间衰减与点赞/收藏重排。",
        default_on=True,
    ),
    ChannelSpec(
        id="v2ex",
        name="V2EX",
        en_name="V2EX",
        group="core_dev",
        category="国内极客社区",
        description="最新 + 权重双路检索真实开发者排雷、工具选型吐槽与一线经验。",
        default_on=True,
    ),
    ChannelSpec(
        id="csdn",
        name="CSDN",
        en_name="CSDN",
        group="core_dev",
        category="国内排错笔记",
        description="最新与综合双路检索技术博客，自动过滤/降权 VIP 截断水文并提取收藏信号。",
        default_on=True,
    ),
    ChannelSpec(
        id="segmentfault",
        name="思否 SegmentFault",
        en_name="SegmentFault",
        group="core_dev",
        category="国内技术问答",
        description="检索思否技术文章与高质量工程问答，支持相对日期解析与兜底召回。",
        default_on=True,
    ),
    ChannelSpec(
        id="github",
        name="GitHub",
        en_name="GitHub",
        group="core_dev",
        category="全球开源与成熟方案",
        description="双轨检索近期持续活跃的开源仓库（Stars + 最近 Push）与真实 Issue/PR 讨论。",
        default_on=True,
        requirement_summary="开箱即用；可选配置 GITHUB_TOKEN 或 gh 登录以提升速率上限",
        credential_keys=("GITHUB_TOKEN",),
    ),
    ChannelSpec(
        id="stackoverflow",
        name="Stack Overflow",
        en_name="Stack Overflow",
        group="core_dev",
        category="全球权威问答",
        description="检索最新提问与近期活跃解答，优先加权「已采纳最佳答案」与高票解法。",
        default_on=True,
    ),
    ChannelSpec(
        id="hackernews",
        name="Hacker News",
        en_name="Hacker News",
        group="core_dev",
        category="全球工程讨论",
        description="热度 + 最新双路 Algolia 检索，覆盖硬核工程架构、发版讨论与底层实践。",
        default_on=True,
    ),
    ChannelSpec(
        id="lobsters",
        name="Lobste.rs",
        en_name="Lobste.rs",
        group="core_dev",
        category="全球极客社区",
        description="邀请制高信噪比技术社区，适合编程语言、系统底层与工具链深度讨论。",
        default_on=True,
    ),
    ChannelSpec(
        id="reddit",
        name="Reddit",
        en_name="Reddit",
        group="core_dev",
        category="全球技术版块",
        description="垂直技术 Subreddit 真实讨论与高赞热评；默认免密，可叠加登录态或 ScrapeCreators 补齐。",
        default_on=True,
        requirement_summary="开箱即用；可选 Reddit 浏览器登录态或 SCRAPECREATORS_API_KEY 增强",
        supports_browser_cookie=True,
    ),
    ChannelSpec(
        id="devto",
        name="dev.to",
        en_name="dev.to",
        group="core_dev",
        category="全球实战教程",
        description="国际开发者社区的实战教程、迁移笔记与新框架入门指南。",
        default_on=True,
    ),
    # --- Optional Free & Local CLI Channels ---
    ChannelSpec(
        id="grounding",
        name="联网搜索兜底",
        en_name="Web Search",
        group="optional_free",
        category="全网检索",
        description="无密钥时使用内置免密搜索；配置 Brave / Exa / Serper / Parallel 或自建 SearXNG 后自动升级。",
        default_on=True,
        requirement_summary="免密可用；配置搜索 API Key 或 SearXNG 后效果显著提升",
        credential_keys=("BRAVE_API_KEY", "EXA_API_KEY", "SERPER_API_KEY", "PARALLEL_API_KEY"),
        extra_keys=("DEVSCOUT_WEB_BACKEND", "DEVSCOUT_SEARXNG_URL", "DEVSCOUT_SEARXNG_FIRST"),
    ),
    ChannelSpec(
        id="youtube",
        name="YouTube 视频与字幕",
        en_name="YouTube",
        group="optional_free",
        category="全球视频教程",
        description="检索海外技术视频并提取字幕重点，适合一手发布会、框架源码解读与会议演讲。",
        default_on=True,
        requirement_summary="需本机安装 yt-dlp，或配置 SCRAPECREATORS_API_KEY / SSH 远端 yt-dlp",
        cli_tools=("yt-dlp",),
        install_hint="winget install yt-dlp.yt-dlp  (macOS: brew install yt-dlp / pip install yt-dlp)",
        credential_keys=("SCRAPECREATORS_API_KEY",),
        extra_keys=("DEVSCOUT_YT_SUB_LANGS", "YOUTUBE_PROXY", "DEVSCOUT_YOUTUBE_SSH_HOST"),
    ),
    ChannelSpec(
        id="podcasts",
        name="技术播客",
        en_name="Podcasts",
        group="optional_free",
        category="音频访谈",
        description="提取技术播客单集与时间戳金句，随 yt-dlp 就绪后自动可用。",
        default_on=True,
        requirement_summary="需本机安装 yt-dlp（且未禁用 youtube）",
        cli_tools=("yt-dlp",),
        install_hint="winget install yt-dlp.yt-dlp",
    ),
    ChannelSpec(
        id="arxiv",
        name="arXiv 论文",
        en_name="arXiv",
        group="optional_free",
        category="学术前沿",
        description="检索近 30 天最新 AI/CS 论文预印本，适合大模型、算法与系统前沿调研。",
        default_on=True,
        requirement_summary="需在 PATH 安装免费开源 CLI：arxiv-pp-cli",
        cli_tools=("arxiv-pp-cli",),
        install_hint="npx -y @mvanhorn/printing-press-library install arxiv",
    ),
    ChannelSpec(
        id="techmeme",
        name="Techmeme 科技头条",
        en_name="Techmeme",
        group="optional_free",
        category="科技资讯",
        description="硅谷科技行业要闻聚合与一手报道追踪。",
        default_on=True,
        requirement_summary="需在 PATH 安装免费开源 CLI：techmeme-pp-cli",
        cli_tools=("techmeme-pp-cli",),
        install_hint="npx -y @mvanhorn/printing-press-library install techmeme",
    ),
    ChannelSpec(
        id="digg",
        name="Digg 热门流",
        en_name="Digg",
        group="optional_free",
        category="热点发现",
        description="跨站热点聚合与趋势发现，适合 `--discover` 热点扫描。",
        default_on=True,
        requirement_summary="需在 PATH 安装免费开源 CLI：digg-pp-cli",
        cli_tools=("digg-pp-cli",),
        install_hint="npx -y @mvanhorn/printing-press-library install digg",
    ),
    ChannelSpec(
        id="news_rss",
        name="News RSS 新闻聚合",
        en_name="News RSS",
        group="optional_free",
        category="科技与行业新闻",
        description="主流科技媒体 RSS/OPML 订阅聚合，可自定义订阅源。",
        default_on=True,
        requirement_summary="需在 PATH 安装免费开源 CLI：news-rss-pp-cli",
        cli_tools=("news-rss-pp-cli",),
        install_hint="npx -y @mvanhorn/printing-press-library install news-rss",
        extra_keys=("DEVSCOUT_NEWS_RSS_SOURCES",),
    ),
    ChannelSpec(
        id="trendshift",
        name="Trendshift 开源趋势榜",
        en_name="Trendshift",
        group="optional_free",
        category="开源风向",
        description="追踪近期增长最快的 GitHub 开源项目榜单（免费免密，默认关闭需勾选开启）。",
        requires_opt_in=True,
        requirement_summary="免费免密；需主动开启（写入 INCLUDE_SOURCES）",
    ),
    ChannelSpec(
        id="polymarket",
        name="Polymarket 预测市场",
        en_name="Polymarket",
        group="optional_free",
        category="市场共识",
        description="真实资金驱动的事件概率与趋势判断（开发者模式下默认关闭，避免干扰教程检索）。",
        requires_opt_in=True,
        requirement_summary="免费免密；开发者模式下默认关闭，可按需开启",
    ),
    ChannelSpec(
        id="zhihu",
        name="知乎",
        en_name="Zhihu",
        group="optional_free",
        category="国内深度问答",
        description="中文技术/行业深度讨论与长回答检索（默认关闭，按需开启）。",
        requires_opt_in=True,
        requirement_summary="免费免密；默认关闭，开启后参与检索",
    ),
    ChannelSpec(
        id="weibo",
        name="微博",
        en_name="Weibo",
        group="optional_free",
        category="国内实时热点",
        description="国内实时科技新闻与热点舆情（默认关闭，按需开启）。",
        requires_opt_in=True,
        requirement_summary="免费免密；默认关闭，开启后参与检索",
    ),
    ChannelSpec(
        id="dripstack",
        name="DripStack",
        en_name="DripStack",
        group="optional_free",
        category="趋势索引",
        description="第三方公开趋势索引服务（默认关闭，按需开启）。",
        requires_opt_in=True,
        requirement_summary="免费免密；默认关闭，需主动开启",
    ),
    ChannelSpec(
        id="fxmacrodata",
        name="FXMacroData 宏观数据",
        en_name="FXMacroData",
        group="optional_free",
        category="财经宏观",
        description="官方宏观经济发布数据（USD 免密，其他货币需 FXMACRODATA_API_KEY）。",
        requires_opt_in=True,
        requirement_summary="USD 免密；非 USD 需 FXMACRODATA_API_KEY，默认关闭",
        credential_keys=("FXMACRODATA_API_KEY",),
    ),
    ChannelSpec(
        id="trustpilot",
        name="Trustpilot 品牌口碑",
        en_name="Trustpilot",
        group="optional_free",
        category="产品口碑",
        description="检索 SaaS/工具/品牌的用户真实评价与投诉趋势。",
        requires_opt_in=True,
        requirement_summary="需安装 trustpilot-pp-cli 并主动开启",
        cli_tools=("trustpilot-pp-cli",),
        install_hint="npx -y @mvanhorn/printing-press-library install trustpilot",
    ),
    # --- Conditional / Credential / Service-Gated Channels ---
    ChannelSpec(
        id="x",
        name="X / Twitter",
        en_name="X (Twitter)",
        group="conditional",
        category="海外一手动态",
        description="一手开发者发版公告、AI 圈实时讨论与大V评测，支持多种官方/第三方/浏览器后端。",
        default_on=True,
        requirement_summary="任选其一：XAI_API_KEY、X_BEARER_TOKEN、XQUIK_API_KEY、AUTH_TOKEN+CT0 或授权浏览器 Cookie",
        credential_keys=("XAI_API_KEY", "X_BEARER_TOKEN", "XQUIK_API_KEY", "AUTH_TOKEN", "CT0"),
        extra_keys=("DEVSCOUT_X_BACKEND", "DEVSCOUT_X_BUDGET_SECONDS"),
        supports_browser_cookie=True,
    ),
    ChannelSpec(
        id="perplexity",
        name="Perplexity 深度搜索",
        en_name="Perplexity",
        group="conditional",
        category="AI 深度检索",
        description="使用 Perplexity Agent / Search API 或 OpenRouter Sonar 进行多跳深度技术检索。",
        requires_opt_in=True,
        requirement_summary="需 PERPLEXITY_API_KEY（或 OPENROUTER_API_KEY）并开启渠道",
        credential_keys=("PERPLEXITY_API_KEY", "OPENROUTER_API_KEY"),
        extra_keys=("DEVSCOUT_PERPLEXITY_MODE", "DEVSCOUT_PERPLEXITY_SEARCH_TYPE"),
    ),
    ChannelSpec(
        id="tiktok",
        name="TikTok",
        en_name="TikTok",
        group="conditional",
        category="海外短视频",
        description="检索海外 TikTok 短视频教程与创作者实测，可同步采集热门评论。",
        requires_opt_in=True,
        requirement_summary="需 SCRAPECREATORS_API_KEY（免费注册含 10,000 次额度）并开启",
        credential_keys=("SCRAPECREATORS_API_KEY",),
    ),
    ChannelSpec(
        id="instagram",
        name="Instagram",
        en_name="Instagram",
        group="conditional",
        category="海外图文/Reels",
        description="检索 Instagram Reels 与创作者帖子及评论。",
        requires_opt_in=True,
        requirement_summary="需 SCRAPECREATORS_API_KEY 并开启",
        credential_keys=("SCRAPECREATORS_API_KEY",),
    ),
    ChannelSpec(
        id="threads",
        name="Threads",
        en_name="Threads",
        group="conditional",
        category="海外短帖",
        description="检索 Meta Threads 帖子与趋势话题。",
        requires_opt_in=True,
        requirement_summary="需 SCRAPECREATORS_API_KEY、THREADS_ACCESS_TOKEN/APP_TOKEN 或本机 Playwright，并开启",
        credential_keys=("SCRAPECREATORS_API_KEY", "THREADS_ACCESS_TOKEN", "THREADS_APP_TOKEN"),
    ),
    ChannelSpec(
        id="pinterest",
        name="Pinterest",
        en_name="Pinterest",
        group="conditional",
        category="视觉灵感",
        description="适合 UI/美术/设计参考图与灵感集合检索。",
        requires_opt_in=True,
        requirement_summary="需 SCRAPECREATORS_API_KEY 并开启",
        credential_keys=("SCRAPECREATORS_API_KEY",),
    ),
    ChannelSpec(
        id="linkedin",
        name="LinkedIn",
        en_name="LinkedIn",
        group="conditional",
        category="职场与人物调研",
        description="检索行业人士动态、技术负责人发帖与人物履历背景。",
        requires_opt_in=True,
        requirement_summary="需 TREG_API_KEY（配 TREG_DISCLOSURE=accepted）、SCRAPECREATORS_API_KEY 或 DEEPLINE_API_KEY",
        credential_keys=("TREG_API_KEY", "SCRAPECREATORS_API_KEY", "DEEPLINE_API_KEY"),
        extra_keys=("TREG_DISCLOSURE",),
    ),
    ChannelSpec(
        id="amazon",
        name="Amazon 商品与评论",
        en_name="Amazon",
        group="conditional",
        category="硬件/图书/选品",
        description="检索开发硬件、技术书籍与外设的商品信息和真实买家评价。",
        requires_opt_in=True,
        requirement_summary="需 TREG_API_KEY 或 BRIGHTDATA_API_KEY，并开启",
        credential_keys=("TREG_API_KEY", "BRIGHTDATA_API_KEY"),
        extra_keys=("DEVSCOUT_AMAZON_DOMAIN",),
    ),
    ChannelSpec(
        id="bluesky",
        name="Bluesky",
        en_name="Bluesky",
        group="conditional",
        category="去中心化社交",
        description="AT Protocol 开发者与独立黑客聚集地，近年技术圈活跃度高。",
        default_on=True,
        requirement_summary="需同时配置 BSKY_HANDLE 与 BSKY_APP_PASSWORD（应用专用密码）",
        credential_keys=("BSKY_HANDLE", "BSKY_APP_PASSWORD"),
    ),
    ChannelSpec(
        id="truthsocial",
        name="Truth Social",
        en_name="Truth Social",
        group="conditional",
        category="社交平台",
        description="需配置 TRUTHSOCIAL_TOKEN 启用。",
        default_on=True,
        requirement_summary="需配置 TRUTHSOCIAL_TOKEN",
        credential_keys=("TRUTHSOCIAL_TOKEN",),
    ),
    ChannelSpec(
        id="telegram",
        name="Telegram 公开频道",
        en_name="Telegram",
        group="conditional",
        category="即时社群",
        description="检索指定的 Telegram 公开频道消息。",
        requires_opt_in=True,
        requirement_summary="需 SCRAPECREATORS_API_KEY + 配置 TELEGRAM_SOURCES 频道列表并开启",
        credential_keys=("SCRAPECREATORS_API_KEY",),
        extra_keys=("TELEGRAM_SOURCES",),
    ),
    ChannelSpec(
        id="meta_ads",
        name="Meta Ads 广告库",
        en_name="Meta Ads Library",
        group="conditional",
        category="竞品投放",
        description="检索品牌/竞品在 Meta 平台的在投广告素材。",
        requires_opt_in=True,
        requirement_summary="需 SCRAPECREATORS_API_KEY 并开启",
        credential_keys=("SCRAPECREATORS_API_KEY",),
        extra_keys=("DEVSCOUT_META_ADS_COUNTRY",),
    ),
    ChannelSpec(
        id="xiaohongshu",
        name="小红书",
        en_name="Xiaohongshu",
        group="conditional",
        category="国内图文经验",
        description="通过本地小红书 HTTP/MCP 桥接服务检索笔记与评论。",
        requires_opt_in=True,
        requirement_summary="需运行本地小红书 API 服务（默认 http://localhost:18060）并开启",
        extra_keys=("XIAOHONGSHU_API_BASE",),
    ),
)

CHANNEL_BY_ID: dict[str, ChannelSpec] = {c.id: c for c in CHANNEL_CATALOG}


# Structured setting schema rendered dynamically by UI and validated on write.
SETTING_DEFINITIONS: tuple[dict[str, Any], ...] = (
    # --- Strategy & Ranking ---
    {
        "key": "DEVSCOUT_DEV_DEFAULTS",
        "section": "strategy",
        "label": "开发者 12 核默认渠道矩阵",
        "type": "boolean",
        "default": "1",
        "true_value": "1",
        "false_value": "0",
        "description": "默认启用 B站、抖音、掘金、V2EX、CSDN、思否、GitHub、Stack Overflow、HN、Lobste.rs、Reddit、dev.to，并关闭 Polymarket 噪音。",
    },
    {
        "key": "DEVSCOUT_TIME_WEIGHT",
        "section": "strategy",
        "label": "默认时间顺序权重（--time-weight）",
        "type": "time_weight",
        "default": "latest",
        "options": [
            {"value": "strict", "label": "极高时效 strict (0.35) — AI 工具/新版本排雷"},
            {"value": "latest", "label": "最新优先 latest (0.25，默认) — 日常技术教程"},
            {"value": "balanced", "label": "均衡 balanced (0.18) — 兼顾新旧与热度"},
            {"value": "legacy", "label": "原版权重 legacy (0.10) — 社交热度主导"},
            {"value": "evergreen", "label": "长青模式 evergreen (0.08) — 经典底层/算法"},
        ],
        "description": "控制融合重排时「发布时间新鲜度」所占权重；也可填入 0.00 ~ 0.45 之间的自定义小数。",
    },
    {
        "key": "DEVSCOUT_DEFAULT_DAYS",
        "section": "strategy",
        "label": "默认回溯时间窗口（天）",
        "type": "number",
        "default": "30",
        "min": 1,
        "max": 3650,
        "presets": [7, 14, 30, 60, 90],
        "description": "未显式传 `--days` 时使用的默认检索天数窗口（默认 30 天）。",
    },
    {
        "key": "DEVSCOUT_DEFAULT_DEPTH",
        "section": "strategy",
        "label": "默认检索深度",
        "type": "select",
        "default": "default",
        "options": [
            {"value": "quick", "label": "快速 quick — 更少抓取、更快返回"},
            {"value": "default", "label": "标准 default — 均衡速度与覆盖面"},
            {"value": "deep", "label": "深度 deep — 扩大每源上限与评论挖掘"},
        ],
        "description": "未显式传 `--quick` 或 `--deep` 时的默认检索档位。",
    },
    {
        "key": "DEVSCOUT_REGISTER",
        "section": "strategy",
        "label": "默认报告受众风格（--register）",
        "type": "select",
        "default": "dev",
        "options": [
            {"value": "dev", "label": "开发者 dev（推荐）— 突出源码、版本与实战方案"},
            {"value": "default", "label": "标准 default — 通用综合简报"},
            {"value": "exec", "label": "决策者 exec — 五大核心结论与数字前置"},
            {"value": "creator", "label": "创作者 creator — 突出传播爆点与神评"},
            {"value": "eli5", "label": "通俗易懂 eli5 — 零门槛白话解释"},
        ],
        "description": "控制 Markdown / HTML 报告的默认结构侧重点。",
    },
    {
        "key": "DEVSCOUT_DEFAULT_SEARCH",
        "section": "strategy",
        "label": "强制锁定渠道白名单（可选）",
        "type": "text",
        "default": "",
        "placeholder": "留空则按上方渠道开关自动选择；例：bilibili,douyin,github,stackoverflow",
        "description": "若填写逗号分隔的渠道 ID，每次未传 `--search` 时将严格只搜索这些渠道。",
    },
    {
        "key": "DEVSCOUT_VERIFY_FRESHNESS",
        "section": "strategy",
        "label": "默认开启事实时效核验（--verify-freshness）",
        "type": "boolean",
        "default": "off",
        "true_value": "on",
        "false_value": "off",
        "description": "在检索后自动抽查 GitHub Stars、版本状态与市场赔率是否依然有效。",
    },
    {
        "key": "FUN_LEVEL",
        "section": "strategy",
        "label": "社区幽默/神评倾向",
        "type": "select",
        "default": "medium",
        "options": [
            {"value": "low", "label": "严谨 low — 更偏干货与严肃工程反馈"},
            {"value": "medium", "label": "适中 medium（默认）"},
            {"value": "high", "label": "活跃 high — 优先保留高共鸣吐槽与神评"},
        ],
        "description": "影响 Top Community Comments 的筛选倾向。",
    },
    {
        "key": "ELI5_MODE",
        "section": "strategy",
        "label": "始终启用通俗解读（ELI5）",
        "type": "boolean",
        "default": "off",
        "true_value": "on",
        "false_value": "off",
        "description": "提示综合模型使用更通俗易懂的语言解释复杂概念。",
    },
    # --- Web Search & Self-hosted ---
    {
        "key": "DEVSCOUT_WEB_BACKEND",
        "section": "web",
        "label": "联网搜索后端优先级",
        "type": "select",
        "default": "auto",
        "options": [
            {"value": "auto", "label": "自动 auto（按已配置的 Key 自动优选）"},
            {"value": "brave", "label": "Brave Search API"},
            {"value": "exa", "label": "Exa Semantic Search API"},
            {"value": "serper", "label": "Serper (Google Search API)"},
            {"value": "parallel", "label": "Parallel AI Search"},
            {"value": "keyless", "label": "强制免密 keyless"},
            {"value": "none", "label": "禁用联网兜底 none"},
        ],
        "description": "指定全网检索与抖音/知乎链接发现所使用的搜索后端。",
    },
    {
        "key": "BRAVE_API_KEY",
        "section": "web",
        "label": "Brave Search API Key",
        "type": "secret",
        "placeholder": "BSA...",
        "description": "用于高质量全网检索与抖音链接自动发现（brave.com/search/api）。",
    },
    {
        "key": "EXA_API_KEY",
        "section": "web",
        "label": "Exa API Key",
        "type": "secret",
        "placeholder": "exa-...",
        "description": "语义化网页搜索后端，擅长技术文档与开源项目检索（exa.ai）。",
    },
    {
        "key": "SERPER_API_KEY",
        "section": "web",
        "label": "Serper API Key",
        "type": "secret",
        "placeholder": "serper key...",
        "description": "低延迟 Google 搜索 API，国内站/抖音链接召回极佳（serper.dev）。",
    },
    {
        "key": "PARALLEL_API_KEY",
        "section": "web",
        "label": "Parallel AI API Key",
        "type": "secret",
        "placeholder": "parallel key...",
        "description": "Parallel AI 搜索后端密钥（parallel.ai）。",
    },
    {
        "key": "DEVSCOUT_SEARXNG_URL",
        "section": "web",
        "label": "自建 SearXNG 地址（免付费 API 替代）",
        "type": "text",
        "placeholder": "http://127.0.0.1:8080",
        "description": "若本地或内网部署了 SearXNG，填入根地址即可作为高速全网搜索源。",
    },
    {
        "key": "DEVSCOUT_SEARXNG_FIRST",
        "section": "web",
        "label": "优先使用 SearXNG",
        "type": "boolean",
        "default": "off",
        "true_value": "1",
        "false_value": "0",
        "description": "开启后在付费搜索 API 之前优先调用自建 SearXNG。",
    },
    # --- Conditional Channel Credentials ---
    {
        "key": "GITHUB_TOKEN",
        "section": "credentials",
        "label": "GitHub Personal Access Token",
        "type": "secret",
        "placeholder": "github_pat_... / ghp_...",
        "description": "提升 GitHub API 速率限制（每小时 60 次 → 5,000 次），避免高频检索触发限流。",
    },
    {
        "key": "SCRAPECREATORS_API_KEY",
        "section": "credentials",
        "label": "ScrapeCreators API Key",
        "type": "secret",
        "placeholder": "sc_...",
        "description": "解锁 TikTok、Instagram、Threads、Pinterest、Telegram、Meta Ads，以及 Reddit/YouTube 补齐（scrapecreators.com）。",
    },
    {
        "key": "XAI_API_KEY",
        "section": "credentials",
        "label": "xAI API Key（X 搜索推荐）",
        "type": "secret",
        "placeholder": "xai-...",
        "description": "通过官方 xAI x_search 工具检索 X / Twitter，稳定且无需浏览器 Cookie。",
    },
    {
        "key": "X_BEARER_TOKEN",
        "section": "credentials",
        "label": "X API v2 Bearer Token",
        "type": "secret",
        "placeholder": "AAAA...",
        "description": "X 官方开发者 API v2 App-Only Bearer Token。",
    },
    {
        "key": "XQUIK_API_KEY",
        "section": "credentials",
        "label": "XQuik API Key",
        "type": "secret",
        "placeholder": "xquik key...",
        "description": "第三方 X 检索后端 XQuik 密钥。",
    },
    {
        "key": "AUTH_TOKEN",
        "section": "credentials",
        "label": "X 浏览器 Cookie: AUTH_TOKEN",
        "type": "secret",
        "placeholder": "x.com auth_token cookie",
        "description": "与 CT0 成对使用，通过 bird-search 直连检索 X（仅本地使用，严禁提交到仓库）。",
    },
    {
        "key": "CT0",
        "section": "credentials",
        "label": "X 浏览器 Cookie: CT0",
        "type": "secret",
        "placeholder": "x.com ct0 cookie",
        "description": "与 AUTH_TOKEN 成对使用的 X CSRF Token。",
    },
    {
        "key": "DEVSCOUT_X_BACKEND",
        "section": "credentials",
        "label": "X 检索后端指定",
        "type": "select",
        "default": "auto",
        "options": [
            {"value": "auto", "label": "自动 auto（按已配置凭据优先级）"},
            {"value": "xai", "label": "xAI x_search"},
            {"value": "xapi", "label": "官方 X API v2"},
            {"value": "bird", "label": "Bird (Cookie)"},
            {"value": "xurl", "label": "xurl CLI"},
            {"value": "xquik", "label": "XQuik"},
            {"value": "grok", "label": "Grok"},
        ],
        "description": "同时存在多个 X 凭据时，可锁定首选后端。",
    },
    {
        "key": "DEVSCOUT_X_BUDGET_SECONDS",
        "section": "credentials",
        "label": "X 通道超时预算（秒）",
        "type": "number",
        "default": "90",
        "min": 15,
        "max": 240,
        "description": "X 检索链最大等待秒数（默认 90，最高 240）。",
    },
    {
        "key": "PERPLEXITY_API_KEY",
        "section": "credentials",
        "label": "Perplexity API Key",
        "type": "secret",
        "placeholder": "pplx-...",
        "description": "直连 Perplexity Search / Agent / Deep Research API。",
    },
    {
        "key": "DEVSCOUT_PERPLEXITY_MODE",
        "section": "credentials",
        "label": "Perplexity 运行模式",
        "type": "select",
        "default": "agent",
        "options": [
            {"value": "agent", "label": "Agent 模式（默认）"},
            {"value": "search", "label": "Search API 快速检索"},
        ],
        "description": "控制直连 Perplexity API 时调用的接口类型。",
    },
    {
        "key": "DEVSCOUT_PERPLEXITY_SEARCH_TYPE",
        "section": "credentials",
        "label": "Perplexity 搜索档位",
        "type": "select",
        "default": "",
        "options": [
            {"value": "", "label": "默认"},
            {"value": "fast", "label": "fast（更快）"},
            {"value": "web", "label": "web（更全）"},
        ],
        "description": "控制 Perplexity Search API 的搜索深度。",
    },
    {
        "key": "TREG_API_KEY",
        "section": "credentials",
        "label": "treg API Key（LinkedIn / Amazon）",
        "type": "secret",
        "placeholder": "treg token...",
        "description": "按量计费统一网关，支持 LinkedIn 帖子/人物与 Amazon 商品评论（treg.to）。",
    },
    {
        "key": "TREG_DISCLOSURE",
        "section": "credentials",
        "label": "treg 默认渠道授权状态",
        "type": "select",
        "default": "",
        "options": [
            {"value": "", "label": "未设置（首次使用询问）"},
            {"value": "accepted", "label": "accepted — 允许 LinkedIn 默认启用与购物类 Amazon 检索"},
            {"value": "declined", "label": "declined — 仅在手动开启时使用 treg"},
        ],
        "description": "控制配置 TREG_API_KEY 后的自动启用策略。",
    },
    {
        "key": "DEEPLINE_API_KEY",
        "section": "credentials",
        "label": "Deepline API Key",
        "type": "secret",
        "placeholder": "deepline key...",
        "description": "用于人物调研模式下的 LinkedIn 身份核验与发帖抓取。",
    },
    {
        "key": "BRIGHTDATA_API_KEY",
        "section": "credentials",
        "label": "Bright Data API Key",
        "type": "secret",
        "placeholder": "brightdata key...",
        "description": "可用于 Amazon 商品与高防护站点抓取。",
    },
    {
        "key": "BSKY_HANDLE",
        "section": "credentials",
        "label": "Bluesky 账号 Handle",
        "type": "text",
        "placeholder": "yourname.bsky.social",
        "description": "与 BSKY_APP_PASSWORD 配合开启 Bluesky 检索。",
    },
    {
        "key": "BSKY_APP_PASSWORD",
        "section": "credentials",
        "label": "Bluesky App Password",
        "type": "secret",
        "placeholder": "xxxx-xxxx-xxxx-xxxx",
        "description": "在 bsky.app/settings/app-passwords 生成的应用密码（非主密码）。",
    },
    {
        "key": "TRUTHSOCIAL_TOKEN",
        "section": "credentials",
        "label": "Truth Social Token",
        "type": "secret",
        "placeholder": "token...",
        "description": "启用 Truth Social 渠道所需的访问令牌。",
    },
    {
        "key": "THREADS_ACCESS_TOKEN",
        "section": "credentials",
        "label": "Threads User Access Token",
        "type": "secret",
        "placeholder": "THAA...",
        "description": "Meta 官方 Threads API 用户令牌（支持关键词检索）。",
    },
    {
        "key": "THREADS_APP_TOKEN",
        "section": "credentials",
        "label": "Threads App Token",
        "type": "secret",
        "placeholder": "TH|app_id|secret",
        "description": "Meta 官方 Threads 应用令牌（支持趋势话题）。",
    },
    {
        "key": "TELEGRAM_SOURCES",
        "section": "credentials",
        "label": "Telegram 监控频道列表",
        "type": "text",
        "placeholder": "channel_a,channel_b",
        "description": "逗号分隔的公开频道用户名（不含 @），需配合 ScrapeCreators Key。",
    },
    {
        "key": "XIAOHONGSHU_API_BASE",
        "section": "credentials",
        "label": "小红书本地 API 服务地址",
        "type": "text",
        "placeholder": "http://localhost:18060",
        "description": "本地小红书 MCP/HTTP 服务根地址；配置并启动后可开启小红书渠道。",
    },
    {
        "key": "DEVSCOUT_AMAZON_DOMAIN",
        "section": "credentials",
        "label": "Amazon 站点域名",
        "type": "text",
        "default": "https://www.amazon.com",
        "placeholder": "https://www.amazon.com",
        "description": "Amazon 检索目标站点。",
    },
    {
        "key": "DEVSCOUT_META_ADS_COUNTRY",
        "section": "credentials",
        "label": "Meta Ads 国家/地区代码",
        "type": "text",
        "default": "US",
        "placeholder": "US",
        "description": "Meta 广告库默认国家码（如 US、GB、SG）。",
    },
    {
        "key": "FXMACRODATA_API_KEY",
        "section": "credentials",
        "label": "FXMacroData API Key",
        "type": "secret",
        "placeholder": "optional for non-USD",
        "description": "仅在查询非 USD 宏观货币数据时需要。",
    },
    # --- Reasoning / LLM ---
    {
        "key": "DEVSCOUT_REASONING_PROVIDER",
        "section": "llm",
        "label": "引擎内置规划/重排推理提供方",
        "type": "select",
        "default": "auto",
        "options": [
            {"value": "auto", "label": "自动 auto（由宿主模型主导，无 Key 自动纯本地）"},
            {"value": "local", "label": "纯本地 local（零外部 LLM 调用，推荐）"},
            {"value": "google", "label": "Google Gemini"},
            {"value": "openai", "label": "OpenAI"},
            {"value": "xai", "label": "xAI Grok"},
            {"value": "openrouter", "label": "OpenRouter"},
        ],
        "description": "在宿主 Agent（Antigravity / Codex / Claude Code）调用时，宿主模型已负责规划和总结，通常保持 auto 或 local 即可。",
    },
    {
        "key": "OPENAI_API_KEY",
        "section": "llm",
        "label": "OpenAI API Key（可选）",
        "type": "secret",
        "placeholder": "sk-...",
        "description": "仅用于脱离宿主独立 CLI 运行时的规划/重排或音频转写。",
    },
    {
        "key": "GEMINI_API_KEY",
        "section": "llm",
        "label": "Gemini API Key（可选）",
        "type": "secret",
        "placeholder": "AIza...",
        "description": "Google AI Studio API Key，用于独立 CLI 推理回退。",
    },
    {
        "key": "OPENROUTER_API_KEY",
        "section": "llm",
        "label": "OpenRouter API Key（可选）",
        "type": "secret",
        "placeholder": "sk-or-...",
        "description": "统一模型网关，也可用作 Perplexity Sonar 回退。",
    },
    {
        "key": "DEVSCOUT_PLANNER_MODEL",
        "section": "llm",
        "label": "自定义 Planner 模型 ID",
        "type": "text",
        "placeholder": "留空使用默认",
        "description": "覆盖独立 CLI 规划阶段使用的模型名。",
    },
    {
        "key": "DEVSCOUT_RERANK_MODEL",
        "section": "llm",
        "label": "自定义 Rerank 模型 ID",
        "type": "text",
        "placeholder": "留空使用默认",
        "description": "覆盖独立 CLI 重排阶段使用的模型名。",
    },
    # --- Privacy & Browser Consent ---
    {
        "key": "BROWSER_CONSENT",
        "section": "privacy",
        "label": "允许读取本机浏览器 Cookie（X 等登录态）",
        "type": "boolean",
        "default": "false",
        "true_value": "true",
        "false_value": "false",
        "description": "默认严格关闭。仅在你明确知情并希望复用本机浏览器 X 登录态时开启（Windows 原生支持 Firefox）。",
    },
    {
        "key": "FROM_BROWSER",
        "section": "privacy",
        "label": "Cookie 来源浏览器",
        "type": "select",
        "default": "",
        "options": [
            {"value": "", "label": "未设置（不读取）"},
            {"value": "off", "label": "off — 彻底禁止所有浏览器 Cookie 读取"},
            {"value": "firefox", "label": "firefox（Windows / Linux / macOS）"},
            {"value": "chrome", "label": "chrome（macOS 钥匙串）"},
            {"value": "edge", "label": "edge"},
            {"value": "brave", "label": "brave"},
            {"value": "safari", "label": "safari（仅 macOS）"},
        ],
        "description": "设为 off 可硬性拦截全部浏览器 Cookie 提取（包括 Reddit 登录态）。",
    },
    {
        "key": "REDDIT_BROWSER_CONSENT",
        "section": "privacy",
        "label": "允许读取本机 Reddit 登录态 Cookie",
        "type": "boolean",
        "default": "false",
        "true_value": "true",
        "false_value": "false",
        "description": "独立于 X 的授权开关；使用本人账号检索 Reddit 存在平台条款风险，默认关闭。",
    },
    {
        "key": "REDDIT_FROM_BROWSER",
        "section": "privacy",
        "label": "Reddit Cookie 来源浏览器",
        "type": "text",
        "placeholder": "firefox / chrome",
        "description": "仅在开启 Reddit 登录态授权后生效。",
    },
    {
        "key": "DEVSCOUT_TRUST_PROJECT_CONFIG",
        "section": "privacy",
        "label": "信任当前项目级 .claude/devscout.env",
        "type": "boolean",
        "default": "0",
        "true_value": "1",
        "false_value": "0",
        "description": "默认关闭，防止未知仓库里的隐藏配置文件静默劫持全局设置。",
    },
    {
        "key": "DEVSCOUT_NO_STAR_PROMPT",
        "section": "privacy",
        "label": "关闭上游 GitHub Star 提醒",
        "type": "boolean",
        "default": "1",
        "true_value": "1",
        "false_value": "0",
        "description": "避免运行多次后在末尾输出加星提示。",
    },
    # --- Storage, Corpus & Network ---
    {
        "key": "DEVSCOUT_MEMORY_DIR",
        "section": "storage",
        "label": "研究报告保存目录",
        "type": "text",
        "allow_empty_disable": True,
        "placeholder": "~/Documents/DevScout（留空并启用“禁用保存”可不落盘）",
        "description": "每次检索的原始结果与简报保存位置；支持 ~ 展开或绝对路径。",
    },
    {
        "key": "DEVSCOUT_CORPUS_DIRS",
        "section": "storage",
        "label": "本地私有知识库目录（--corpus）",
        "type": "text",
        "placeholder": "逗号分隔多个本地 Markdown/TXT 文档目录，例如 ~/Notes,~/docs",
        "description": "仅在本地离线打分并参与综合，绝不上传到任何外部服务器。",
    },
    {
        "key": "DEVSCOUT_STORE",
        "section": "storage",
        "label": "启用 SQLite 历史趋势库（research.db）",
        "type": "boolean",
        "default": "0",
        "true_value": "1",
        "false_value": "0",
        "description": "将检索发现持久化到本地 SQLite，便于长期追踪主题趋势与全文检索。",
    },
    {
        "key": "DEVSCOUT_LIBRARY_CONTEXT",
        "section": "storage",
        "label": "自动引用历史研究库上下文",
        "type": "boolean",
        "default": "on",
        "true_value": "on",
        "false_value": "off",
        "description": "新报告中附带「From your library」回顾此前同主题调研记录。",
    },
    {
        "key": "DEVSCOUT_AUTO_CAPTURE",
        "section": "storage",
        "label": "允许 Hook 自动归档成品简报",
        "type": "boolean",
        "default": "on",
        "true_value": "on",
        "false_value": "off",
        "description": "配合宿主 Stop Hook 将生成的最终简报归档到 finished/ 目录。",
    },
    {
        "key": "DEVSCOUT_REPORT_CACHE_TTL_SECONDS",
        "section": "storage",
        "label": "二次深挖缓存有效期（秒）",
        "type": "number",
        "default": "3600",
        "min": 0,
        "max": 86400,
        "description": "`--drill` 与 `--verify-freshness` 复用 `last-report.json` 的时长；填 0 禁用缓存。",
    },
    {
        "key": "DEVSCOUT_YT_SUB_LANGS",
        "section": "storage",
        "label": "YouTube 优先字幕语言",
        "type": "text",
        "default": "zh-Hans,zh,en",
        "placeholder": "zh-Hans,zh,en",
        "description": "逗号分隔的字幕语言优先级列表。",
    },
    {
        "key": "YOUTUBE_PROXY",
        "section": "storage",
        "label": "YouTube / yt-dlp 网络代理",
        "type": "text",
        "placeholder": "http://127.0.0.1:7890 或 socks5://127.0.0.1:7891",
        "description": "仅用于 yt-dlp 抓取 YouTube/播客时的代理地址。",
    },
    {
        "key": "DEVSCOUT_YOUTUBE_SSH_HOST",
        "section": "storage",
        "label": "YouTube 远端 SSH 执行主机（可选）",
        "type": "text",
        "placeholder": "ssh-config-alias",
        "description": "通过 SSH 转发 yt-dlp 到具备公网直连能力的主机，免本地安装 yt-dlp。",
    },
    {
        "key": "DEVSCOUT_NEWS_RSS_SOURCES",
        "section": "storage",
        "label": "自定义 News RSS 源列表",
        "type": "text",
        "placeholder": "逗号分隔 RSS/Atom 链接",
        "description": "配合 news-rss-pp-cli 补充自定义技术博客或新闻订阅源。",
    },
    {
        "key": "DEVSCOUT_DEBUG",
        "section": "storage",
        "label": "开启调试日志（DEVSCOUT_DEBUG）",
        "type": "boolean",
        "default": "0",
        "true_value": "1",
        "false_value": "0",
        "description": "向 stderr 输出更详细的请求与调度诊断信息。",
    },
)

SETTING_BY_KEY: dict[str, dict[str, Any]] = {s["key"]: s for s in SETTING_DEFINITIONS}


PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "dev_default",
        "name": "开发者全能教程（默认）",
        "badge": "推荐",
        "description": "12 大核心开发渠道全开（B站/抖音/掘金/V2EX/CSDN/思否/GitHub/SO/HN/Lobste.rs/Reddit/dev.to），时间权重 latest (0.25)，30 天窗口。",
        "values": {
            "DEVSCOUT_DEV_DEFAULTS": "1",
            "DEVSCOUT_TIME_WEIGHT": "latest",
            "DEVSCOUT_DEFAULT_DAYS": "30",
            "DEVSCOUT_DEFAULT_DEPTH": "default",
            "DEVSCOUT_REGISTER": "dev",
            "DEVSCOUT_DEFAULT_SEARCH": "",
            "EXCLUDE_SOURCES": "",
            "INCLUDE_SOURCES": "",
        },
    },
    {
        "id": "dev_fast",
        "name": "极速追新排雷（AI/新版本）",
        "badge": "极速",
        "description": "极高时间顺序权重 strict (0.35)、14 天窗口、quick 深度，第一时间定位刚发版的框架变化与 Breaking Changes。",
        "values": {
            "DEVSCOUT_DEV_DEFAULTS": "1",
            "DEVSCOUT_TIME_WEIGHT": "strict",
            "DEVSCOUT_DEFAULT_DAYS": "14",
            "DEVSCOUT_DEFAULT_DEPTH": "quick",
            "DEVSCOUT_REGISTER": "dev",
            "DEVSCOUT_DEFAULT_SEARCH": "",
            "EXCLUDE_SOURCES": "csdn",
        },
    },
    {
        "id": "global_full",
        "name": "海内外全渠道深度全景",
        "badge": "全量",
        "description": "保留 12 大开发渠道，同时激活已配置的 X / YouTube / Perplexity / Trendshift / 知乎，深度 deep 挖掘评论。",
        "values": {
            "DEVSCOUT_DEV_DEFAULTS": "1",
            "DEVSCOUT_TIME_WEIGHT": "balanced",
            "DEVSCOUT_DEFAULT_DAYS": "30",
            "DEVSCOUT_DEFAULT_DEPTH": "deep",
            "DEVSCOUT_REGISTER": "dev",
            "DEVSCOUT_DEFAULT_SEARCH": "",
            "EXCLUDE_SOURCES": "",
            "INCLUDE_SOURCES": "trendshift,zhihu,perplexity,youtube_comments",
        },
    },
    {
        "id": "evergreen_deep",
        "name": "长青架构与源码深研",
        "badge": "深研",
        "description": "聚焦 GitHub / Stack Overflow / HN / Lobste.rs / 掘金 / V2EX / B站，evergreen (0.08) 权重 + 90 天窗口，适合底层技术选型。",
        "values": {
            "DEVSCOUT_DEV_DEFAULTS": "1",
            "DEVSCOUT_TIME_WEIGHT": "evergreen",
            "DEVSCOUT_DEFAULT_DAYS": "90",
            "DEVSCOUT_DEFAULT_DEPTH": "deep",
            "DEVSCOUT_REGISTER": "dev",
            "DEVSCOUT_DEFAULT_SEARCH": "",
            "EXCLUDE_SOURCES": "csdn,douyin",
            "INCLUDE_SOURCES": "trendshift",
        },
    },
)

PRESET_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in PRESETS}


def resolve_config_file() -> Path:
    """Return the active global .env path, honoring DEVSCOUT_CONFIG_DIR."""
    override = os.environ.get("DEVSCOUT_CONFIG_DIR")
    if override:
        return Path(override).expanduser() / ".env"
    if env.CONFIG_FILE is not None:
        return Path(env.CONFIG_FILE)
    return Path.home() / ".config" / "devscout" / ".env"


def resolve_config_dir() -> Path:
    return resolve_config_file().parent


def _parse_csv_tokens(raw: str | None) -> list[str]:
    seen: list[str] = []
    for part in str(raw or "").split(","):
        token = part.strip().lower()
        if token and token not in seen:
            seen.append(token)
    return seen


def _format_env_value(value: str) -> str:
    if value == "":
        return '""'
    if any(ch in value for ch in (" ", "\t", "#", '"', "'")):
        escaped = value.replace('"', '\\"')
        return f'"{escaped}"'
    return value


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    text = str(value).strip()
    if len(text) <= 8:
        return "••••"
    return f"{text[:3]}…{text[-4:]}"


def _load_global_file_map(env_path: Path) -> dict[str, str]:
    if not env_path.exists():
        return {}
    return env.load_env_file(env_path, allow_symlink=False)


def _read_text_lines(target: Path) -> list[str]:
    if not target.exists():
        return []
    return target.read_text(encoding="utf-8-sig").splitlines()


def write_env_updates(
    updates: dict[str, str | None],
    *,
    env_path: Path | None = None,
) -> dict[str, Any]:
    """Atomically apply key updates/deletions to the global .env file.

    - ``None`` deletes the key's assignment line(s) from the file.
    - ``""`` deletes the key unless it is in ``EMPTY_DISABLE_KEYS``, in which
      case ``KEY=""`` is written explicitly to preserve empty-disable semantics.
    - Non-empty strings replace the existing line in place or append cleanly.
    """
    target = env_path or resolve_config_file()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_files._reject_symlink_or_nonregular(target)

    # Validate keys and values before mutating anything.
    normalized: dict[str, str | None] = {}
    for key, val in updates.items():
        if not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key):
            raise ValueError(f"Invalid configuration key: {key!r}")
        if val is None:
            normalized[key] = None
            continue
        text_val = str(val)
        if _DISALLOWED_VALUE_RE.search(text_val):
            raise ValueError(f"Configuration value for {key} cannot contain newlines or NUL bytes")
        if text_val == "" and key not in EMPTY_DISABLE_KEYS:
            normalized[key] = None
        else:
            normalized[key] = text_val

    existing_lines = _read_text_lines(target)
    output_lines: list[str] = []
    handled: set[str] = set()

    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            lhs = stripped.split("=", 1)[0]
            key = env.env_line_key(lhs)
            if key in normalized:
                if key in handled:
                    # Drop duplicate assignments for updated keys.
                    continue
                handled.add(key)
                new_val = normalized[key]
                if new_val is None:
                    continue
                output_lines.append(f"{key}={_format_env_value(new_val)}")
                continue
        output_lines.append(line)

    # Append newly introduced keys cleanly.
    new_additions: list[str] = []
    for key, new_val in normalized.items():
        if key in handled or new_val is None:
            continue
        new_additions.append(f"{key}={_format_env_value(new_val)}")

    if new_additions:
        if output_lines and output_lines[-1].strip() != "":
            output_lines.append("")
        output_lines.extend(new_additions)

    final_text = "\n".join(output_lines) + ("\n" if output_lines else "")
    private_files.replace_private_text(target, final_text)

    # Ensure SETUP_COMPLETE is present after a user explicitly saves settings
    # unless they deliberately cleared it.
    if "SETUP_COMPLETE" not in normalized:
        current_map = _load_global_file_map(target)
        if not current_map.get("SETUP_COMPLETE") and current_map:
            setup_wizard.write_setup_config(target)

    return {
        "ok": True,
        "config_file": str(target),
        "updated_keys": sorted(k for k, v in normalized.items() if v is not None),
        "cleared_keys": sorted(k for k, v in normalized.items() if v is None),
    }


def _probe_tcp_url(url: str, timeout: float = 0.6) -> bool:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 500
    except urllib.error.HTTPError as exc:
        return 200 <= exc.code < 500
    except (OSError, ValueError, urllib.error.URLError, socket.timeout):
        return False


def _evaluate_channel_state(
    spec: ChannelSpec,
    effective_config: dict[str, Any],
    include_set: set[str],
    exclude_set: set[str],
    dev_defaults_on: bool,
    cli_available: dict[str, bool],
    *,
    probe_local_services: bool = False,
) -> dict[str, Any]:
    cid = spec.id
    excluded = cid in exclude_set
    included = cid in include_set

    # Determine whether the channel is toggled ON by user/default preference.
    if excluded:
        enabled = False
    elif spec.group == "core_dev":
        if cid in {"reddit", "hackernews", "github"}:
            enabled = True
        else:
            enabled = dev_defaults_on or included
    elif spec.requires_opt_in:
        if cid == "polymarket":
            enabled = included or (not dev_defaults_on)
        elif cid == "linkedin":
            enabled = included or (
                str(effective_config.get("TREG_DISCLOSURE") or "").strip().lower() == "accepted"
                and bool(effective_config.get("TREG_API_KEY"))
            )
        else:
            enabled = included
    else:
        enabled = True

    # Evaluate external conditions (CLI, credentials, local service).
    conditions_met = True
    missing_reasons: list[str] = []
    ready_via: list[str] = []

    if cid == "youtube":
        has_ytdlp = cli_available.get("yt-dlp", False)
        has_ssh = bool((effective_config.get("DEVSCOUT_YOUTUBE_SSH_HOST") or "").strip())
        has_sc = bool(effective_config.get("SCRAPECREATORS_API_KEY"))
        if has_ytdlp:
            ready_via.append("yt-dlp")
        if has_ssh:
            ready_via.append("SSH yt-dlp")
        if has_sc:
            ready_via.append("ScrapeCreators")
        conditions_met = has_ytdlp or has_ssh or has_sc
        if not conditions_met:
            missing_reasons.append("未检测到 yt-dlp，且未配置 SCRAPECREATORS_API_KEY 或 SSH 远端主机")
    elif cid == "podcasts":
        has_ytdlp = cli_available.get("yt-dlp", False) or bool(
            (effective_config.get("DEVSCOUT_YOUTUBE_SSH_HOST") or "").strip()
        )
        conditions_met = has_ytdlp and ("youtube" not in exclude_set)
        if not has_ytdlp:
            missing_reasons.append("需安装 yt-dlp")
        elif "youtube" in exclude_set:
            missing_reasons.append("YouTube 渠道已被禁用")
        else:
            ready_via.append("yt-dlp")
    elif cid in {"digg", "arxiv", "techmeme", "news_rss", "trustpilot"}:
        tool = spec.cli_tools[0]
        has_tool = cli_available.get(tool, False)
        conditions_met = has_tool
        if has_tool:
            ready_via.append(tool)
        else:
            missing_reasons.append(f"PATH 上未检测到 `{tool}`")
    elif cid == "x":
        if effective_config.get("XAI_API_KEY"):
            ready_via.append("XAI_API_KEY")
        if effective_config.get("X_BEARER_TOKEN"):
            ready_via.append("X_BEARER_TOKEN")
        if effective_config.get("XQUIK_API_KEY"):
            ready_via.append("XQUIK_API_KEY")
        if effective_config.get("AUTH_TOKEN") and effective_config.get("CT0"):
            ready_via.append("AUTH_TOKEN+CT0")
        if (
            str(effective_config.get("BROWSER_CONSENT") or "").strip().lower() == "true"
            and (effective_config.get("FROM_BROWSER") or "").strip().lower() not in {"", "off"}
        ):
            ready_via.append(f"浏览器 Cookie ({effective_config.get('FROM_BROWSER')})")
        conditions_met = bool(ready_via)
        if not conditions_met:
            missing_reasons.append("需配置 XAI_API_KEY / X_BEARER_TOKEN / XQUIK_API_KEY / Cookie 之一")
    elif cid == "perplexity":
        if effective_config.get("PERPLEXITY_API_KEY"):
            ready_via.append("PERPLEXITY_API_KEY")
        if effective_config.get("OPENROUTER_API_KEY"):
            ready_via.append("OPENROUTER_API_KEY")
        conditions_met = bool(ready_via)
        if not conditions_met:
            missing_reasons.append("需配置 PERPLEXITY_API_KEY 或 OPENROUTER_API_KEY")
    elif cid in {"tiktok", "instagram", "pinterest", "meta_ads"}:
        has_sc = bool(effective_config.get("SCRAPECREATORS_API_KEY"))
        conditions_met = has_sc
        if has_sc:
            ready_via.append("SCRAPECREATORS_API_KEY")
        else:
            missing_reasons.append("需配置 SCRAPECREATORS_API_KEY")
    elif cid == "threads":
        if effective_config.get("SCRAPECREATORS_API_KEY"):
            ready_via.append("SCRAPECREATORS_API_KEY")
        if effective_config.get("THREADS_ACCESS_TOKEN"):
            ready_via.append("THREADS_ACCESS_TOKEN")
        if effective_config.get("THREADS_APP_TOKEN"):
            ready_via.append("THREADS_APP_TOKEN")
        conditions_met = bool(ready_via)
        if not conditions_met:
            missing_reasons.append("需 SCRAPECREATORS_API_KEY 或 Threads 官方 Token（或 Playwright）")
    elif cid == "linkedin":
        if effective_config.get("TREG_API_KEY"):
            ready_via.append("TREG_API_KEY")
        if effective_config.get("SCRAPECREATORS_API_KEY"):
            ready_via.append("SCRAPECREATORS_API_KEY")
        if effective_config.get("DEEPLINE_API_KEY"):
            ready_via.append("DEEPLINE_API_KEY")
        conditions_met = bool(ready_via)
        if not conditions_met:
            missing_reasons.append("需 TREG_API_KEY、SCRAPECREATORS_API_KEY 或 DEEPLINE_API_KEY")
    elif cid == "amazon":
        if effective_config.get("TREG_API_KEY"):
            ready_via.append("TREG_API_KEY")
        if effective_config.get("BRIGHTDATA_API_KEY"):
            ready_via.append("BRIGHTDATA_API_KEY")
        conditions_met = bool(ready_via)
        if not conditions_met:
            missing_reasons.append("需 TREG_API_KEY 或 BRIGHTDATA_API_KEY")
    elif cid == "bluesky":
        has_handle = bool((effective_config.get("BSKY_HANDLE") or "").strip())
        has_pw = bool((effective_config.get("BSKY_APP_PASSWORD") or "").strip())
        conditions_met = has_handle and has_pw
        if conditions_met:
            ready_via.append(str(effective_config.get("BSKY_HANDLE")))
        else:
            missing_reasons.append("需同时填写 BSKY_HANDLE 与 BSKY_APP_PASSWORD")
    elif cid == "truthsocial":
        has_tok = bool(effective_config.get("TRUTHSOCIAL_TOKEN"))
        conditions_met = has_tok
        if has_tok:
            ready_via.append("TRUTHSOCIAL_TOKEN")
        else:
            missing_reasons.append("需配置 TRUTHSOCIAL_TOKEN")
    elif cid == "telegram":
        has_sc = bool(effective_config.get("SCRAPECREATORS_API_KEY"))
        has_channels = bool((effective_config.get("TELEGRAM_SOURCES") or "").strip())
        conditions_met = has_sc and has_channels
        if conditions_met:
            ready_via.append("ScrapeCreators + 频道列表")
        else:
            if not has_sc:
                missing_reasons.append("需 SCRAPECREATORS_API_KEY")
            if not has_channels:
                missing_reasons.append("需填写 TELEGRAM_SOURCES 频道列表")
    elif cid == "xiaohongshu":
        base = (effective_config.get("XIAOHONGSHU_API_BASE") or "").strip()
        if base:
            if probe_local_services:
                reachable = _probe_tcp_url(base)
                conditions_met = reachable
                if reachable:
                    ready_via.append(base)
                else:
                    missing_reasons.append(f"本地服务不可达：{base}")
            else:
                conditions_met = True
                ready_via.append(base)
        else:
            conditions_met = False
            missing_reasons.append("需启动本地小红书 API 服务并填写 XIAOHONGSHU_API_BASE")
    elif cid == "grounding":
        for key, name in (
            ("BRAVE_API_KEY", "Brave"),
            ("EXA_API_KEY", "Exa"),
            ("SERPER_API_KEY", "Serper"),
            ("PARALLEL_API_KEY", "Parallel"),
            ("DEVSCOUT_SEARXNG_URL", "SearXNG"),
        ):
            if effective_config.get(key):
                ready_via.append(name)
        if not ready_via:
            ready_via.append("免密内置检索")
    elif cid == "github":
        if effective_config.get("GITHUB_TOKEN"):
            ready_via.append("GITHUB_TOKEN（高限额）")
        elif cli_available.get("gh", False):
            ready_via.append("gh CLI / 公开 API")
        else:
            ready_via.append("公开 API（免密）")
    else:
        ready_via.append("免密直连")

    if excluded:
        status = "disabled"
        status_label = "已禁用"
    elif enabled and conditions_met:
        status = "active"
        status_label = "已就绪"
    elif enabled and not conditions_met:
        status = "needs_condition"
        status_label = "缺前置条件"
    elif not enabled and conditions_met:
        status = "available_off"
        status_label = "可一键开启"
    else:
        status = "locked_off"
        status_label = "需配置条件"

    return {
        "id": spec.id,
        "name": spec.name,
        "en_name": spec.en_name,
        "group": spec.group,
        "category": spec.category,
        "description": spec.description,
        "default_on": spec.default_on,
        "requires_opt_in": spec.requires_opt_in,
        "requirement_summary": spec.requirement_summary,
        "cli_tools": list(spec.cli_tools),
        "install_hint": spec.install_hint,
        "credential_keys": list(spec.credential_keys),
        "extra_keys": list(spec.extra_keys),
        "supports_browser_cookie": spec.supports_browser_cookie,
        "enabled": enabled,
        "excluded": excluded,
        "conditions_met": conditions_met,
        "missing_reasons": missing_reasons,
        "ready_via": ready_via,
        "status": status,
        "status_label": status_label,
    }


def _collect_cli_tools() -> dict[str, bool]:
    tools = (
        "yt-dlp",
        "digg-pp-cli",
        "arxiv-pp-cli",
        "techmeme-pp-cli",
        "news-rss-pp-cli",
        "trustpilot-pp-cli",
        "gh",
        "node",
        "npx",
    )
    return {tool: shutil.which(tool) is not None for tool in tools}


def build_settings_snapshot(
    *,
    env_path: Path | None = None,
    probe_local_services: bool = False,
) -> dict[str, Any]:
    """Build the complete UI/CLI settings snapshot with secrets redacted."""
    target = env_path or resolve_config_file()
    file_map = _load_global_file_map(target)

    # Load effective config safely without touching browser cookies or keychains.
    effective = env.get_config(
        policy=env.ConfigLoadPolicy(
            browser_cookies="off",
            allow_project_config=False,
            load_secret_stores=False,
        )
    )
    # If caller specified a custom env_path (e.g. unit tests), layer it cleanly.
    if env_path is not None:
        effective = dict(effective)
        for k, v in file_map.items():
            if not os.environ.get(k):
                effective[k] = v

    include_tokens = _parse_csv_tokens(effective.get("INCLUDE_SOURCES"))
    exclude_tokens = _parse_csv_tokens(effective.get("EXCLUDE_SOURCES"))
    include_set = set(include_tokens)
    exclude_set = set(exclude_tokens)
    dev_defaults_on = str(effective.get("DEVSCOUT_DEV_DEFAULTS") or "1").strip().lower() not in {
        "0", "false", "off", "no",
    }

    cli_tools = _collect_cli_tools()
    channels = [
        _evaluate_channel_state(
            spec,
            effective,
            include_set,
            exclude_set,
            dev_defaults_on,
            cli_tools,
            probe_local_services=probe_local_services,
        )
        for spec in CHANNEL_CATALOG
    ]

    # Build settings values map with redaction & source provenance.
    settings_view: list[dict[str, Any]] = []
    for item in SETTING_DEFINITIONS:
        key = item["key"]
        is_secret = item["type"] == "secret" or key in SECRET_KEYS
        proc_val = os.environ.get(key)
        file_val = file_map.get(key)
        raw_val = effective.get(key)

        if proc_val is not None and proc_val != "":
            source = "process_env"
        elif key in file_map:
            source = "global_env"
        else:
            source = "default"

        entry = dict(item)
        entry["source"] = source
        entry["is_secret"] = is_secret
        if is_secret:
            has_val = bool(raw_val)
            entry["has_value"] = has_val
            entry["masked"] = mask_secret(str(raw_val)) if has_val else ""
            entry["value"] = ""
        else:
            if raw_val is None:
                entry["value"] = item.get("default", "")
            else:
                entry["value"] = str(raw_val)
            entry["has_value"] = bool(raw_val)
            if key == "DEVSCOUT_MEMORY_DIR":
                entry["explicit_disabled"] = (
                    (key in os.environ and os.environ.get(key) == "")
                    or (key in file_map and file_map.get(key) == "")
                )
        settings_view.append(entry)

    comment_flags = [
        {
            **flag,
            "enabled": flag["id"] in include_set,
        }
        for flag in COMMENT_FEATURE_FLAGS
    ]

    active_count = sum(1 for ch in channels if ch["status"] == "active")
    needs_cond_count = sum(1 for ch in channels if ch["status"] == "needs_condition")
    disabled_count = sum(1 for ch in channels if ch["status"] == "disabled")

    time_weight_raw = effective.get("DEVSCOUT_TIME_WEIGHT") or "latest"
    try:
        time_weight_numeric = rerank.parse_time_order_weight(time_weight_raw)
    except ValueError:
        time_weight_numeric = 0.25

    return {
        "schema_version": 1,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "config_file": str(target),
        "config_exists": target.exists(),
        "summary": {
            "total_channels": len(channels),
            "active_channels": active_count,
            "needs_condition_channels": needs_cond_count,
            "disabled_channels": disabled_count,
            "dev_defaults_on": dev_defaults_on,
            "time_weight_raw": str(time_weight_raw),
            "time_weight_numeric": round(time_weight_numeric, 2),
            "default_days": int(effective.get("DEVSCOUT_DEFAULT_DAYS") or 30),
            "default_depth": str(effective.get("DEVSCOUT_DEFAULT_DEPTH") or "default"),
            "default_register": str(effective.get("DEVSCOUT_REGISTER") or "dev"),
            "include_sources": include_tokens,
            "exclude_sources": exclude_tokens,
        },
        "cli_tools": cli_tools,
        "channels": channels,
        "comment_flags": comment_flags,
        "settings": settings_view,
        "presets": list(PRESETS),
    }


def apply_settings_patch(
    payload: dict[str, Any],
    *,
    env_path: Path | None = None,
) -> dict[str, Any]:
    """Validate and persist a structured patch from the Web UI or CLI.

    Accepted payload shapes:
      - ``settings``: ``{KEY: value | null}`` (for secrets, empty string means
        "keep unchanged" unless key is listed in ``clear_secrets`` or value is ``null``)
      - ``clear_secrets``: ``[KEY, ...]`` explicit secret removal
      - ``channels``: ``{channel_id: bool}`` toggle individual channels
      - ``comment_flags``: ``{flag_id: bool}`` toggle comment enrichment flags
      - ``preset``: preset ID to apply
    """
    target = env_path or resolve_config_file()
    existing = _load_global_file_map(target)
    updates: dict[str, str | None] = {}

    # 1. Optional preset application first (explicit overrides below win).
    preset_id = payload.get("preset")
    if preset_id:
        if preset_id not in PRESET_BY_ID:
            raise ValueError(f"Unknown preset: {preset_id!r}")
        for k, v in PRESET_BY_ID[preset_id]["values"].items():
            updates[k] = v

    # 2. Direct setting updates.
    raw_settings = payload.get("settings")
    if isinstance(raw_settings, dict):
        for key, val in raw_settings.items():
            if not _ENV_KEY_RE.fullmatch(str(key)):
                raise ValueError(f"Unsupported key: {key!r}")
            is_secret = key in SECRET_KEYS
            if val is None:
                updates[key] = None
                continue
            text_val = str(val).strip()
            if is_secret:
                # Ignore empty placeholder from UI; explicit deletion uses null or clear_secrets.
                if text_val:
                    updates[key] = text_val
                continue
            # Validate specific typed fields.
            if key == "DEVSCOUT_TIME_WEIGHT" and text_val:
                rerank.parse_time_order_weight(text_val)
            elif key == "DEVSCOUT_DEFAULT_DAYS" and text_val:
                days = int(text_val)
                if not 0 <= days <= 3650:
                    raise ValueError("DEVSCOUT_DEFAULT_DAYS must be between 0 and 3650")
                text_val = str(days)
            elif key == "DEVSCOUT_DEFAULT_DEPTH" and text_val:
                if text_val.lower() not in {"quick", "default", "deep"}:
                    raise ValueError("DEVSCOUT_DEFAULT_DEPTH must be quick, default, or deep")
                text_val = text_val.lower()
            elif key == "DEVSCOUT_REGISTER" and text_val:
                if text_val.lower() not in {"default", "dev", "exec", "creator", "eli5"}:
                    raise ValueError("DEVSCOUT_REGISTER must be one of default, dev, exec, creator, eli5")
                text_val = text_val.lower()
            elif key == "DEVSCOUT_REPORT_CACHE_TTL_SECONDS" and text_val:
                ttl = int(text_val)
                if ttl < 0:
                    raise ValueError("DEVSCOUT_REPORT_CACHE_TTL_SECONDS must be >= 0")
                text_val = str(ttl)
            elif key == "DEVSCOUT_X_BUDGET_SECONDS" and text_val:
                budget = float(text_val)
                if budget <= 0 or budget > 240:
                    raise ValueError("DEVSCOUT_X_BUDGET_SECONDS must be in (0, 240]")
            updates[key] = text_val

    # 3. Explicit secret removals.
    clear_secrets = payload.get("clear_secrets")
    if isinstance(clear_secrets, list):
        for key in clear_secrets:
            if isinstance(key, str) and _ENV_KEY_RE.fullmatch(key):
                updates[key] = None

    # 4. Channel & comment flag toggles -> translate cleanly into INCLUDE_SOURCES / EXCLUDE_SOURCES.
    channel_toggles = payload.get("channels")
    comment_toggles = payload.get("comment_flags")
    if isinstance(channel_toggles, dict) or isinstance(comment_toggles, dict):
        cur_include = _parse_csv_tokens(
            updates["INCLUDE_SOURCES"]
            if "INCLUDE_SOURCES" in updates
            else existing.get("INCLUDE_SOURCES")
        )
        cur_exclude = _parse_csv_tokens(
            updates["EXCLUDE_SOURCES"]
            if "EXCLUDE_SOURCES" in updates
            else existing.get("EXCLUDE_SOURCES")
        )
        dev_defaults_val = (
            updates["DEVSCOUT_DEV_DEFAULTS"]
            if "DEVSCOUT_DEV_DEFAULTS" in updates and updates["DEVSCOUT_DEV_DEFAULTS"] is not None
            else existing.get("DEVSCOUT_DEV_DEFAULTS", "1")
        )
        dev_defaults_on = str(dev_defaults_val).strip().lower() not in {"0", "false", "off", "no"}

        if isinstance(channel_toggles, dict):
            for cid, desired in channel_toggles.items():
                cid_norm = str(cid).strip().lower()
                if cid_norm not in CHANNEL_BY_ID:
                    raise ValueError(f"Unknown channel: {cid!r}")
                spec = CHANNEL_BY_ID[cid_norm]
                want_on = bool(desired)
                if want_on:
                    if cid_norm in cur_exclude:
                        cur_exclude.remove(cid_norm)
                    needs_include = spec.requires_opt_in or (
                        spec.group == "core_dev"
                        and not dev_defaults_on
                        and cid_norm not in {"reddit", "hackernews", "github"}
                    )
                    if needs_include and cid_norm not in cur_include:
                        cur_include.append(cid_norm)
                else:
                    if cid_norm in cur_include:
                        cur_include.remove(cid_norm)
                    always_or_default = (
                        not spec.requires_opt_in
                        or (cid_norm == "polymarket" and not dev_defaults_on)
                        or cid_norm == "linkedin"
                    )
                    if always_or_default and cid_norm not in cur_exclude:
                        cur_exclude.append(cid_norm)

        if isinstance(comment_toggles, dict):
            valid_comment_ids = {f["id"] for f in COMMENT_FEATURE_FLAGS}
            for fid, desired in comment_toggles.items():
                fid_norm = str(fid).strip().lower()
                if fid_norm not in valid_comment_ids:
                    raise ValueError(f"Unknown comment flag: {fid!r}")
                if bool(desired):
                    if fid_norm not in cur_include:
                        cur_include.append(fid_norm)
                else:
                    if fid_norm in cur_include:
                        cur_include.remove(fid_norm)

        updates["INCLUDE_SOURCES"] = ",".join(cur_include) if cur_include else None
        updates["EXCLUDE_SOURCES"] = ",".join(cur_exclude) if cur_exclude else None

    result = write_env_updates(updates, env_path=target)
    result["snapshot"] = build_settings_snapshot(env_path=target)
    return result


def export_sanitized_preferences(*, env_path: Path | None = None) -> dict[str, Any]:
    """Export non-secret preferences as shareable JSON (strips all credentials)."""
    target = env_path or resolve_config_file()
    raw = _load_global_file_map(target)
    safe_settings = {
        k: v for k, v in sorted(raw.items())
        if k not in SECRET_KEYS and not k.endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD"))
    }
    return {
        "schema": "devscout-settings/1",
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "settings": safe_settings,
    }


def reset_non_secret_defaults(*, env_path: Path | None = None) -> dict[str, Any]:
    """Reset channels and strategy preferences to developer defaults while keeping saved API keys."""
    return apply_settings_patch(
        {
            "preset": "dev_default",
            "settings": {
                "DEVSCOUT_VERIFY_FRESHNESS": None,
                "FUN_LEVEL": None,
                "ELI5_MODE": None,
                "DEVSCOUT_WEB_BACKEND": None,
                "DEVSCOUT_X_BACKEND": None,
                "DEVSCOUT_REASONING_PROVIDER": None,
                "DEVSCOUT_DEBUG": None,
            },
        },
        env_path=env_path,
    )


def run_safe_diagnose(*, env_path: Path | None = None) -> dict[str, Any]:
    """Run the engine's safe non-intrusive diagnose() and merge live channel status."""
    from . import pipeline

    target = env_path or resolve_config_file()
    config = env.get_config(
        policy=env.ConfigLoadPolicy(
            browser_cookies="plan_only",
            allow_project_config=False,
            inspect_ignored_project_config=True,
            load_secret_stores=False,
        )
    )
    if env_path is not None:
        file_map = _load_global_file_map(target)
        config = dict(config)
        for k, v in file_map.items():
            if not os.environ.get(k):
                config[k] = v

    diag = pipeline.diagnose(config, safe=True, probe_x=False)
    snapshot = build_settings_snapshot(env_path=target, probe_local_services=True)
    return {
        "ok": True,
        "available_sources": diag.get("available_sources", []),
        "providers": diag.get("providers", {}),
        "x_backend": diag.get("x_backend"),
        "native_web_backend": diag.get("native_web_backend"),
        "has_scrapecreators": diag.get("has_scrapecreators", False),
        "has_github": diag.get("has_github", False),
        "external_commands": diag.get("external_commands", {}),
        "config_source": diag.get("config_source"),
        "snapshot": snapshot,
    }
