"""Self-contained Web Settings UI renderer for DevScout.

Serves a single-document HTML/CSS/JS console that works identically in:
  - Antigravity Plugin Sidecar (narrow aux pane, inherits host theme variables)
  - Standalone desktop browser launched from Codex, Claude Code, Cursor,
    Gemini CLI, or raw terminal (`devscout.py settings`)

No external CDN dependencies, no build step required, zero inline secret leaks.
"""

from __future__ import annotations

import json


def render_settings_html(
    *,
    mode: str = "standalone",
    auth_token: str = "",
    version: str = "1.0.0",
) -> str:
    """Render the complete self-contained Settings Console HTML document."""
    is_sidecar = mode == "sidecar"
    preload_tag = '<script src="/preload.js"></script>' if is_sidecar else ""
    boot_config = json.dumps(
        {
            "mode": mode,
            "isSidecar": is_sidecar,
            "csrf": auth_token,
            "version": version,
        },
        ensure_ascii=False,
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>DevScout · 设置中心</title>
  {preload_tag}
  <style>
    :root {{
      color-scheme: light dark;
      --bg: var(--background, #f6f8fa);
      --fg: var(--foreground, #111827);
      --muted: var(--muted-foreground, #5b6472);
      --card-bg: var(--card, #ffffff);
      --card-subtle: rgba(127, 127, 127, 0.055);
      --border-color: var(--border, rgba(15, 23, 42, 0.12));
      --accent: #2563eb;
      --accent-hover: #1d4ed8;
      --accent-soft: rgba(37, 99, 235, 0.12);
      --ok: #15803d;
      --ok-soft: rgba(21, 128, 61, 0.13);
      --warn: #b45309;
      --warn-soft: rgba(180, 83, 9, 0.14);
      --danger: #dc2626;
      --danger-soft: rgba(220, 38, 38, 0.12);
      --radius: 12px;
      --radius-sm: 8px;
      --shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
    }}
    @media (prefers-color-scheme: dark) {{
      :root:not([data-theme="light"]) {{
        --bg: var(--background, #0f141c);
        --fg: var(--foreground, #e5e7eb);
        --muted: var(--muted-foreground, #94a3b8);
        --card-bg: var(--card, #161d29);
        --card-subtle: rgba(255, 255, 255, 0.04);
        --border-color: var(--border, rgba(148, 163, 184, 0.18));
        --accent: #3b82f6;
        --accent-hover: #60a5fa;
        --accent-soft: rgba(59, 130, 246, 0.18);
        --ok: #4ade80;
        --ok-soft: rgba(74, 222, 128, 0.15);
        --warn: #fbbf24;
        --warn-soft: rgba(251, 191, 36, 0.16);
        --danger: #f87171;
        --danger-soft: rgba(248, 113, 113, 0.15);
      }}
    }}
    :root[data-theme="dark"] {{
      --bg: #0f141c;
      --fg: #e5e7eb;
      --muted: #94a3b8;
      --card-bg: #161d29;
      --card-subtle: rgba(255, 255, 255, 0.04);
      --border-color: rgba(148, 163, 184, 0.18);
      --accent: #3b82f6;
      --accent-hover: #60a5fa;
      --accent-soft: rgba(59, 130, 246, 0.18);
      --ok: #4ade80;
      --ok-soft: rgba(74, 222, 128, 0.15);
      --warn: #fbbf24;
      --warn-soft: rgba(251, 191, 36, 0.16);
      --danger: #f87171;
      --danger-soft: rgba(248, 113, 113, 0.15);
    }}
    :root[data-theme="light"] {{
      --bg: #f6f8fa;
      --fg: #111827;
      --muted: #5b6472;
      --card-bg: #ffffff;
      --card-subtle: rgba(15, 23, 42, 0.035);
      --border-color: rgba(15, 23, 42, 0.12);
    }}
    * {{ box-sizing: border-box; }}
    [hidden] {{ display: none !important; }}
    html, body {{
      margin: 0;
      padding: 0;
      min-height: 100%;
      background: var(--bg);
      color: var(--fg);
      font: 13.5px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", Roboto, sans-serif;
    }}
    code, pre {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
    }}
    .shell {{
      display: flex;
      min-height: 100vh;
    }}
    /* Sidebar */
    .sidebar {{
      width: 228px;
      flex-shrink: 0;
      border-right: 1px solid var(--border-color);
      background: var(--card-bg);
      padding: 16px 12px;
      display: flex;
      flex-direction: column;
      gap: 6px;
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 6px 8px 14px;
      border-bottom: 1px solid var(--border-color);
      margin-bottom: 6px;
    }}
    .brand-icon {{
      width: 30px;
      height: 30px;
      border-radius: 9px;
      background: linear-gradient(135deg, #2563eb, #6366f1);
      color: #fff;
      display: grid;
      place-items: center;
      font-weight: 700;
      font-size: 13px;
      flex-shrink: 0;
    }}
    .brand-title {{
      font-weight: 700;
      font-size: 14px;
      line-height: 1.2;
    }}
    .brand-sub {{
      font-size: 11px;
      color: var(--muted);
    }}
    .nav-btn {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      width: 100%;
      border: 0;
      background: transparent;
      color: var(--fg);
      padding: 8px 10px;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 13px;
      text-align: left;
      transition: background 0.15s, color 0.15s;
    }}
    .nav-btn:hover {{ background: var(--card-subtle); }}
    .nav-btn.active {{
      background: var(--accent-soft);
      color: var(--accent);
      font-weight: 600;
    }}
    .nav-badge {{
      font-size: 11px;
      padding: 1px 6px;
      border-radius: 999px;
      background: var(--card-subtle);
      color: var(--muted);
    }}
    .nav-btn.active .nav-badge {{
      background: rgba(37, 99, 235, 0.18);
      color: var(--accent);
    }}
    .sidebar-foot {{
      margin-top: auto;
      padding-top: 12px;
      border-top: 1px solid var(--border-color);
      display: flex;
      flex-direction: column;
      gap: 6px;
      font-size: 11.5px;
      color: var(--muted);
    }}
    /* Main area */
    .main {{
      flex: 1;
      min-width: 0;
      display: flex;
      flex-direction: column;
    }}
    .topbar {{
      position: sticky;
      top: 0;
      z-index: 20;
      background: var(--card-bg);
      border-bottom: 1px solid var(--border-color);
      padding: 10px 18px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .topbar-left {{
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
    }}
    .topbar-title {{
      font-size: 15px;
      font-weight: 700;
      white-space: nowrap;
    }}
    .pill {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-size: 11.5px;
      padding: 2px 8px;
      border-radius: 999px;
      border: 1px solid var(--border-color);
      background: var(--card-subtle);
      color: var(--muted);
      white-space: nowrap;
    }}
    .pill.ok {{ background: var(--ok-soft); color: var(--ok); border-color: transparent; }}
    .pill.warn {{ background: var(--warn-soft); color: var(--warn); border-color: transparent; }}
    .pill.danger {{ background: var(--danger-soft); color: var(--danger); border-color: transparent; }}
    .pill.accent {{ background: var(--accent-soft); color: var(--accent); border-color: transparent; }}
    .topbar-actions {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .btn {{
      border: 1px solid var(--border-color);
      background: var(--card-bg);
      color: var(--fg);
      padding: 6px 12px;
      border-radius: var(--radius-sm);
      font-size: 12.5px;
      font-weight: 500;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: background 0.15s, border-color 0.15s, opacity 0.15s;
    }}
    .btn:hover {{ background: var(--card-subtle); }}
    .btn:disabled {{ opacity: 0.55; cursor: not-allowed; }}
    .btn-primary {{
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }}
    .btn-primary:hover {{ background: var(--accent-hover); border-color: var(--accent-hover); }}
    .btn-danger {{
      color: var(--danger);
      border-color: rgba(220, 38, 38, 0.35);
    }}
    .btn-sm {{
      padding: 4px 9px;
      font-size: 11.5px;
    }}
    .content {{
      padding: 18px;
      max-width: 1020px;
      width: 100%;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }}
    /* Responsive narrow aux-pane mode */
    .mobile-tabs {{
      display: none;
      gap: 6px;
      overflow-x: auto;
      padding: 8px 12px;
      background: var(--card-bg);
      border-bottom: 1px solid var(--border-color);
    }}
    .mobile-tabs .nav-btn {{
      width: auto;
      white-space: nowrap;
      padding: 6px 10px;
      font-size: 12px;
    }}
    @media (max-width: 820px) {{
      .sidebar {{ display: none; }}
      .mobile-tabs {{ display: flex; }}
      .content {{ padding: 12px; }}
      .topbar {{ padding: 10px 12px; }}
    }}
    /* Cards & Grids */
    .card {{
      background: var(--card-bg);
      border: 1px solid var(--border-color);
      border-radius: var(--radius);
      padding: 16px;
      box-shadow: var(--shadow);
    }}
    .card-head {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 12px;
    }}
    .card-title {{
      font-size: 14.5px;
      font-weight: 700;
      margin: 0;
    }}
    .card-desc {{
      font-size: 12px;
      color: var(--muted);
      margin: 3px 0 0;
    }}
    .stat-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 10px;
    }}
    .stat-box {{
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      padding: 12px;
      background: var(--card-subtle);
    }}
    .stat-label {{ font-size: 11.5px; color: var(--muted); }}
    .stat-value {{ font-size: 20px; font-weight: 700; margin-top: 2px; }}
    .preset-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 10px;
    }}
    .preset-card {{
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      padding: 12px;
      background: var(--card-subtle);
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .preset-card h4 {{
      margin: 0;
      font-size: 13.5px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
    }}
    .preset-card p {{
      margin: 0;
      font-size: 12px;
      color: var(--muted);
      flex: 1;
    }}
    /* Channels */
    .filter-bar {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }}
    .input, select {{
      border: 1px solid var(--border-color);
      background: var(--bg);
      color: var(--fg);
      border-radius: var(--radius-sm);
      padding: 7px 10px;
      font-size: 13px;
      outline: none;
    }}
    .input:focus, select:focus {{
      border-color: var(--accent);
      box-shadow: 0 0 0 2px var(--accent-soft);
    }}
    .channel-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
      gap: 10px;
    }}
    .channel-card {{
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      padding: 12px;
      background: var(--card-subtle);
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .channel-card.is-disabled {{ opacity: 0.72; }}
    .channel-top {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
    }}
    .channel-name {{
      font-weight: 700;
      font-size: 13.5px;
    }}
    .channel-meta {{
      font-size: 11px;
      color: var(--muted);
      margin-top: 2px;
    }}
    .channel-desc {{
      font-size: 12px;
      color: var(--muted);
      margin: 0;
    }}
    .channel-req {{
      font-size: 11.5px;
      padding: 6px 8px;
      border-radius: 6px;
      background: var(--card-bg);
      border: 1px dashed var(--border-color);
      color: var(--muted);
      word-break: break-word;
    }}
    .channel-inline-fields {{
      border-top: 1px solid var(--border-color);
      padding-top: 8px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    /* Toggle Switch */
    .switch {{
      position: relative;
      display: inline-block;
      width: 38px;
      height: 22px;
      flex-shrink: 0;
    }}
    .switch input {{
      opacity: 0;
      width: 0;
      height: 0;
    }}
    .slider {{
      position: absolute;
      inset: 0;
      cursor: pointer;
      background: rgba(148, 163, 184, 0.4);
      border-radius: 999px;
      transition: background 0.18s;
    }}
    .slider:before {{
      content: "";
      position: absolute;
      width: 16px;
      height: 16px;
      left: 3px;
      top: 3px;
      border-radius: 50%;
      background: #fff;
      transition: transform 0.18s;
      box-shadow: 0 1px 2px rgba(0, 0, 0, 0.25);
    }}
    .switch input:checked + .slider {{
      background: var(--accent);
    }}
    .switch input:checked + .slider:before {{
      transform: translateX(16px);
    }}
    /* Form rows */
    .field-list {{
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .field-row {{
      display: flex;
      flex-direction: column;
      gap: 5px;
      padding: 10px 12px;
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      background: var(--card-subtle);
    }}
    .field-row-inline {{
      flex-direction: row;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}
    .field-label {{
      font-weight: 600;
      font-size: 13px;
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .field-key {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11px;
      color: var(--muted);
      font-weight: 400;
    }}
    .field-help {{
      font-size: 11.5px;
      color: var(--muted);
    }}
    .input-row {{
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .input-row .input, .input-row select {{
      flex: 1;
      min-width: 160px;
    }}
    .chip-row {{
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin-top: 4px;
    }}
    .chip {{
      border: 1px solid var(--border-color);
      background: var(--card-bg);
      color: var(--fg);
      border-radius: 999px;
      padding: 3px 9px;
      font-size: 11.5px;
      cursor: pointer;
    }}
    .chip.active {{
      background: var(--accent-soft);
      color: var(--accent);
      border-color: var(--accent);
      font-weight: 600;
    }}
    .range-wrap {{
      display: flex;
      align-items: center;
      gap: 10px;
    }}
    .range-wrap input[type="range"] {{
      flex: 1;
      accent-color: var(--accent);
    }}
    .code-box {{
      background: var(--bg);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      padding: 10px 12px;
      font-size: 12px;
      overflow-x: auto;
      white-space: pre-wrap;
      word-break: break-all;
      margin: 0;
    }}
    .toast {{
      position: fixed;
      right: 18px;
      bottom: 18px;
      z-index: 60;
      background: #111827;
      color: #f9fafb;
      padding: 10px 14px;
      border-radius: 10px;
      font-size: 12.5px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
      max-width: 360px;
      opacity: 0;
      transform: translateY(8px);
      pointer-events: none;
      transition: opacity 0.2s, transform 0.2s;
    }}
    .toast.show {{
      opacity: 1;
      transform: translateY(0);
    }}
  </style>
</head>
<body>
  <div class="shell">
    <aside class="sidebar" aria-label="设置导航">
      <div class="brand">
        <div class="brand-icon">DS</div>
        <div>
          <div class="brand-title">DevScout</div>
          <div class="brand-sub" id="brand-mode">统一配置中心</div>
        </div>
      </div>
      <button class="nav-btn active" data-tab="overview"><span>概览与预设</span><span class="nav-badge" id="badge-active">-</span></button>
      <button class="nav-btn" data-tab="channels"><span>核心与拓展渠道</span><span class="nav-badge" id="badge-free">-</span></button>
      <button class="nav-btn" data-tab="conditional"><span>条件渠道与凭据</span><span class="nav-badge" id="badge-cond">-</span></button>
      <button class="nav-btn" data-tab="strategy"><span>排序与检索策略</span></button>
      <button class="nav-btn" data-tab="storage"><span>存储与高级设置</span></button>
      <button class="nav-btn" data-tab="diagnostics"><span>诊断与工具</span></button>
      <div class="sidebar-foot">
        <div id="env-path-label">配置文件：加载中…</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button class="btn btn-sm" id="btn-theme" type="button">切换明暗</button>
          <button class="btn btn-sm btn-danger" id="btn-stop-server" type="button" hidden>关闭服务</button>
        </div>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <div class="topbar-left">
          <span class="topbar-title" id="page-title">概览与预设</span>
          <span class="pill accent" id="dirty-pill" hidden>有未保存更改</span>
        </div>
        <div class="topbar-actions">
          <button class="btn btn-sm" id="btn-reload" type="button">刷新状态</button>
          <button class="btn btn-primary" id="btn-save" type="button">保存设置</button>
        </div>
      </header>

      <nav class="mobile-tabs" aria-label="快捷切换">
        <button class="nav-btn active" data-tab="overview">概览</button>
        <button class="nav-btn" data-tab="channels">核心渠道</button>
        <button class="nav-btn" data-tab="conditional">条件渠道</button>
        <button class="nav-btn" data-tab="strategy">排序策略</button>
        <button class="nav-btn" data-tab="storage">存储高级</button>
        <button class="nav-btn" data-tab="diagnostics">诊断</button>
      </nav>

      <main class="content">
        <!-- TAB: Overview -->
        <section id="tab-overview" class="tab-panel">
          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">当前检索配置概览</h2>
                <p class="card-desc">所有修改统一写入全局配置文件，Antigravity、Codex、Claude Code、Gemini CLI 与终端实时共享。</p>
              </div>
              <button class="btn btn-sm" id="btn-copy-env-path" type="button">复制配置路径</button>
            </div>
            <div class="stat-grid" id="overview-stats"></div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">一键场景预设</h2>
                <p class="card-desc">根据你的常见研发检索场景一键切换渠道组合、时间顺序权重与回溯窗口（不会清除已保存的 API 凭据）。</p>
              </div>
            </div>
            <div class="preset-grid" id="preset-grid"></div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">全 Agent 通用打开方式</h2>
                <p class="card-desc">无论是 Antigravity 插件页面，还是 Codex / Claude Code / Cursor / 终端，均可直接打开同一套设置。</p>
              </div>
            </div>
            <pre class="code-box" id="agent-guide-box"></pre>
          </div>
        </section>

        <!-- TAB: Core & Optional Free Channels -->
        <section id="tab-channels" class="tab-panel" hidden>
          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">核心开发者渠道与免费拓展</h2>
                <p class="card-desc">开关任一渠道会自动同步到 INCLUDE_SOURCES / EXCLUDE_SOURCES；本地 CLI 渠道会实时检测 PATH 状态。</p>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button class="btn btn-sm" id="btn-enable-core12" type="button">全开 12 核默认</button>
              </div>
            </div>
            <div class="filter-bar">
              <input class="input" id="channel-search" type="search" placeholder="搜索渠道名称、ID 或分类…" style="flex:1;min-width:180px;" />
              <div class="chip-row" id="channel-filters">
                <button class="chip active" data-filter="all" type="button">全部</button>
                <button class="chip" data-filter="core_dev" type="button">12 核开发默认</button>
                <button class="chip" data-filter="optional_free" type="button">免费拓展 / CLI</button>
                <button class="chip" data-filter="active" type="button">已就绪</button>
                <button class="chip" data-filter="needs_condition" type="button">缺 CLI/条件</button>
              </div>
            </div>
            <div class="channel-grid" id="free-channel-grid"></div>
          </div>
        </section>

        <!-- TAB: Conditional Channels & Credentials -->
        <section id="tab-conditional" class="tab-panel" hidden>
          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">条件驱动搜索渠道（API Key / Token / 本地服务）</h2>
                <p class="card-desc">勾选开启并填写对应凭据或地址即可启用。所有密钥仅存于本地 0600 权限文件，页面仅展示脱敏状态。</p>
              </div>
            </div>
            <div class="channel-grid" id="cond-channel-grid"></div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">全网搜索 API、GitHub 提速与独立 CLI 模型凭据</h2>
                <p class="card-desc">配置 Brave / Exa / Serper / Parallel 或自建 SearXNG 可大幅提升抖音与全网检索召回。</p>
              </div>
            </div>
            <div class="field-list" id="web-llm-fields"></div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">浏览器 Cookie 授权与隐私边界</h2>
                <p class="card-desc">默认严格免登录运行；仅在你主动同意复用本机登录态时才读取指定浏览器 Cookie。</p>
              </div>
            </div>
            <div class="field-list" id="privacy-fields"></div>
          </div>
        </section>

        <!-- TAB: Ranking & Strategy -->
        <section id="tab-strategy" class="tab-panel" hidden>
          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">时间顺序排序与默认检索策略</h2>
                <p class="card-desc">这些设置会成为每次检索的默认行为，命令行显式传入 --days / --time-weight / --quick / --deep 时仍以命令行优先。</p>
              </div>
            </div>
            <div class="field-list" id="strategy-fields"></div>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">热门评论抓取增强</h2>
                <p class="card-desc">为视频与社交平台开启高赞评论采集（写入 INCLUDE_SOURCES）。</p>
              </div>
            </div>
            <div class="field-list" id="comment-flag-list"></div>
          </div>
        </section>

        <!-- TAB: Storage & Advanced -->
        <section id="tab-storage" class="tab-panel" hidden>
          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">报告保存、私有知识库与高级网络</h2>
                <p class="card-desc">配置研究结果落盘路径、本地离线 --corpus 语料目录、SQLite 趋势追踪及代理/SSH 路由。</p>
              </div>
            </div>
            <div class="field-list" id="storage-fields"></div>
          </div>
        </section>

        <!-- TAB: Diagnostics & Tools -->
        <section id="tab-diagnostics" class="tab-panel" hidden>
          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">环境诊断与活跃渠道实测</h2>
                <p class="card-desc">执行安全只读诊断（不读取 Cookie、不消耗付费额度），校验实际可用渠道与本地 CLI。</p>
              </div>
              <button class="btn btn-primary btn-sm" id="btn-run-diag" type="button">运行实时诊断</button>
            </div>
            <pre class="code-box" id="diag-output">点击右上角「运行实时诊断」查看当前环境生效渠道、CLI 检测和配置来源。</pre>
          </div>

          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">配置备份、导入与重置</h2>
                <p class="card-desc">导出仅包含非敏感偏好（自动剥离全部 API Key / Token / Cookie）；重置也会保留已保存的密钥。</p>
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button class="btn" id="btn-export-json" type="button">导出脱敏配置 JSON</button>
              <button class="btn" id="btn-import-json" type="button">导入配置 JSON</button>
              <button class="btn btn-danger" id="btn-reset-defaults" type="button">恢复默认偏好（保留密钥）</button>
              <input type="file" id="import-file-input" accept="application/json" hidden />
            </div>
          </div>
        </section>
      </main>
    </div>
  </div>

  <div class="toast" id="toast" role="status" aria-live="polite"></div>

  <script>
  (function() {{
    const BOOT = {boot_config};
    const TAB_TITLES = {{
      overview: '概览与预设',
      channels: '核心与拓展渠道',
      conditional: '条件渠道与凭据',
      strategy: '排序与检索策略',
      storage: '存储与高级设置',
      diagnostics: '诊断与工具',
    }};

    let snapshot = null;
    let draftChannels = {{}};
    let draftComments = {{}};
    let draftSettings = {{}};
    let clearSecrets = new Set();
    let currentFilter = 'all';
    let currentTab = 'overview';

    function esc(text) {{
      return String(text ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }}

    function showToast(msg) {{
      const el = document.getElementById('toast');
      el.textContent = msg;
      el.classList.add('show');
      clearTimeout(el._timer);
      el._timer = setTimeout(() => el.classList.remove('show'), 2800);
    }}

    function setDirty(flag) {{
      document.getElementById('dirty-pill').hidden = !flag;
    }}

    function hasDraftChanges() {{
      return (
        Object.keys(draftChannels).length > 0 ||
        Object.keys(draftComments).length > 0 ||
        Object.keys(draftSettings).length > 0 ||
        clearSecrets.size > 0
      );
    }}

    function updateDirtyState() {{
      setDirty(hasDraftChanges());
    }}

    async function apiCall(path, method = 'GET', payload = null) {{
      const headers = {{ 'Accept': 'application/json' }};
      if (BOOT.csrf) {{
        headers['x-sidecar-token'] = BOOT.csrf;
        headers['x-settings-token'] = BOOT.csrf;
      }}
      const opts = {{ method, headers }};
      if (payload !== null) {{
        headers['Content-Type'] = 'application/json';
        opts.body = JSON.stringify(payload);
      }}
      const resp = await fetch(path, opts);
      const data = await resp.json().catch(() => ({{}}));
      if (!resp.ok) {{
        throw new Error(data.error || ('HTTP ' + resp.status));
      }}
      return data;
    }}

    function settingByKey(key) {{
      return (snapshot?.settings || []).find(s => s.key === key);
    }}

    function currentSettingValue(key) {{
      if (Object.prototype.hasOwnProperty.call(draftSettings, key)) {{
        return draftSettings[key];
      }}
      const def = settingByKey(key);
      return def ? def.value : '';
    }}

    function currentChannelEnabled(ch) {{
      if (Object.prototype.hasOwnProperty.call(draftChannels, ch.id)) {{
        return draftChannels[ch.id];
      }}
      return ch.enabled;
    }}

    function switchTab(tab) {{
      currentTab = tab;
      document.querySelectorAll('.tab-panel').forEach(el => {{
        el.hidden = el.id !== ('tab-' + tab);
      }});
      document.querySelectorAll('.nav-btn[data-tab]').forEach(btn => {{
        btn.classList.toggle('active', btn.dataset.tab === tab);
      }});
      document.getElementById('page-title').textContent = TAB_TITLES[tab] || tab;
    }}

    function renderOverview() {{
      const s = snapshot.summary;
      const stats = [
        {{ label: '已就绪渠道', value: s.active_channels + ' / ' + s.total_channels }},
        {{ label: '缺前置条件', value: String(s.needs_condition_channels) }},
        {{ label: '时间顺序权重', value: s.time_weight_raw + ' (' + s.time_weight_numeric + ')' }},
        {{ label: '默认窗口 / 深度', value: s.default_days + ' 天 · ' + s.default_depth }},
      ];
      document.getElementById('overview-stats').innerHTML = stats.map(st => `
        <div class="stat-box">
          <div class="stat-label">${{esc(st.label)}}</div>
          <div class="stat-value">${{esc(st.value)}}</div>
        </div>
      `).join('');

      document.getElementById('preset-grid').innerHTML = snapshot.presets.map(p => `
        <div class="preset-card">
          <h4><span>${{esc(p.name)}}</span><span class="pill accent">${{esc(p.badge)}}</span></h4>
          <p>${{esc(p.description)}}</p>
          <button class="btn btn-sm" data-preset="${{esc(p.id)}}" type="button">应用此预设</button>
        </div>
      `).join('');

      document.querySelectorAll('[data-preset]').forEach(btn => {{
        btn.addEventListener('click', async () => {{
          try {{
            btn.disabled = true;
            const res = await apiCall('/api/settings', 'POST', {{ preset: btn.dataset.preset }});
            applySnapshot(res.snapshot);
            showToast('已应用预设：' + btn.dataset.preset);
          }} catch (e) {{
            showToast('应用预设失败：' + e.message);
          }} finally {{
            btn.disabled = false;
          }}
        }});
      }});

      document.getElementById('agent-guide-box').textContent = [
        '# 1. Antigravity 插件页面 / 侧边栏',
        '打开 Customizations → Plugins → DevScout，或点击右侧辅助面板的「DevScout 设置」',
        '',
        '# 2. Codex / Claude Code / Cursor / Gemini CLI / 任意对话 Agent',
        '直接对 Agent 说：「打开 DevScout 设置」或输入 `/devscout settings`',
        '',
        '# 3. 命令行直接打开可视化设置页（浏览器）',
        'python skills/devscout/scripts/devscout.py settings',
        '',
        '# 4. 无头终端 / SSH 环境纯命令行修改配置',
        'python skills/devscout/scripts/devscout.py config show',
        'python skills/devscout/scripts/devscout.py config enable x,perplexity,youtube',
        'python skills/devscout/scripts/devscout.py config set DEVSCOUT_TIME_WEIGHT=strict DEVSCOUT_DEFAULT_DAYS=14',
      ].join('\\n');
    }}

    function statusBadgeHtml(ch, enabled) {{
      if (!enabled) {{
        return '<span class="pill">已关闭</span>';
      }}
      if (ch.conditions_met) {{
        return '<span class="pill ok">已就绪</span>';
      }}
      return '<span class="pill warn">缺前置条件</span>';
    }}

    function renderFreeChannels() {{
      const query = (document.getElementById('channel-search').value || '').trim().toLowerCase();
      const list = snapshot.channels.filter(ch => ch.group !== 'conditional').filter(ch => {{
        const enabled = currentChannelEnabled(ch);
        if (currentFilter === 'core_dev' && ch.group !== 'core_dev') return false;
        if (currentFilter === 'optional_free' && ch.group !== 'optional_free') return false;
        if (currentFilter === 'active' && !(enabled && ch.conditions_met)) return false;
        if (currentFilter === 'needs_condition' && ch.conditions_met) return false;
        if (query) {{
          const hay = (ch.name + ' ' + ch.en_name + ' ' + ch.id + ' ' + ch.category + ' ' + ch.description).toLowerCase();
          if (!hay.includes(query)) return false;
        }}
        return true;
      }});

      const container = document.getElementById('free-channel-grid');
      if (!list.length) {{
        container.innerHTML = '<div class="card-desc">没有匹配的渠道。</div>';
        return;
      }}
      container.innerHTML = list.map(ch => {{
        const enabled = currentChannelEnabled(ch);
        const readyText = ch.conditions_met
          ? ('生效方式：' + (ch.ready_via || []).join(' / '))
          : ('未满足条件：' + (ch.missing_reasons || [ch.requirement_summary]).join('；'));
        const installBtn = (!ch.conditions_met && ch.install_hint)
          ? `<button class="btn btn-sm" data-copy-text="${{esc(ch.install_hint)}}" type="button">复制安装命令</button>`
          : '';
        const credBtn = (ch.credential_keys && ch.credential_keys.length)
          ? `<button class="btn btn-sm" data-jump-tab="conditional" type="button">配置 Key →</button>`
          : '';
        return `
          <div class="channel-card ${{enabled ? '' : 'is-disabled'}}">
            <div class="channel-top">
              <div>
                <div class="channel-name">${{esc(ch.name)}}</div>
                <div class="channel-meta"><code>${{esc(ch.id)}}</code> · ${{esc(ch.category)}}</div>
              </div>
              <label class="switch" title="开启或关闭 ${{esc(ch.name)}}">
                <input type="checkbox" data-channel-toggle="${{esc(ch.id)}}" ${{enabled ? 'checked' : ''}} />
                <span class="slider"></span>
              </label>
            </div>
            <p class="channel-desc">${{esc(ch.description)}}</p>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${{statusBadgeHtml(ch, enabled)}}
              ${{installBtn}}
              ${{credBtn}}
            </div>
            <div class="channel-req">${{esc(readyText)}}</div>
          </div>
        `;
      }}).join('');

      container.querySelectorAll('[data-channel-toggle]').forEach(el => {{
        el.addEventListener('change', () => {{
          draftChannels[el.dataset.channelToggle] = el.checked;
          updateDirtyState();
          renderFreeChannels();
        }});
      }});
      container.querySelectorAll('[data-copy-text]').forEach(btn => {{
        btn.addEventListener('click', async () => {{
          try {{
            await navigator.clipboard.writeText(btn.dataset.copyText);
            showToast('已复制：' + btn.dataset.copyText);
          }} catch {{
            showToast(btn.dataset.copyText);
          }}
        }});
      }});
      container.querySelectorAll('[data-jump-tab]').forEach(btn => {{
        btn.addEventListener('click', () => switchTab(btn.dataset.jumpTab));
      }});
    }}

    function renderSettingInputHtml(def, compact = false) {{
      const key = def.key;
      const val = currentSettingValue(key);
      const sourcePill = def.source === 'process_env'
        ? '<span class="pill warn">环境变量覆盖</span>'
        : (def.source === 'global_env' ? '<span class="pill">已写入 .env</span>' : '');

      if (def.type === 'boolean') {{
        const trueVal = def.true_value || 'true';
        const checked = String(val).toLowerCase() === String(trueVal).toLowerCase() || (trueVal === '1' && String(val).toLowerCase() === 'true');
        return `
          <div class="field-row field-row-inline">
            <div>
              <div class="field-label">${{esc(def.label)}} <span class="field-key">${{esc(key)}}</span> ${{sourcePill}}</div>
              <div class="field-help">${{esc(def.description || '')}}</div>
            </div>
            <label class="switch">
              <input type="checkbox" data-setting-bool="${{esc(key)}}" data-true="${{esc(trueVal)}}" data-false="${{esc(def.false_value || 'false')}}" ${{checked ? 'checked' : ''}} />
              <span class="slider"></span>
            </label>
          </div>
        `;
      }}

      if (def.type === 'secret') {{
        const pendingClear = clearSecrets.has(key);
        const statusHtml = pendingClear
          ? '<span class="pill danger">保存后将清除</span>'
          : (def.has_value ? `<span class="pill ok">已配置 · ${{esc(def.masked)}}</span>` : '<span class="pill">未配置</span>');
        const clearBtn = def.has_value
          ? `<button class="btn btn-sm btn-danger" data-clear-secret="${{esc(key)}}" type="button">${{pendingClear ? '撤销清除' : '清除'}}</button>`
          : '';
        return `
          <div class="field-row" style="${{compact ? 'padding:8px 10px;' : ''}}">
            <div class="field-label">${{esc(def.label)}} <span class="field-key">${{esc(key)}}</span> ${{statusHtml}} ${{sourcePill}}</div>
            <div class="input-row">
              <input class="input" type="password" autocomplete="off" spellcheck="false"
                data-setting-input="${{esc(key)}}"
                value="${{esc(draftSettings[key] || '')}}"
                placeholder="${{esc(def.has_value ? '输入新值以覆盖（留空保持不变）' : (def.placeholder || '粘贴密钥'))}}" />
              <button class="btn btn-sm" data-toggle-vis="${{esc(key)}}" type="button">显隐</button>
              ${{clearBtn}}
            </div>
            ${{compact ? '' : `<div class="field-help">${{esc(def.description || '')}}</div>`}}
          </div>
        `;
      }}

      if (def.type === 'select') {{
        const opts = (def.options || []).map(o =>
          `<option value="${{esc(o.value)}}" ${{String(val) === String(o.value) ? 'selected' : ''}}>${{esc(o.label)}}</option>`
        ).join('');
        return `
          <div class="field-row" style="${{compact ? 'padding:8px 10px;' : ''}}">
            <div class="field-label">${{esc(def.label)}} <span class="field-key">${{esc(key)}}</span> ${{sourcePill}}</div>
            <div class="input-row">
              <select data-setting-input="${{esc(key)}}">${{opts}}</select>
            </div>
            ${{compact ? '' : `<div class="field-help">${{esc(def.description || '')}}</div>`}}
          </div>
        `;
      }}

      if (def.type === 'time_weight') {{
        const presetMap = {{ strict: 0.35, latest: 0.25, balanced: 0.18, legacy: 0.10, evergreen: 0.08 }};
        const numVal = Object.prototype.hasOwnProperty.call(presetMap, String(val).toLowerCase())
          ? presetMap[String(val).toLowerCase()]
          : Math.max(0, Math.min(0.45, parseFloat(val) || 0.25));
        const chips = Object.entries(presetMap).map(([k, v]) => `
          <button class="chip ${{String(val).toLowerCase() === k ? 'active' : ''}}" data-tw-chip="${{k}}" type="button">${{k}} (${{v}})</button>
        `).join('');
        return `
          <div class="field-row">
            <div class="field-label">${{esc(def.label)}} <span class="field-key">${{esc(key)}}</span> <span class="pill accent" id="tw-live-label">${{esc(val || 'latest')}} (${{numVal.toFixed(2)}})</span> ${{sourcePill}}</div>
            <div class="range-wrap">
              <input type="range" min="0" max="0.45" step="0.01" value="${{numVal.toFixed(2)}}" id="tw-slider" />
              <input class="input" style="width:110px;flex:0 0 auto;" data-setting-input="${{esc(key)}}" value="${{esc(val || 'latest')}}" />
            </div>
            <div class="chip-row">${{chips}}</div>
            <div class="field-help">${{esc(def.description || '')}}</div>
          </div>
        `;
      }}

      if (def.type === 'number') {{
        const presetBtns = (def.presets || []).map(n => `
          <button class="chip ${{String(val) === String(n) ? 'active' : ''}}" data-num-preset="${{esc(key)}}" data-val="${{n}}" type="button">${{n}} 天</button>
        `).join('');
        return `
          <div class="field-row" style="${{compact ? 'padding:8px 10px;' : ''}}">
            <div class="field-label">${{esc(def.label)}} <span class="field-key">${{esc(key)}}</span> ${{sourcePill}}</div>
            <div class="input-row">
              <input class="input" type="number" min="${{def.min ?? 0}}" max="${{def.max ?? 3650}}"
                data-setting-input="${{esc(key)}}" value="${{esc(val)}}" />
            </div>
            ${{presetBtns ? `<div class="chip-row">${{presetBtns}}</div>` : ''}}
            ${{compact ? '' : `<div class="field-help">${{esc(def.description || '')}}</div>`}}
          </div>
        `;
      }}

      // Default text field (with optional explicit-disable toggle for DEVSCOUT_MEMORY_DIR)
      const emptyDisableHtml = def.allow_empty_disable
        ? `<button class="btn btn-sm" data-empty-disable="${{esc(key)}}" type="button">设为不落盘保存</button>`
        : '';
      return `
        <div class="field-row" style="${{compact ? 'padding:8px 10px;' : ''}}">
          <div class="field-label">${{esc(def.label)}} <span class="field-key">${{esc(key)}}</span> ${{sourcePill}}</div>
          <div class="input-row">
            <input class="input" type="text" data-setting-input="${{esc(key)}}"
              value="${{esc(val)}}" placeholder="${{esc(def.placeholder || '')}}" />
            ${{emptyDisableHtml}}
          </div>
          ${{compact ? '' : `<div class="field-help">${{esc(def.description || '')}}</div>`}}
        </div>
      `;
    }}

    function bindFieldEvents(root) {{
      root.querySelectorAll('[data-setting-input]').forEach(el => {{
        const handler = () => {{
          const key = el.dataset.settingInput;
          draftSettings[key] = el.value;
          if (clearSecrets.has(key) && el.value) {{
            clearSecrets.delete(key);
          }}
          updateDirtyState();
        }};
        el.addEventListener('input', handler);
        el.addEventListener('change', handler);
      }});
      root.querySelectorAll('[data-setting-bool]').forEach(el => {{
        el.addEventListener('change', () => {{
          const key = el.dataset.settingBool;
          draftSettings[key] = el.checked ? el.dataset.true : el.dataset.false;
          updateDirtyState();
        }});
      }});
      root.querySelectorAll('[data-clear-secret]').forEach(btn => {{
        btn.addEventListener('click', () => {{
          const key = btn.dataset.clearSecret;
          if (clearSecrets.has(key)) clearSecrets.delete(key);
          else clearSecrets.add(key);
          updateDirtyState();
          renderConditionalTab();
        }});
      }});
      root.querySelectorAll('[data-toggle-vis]').forEach(btn => {{
        btn.addEventListener('click', () => {{
          const inp = btn.parentElement.querySelector('input[data-setting-input]');
          if (inp) inp.type = inp.type === 'password' ? 'text' : 'password';
        }});
      }});
      root.querySelectorAll('[data-empty-disable]').forEach(btn => {{
        btn.addEventListener('click', () => {{
          const key = btn.dataset.emptyDisable;
          draftSettings[key] = '';
          const inp = root.querySelector(`[data-setting-input="${{key}}"]`);
          if (inp) inp.value = '';
          updateDirtyState();
          showToast('已标记 ' + key + ' 为禁用落盘保存，点击「保存设置」生效');
        }});
      }});
      root.querySelectorAll('[data-num-preset]').forEach(btn => {{
        btn.addEventListener('click', () => {{
          const key = btn.dataset.numPreset;
          draftSettings[key] = btn.dataset.val;
          updateDirtyState();
          renderStrategyTab();
        }});
      }});
      const twSlider = root.querySelector('#tw-slider');
      if (twSlider) {{
        twSlider.addEventListener('input', () => {{
          const v = Number(twSlider.value).toFixed(2);
          draftSettings['DEVSCOUT_TIME_WEIGHT'] = v;
          const inp = root.querySelector('[data-setting-input="DEVSCOUT_TIME_WEIGHT"]');
          if (inp) inp.value = v;
          const lbl = root.querySelector('#tw-live-label');
          if (lbl) lbl.textContent = v + ' (' + v + ')';
          updateDirtyState();
        }});
      }}
      root.querySelectorAll('[data-tw-chip]').forEach(btn => {{
        btn.addEventListener('click', () => {{
          draftSettings['DEVSCOUT_TIME_WEIGHT'] = btn.dataset.twChip;
          updateDirtyState();
          renderStrategyTab();
        }});
      }});
    }}

    function renderConditionalTab() {{
      const condChannels = snapshot.channels.filter(ch => ch.group === 'conditional');
      const grid = document.getElementById('cond-channel-grid');
      grid.innerHTML = condChannels.map(ch => {{
        const enabled = currentChannelEnabled(ch);
        const linkedKeys = [...(ch.credential_keys || []), ...(ch.extra_keys || [])];
        const fieldsHtml = linkedKeys
          .map(k => settingByKey(k))
          .filter(Boolean)
          .map(def => renderSettingInputHtml(def, true))
          .join('');
        const statusDesc = ch.conditions_met
          ? ('已满足：' + (ch.ready_via || []).join(' / '))
          : (ch.missing_reasons || [ch.requirement_summary]).join('；');
        return `
          <div class="channel-card ${{enabled ? '' : 'is-disabled'}}">
            <div class="channel-top">
              <div>
                <div class="channel-name">${{esc(ch.name)}}</div>
                <div class="channel-meta"><code>${{esc(ch.id)}}</code> · ${{esc(ch.category)}}</div>
              </div>
              <label class="switch">
                <input type="checkbox" data-cond-toggle="${{esc(ch.id)}}" ${{enabled ? 'checked' : ''}} />
                <span class="slider"></span>
              </label>
            </div>
            <p class="channel-desc">${{esc(ch.description)}}</p>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${{statusBadgeHtml(ch, enabled)}}
              <span class="pill">${{esc(ch.requires_opt_in ? '需勾选开启' : '满足条件自动启用')}}</span>
            </div>
            <div class="channel-req">${{esc(statusDesc)}}</div>
            ${{fieldsHtml ? `<details><summary style="cursor:pointer;font-size:12px;font-weight:600;color:var(--accent);">展开配置凭据与参数 (${{linkedKeys.length}})</summary><div class="channel-inline-fields" style="margin-top:8px;">${{fieldsHtml}}</div></details>` : ''}}
          </div>
        `;
      }}).join('');

      grid.querySelectorAll('[data-cond-toggle]').forEach(el => {{
        el.addEventListener('change', () => {{
          draftChannels[el.dataset.condToggle] = el.checked;
          updateDirtyState();
          renderConditionalTab();
        }});
      }});
      bindFieldEvents(grid);

      const webLlm = document.getElementById('web-llm-fields');
      const webLlmDefs = snapshot.settings.filter(s =>
        s.section === 'web' || s.section === 'llm' || s.key === 'GITHUB_TOKEN'
      );
      webLlm.innerHTML = webLlmDefs.map(def => renderSettingInputHtml(def)).join('');
      bindFieldEvents(webLlm);

      const priv = document.getElementById('privacy-fields');
      priv.innerHTML = snapshot.settings.filter(s => s.section === 'privacy').map(def => renderSettingInputHtml(def)).join('');
      bindFieldEvents(priv);
    }}

    function renderStrategyTab() {{
      const root = document.getElementById('strategy-fields');
      root.innerHTML = snapshot.settings.filter(s => s.section === 'strategy').map(def => renderSettingInputHtml(def)).join('');
      bindFieldEvents(root);

      const comments = document.getElementById('comment-flag-list');
      comments.innerHTML = (snapshot.comment_flags || []).map(f => {{
        const checked = Object.prototype.hasOwnProperty.call(draftComments, f.id) ? draftComments[f.id] : f.enabled;
        return `
          <div class="field-row field-row-inline">
            <div>
              <div class="field-label">${{esc(f.label)}} <span class="field-key">${{esc(f.id)}}</span></div>
              <div class="field-help">${{esc(f.description)}}</div>
            </div>
            <label class="switch">
              <input type="checkbox" data-comment-toggle="${{esc(f.id)}}" ${{checked ? 'checked' : ''}} />
              <span class="slider"></span>
            </label>
          </div>
        `;
      }}).join('');
      comments.querySelectorAll('[data-comment-toggle]').forEach(el => {{
        el.addEventListener('change', () => {{
          draftComments[el.dataset.commentToggle] = el.checked;
          updateDirtyState();
        }});
      }});
    }}

    function renderStorageTab() {{
      const root = document.getElementById('storage-fields');
      root.innerHTML = snapshot.settings.filter(s => s.section === 'storage').map(def => renderSettingInputHtml(def)).join('');
      bindFieldEvents(root);
    }}

    function applySnapshot(nextSnapshot) {{
      snapshot = nextSnapshot;
      draftChannels = {{}};
      draftComments = {{}};
      draftSettings = {{}};
      clearSecrets = new Set();
      updateDirtyState();

      const freeCount = snapshot.channels.filter(c => c.group !== 'conditional' && c.enabled && c.conditions_met).length;
      const condCount = snapshot.channels.filter(c => c.group === 'conditional' && c.enabled && c.conditions_met).length;
      document.getElementById('badge-active').textContent = snapshot.summary.active_channels;
      document.getElementById('badge-free').textContent = freeCount;
      document.getElementById('badge-cond').textContent = condCount;
      document.getElementById('env-path-label').textContent = '配置：' + snapshot.config_file;

      renderOverview();
      renderFreeChannels();
      renderConditionalTab();
      renderStrategyTab();
      renderStorageTab();
    }}

    async function loadSettings() {{
      try {{
        const data = await apiCall('/api/settings', 'GET');
        applySnapshot(data);
      }} catch (e) {{
        showToast('加载设置失败：' + e.message);
      }}
    }}

    async function saveAll() {{
      const btn = document.getElementById('btn-save');
      btn.disabled = true;
      try {{
        const payload = {{
          channels: draftChannels,
          comment_flags: draftComments,
          settings: draftSettings,
          clear_secrets: Array.from(clearSecrets),
        }};
        const res = await apiCall('/api/settings', 'POST', payload);
        applySnapshot(res.snapshot);
        showToast('设置已保存到 ' + res.config_file);
      }} catch (e) {{
        showToast('保存失败：' + e.message);
      }} finally {{
        btn.disabled = false;
      }}
    }}

    // Bind navigation & top-level actions
    document.querySelectorAll('.nav-btn[data-tab]').forEach(btn => {{
      btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    }});

    document.getElementById('channel-search').addEventListener('input', () => renderFreeChannels());
    document.querySelectorAll('#channel-filters .chip').forEach(btn => {{
      btn.addEventListener('click', () => {{
        currentFilter = btn.dataset.filter;
        document.querySelectorAll('#channel-filters .chip').forEach(c => c.classList.toggle('active', c === btn));
        renderFreeChannels();
      }});
    }});

    document.getElementById('btn-enable-core12').addEventListener('click', () => {{
      (snapshot?.channels || []).filter(c => c.group === 'core_dev').forEach(c => {{
        draftChannels[c.id] = true;
      }});
      draftSettings['DEVSCOUT_DEV_DEFAULTS'] = '1';
      updateDirtyState();
      renderFreeChannels();
      showToast('已勾选全部 12 核开发渠道，点击「保存设置」生效');
    }});

    document.getElementById('btn-save').addEventListener('click', saveAll);
    document.getElementById('btn-reload').addEventListener('click', async () => {{
      await loadSettings();
      showToast('已刷新配置状态');
    }});

    document.getElementById('btn-copy-env-path').addEventListener('click', async () => {{
      if (!snapshot) return;
      try {{
        await navigator.clipboard.writeText(snapshot.config_file);
        showToast('已复制配置文件路径');
      }} catch {{
        showToast(snapshot.config_file);
      }}
    }});

    document.getElementById('btn-run-diag').addEventListener('click', async () => {{
      const out = document.getElementById('diag-output');
      out.textContent = '正在执行安全只读诊断…';
      try {{
        const res = await apiCall('/api/diagnose', 'POST', {{}});
        if (res.snapshot) applySnapshot(res.snapshot);
        const lines = [
          '配置来源: ' + (res.config_source || '默认'),
          '当前可用渠道 (' + (res.available_sources || []).length + '): ' + (res.available_sources || []).join(', '),
          'X 后端: ' + (res.x_backend || '未配置'),
          '联网搜索 API 后端: ' + (res.native_web_backend || '免密兜底'),
          'ScrapeCreators: ' + (res.has_scrapecreators ? '已配置' : '未配置'),
          'GitHub 提速凭据: ' + (res.has_github ? '已配置' : '公开免密'),
          '本机 CLI 检测: ' + JSON.stringify(res.external_commands || {{}}, null, 2),
        ];
        out.textContent = lines.join('\\n');
        showToast('诊断完成');
      }} catch (e) {{
        out.textContent = '诊断失败：' + e.message;
      }}
    }});

    document.getElementById('btn-export-json').addEventListener('click', async () => {{
      try {{
        const data = await apiCall('/api/export', 'GET');
        const blob = new Blob([JSON.stringify(data, null, 2)], {{ type: 'application/json' }});
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'devscout-settings.json';
        a.click();
        URL.revokeObjectURL(a.href);
        showToast('已导出脱敏配置 JSON');
      }} catch (e) {{
        showToast('导出失败：' + e.message);
      }}
    }});

    document.getElementById('btn-import-json').addEventListener('click', () => {{
      document.getElementById('import-file-input').click();
    }});
    document.getElementById('import-file-input').addEventListener('change', async (ev) => {{
      const file = ev.target.files?.[0];
      if (!file) return;
      try {{
        const parsed = JSON.parse(await file.text());
        const imported = parsed.settings || parsed;
        if (!imported || typeof imported !== 'object') throw new Error('无效的 JSON 格式');
        const res = await apiCall('/api/settings', 'POST', {{ settings: imported }});
        applySnapshot(res.snapshot);
        showToast('已导入配置');
      }} catch (e) {{
        showToast('导入失败：' + e.message);
      }} finally {{
        ev.target.value = '';
      }}
    }});

    document.getElementById('btn-reset-defaults').addEventListener('click', async () => {{
      if (!confirm('确认将渠道与排序策略恢复为开发者默认设置？（已保存的 API Key 与 Token 将完整保留）')) return;
      try {{
        const res = await apiCall('/api/reset', 'POST', {{}});
        applySnapshot(res.snapshot);
        showToast('已恢复开发者默认偏好');
      }} catch (e) {{
        showToast('恢复失败：' + e.message);
      }}
    }});

    document.getElementById('btn-theme').addEventListener('click', () => {{
      const root = document.documentElement;
      const cur = root.getAttribute('data-theme');
      const next = cur === 'dark' ? 'light' : 'dark';
      root.setAttribute('data-theme', next);
    }});

    if (BOOT.isSidecar) {{
      document.getElementById('brand-mode').textContent = 'Antigravity 插件设置';
    }} else {{
      document.getElementById('brand-mode').textContent = '跨 Agent 独立设置页';
      const stopBtn = document.getElementById('btn-stop-server');
      stopBtn.hidden = false;
      stopBtn.addEventListener('click', async () => {{
        try {{
          await apiCall('/api/shutdown', 'POST', {{}});
          showToast('本地设置服务已关闭，可关闭此标签页');
        }} catch {{
          showToast('服务已停止');
        }}
      }});
    }}

    document.addEventListener('keydown', (e) => {{
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {{
        e.preventDefault();
        saveAll();
      }}
    }});

    loadSettings();
  }})();
  </script>
</body>
</html>
"""
