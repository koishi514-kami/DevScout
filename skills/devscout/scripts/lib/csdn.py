"""CSDN developer blog & troubleshooting search (so.csdn.net/api/v3/search).

CSDN hosts a massive volume of Chinese environment-setup tutorials, compiler/SDK
error fixes, and domestic network adaptation guides. Because raw CSDN results
can vary in quality, this module applies three engineering safeguards:
1. Dual-lane server-windowed search (``tm=7`` / ``tm=30`` / ``tm=365``):
   - ``s=new`` (最新发布) to capture the newest version configurations & fixes
   - ``s=0`` (综合高权重) to capture verified high-bookmark / high-like posts
2. Canonical URL cleaning: strips ``ops_request_misc`` / ``utm_*`` tracking
   parameters down to ``https://blog.csdn.net/<author>/article/details/<id>``
   so RRF deduplication works cleanly.
3. Quality & noise filtering: drops VIP-locked thin stubs when substantive text
   is absent, enforces ``SEARCH_RELEVANCE_FLOOR``, and weights bookmarks
   (``collections``) + likes (``digg``) alongside recency.
"""

from __future__ import annotations

import datetime
import html
import re
import time
import urllib.parse
from typing import Any

from . import dates, http, log, signals
from .relevance import token_overlap_relevance

SEARCH_URL = "https://so.csdn.net/api/v3/search"

KEEP_LIMIT = {"quick": 10, "default": 18, "deep": 28}
SEARCH_RELEVANCE_FLOOR = 0.24
REQUEST_DEADLINE_SECONDS = 15.0
SEARCH_BUDGET_SECONDS = 24.0
TEXT_LIMIT = 500

_TAG_RE = re.compile(r"<[^>]*>")
_CANONICAL_BLOG_RE = re.compile(
    r"^https?://blog\.csdn\.net/[^/?#]+/article/details/\d+",
    re.IGNORECASE,
)


def _log(msg: str) -> None:
    log.source_log("CSDN", msg, tty_only=False)


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _clean(value: Any) -> str:
    raw = _TAG_RE.sub("", str(value or ""))
    return " ".join(html.unescape(raw).split())


def _canonical_url(raw_url: str) -> str:
    cleaned = (raw_url or "").strip()
    match = _CANONICAL_BLOG_RE.match(cleaned)
    if match:
        return match.group(0).replace("http://", "https://", 1)
    return cleaned.split("?", 1)[0].split("#", 1)[0]


def _window_tm_param(start: str | None, end: str | None) -> str:
    if not start or not end:
        return "30"
    try:
        s_day = datetime.date.fromisoformat(start)
        e_day = datetime.date.fromisoformat(end)
        today = datetime.datetime.now(datetime.timezone.utc).date()
        # CSDN's tm filter counts back from real today.
        span_from_today = (today - s_day).days
        if span_from_today <= 7 and (e_day >= today - datetime.timedelta(days=1)):
            return "7"
        if span_from_today <= 31:
            return "30"
        if span_from_today <= 365:
            return "365"
    except ValueError:
        pass
    return "0"


def _row_date(row: dict[str, Any]) -> str | None:
    for field in ("create_time_str", "created_at"):
        day = dates.iso_day(str(row.get(field) or ""))
        if day:
            return day
    ms = _int(row.get("create_time"))
    if ms > 1_000_000_000_000:
        return dates.timestamp_to_date(ms / 1000.0)
    if ms > 100_000_000:
        return dates.timestamp_to_date(ms)
    return None


def _local_keep_rank(
    item: dict[str, Any],
    reference_date: str | None,
    *,
    max_days: int = 30,
) -> tuple[float, float]:
    eng = item.get("engagement") or {}
    eng_mix = (
        0.38 * signals.log1p_safe(eng.get("likes", 0))
        + 0.32 * signals.log1p_safe(eng.get("saves", 0))
        + 0.15 * signals.log1p_safe(eng.get("comments", 0))
        + 0.15 * signals.log1p_safe(eng.get("views", 0))
    )
    eng_norm = min(1.0, eng_mix / 7.0)
    rec = dates.tech_recency_score(item.get("date"), max_days=max_days, reference_date=reference_date) / 100.0
    rel = float(item.get("relevance") or 0.0)
    vip_penalty = 0.10 if (item.get("metadata") or {}).get("vip_only") else 0.0
    combined = (0.42 * rel) + (0.38 * rec) + (0.20 * eng_norm) - vip_penalty
    return (combined, rec)


def search_csdn(
    topic: str,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    depth: str = "default",
    search_query: str | None = None,
    deadline: float | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    """Search CSDN technical blogs with dual newest + relevance lanes."""
    query = " ".join((search_query or topic or "").replace('"', " ").split())
    if not query:
        return {"items": []}

    tm = _window_tm_param(from_date, to_date)
    pages_per_lane = 1 if depth == "quick" else (2 if depth == "default" else 3)
    source_deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
    effective_deadline = min(deadline, source_deadline) if deadline is not None else source_deadline
    span_days = dates.window_days(from_date, to_date)
    relevance_target = topic or query

    items_by_url: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for sort_mode in ("new", "0"):
        for page in range(1, pages_per_lane + 1):
            if time.monotonic() >= effective_deadline or (cancel is not None and cancel.is_set()):
                break
            params = {
                "q": query,
                "t": "blog",
                "p": page,
                "s": sort_mode,
                "tm": tm,
            }
            full_url = f"{SEARCH_URL}?{urllib.parse.urlencode(params)}"
            try:
                data = http.request(
                    "GET",
                    full_url,
                    headers={"Referer": "https://so.csdn.net/"},
                    timeout=12,
                    retries=1,
                    deadline_monotonic=min(time.monotonic() + REQUEST_DEADLINE_SECONDS, effective_deadline),
                    cancel=cancel,
                    owned_get=True,
                )
                rows = data.get("result_vos") if isinstance(data, dict) else None
                if not isinstance(rows, list) or not rows:
                    break
            except Exception as exc:
                errors.append(f"s={sort_mode} p{page}: {exc}")
                break

            for row in rows:
                if not isinstance(row, dict):
                    continue
                raw_url = str(row.get("url") or row.get("url_location") or "").strip()
                if not raw_url:
                    continue
                url = _canonical_url(raw_url)
                if not url.startswith("https://blog.csdn.net/"):
                    continue
                day = _row_date(row)
                if not day:
                    continue
                if (from_date and day < from_date) or (to_date and day > to_date):
                    continue

                title = _clean(row.get("title"))
                desc = _clean(row.get("description") or row.get("digest"))
                if not title or len(desc) < 20:
                    continue

                raw_tags = row.get("search_tag") or row.get("tags") or []
                if isinstance(raw_tags, str):
                    tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
                elif isinstance(raw_tags, list):
                    tags = [_clean(t) for t in raw_tags if _clean(t)]
                else:
                    tags = []

                rel = token_overlap_relevance(
                    relevance_target,
                    f"{title} {desc} {' '.join(tags)}",
                    hashtags=tags or None,
                )
                if rel < SEARCH_RELEVANCE_FLOOR:
                    continue

                article_id = str(row.get("articleid") or row.get("id") or url.rsplit("/", 1)[-1])
                vip_only = str(row.get("vip_view_auth") or "") in {"1", "true", "True"}
                engagement = {
                    "likes": _int(row.get("digg") or row.get("diggcount")),
                    "comments": _int(row.get("comment") or row.get("commentcount")),
                    "saves": _int(row.get("collections")),
                    "views": _int(row.get("view") or row.get("viewcount") or row.get("view_num")),
                }
                items_by_url.setdefault(url, {
                    "id": article_id,
                    "url": url,
                    "title": title,
                    "text": desc[:TEXT_LIMIT],
                    "date": day,
                    "author": _clean(row.get("nickname") or row.get("author")),
                    "engagement": engagement,
                    "relevance": round(rel, 3),
                    "why_relevant": f"CSDN tech blog ({'newest' if sort_mode == 'new' else 'top'})",
                    "metadata": {
                        "tags": tags[:8],
                        "hashtags": tags[:8],
                        "vip_only": vip_only,
                    },
                })

    kept = sorted(
        items_by_url.values(),
        key=lambda it: _local_keep_rank(it, to_date, max_days=span_days),
        reverse=True,
    )[: KEEP_LIMIT.get(depth, KEEP_LIMIT["default"])]

    _log(f"search '{query}': kept {len(kept)} articles (from {len(items_by_url)} in-window)")
    result: dict[str, Any] = {"items": kept}
    if errors and not kept:
        result["error"] = "; ".join(errors[:2])
    elif errors:
        result["partial_error"] = "; ".join(errors[:2])
    return result
