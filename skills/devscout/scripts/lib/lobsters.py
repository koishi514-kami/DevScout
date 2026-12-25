"""Lobste.rs (lobste.rs) high-signal software engineering community source.

Lobste.rs is an invite-only software engineering link-aggregation & architecture
discussion site with near-zero marketing noise. It exposes clean keyless JSON
feeds:
- ``https://lobste.rs/t/<tag>.json`` (per-tag newest stories, 25/page)
- ``https://lobste.rs/newest.json`` & ``https://lobste.rs/hottest.json``
- ``https://lobste.rs/s/<short_id>.json`` (story detail with comments)

This module maps technical keywords in the topic to Lobste.rs tags (e.g. ``ai``,
``rust``, ``go``, ``python``, ``javascript``, ``web``, ``devops``, ``databases``,
``security``, ``gamedev``, ``linux``, ``programming``), sweeps matching tag feeds
plus hottest/newest within the time budget, filters by ``[from_date, to_date]``
and ``token_overlap_relevance``, and enriches top matches with community comments.
"""

from __future__ import annotations

import html
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from . import dates, http, log, signals
from .relevance import token_overlap_relevance

BASE_URL = "https://lobste.rs"
KEEP_LIMIT = {"quick": 6, "default": 12, "deep": 18}
ENRICH_LIMIT = 3
SEARCH_RELEVANCE_FLOOR = 0.22
SEARCH_BUDGET_SECONDS = 18.0
TEXT_LIMIT = 500

_TAG_ALIASES: dict[str, str] = {
    "ai": "ai",
    "llm": "ai",
    "ml": "ai",
    "claude": "ai",
    "gpt": "ai",
    "mcp": "ai",
    "agent": "ai",
    "agents": "ai",
    "openai": "ai",
    "gemini": "ai",
    "rust": "rust",
    "cargo": "rust",
    "go": "go",
    "golang": "go",
    "python": "python",
    "uv": "python",
    "pytest": "python",
    "javascript": "javascript",
    "typescript": "javascript",
    "node": "javascript",
    "nodejs": "javascript",
    "react": "web",
    "nextjs": "web",
    "css": "css",
    "html": "web",
    "web": "web",
    "wasm": "wasm",
    "webgpu": "graphics",
    "shader": "graphics",
    "shaders": "graphics",
    "graphics": "graphics",
    "godot": "games",
    "unity": "games",
    "unreal": "games",
    "gamedev": "games",
    "game": "games",
    "linux": "linux",
    "docker": "devops",
    "kubernetes": "devops",
    "k8s": "devops",
    "devops": "devops",
    "postgres": "databases",
    "postgresql": "databases",
    "sqlite": "databases",
    "redis": "databases",
    "database": "databases",
    "sql": "databases",
    "security": "security",
    "auth": "security",
    "git": "vcs",
    "github": "vcs",
    "c": "c",
    "cpp": "c++",
    "c++": "c++",
    "zig": "zig",
    "elixir": "elixir",
    "ruby": "ruby",
    "java": "java",
    "kotlin": "kotlin",
    "swift": "swift",
    "ios": "ios",
    "android": "android",
    "performance": "performance",
    "compiler": "compilers",
    "distributed": "distributed",
    "api": "api",
    "cli": "commandline",
    "terminal": "commandline",
    "fastapi": "python",
    "django": "python",
    "pytorch": "ai",
    "langchain": "ai",
    "langgraph": "ai",
    "tokio": "rust",
    "svelte": "web",
    "vue": "web",
    "tailwind": "css",
    "bun": "javascript",
    "deno": "javascript",
    "vulkan": "graphics",
    "opengl": "graphics",
    "cuda": "graphics",
    "blender": "graphics",
    "webassembly": "wasm",
    "rag": "ai",
}

_CN_TAG_ALIASES: tuple[tuple[str, str], ...] = (
    ("着色器", "graphics"),
    ("渲染", "graphics"),
    ("光影", "graphics"),
    ("游戏", "games"),
    ("大模型", "ai"),
    ("智能体", "ai"),
    ("数据库", "databases"),
    ("前端", "web"),
    ("性能", "performance"),
    ("安全", "security"),
    ("容器", "devops"),
    ("分布式", "distributed"),
    ("编译器", "compilers"),
    ("内核", "linux"),
)

_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def _log(msg: str) -> None:
    log.source_log("Lobsters", msg, tty_only=False)


def _clean(raw: Any) -> str:
    return " ".join(html.unescape(_TAG_STRIP_RE.sub(" ", str(raw or ""))).split())


def _infer_lobsters_tags(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9+#-]+", (text or "").lower())
    tags: list[str] = []
    for tok in tokens:
        mapped = _TAG_ALIASES.get(tok)
        if mapped and mapped not in tags:
            tags.append(mapped)
        if len(tags) >= 3:
            break
    if len(tags) < 3:
        for cn_kw, mapped in _CN_TAG_ALIASES:
            if cn_kw in (text or "") and mapped not in tags:
                tags.append(mapped)
            if len(tags) >= 3:
                break
    return tags


def _fetch_feed(path: str, deadline: float, cancel: Any = None) -> list[dict[str, Any]]:
    if cancel is not None and cancel.is_set():
        return []
    remaining = deadline - time.monotonic()
    if remaining <= 0.5:
        return []
    data = http.request(
        "GET",
        f"{BASE_URL}{path}",
        timeout=min(10.0, remaining),
        retries=1,
        deadline_monotonic=deadline,
        cancel=cancel,
        owned_get=True,
    )
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


def _fetch_story_comments(
    short_id: str,
    story_url: str,
    story_author: str,
    deadline: float | None = None,
) -> list[dict[str, Any]]:
    if not short_id or (deadline is not None and time.monotonic() >= deadline):
        return []
    timeout = 8.0 if deadline is None else min(8.0, max(1.5, deadline - time.monotonic()))
    detail = http.request(
        "GET",
        f"{BASE_URL}/s/{short_id}.json",
        timeout=timeout,
        retries=1,
        deadline_monotonic=deadline,
        owned_get=True,
    )
    raw_comments = detail.get("comments") if isinstance(detail, dict) else None
    if not isinstance(raw_comments, list):
        return []
    parsed_c: list[dict[str, Any]] = []
    for c in raw_comments:
        if not isinstance(c, dict) or c.get("is_deleted") or c.get("is_moderated"):
            continue
        c_text = _clean(c.get("comment_plain") or c.get("comment"))
        if not c_text:
            continue
        c_user = c.get("commenting_user")
        c_author = c_user.get("username", "") if isinstance(c_user, dict) else str(c_user or "")
        if c_author and story_author and c_author == story_author:
            continue
        parsed_c.append({
            "author": c_author,
            "excerpt": c_text[:280],
            "score": max(0, int(c.get("score") or 0)),
            "url": str(c.get("url") or f"{story_url}#c_{c.get('short_id', '')}"),
        })
    parsed_c.sort(key=lambda x: x["score"], reverse=True)
    return parsed_c[:3]


def search_lobsters(
    topic: str,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    depth: str = "default",
    search_query: str | None = None,
    deadline: float | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    """Sweep relevant Lobste.rs tag JSON feeds and filter by topic & window."""
    query = " ".join((search_query or topic or "").replace('"', " ").split())
    if not query:
        return {"items": []}

    source_deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
    effective_deadline = min(deadline, source_deadline) if deadline is not None else source_deadline
    span_days = dates.window_days(from_date, to_date)
    tags = _infer_lobsters_tags(f"{topic} {query}")
    paths = [f"/t/{tag}.json" for tag in tags]
    if depth != "quick":
        for tag in tags[:2]:
            paths.append(f"/t/{tag}/page/2.json")
    if depth == "deep" and tags:
        paths.append(f"/t/{tags[0]}/page/3.json")
    paths.extend(["/hottest.json", "/newest.json"])
    paths = list(dict.fromkeys(paths))[:7]

    raw_by_id: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=min(4, len(paths))) as pool:
        futs = {http.submit_with_context(pool, _fetch_feed, p, effective_deadline, cancel): p for p in paths}
        for fut in as_completed(futs):
            try:
                for row in fut.result():
                    sid = str(row.get("short_id") or "").strip()
                    if sid:
                        raw_by_id.setdefault(sid, row)
            except Exception as exc:
                errors.append(f"{futs[fut]}: {exc}")

    relevance_target = query or topic
    ascii_tokens = re.findall(r"[A-Za-z0-9_.+#-]{2,}", f"{query} {topic}")
    if any("\u4e00" <= ch <= "\u9fff" for ch in relevance_target):
        if not ascii_tokens:
            return {"items": []}
        relevance_target = " ".join(dict.fromkeys(ascii_tokens))

    candidates: list[dict[str, Any]] = []
    for sid, row in raw_by_id.items():
        day = dates.iso_day(str(row.get("created_at") or ""))
        if not day:
            continue
        if (from_date and day < from_date) or (to_date and day > to_date):
            continue

        title = _clean(row.get("title"))
        desc = _clean(row.get("description_plain") or row.get("description"))
        story_tags = [str(t).strip() for t in (row.get("tags") or []) if str(t).strip()]
        if not title:
            continue

        rel = token_overlap_relevance(
            relevance_target,
            f"{title} {desc} {' '.join(story_tags)}",
            hashtags=story_tags or None,
        )
        if rel < SEARCH_RELEVANCE_FLOOR:
            continue

        score = max(0, int(row.get("score") or 0))
        comments_count = max(0, int(row.get("comment_count") or 0))
        comments_url = str(row.get("comments_url") or f"{BASE_URL}/s/{sid}")
        ext_url = str(row.get("url") or "").strip() or comments_url
        submitter = row.get("submitter_user")
        if isinstance(submitter, dict):
            author = str(submitter.get("username") or "")
        else:
            author = str(submitter or "")

        snippet_parts = []
        if story_tags:
            snippet_parts.append("[" + ", ".join(story_tags[:5]) + "]")
        if desc:
            snippet_parts.append(desc)
        elif ext_url != comments_url:
            snippet_parts.append(f"讨论串: {comments_url}")

        candidates.append({
            "id": sid,
            "url": comments_url,
            "title": title,
            "text": " ".join(snippet_parts)[:TEXT_LIMIT],
            "date": day,
            "author": author,
            "engagement": {
                "points": score,
                "comments": comments_count,
            },
            "relevance": round(rel, 3),
            "why_relevant": "Lobste.rs engineering story",
            "metadata": {
                "short_id": sid,
                "external_url": ext_url,
                "tags": story_tags,
                "hashtags": story_tags,
            },
        })

    def _rank(it: dict[str, Any]) -> tuple[float, float]:
        eng = it["engagement"]
        eng_norm = min(
            1.0,
            (0.55 * signals.log1p_safe(eng["points"]) + 0.45 * signals.log1p_safe(eng["comments"])) / 5.0,
        )
        rec = dates.tech_recency_score(it["date"], max_days=span_days, reference_date=to_date) / 100.0
        return ((0.44 * it["relevance"]) + (0.38 * rec) + (0.18 * eng_norm), rec)

    candidates.sort(key=_rank, reverse=True)
    kept = candidates[: KEEP_LIMIT.get(depth, KEEP_LIMIT["default"])]

    # Enrich top commented Lobste.rs threads with top community comments.
    comment_targets = [it for it in kept if it["engagement"]["comments"] > 0][:ENRICH_LIMIT]
    for it in comment_targets:
        if time.monotonic() >= effective_deadline or (cancel is not None and cancel.is_set()):
            break
        try:
            parsed_c = _fetch_story_comments(it["id"], it["url"], it["author"], effective_deadline)
            if parsed_c:
                it["metadata"]["top_comments"] = parsed_c
        except Exception:
            pass

    _log(f"search '{query}': kept {len(kept)} stories (tags={tags or ['general']})")
    result: dict[str, Any] = {"items": kept}
    if errors and not kept and len(errors) == len(paths):
        result["error"] = "; ".join(errors[:2])
    return result


def enrich_source_items(
    items: list[Any],
    top_k: int = ENRICH_LIMIT,
    deadline: float | None = None,
) -> list[Any]:
    """Idempotently attach top community comments to ranked Lobste.rs SourceItems."""
    from .normalize import _remap_comments

    targets = [
        item for item in items
        if getattr(item, "source", None) == "lobsters"
        and not (item.metadata or {}).get("top_comments")
        and (item.engagement or {}).get("comments")
    ][:top_k]
    if not targets:
        return items

    attached = 0
    for item in targets:
        if deadline is not None and (deadline - time.monotonic()) <= 1.0:
            break
        sid = str((item.metadata or {}).get("short_id") or item.item_id)
        if not sid:
            continue
        try:
            comments = _fetch_story_comments(sid, item.url or "", item.author or "", deadline)
            if comments:
                item.metadata["top_comments"] = _remap_comments(
                    comments,
                    score_keys=("score",),
                    excerpt_keys=("excerpt", "text"),
                )
                attached += 1
        except Exception as exc:
            _log(f"comment enrichment failed for {sid}: {exc}")
    _log(f"finalized comments for {attached} of {len(targets)} items")
    return items
