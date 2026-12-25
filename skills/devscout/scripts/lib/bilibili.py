"""Bilibili (B站) tutorial video & tech column search for dev research.

Upgrades over the legacy regional stub in ``juejin.py``:
1. Automatic keyless ``buvid3``/``buvid4`` session fingerprint via
   ``api.bilibili.com/x/frontend/finger/spi`` so search calls never fail with
   HTTP 412 Precondition Failed.
2. Dual-sort retrieval for videos:
   - ``order=pubdate`` (最新发布) to surface the freshest tutorials and demos
   - ``order=totalrank`` (综合排序) to capture high-engagement tutorials inside
     the date window
3. Dual content-type retrieval:
   - ``search_type=video`` (B站视频教程 / 源码剖析 / 实战演示)
   - ``search_type=article`` (B站专栏图文技术笔记 / 报错排坑指南)
4. Time-aware + bookmark-weighted local truncation: tutorials on Bilibili earn
   heavy ``favorites`` (收藏) relative to casual entertainment; combining
   recency with favorites/likes/comments keeps brand-new high-value tutorials
   from being truncated behind older high-view videos.
5. Top community comment enrichment via ``/x/v2/reply/main`` (oid=aid, type=1
   for videos; oid=cv_id, type=12 for articles).
"""

from __future__ import annotations

import datetime
import html
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Any

from . import dates, http, log, signals
from .relevance import token_overlap_relevance

SPI_URL = "https://api.bilibili.com/x/frontend/finger/spi"
SEARCH_TYPE_URL = "https://api.bilibili.com/x/web-interface/search/type"
REPLY_URL = "https://api.bilibili.com/x/v2/reply/main"

VIDEO_PAGES = {"quick": 1, "default": 2, "deep": 3}
KEEP_LIMIT = {"quick": 12, "default": 24, "deep": 36}
ENRICH_LIMIT = 4
MAX_COMMENTS = 5
SEARCH_RELEVANCE_FLOOR = 0.22
REQUEST_DEADLINE_SECONDS = 18.0
SEARCH_BUDGET_SECONDS = 28.0
ENRICH_WAIT_SECONDS = 20.0
TEXT_LIMIT = 500

_TAG_STRIP_RE = re.compile(r"<[^>]*>")
_BVID_RE = re.compile(r"^BV[a-zA-Z0-9]+$")

_BUVID_LOCK = threading.Lock()
_CACHED_COOKIE: str | None = None
_CACHED_COOKIE_AT: float = 0.0
_COOKIE_TTL_SECONDS = 1800.0


def _log(msg: str) -> None:
    log.source_log("Bilibili", msg, tty_only=False)


def _clean(value: Any) -> str:
    raw = _TAG_STRIP_RE.sub("", str(value or ""))
    return " ".join(html.unescape(raw).split())


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _epoch(day: str | None, *, end_of_day: bool = False) -> int | None:
    try:
        parsed = datetime.date.fromisoformat(day or "")
    except ValueError:
        return None
    moment = datetime.datetime.combine(
        parsed,
        datetime.time.max if end_of_day else datetime.time.min,
        tzinfo=datetime.timezone.utc,
    )
    return int(moment.timestamp())


def _get_buvid_cookie(deadline: float | None = None, cancel: Any = None) -> str:
    """Fetch and cache an anonymous buvid3/buvid4 cookie pair from Bilibili SPI."""
    global _CACHED_COOKIE, _CACHED_COOKIE_AT
    now = time.monotonic()
    with _BUVID_LOCK:
        if _CACHED_COOKIE and (now - _CACHED_COOKIE_AT) < _COOKIE_TTL_SECONDS:
            return _CACHED_COOKIE

    try:
        end = min(
            now + 8.0,
            deadline if deadline is not None else float("inf"),
        )
        data = http.request(
            "GET",
            SPI_URL,
            headers={"Referer": "https://www.bilibili.com/"},
            timeout=8,
            retries=1,
            deadline_monotonic=end,
            cancel=cancel,
            owned_get=True,
        )
        payload = data.get("data") if isinstance(data, dict) else None
        b3 = str((payload or {}).get("b_3") or "").strip()
        b4 = str((payload or {}).get("b_4") or "").strip()
        if b3:
            cookie = f"buvid3={b3}; buvid4={b4}" if b4 else f"buvid3={b3}"
            with _BUVID_LOCK:
                _CACHED_COOKIE = cookie
                _CACHED_COOKIE_AT = time.monotonic()
            return cookie
    except Exception as exc:
        _log(f"spi fingerprint fetch skipped: {exc}")
    return ""


def _bili_get(
    url: str,
    params: dict[str, Any],
    deadline: float | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    clean_params = {k: v for k, v in params.items() if v is not None}
    full_url = f"{url}?{urllib.parse.urlencode(clean_params)}"
    cookie = _get_buvid_cookie(deadline=deadline, cancel=cancel)
    headers = {"Referer": "https://search.bilibili.com/"}
    if cookie:
        headers["Cookie"] = cookie
    end = min(
        time.monotonic() + REQUEST_DEADLINE_SECONDS,
        deadline if deadline is not None else float("inf"),
    )
    resp = http.request(
        "GET",
        full_url,
        headers=headers,
        timeout=15,
        retries=2,
        deadline_monotonic=end,
        cancel=cancel,
        owned_get=True,
    )
    if not isinstance(resp, dict):
        raise ValueError("expected JSON object from Bilibili API")
    return resp


def _fetch_search_page(
    query: str,
    *,
    search_type: str,
    order: str,
    page: int,
    start: str | None,
    end: str | None,
    deadline: float | None,
    cancel: Any = None,
) -> tuple[list[dict[str, Any]], bool]:
    params: dict[str, Any] = {
        "keyword": query,
        "page": page,
        "page_size": 20,
        "search_type": search_type,
        "order": order,
    }
    if search_type == "video":
        params["pubdate_begin"] = _epoch(start)
        params["pubdate_end"] = _epoch(end, end_of_day=True)
    data = _bili_get(SEARCH_TYPE_URL, params, deadline=deadline, cancel=cancel)
    if data.get("code") != 0:
        raise ValueError(f"Bilibili {search_type}/{order} search failed ({data.get('code')})")
    payload = data.get("data") if isinstance(data.get("data"), dict) else {}
    raw_rows = payload.get("result")
    if not isinstance(raw_rows, list):
        return [], False
    rows = [r for r in raw_rows if isinstance(r, dict)]
    has_more = bool(rows and (payload.get("has_more") or page < _int(payload.get("numPages"))))
    return rows, has_more


def _parse_video_row(
    row: dict[str, Any],
    topic: str,
    start: str | None,
    end: str | None,
    lane: str,
) -> dict[str, Any] | None:
    bvid = str(row.get("bvid") or "").strip()
    if not _BVID_RE.fullmatch(bvid):
        return None
    day = dates.timestamp_to_date(_int(row.get("pubdate") or row.get("senddate")))
    if not day:
        return None
    if (start and day < start) or (end and day > end):
        return None

    title = _clean(row.get("title"))
    desc = _clean(row.get("description"))
    tag_str = _clean(row.get("tag"))
    if not title and not desc:
        return None

    combined_text = " ".join(part for part in (title, desc, tag_str) if part)
    rel = token_overlap_relevance(topic, combined_text)
    if rel < SEARCH_RELEVANCE_FLOOR:
        return None

    tags = [t.strip() for t in tag_str.split(",") if t.strip()][:8]
    duration = _clean(row.get("duration"))
    cate_name = _clean(row.get("typename") or row.get("cate_name"))
    engagement = {
        "likes": _int(row.get("like")),
        "comments": _int(row.get("review") or row.get("reply") or row.get("comment") or row.get("video_review")),
        "views": _int(row.get("play")),
        "favorites": _int(row.get("favorites") or row.get("favorite")),
    }
    snippet_parts = []
    if duration:
        snippet_parts.append(f"[时长 {duration}]")
    if cate_name:
        snippet_parts.append(f"[{cate_name}]")
    if desc:
        snippet_parts.append(desc)
    elif tags:
        snippet_parts.append("标签: " + ", ".join(tags))
    text = " ".join(snippet_parts)[:TEXT_LIMIT]

    return {
        "id": bvid,
        "url": f"https://www.bilibili.com/video/{bvid}",
        "title": title or text[:100],
        "text": text,
        "date": day,
        "author": _clean(row.get("author")),
        "engagement": engagement,
        "relevance": round(rel, 3),
        "why_relevant": f"Bilibili video ({lane})",
        "metadata": {
            "kind": "video",
            "aid": _int(row.get("aid") or row.get("id")),
            "author_id": str(row.get("mid") or ""),
            "tid": str(row.get("typeid") or row.get("tid") or ""),
            "duration": duration,
            "hashtags": tags,
            "lane": lane,
        },
    }


def _parse_article_row(
    row: dict[str, Any],
    topic: str,
    start: str | None,
    end: str | None,
) -> dict[str, Any] | None:
    cv_id = _int(row.get("id"))
    if not cv_id:
        return None
    day = dates.timestamp_to_date(_int(row.get("pub_time") or row.get("pubdate") or row.get("ctime")))
    if not day:
        return None
    if (start and day < start) or (end and day > end):
        return None

    title = _clean(row.get("title"))
    desc = _clean(row.get("desc") or row.get("description"))
    cate = _clean(row.get("category_name"))
    if not title and not desc:
        return None

    rel = token_overlap_relevance(topic, f"{title} {desc} {cate}")
    if rel < SEARCH_RELEVANCE_FLOOR:
        return None

    engagement = {
        "likes": _int(row.get("like")),
        "comments": _int(row.get("reply")),
        "views": _int(row.get("view")),
        "favorites": _int(row.get("favorite") or row.get("favorites")),
    }
    prefix = f"[B站专栏 · {cate}] " if cate else "[B站专栏] "
    text = (prefix + desc)[:TEXT_LIMIT]
    return {
        "id": f"cv{cv_id}",
        "url": f"https://www.bilibili.com/read/cv{cv_id}",
        "title": title or desc[:100],
        "text": text,
        "date": day,
        "author": _clean(row.get("author")),
        "engagement": engagement,
        "relevance": round(rel, 3),
        "why_relevant": "Bilibili tech column (article)",
        "metadata": {
            "kind": "article",
            "cv_id": cv_id,
            "aid": cv_id,
            "reply_type": 12,
            "author_id": str(row.get("mid") or ""),
            "category": cate,
        },
    }


def _local_keep_rank(
    item: dict[str, Any],
    reference_date: str | None,
    *,
    max_days: int = 30,
) -> tuple[float, float]:
    """Time-prioritized hybrid score for keeping the best tutorials before truncation."""
    eng = item.get("engagement") or {}
    eng_mix = sum(
        weight * signals.log1p_safe(eng.get(field, 0))
        for field, weight in signals.ENGAGEMENT_WEIGHTS["bilibili"]
    )
    eng_norm = min(1.0, eng_mix / 10.0)
    rec = dates.tech_recency_score(item.get("date"), max_days=max_days, reference_date=reference_date) / 100.0
    rel = float(item.get("relevance") or 0.0)
    # Time order + relevance lead, with bookmark-heavy engagement breaking ties.
    combined = (0.42 * rel) + (0.38 * rec) + (0.20 * eng_norm)
    return (combined, rec)


def search_bilibili(
    topic: str,
    start: str | None,
    end: str | None,
    *,
    depth: str = "default",
    search_query: str | None = None,
    deadline: float | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    """Search Bilibili videos (newest + top-ranked) and tech articles concurrently."""
    query = " ".join((search_query or topic or "").replace('"', " ").split())
    if not query:
        return {"items": []}

    source_deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
    effective_deadline = min(deadline, source_deadline) if deadline is not None else source_deadline
    max_pages = VIDEO_PAGES.get(depth, VIDEO_PAGES["default"])
    relevance_target = topic or query
    span_days = dates.window_days(start, end)

    # Pre-warm anonymous buvid3/buvid4 cookie once before launching concurrent lanes.
    _get_buvid_cookie(deadline=effective_deadline, cancel=cancel)

    def _run_video_lane(order: str) -> tuple[str, list[dict[str, Any]], list[str]]:
        lane_items: list[dict[str, Any]] = []
        lane_errors: list[str] = []
        for page in range(1, max_pages + 1):
            if time.monotonic() >= effective_deadline or (cancel is not None and cancel.is_set()):
                break
            try:
                rows, more = _fetch_search_page(
                    query,
                    search_type="video",
                    order=order,
                    page=page,
                    start=start,
                    end=end,
                    deadline=effective_deadline,
                    cancel=cancel,
                )
            except Exception as exc:
                lane_errors.append(f"video/{order} p{page}: {exc}")
                break
            for row in rows:
                parsed = _parse_video_row(row, relevance_target, start, end, lane=order)
                if parsed:
                    lane_items.append(parsed)
            if not more:
                break
        return order, lane_items, lane_errors

    def _run_article_lane() -> tuple[str, list[dict[str, Any]], list[str]]:
        if time.monotonic() >= effective_deadline or (cancel is not None and cancel.is_set()):
            return "article", [], []
        try:
            art_rows, _ = _fetch_search_page(
                query,
                search_type="article",
                order="pubdate",
                page=1,
                start=start,
                end=end,
                deadline=effective_deadline,
                cancel=cancel,
            )
            parsed = [
                p for row in art_rows
                if (p := _parse_article_row(row, relevance_target, start, end)) is not None
            ]
            return "article", parsed, []
        except Exception as exc:
            _log(f"article column search skipped: {exc}")
            return "article", [], []

    items_by_url: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    executor = ThreadPoolExecutor(max_workers=3)
    futures = [
        http.submit_with_context(executor, _run_video_lane, "pubdate"),
        http.submit_with_context(executor, _run_video_lane, "totalrank"),
        http.submit_with_context(executor, _run_article_lane),
    ]
    wait_budget = max(1.0, effective_deadline - time.monotonic())
    try:
        for fut in as_completed(futures, timeout=wait_budget):
            try:
                lane_name, lane_items, lane_errors = fut.result()
            except Exception as exc:
                errors.append(str(exc))
                continue
            errors.extend(lane_errors)
            for parsed in lane_items:
                existing = items_by_url.get(parsed["url"])
                if existing is None:
                    items_by_url[parsed["url"]] = parsed
                elif lane_name in ("pubdate", "totalrank"):
                    prev_lane = existing["metadata"].get("lane")
                    if prev_lane and prev_lane != lane_name:
                        existing["metadata"]["lane"] = "pubdate+totalrank"
    except FuturesTimeout:
        _log("concurrent search hit deadline; keeping lanes finished so far")
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    ranked = sorted(
        items_by_url.values(),
        key=lambda it: _local_keep_rank(it, end, max_days=span_days),
        reverse=True,
    )[: KEEP_LIMIT.get(depth, KEEP_LIMIT["default"])]

    _log(f"search '{query}': kept {len(ranked)} items (from {len(items_by_url)} in-window matches)")
    result: dict[str, Any] = {"items": ranked}
    if errors and not ranked:
        result["error"] = "; ".join(errors[:2])
    elif errors:
        result["partial_error"] = "; ".join(errors[:2])
    return result


def _comment_date(created: Any) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(created), datetime.timezone.utc).date().isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def fetch_comments(
    oid: int | str,
    author_id: str = "",
    deadline: float | None = None,
    *,
    reply_type: int = 1,
) -> list[dict[str, Any]]:
    """Fetch top community comments for a Bilibili video (type=1) or article (type=12)."""
    oid_int = _int(oid)
    if not oid_int or (deadline is not None and time.monotonic() >= deadline):
        return []
    try:
        data = _bili_get(
            REPLY_URL,
            {"type": reply_type, "oid": oid_int, "mode": 3, "plat": 1},
            deadline=deadline,
        )
        if data.get("code") != 0:
            return []
        payload = data.get("data") if isinstance(data.get("data"), dict) else {}
        replies = payload.get("replies")
        if not isinstance(replies, list):
            return []
    except Exception as exc:
        _log(f"comments failed for oid={oid_int}: {exc}")
        return []

    comments: list[dict[str, Any]] = []
    for reply in replies:
        if not isinstance(reply, dict):
            continue
        member = reply.get("member") if isinstance(reply.get("member"), dict) else {}
        content = reply.get("content") if isinstance(reply.get("content"), dict) else {}
        text = _clean(content.get("message"))
        if not text:
            continue
        if author_id and str(member.get("mid") or "") == author_id:
            continue
        comments.append({
            "author": _clean(member.get("uname")),
            "text": text[:300],
            "likes": _int(reply.get("like")),
            "date": _comment_date(reply.get("ctime")),
        })
    comments.sort(key=lambda c: c["likes"], reverse=True)
    return comments[:MAX_COMMENTS]


def enrich_source_items(
    items: list[Any],
    top_k: int = ENRICH_LIMIT,
    deadline: float | None = None,
) -> list[Any]:
    """Attach top comments to the top-ranked Bilibili videos/articles."""
    from .normalize import _remap_comments

    targets = [
        item for item in items
        if getattr(item, "source", None) == "bilibili"
        and not (item.metadata or {}).get("top_comments")
        and (item.engagement or {}).get("comments")
    ][:top_k]
    if not targets:
        return items

    wait_budget = ENRICH_WAIT_SECONDS
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _log("comment enrichment skipped: no time left")
            return items
        wait_budget = min(wait_budget, remaining)

    executor = ThreadPoolExecutor(max_workers=len(targets))
    futures = {}
    for item in targets:
        meta = item.metadata or {}
        oid = meta.get("aid") or meta.get("cv_id")
        reply_type = int(meta.get("reply_type") or 1)
        author_id = str(meta.get("author_id") or "")
        futures[
            http.submit_with_context(
                executor,
                fetch_comments,
                oid,
                author_id,
                deadline,
                reply_type=reply_type,
            )
        ] = item
    try:
        for future in as_completed(futures, timeout=wait_budget):
            item = futures[future]
            item.metadata["top_comments"] = _remap_comments(
                future.result(),
                score_keys=("likes",),
                excerpt_keys=("text", "excerpt"),
            )
    except FuturesTimeout:
        _log("comment enrichment hit its time limit; keeping arrived comments")
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    attached = sum(1 for item in targets if item.metadata.get("top_comments"))
    _log(f"attached comments to {attached} of {len(targets)} items")
    return items
