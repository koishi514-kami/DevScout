"""SegmentFault (思否 segmentfault.com) Chinese developer articles & Q&A search.

Parses SegmentFault's SSR search listing (``https://segmentfault.com/search``)
with linear, bounded regexes:
- Extracts ``/a/<id>`` technical columns and ``/q/<id>`` developer Q&A items
- Filters strictly to ``[from_date, to_date]``
- Ranks by time recency + token-overlap relevance + upvotes
"""

from __future__ import annotations

import datetime
import html
import re
import time
import urllib.parse
import urllib.request
from typing import Any

from . import dates, http, log, signals
from .relevance import token_overlap_relevance

SEARCH_URL = "https://segmentfault.com/search"

PAGES_BY_DEPTH = {"quick": 1, "default": 2, "deep": 3}
KEEP_LIMIT = {"quick": 8, "default": 16, "deep": 24}
SEARCH_RELEVANCE_FLOOR = 0.22
SEARCH_BUDGET_SECONDS = 20.0
TEXT_LIMIT = 500

_ITEM_BLOCK_RE = re.compile(
    r'<li class="[^"]*list-group-item[^"]*">(.*?)</li>',
    re.DOTALL | re.IGNORECASE,
)
_LINK_TITLE_RE = re.compile(
    r'<a href="(?P<href>/(?:a|q)/\d+)"[^>]*>\s*<h5[^>]*>(?P<title>.*?)</h5>\s*</a>',
    re.DOTALL | re.IGNORECASE,
)
_EXCERPT_RE = re.compile(
    r'<div class="[^"]*text-truncate-1[^"]*">(?P<excerpt>.*?)</div>',
    re.DOTALL | re.IGNORECASE,
)
_DATE_SPAN_RE = re.compile(r"<span>(\d{4}-\d{2}-\d{2})</span>")
_CN_MD_DATE_RE = re.compile(r"<span>(\d{1,2})\s*月\s*(\d{1,2})\s*日</span>")
_MD_DATE_RE = re.compile(r"<span>(\d{2})-(\d{2})</span>")
_REL_DAYS_RE = re.compile(r"<span>(\d+)\s*天前</span>")
_REL_YESTERDAY_RE = re.compile(r"<span>(昨天|前天)</span>")
_REL_HOURS_RE = re.compile(r"<span>(\d+)\s*(?:小时|分钟)前</span>|<span>(?:刚刚|今天)</span>")
_AUTHOR_RE = re.compile(r'<a[^>]+href="/u/[^"]+"[^>]*>(?P<author>.*?)</a>', re.DOTALL | re.IGNORECASE)
_CN_MODIFIER_STRIP_RE = re.compile(r"(?:教程|实战|指南|踩坑|避坑|最新|推荐|入门|方案|排查|总结|分享)")
_LIKE_RE = re.compile(
    r'fa-thumbs-up[^>]*></i>\s*<span[^>]*>(\d+)</span>',
    re.DOTALL | re.IGNORECASE,
)
_TAG_STRIP_RE = re.compile(r"<[^>]*>")

_PC_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _log(msg: str) -> None:
    log.source_log("SegmentFault", msg, tty_only=False)


def _clean(raw: Any) -> str:
    return " ".join(html.unescape(_TAG_STRIP_RE.sub("", str(raw or ""))).split())


def _parse_block_date(block: str, reference_date: str | None = None) -> str | None:
    m_iso = _DATE_SPAN_RE.search(block)
    if m_iso:
        return dates.iso_day(m_iso.group(1))
    try:
        today = datetime.date.fromisoformat(reference_date[:10]) if reference_date else datetime.datetime.now(datetime.timezone.utc).date()
    except ValueError:
        today = datetime.datetime.now(datetime.timezone.utc).date()
    m_days = _REL_DAYS_RE.search(block)
    if m_days:
        return (today - datetime.timedelta(days=int(m_days.group(1)))).isoformat()
    m_yest = _REL_YESTERDAY_RE.search(block)
    if m_yest:
        delta = 1 if m_yest.group(1) == "昨天" else 2
        return (today - datetime.timedelta(days=delta)).isoformat()
    if _REL_HOURS_RE.search(block):
        return today.isoformat()
    m_cn_md = _CN_MD_DATE_RE.search(block) or _MD_DATE_RE.search(block)
    if m_cn_md:
        try:
            month, day_num = int(m_cn_md.group(1)), int(m_cn_md.group(2))
            candidate = datetime.date(today.year, month, day_num)
            if candidate > today + datetime.timedelta(days=1):
                candidate = datetime.date(today.year - 1, month, day_num)
            return candidate.isoformat()
        except ValueError:
            return None
    return None


def _local_keep_rank(
    item: dict[str, Any],
    reference_date: str | None,
    *,
    max_days: int = 30,
) -> tuple[float, float]:
    likes = int((item.get("engagement") or {}).get("likes") or 0)
    eng_norm = min(1.0, signals.log1p_safe(likes) / 4.5)
    rec = dates.tech_recency_score(item.get("date"), max_days=max_days, reference_date=reference_date) / 100.0
    rel = float(item.get("relevance") or 0.0)
    return ((0.44 * rel) + (0.40 * rec) + (0.16 * eng_norm), rec)


def search_segmentfault(
    topic: str,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    depth: str = "default",
    search_query: str | None = None,
    deadline: float | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    """Search SegmentFault developer articles and Q&A threads."""
    query = " ".join((search_query or topic or "").replace('"', " ").split())
    if not query:
        return {"items": []}

    max_pages = PAGES_BY_DEPTH.get(depth, PAGES_BY_DEPTH["default"])
    source_deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
    effective_deadline = min(deadline, source_deadline) if deadline is not None else source_deadline
    span_days = dates.window_days(from_date, to_date)
    relevance_target = topic or query

    items_by_url: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    def _sweep(q_str: str, pages: int) -> None:
        for page in range(1, pages + 1):
            if time.monotonic() >= effective_deadline or (cancel is not None and cancel.is_set()):
                break
            full_url = f"{SEARCH_URL}?{urllib.parse.urlencode({'q': q_str, 'page': page})}"
            req = urllib.request.Request(
                full_url,
                headers={"User-Agent": _PC_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            )
            try:
                with http.open_request(req, timeout=min(12.0, max(2.0, effective_deadline - time.monotonic()))) as resp:
                    body = resp.read(1024 * 1024).decode("utf-8", errors="replace")
            except Exception as exc:
                errors.append(f"p{page}: {exc}")
                break

            blocks = _ITEM_BLOCK_RE.findall(body)
            if not blocks:
                break

            for block in blocks:
                m_lt = _LINK_TITLE_RE.search(block)
                if not m_lt:
                    continue
                href = m_lt.group("href").strip()
                url = f"https://segmentfault.com{href}"
                day = _parse_block_date(block, reference_date=to_date)
                if not day:
                    continue
                if (from_date and day < from_date) or (to_date and day > to_date):
                    continue

                title = _clean(m_lt.group("title"))
                m_ex = _EXCERPT_RE.search(block)
                excerpt = _clean(m_ex.group("excerpt")) if m_ex else ""
                if not title:
                    continue

                rel = token_overlap_relevance(relevance_target, f"{title} {excerpt}")
                if rel < SEARCH_RELEVANCE_FLOOR:
                    continue

                m_like = _LIKE_RE.search(block)
                likes = int(m_like.group(1)) if m_like else 0
                m_author = _AUTHOR_RE.search(block)
                author = _clean(m_author.group("author")) if m_author else ""
                kind = "Q&A" if href.startswith("/q/") else "article"
                item_id = href.strip("/").replace("/", "-")

                items_by_url.setdefault(url, {
                    "id": item_id,
                    "url": url,
                    "title": title,
                    "text": excerpt[:TEXT_LIMIT],
                    "date": day,
                    "author": author,
                    "engagement": {"likes": likes, "comments": 0, "views": 0},
                    "relevance": round(rel, 3),
                    "why_relevant": f"SegmentFault {kind}",
                    "metadata": {"kind": kind},
                })

    _sweep(query, max_pages)

    # Recall fallback: strip generic Chinese intent words (e.g. "Python 教程" -> "Python").
    if not items_by_url and time.monotonic() < effective_deadline and not (cancel is not None and cancel.is_set()):
        stripped = " ".join(_CN_MODIFIER_STRIP_RE.sub(" ", query).split())
        if stripped and stripped != query:
            _sweep(stripped, 1)

    kept = sorted(
        items_by_url.values(),
        key=lambda it: _local_keep_rank(it, to_date, max_days=span_days),
        reverse=True,
    )[: KEEP_LIMIT.get(depth, KEEP_LIMIT["default"])]

    _log(f"search '{query}': kept {len(kept)} items (from {len(items_by_url)} in-window)")
    result: dict[str, Any] = {"items": kept}
    if errors and not kept:
        result["error"] = "; ".join(errors[:2])
    elif errors:
        result["partial_error"] = "; ".join(errors[:2])
    return result
