"""Stack Overflow mature-solution & troubleshooting search via Stack Exchange API v2.3.

Uses the official keyless REST API (``api.stackexchange.com/2.3``):
1. Dual-sort retrieval inside ``[from_date, to_date]``:
   - ``sort=creation`` (最新提问 / 新版本报错与迁移问题)
   - ``sort=votes`` (高票问答 / 已验证成熟解决方案)
2. Explicit mature-solution markers:
   - Questions with ``accepted_answer_id`` or ``is_answered=True`` and positive
     score receive ``has_accepted_answer`` / ``is_mature_solution`` metadata so
     final ranking boosts verified fixes over unanswered complaints.
3. Batched top-answer enrichment:
   - Fetches top/accepted answer bodies for the highest-ranked answered
     questions in a single batched ``/questions/{ids}/answers`` request.
"""

from __future__ import annotations

import datetime
import gzip
import html
import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any

from . import dates, http, log, signals
from .relevance import token_overlap_relevance

SEARCH_URL = "https://api.stackexchange.com/2.3/search/advanced"
ANSWERS_URL_TMPL = "https://api.stackexchange.com/2.3/questions/{ids}/answers"

PAGE_SIZE = {"quick": 12, "default": 20, "deep": 30}
KEEP_LIMIT = {"quick": 10, "default": 20, "deep": 30}
ENRICH_LIMIT = 5
SEARCH_RELEVANCE_FLOOR = 0.20
SEARCH_BUDGET_SECONDS = 25.0
TEXT_LIMIT = 500

_TAG_RE = re.compile(r"<[^>]+>")
_CODE_BLOCK_RE = re.compile(r"<pre><code>(.*?)</code></pre>", re.DOTALL | re.IGNORECASE)


def _log(msg: str) -> None:
    log.source_log("StackOverflow", msg, tty_only=False)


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


def _clean_html(raw: Any) -> str:
    text = str(raw or "")
    # Preserve inline code readability before stripping HTML tags.
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", text, flags=re.DOTALL | re.IGNORECASE)
    text = _TAG_RE.sub(" ", text)
    return " ".join(html.unescape(text).split())


def _se_get(url: str, params: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
    clean_params = {k: v for k, v in params.items() if v is not None}
    full_url = f"{url}?{urllib.parse.urlencode(clean_params)}"
    req = urllib.request.Request(
        full_url,
        headers={
            "User-Agent": "devscout/1.0 (developer research skill)",
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        },
    )
    with http.open_request(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024)
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError("unexpected StackExchange response shape")
    if data.get("error_id"):
        raise ValueError(f"StackExchange error {data.get('error_id')}: {data.get('error_message')}")
    return data


def _local_keep_rank(
    item: dict[str, Any],
    reference_date: str | None,
    *,
    max_days: int = 30,
) -> tuple[float, float]:
    eng = item.get("engagement") or {}
    meta = item.get("metadata") or {}
    eng_mix = (
        0.45 * signals.log1p_safe(max(0, eng.get("score", 0)))
        + 0.35 * signals.log1p_safe(eng.get("answers", 0))
        + 0.20 * signals.log1p_safe(eng.get("views", 0))
    )
    eng_norm = min(1.0, eng_mix / 7.5)
    rec = dates.tech_recency_score(item.get("date"), max_days=max_days, reference_date=reference_date) / 100.0
    rel = float(item.get("relevance") or 0.0)
    solution_boost = 0.14 if meta.get("has_accepted_answer") else (0.07 if meta.get("is_answered") else 0.0)
    combined = (0.40 * rel) + (0.36 * rec) + (0.24 * eng_norm) + solution_boost
    return (combined, rec)


_GENERIC_SO_WORDS = frozenset({
    "tutorial", "tutorials", "guide", "guides", "best", "practice", "practices",
    "solution", "solutions", "pitfalls", "pitfall", "how", "to", "latest",
    "new", "tips", "tricks", "example", "examples", "vs", "versus",
})

_LOW_SPECIFICITY_FALLBACK_WORDS = frozenset({
    "ai", "auto", "fix", "issue", "issues", "error", "errors", "problem",
    "problems", "help", "using", "with", "for", "and", "the", "from",
    "3d", "2d", "python", "javascript", "typescript",
})


def _simplify_so_tokens(query: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9_.+#-]{2,}", query or "")
    core = [t for t in tokens if t.lower() not in _GENERIC_SO_WORDS]
    return core or tokens


def _narrow_so_fallback_terms(tokens: list[str]) -> list[str]:
    """Pick the 2-3 highest-signal technical terms for relaxed Stack Overflow queries."""
    if len(tokens) <= 2:
        return list(tokens)
    primary = tokens[0]
    specific_rest = [
        t for t in tokens[1:]
        if t.lower() not in _LOW_SPECIFICITY_FALLBACK_WORDS
    ]
    chosen = [primary] + (specific_rest[:2] if specific_rest else tokens[1:3])
    return chosen


def _parse_so_row(
    qid: int,
    row: dict[str, Any],
    *,
    from_date: str | None,
    to_date: str | None,
    relevance_target: str,
    evergreen_fallback: bool = False,
) -> dict[str, Any] | None:
    created_ts = _int(row.get("creation_date"))
    activity_ts = _int(row.get("last_activity_date"))
    created_day = dates.timestamp_to_date(created_ts)
    activity_day = dates.timestamp_to_date(activity_ts) if activity_ts else None

    if evergreen_fallback:
        day = created_day or activity_day
        if not day or (to_date and day > to_date):
            return None
        recently_updated_old = False
    else:
        in_window_created = bool(
            created_day
            and (not from_date or created_day >= from_date)
            and (not to_date or created_day <= to_date)
        )
        in_window_activity = bool(
            activity_day
            and (not from_date or activity_day >= from_date)
            and (not to_date or activity_day <= to_date)
        )
        if in_window_created:
            day = created_day
            recently_updated_old = False
        elif in_window_activity and (_int(row.get("answer_count")) > 0 or bool(row.get("is_answered"))):
            day = activity_day
            recently_updated_old = True
        else:
            return None

    title = _clean_html(row.get("title"))
    tags = [str(t).strip() for t in (row.get("tags") or []) if str(t).strip()]
    if not title:
        return None

    rel = token_overlap_relevance(relevance_target, f"{title} {' '.join(tags)}", hashtags=tags or None)
    if rel < SEARCH_RELEVANCE_FLOOR:
        return None

    is_answered = bool(row.get("is_answered"))
    accepted_id = _int(row.get("accepted_answer_id"))
    answer_count = _int(row.get("answer_count"))
    score = int(row.get("score") or 0)
    views = _int(row.get("view_count"))
    owner = row.get("owner") if isinstance(row.get("owner"), dict) else {}

    if evergreen_fallback and not (accepted_id or (is_answered and score >= 1)):
        return None

    if evergreen_fallback:
        badge = (
            f"[✓ 已采纳经典解答 · {created_day or day}]"
            if accepted_id
            else f"[高票经典解答 · {created_day or day}]"
        )
    else:
        badge = (
            "[✓ 已采纳成熟解答]"
            if accepted_id
            else (f"[已解答 · {answer_count} 回答]" if is_answered else f"[{answer_count} 回答]")
        )
        if recently_updated_old and created_day:
            badge += f" [近期更新解答 · 原提问 {created_day}]"
    tag_str = ", ".join(tags[:6])
    snippet = f"{badge} 标签: {tag_str}" if tag_str else badge

    return {
        "id": str(qid),
        "url": f"https://stackoverflow.com/questions/{qid}",
        "title": title,
        "text": snippet[:TEXT_LIMIT],
        "date": day,
        "author": _clean_html(owner.get("display_name")),
        "engagement": {
            "score": max(0, score),
            "answers": answer_count,
            "views": views,
            "comments": answer_count,
        },
        "relevance": round(rel, 3),
        "why_relevant": "Stack Overflow accepted solution" if accepted_id else "Stack Overflow Q&A",
        "metadata": {
            "question_id": qid,
            "tags": tags,
            "hashtags": tags,
            "is_answered": is_answered,
            "has_accepted_answer": bool(accepted_id),
            "accepted_answer_id": accepted_id or None,
            "is_mature_solution": bool(accepted_id or (is_answered and score >= 1)),
            "created_date": created_day or day,
            "last_activity_date": activity_day or day,
            "recently_updated_solution": recently_updated_old,
            "evergreen_fallback": evergreen_fallback,
        },
    }


def _fetch_answers_by_qid(
    qids: list[str],
    *,
    api_key: str | None = None,
    timeout: float = 12.0,
) -> dict[str, list[dict[str, Any]]]:
    if not qids:
        return {}
    ans_params: dict[str, Any] = {
        "order": "desc",
        "sort": "votes",
        "site": "stackoverflow",
        "filter": "withbody",
        "pagesize": min(30, max(15, len(qids) * 3)),
    }
    if api_key:
        ans_params["key"] = api_key
    ans_data = _se_get(
        ANSWERS_URL_TMPL.format(ids=";".join(qids)),
        ans_params,
        timeout=timeout,
    )
    by_qid: dict[str, list[dict[str, Any]]] = {}
    for a_row in ans_data.get("items") or []:
        if not isinstance(a_row, dict):
            continue
        q_key = str(_int(a_row.get("question_id")))
        body_clean = _clean_html(a_row.get("body"))
        if not body_clean:
            continue
        a_owner = a_row.get("owner") if isinstance(a_row.get("owner"), dict) else {}
        is_acc = bool(a_row.get("is_accepted"))
        by_qid.setdefault(q_key, []).append({
            "author": _clean_html(a_owner.get("display_name")),
            "excerpt": (("[✓ 采纳方案] " if is_acc else "") + body_clean)[:320],
            "score": max(1 if is_acc else 0, int(a_row.get("score") or 0)),
            "is_accepted": is_acc,
            "url": f"https://stackoverflow.com/a/{_int(a_row.get('answer_id'))}",
        })
    for answers in by_qid.values():
        answers.sort(key=lambda a: (1 if a["is_accepted"] else 0, a["score"]), reverse=True)
    return by_qid


def search_stackoverflow(
    topic: str,
    from_date: str | None = None,
    to_date: str | None = None,
    *,
    depth: str = "default",
    search_query: str | None = None,
    api_key: str | None = None,
    deadline: float | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    """Search Stack Overflow questions (newest + recently active + top-voted) within the date window."""
    query = " ".join((search_query or topic or "").replace('"', " ").split())
    if not query:
        return {"items": []}

    # StackExchange API rejects pure CJK queries with zero results unless ASCII
    # technical tokens exist; extract ASCII technical tokens when mixed CJK+ASCII.
    ascii_tokens = _simplify_so_tokens(query)
    if any("\u4e00" <= ch <= "\u9fff" for ch in query):
        if not ascii_tokens:
            return {"items": []}
        query = " ".join(ascii_tokens[:5])
    elif ascii_tokens:
        query = " ".join(ascii_tokens[:5])

    from_ts = _epoch(from_date)
    to_ts = _epoch(to_date, end_of_day=True)
    pagesize = PAGE_SIZE.get(depth, PAGE_SIZE["default"])
    source_deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
    effective_deadline = min(deadline, source_deadline) if deadline is not None else source_deadline
    span_days = dates.window_days(from_date, to_date)
    relevance_target = " ".join(ascii_tokens) if ascii_tokens else (topic or query)

    raw_by_qid: dict[int, dict[str, Any]] = {}
    errors: list[str] = []

    # Lane 1: newest questions (sort=creation); Lane 2: recently active / newly
    # answered questions (sort=activity); Lane 3: top-voted in window (sort=votes).
    sort_lanes = ("creation", "activity", "votes") if depth != "quick" else ("creation", "activity")
    for sort_mode in sort_lanes:
        if time.monotonic() >= effective_deadline or (cancel is not None and cancel.is_set()):
            break
        params: dict[str, Any] = {
            "order": "desc",
            "sort": sort_mode,
            "q": query,
            "site": "stackoverflow",
            "pagesize": pagesize,
            "fromdate": from_ts,
            "todate": to_ts,
        }
        if api_key:
            params["key"] = api_key
        try:
            data = _se_get(
                SEARCH_URL,
                params,
                timeout=min(12.0, max(2.0, effective_deadline - time.monotonic())),
            )
            for row in data.get("items") or []:
                if isinstance(row, dict) and _int(row.get("question_id")):
                    qid = _int(row["question_id"])
                    raw_by_qid.setdefault(qid, row)
        except Exception as exc:
            errors.append(f"{sort_mode}: {exc}")

    # Recall fallback: when multi-word full-text search returns few hits, try
    # Stack Overflow tag search or narrowed 2-token query on sort=activity.
    narrow_terms = _narrow_so_fallback_terms(ascii_tokens)
    if len(raw_by_qid) < 4 and ascii_tokens and time.monotonic() < effective_deadline and not (cancel is not None and cancel.is_set()):
        fallback_params: dict[str, Any] = {
            "order": "desc",
            "sort": "activity",
            "site": "stackoverflow",
            "pagesize": pagesize,
            "fromdate": from_ts,
            "todate": to_ts,
        }
        primary_tag = narrow_terms[0].lower()
        if len(narrow_terms) == 1 and re.fullmatch(r"[a-z0-9.+#-]{2,25}", primary_tag):
            fallback_params["tagged"] = primary_tag
        elif len(narrow_terms) >= 2:
            if re.fullmatch(r"[a-z0-9.+#-]{2,25}", primary_tag):
                fallback_params["tagged"] = primary_tag
                fallback_params["q"] = " ".join(narrow_terms[1:3])
            else:
                fallback_params["q"] = " ".join(narrow_terms[:2])
        if api_key:
            fallback_params["key"] = api_key
        if "tagged" in fallback_params or fallback_params.get("q") != query:
            try:
                data = _se_get(
                    SEARCH_URL,
                    fallback_params,
                    timeout=min(10.0, max(2.0, effective_deadline - time.monotonic())),
                )
                for row in data.get("items") or []:
                    if isinstance(row, dict) and _int(row.get("question_id")):
                        qid = _int(row["question_id"])
                        raw_by_qid.setdefault(qid, row)
            except Exception as exc:
                _log(f"fallback tagged search skipped: {exc}")

    parsed_items: list[dict[str, Any]] = []
    for qid, row in raw_by_qid.items():
        parsed = _parse_so_row(
            qid,
            row,
            from_date=from_date,
            to_date=to_date,
            relevance_target=relevance_target,
            evergreen_fallback=False,
        )
        if parsed is not None:
            parsed_items.append(parsed)

    # Evergreen accepted-solution fallback: when a narrow date window yields 0
    # results (common for classic graphics/engine APIs), retrieve top-voted
    # accepted answers with their real original dates preserved.
    if (
        not parsed_items
        and narrow_terms
        and time.monotonic() < effective_deadline - 2.0
        and not (cancel is not None and cancel.is_set())
    ):
        evergreen_raw: dict[int, dict[str, Any]] = {}
        primary_tag = narrow_terms[0].lower()
        evergreen_attempts: list[dict[str, Any]] = []
        if re.fullmatch(r"[a-z0-9.+#-]{2,25}", primary_tag) and len(narrow_terms) >= 2:
            evergreen_attempts.append({
                "order": "desc",
                "sort": "votes",
                "site": "stackoverflow",
                "accepted": "true",
                "tagged": primary_tag,
                "q": " ".join(narrow_terms[1:3]),
                "pagesize": min(12, pagesize),
                "todate": to_ts,
            })
        evergreen_attempts.append({
            "order": "desc",
            "sort": "votes",
            "site": "stackoverflow",
            "accepted": "true",
            "q": " ".join(narrow_terms[:3]),
            "pagesize": min(12, pagesize),
            "todate": to_ts,
        })
        if len(narrow_terms) >= 2:
            evergreen_attempts.append({
                "order": "desc",
                "sort": "votes",
                "site": "stackoverflow",
                "answers": 1,
                "q": " ".join(narrow_terms[:2]),
                "pagesize": min(12, pagesize),
                "todate": to_ts,
            })
        for eg_params in evergreen_attempts:
            if evergreen_raw or time.monotonic() >= effective_deadline - 1.0:
                break
            if api_key:
                eg_params["key"] = api_key
            try:
                eg_data = _se_get(
                    SEARCH_URL,
                    eg_params,
                    timeout=min(10.0, max(2.0, effective_deadline - time.monotonic())),
                )
                for row in eg_data.get("items") or []:
                    if isinstance(row, dict) and _int(row.get("question_id")):
                        evergreen_raw.setdefault(_int(row["question_id"]), row)
            except Exception as exc:
                _log(f"evergreen fallback skipped: {exc}")

        evergreen_items: list[dict[str, Any]] = []
        for qid, row in evergreen_raw.items():
            parsed = _parse_so_row(
                qid,
                row,
                from_date=from_date,
                to_date=to_date,
                relevance_target=relevance_target,
                evergreen_fallback=True,
            )
            if parsed is not None:
                evergreen_items.append(parsed)
        if evergreen_items:
            evergreen_items.sort(
                key=lambda it: (
                    1 if (it.get("metadata") or {}).get("has_accepted_answer") else 0,
                    float(it.get("relevance") or 0.0),
                    (it.get("engagement") or {}).get("score", 0),
                ),
                reverse=True,
            )
            parsed_items = evergreen_items[:6]
            _log(
                f"window yielded 0 hits for '{query}'; recovered {len(parsed_items)} "
                f"evergreen accepted solution(s) via '{' '.join(narrow_terms[:3])}'"
            )

    parsed_items.sort(key=lambda it: _local_keep_rank(it, to_date, max_days=span_days), reverse=True)
    kept = parsed_items[: KEEP_LIMIT.get(depth, KEEP_LIMIT["default"])]

    # Batch-enrich top answered questions with their highest-voted / accepted answers!
    answered_targets = [
        it for it in kept
        if (it["engagement"].get("answers") or 0) > 0
    ][:ENRICH_LIMIT]
    if answered_targets and time.monotonic() < effective_deadline and not (cancel is not None and cancel.is_set()):
        try:
            by_qid = _fetch_answers_by_qid(
                [it["id"] for it in answered_targets],
                api_key=api_key,
                timeout=min(12.0, max(2.0, effective_deadline - time.monotonic())),
            )
            for it in answered_targets:
                answers = by_qid.get(it["id"]) or []
                if answers:
                    it["metadata"]["top_comments"] = answers[:3]
                    best = answers[0]["excerpt"]
                    it["text"] = f"{it['text']} — {best}"[:TEXT_LIMIT]
        except Exception as exc:
            _log(f"answer batch enrichment skipped: {exc}")

    _log(f"search '{query}': kept {len(kept)} questions ({len(answered_targets)} with answers)")
    result: dict[str, Any] = {"items": kept}
    if errors and not kept:
        result["error"] = "; ".join(errors[:2])
    elif errors:
        result["partial_error"] = "; ".join(errors[:2])
    return result


def enrich_source_items(
    items: list[Any],
    top_k: int = ENRICH_LIMIT,
    deadline: float | None = None,
    *,
    api_key: str | None = None,
) -> list[Any]:
    """Idempotently attach top/accepted Stack Overflow answers to ranked SourceItems."""
    from .normalize import _remap_comments

    targets = [
        item for item in items
        if getattr(item, "source", None) == "stackoverflow"
        and not (item.metadata or {}).get("top_comments")
        and ((item.engagement or {}).get("answers") or (item.engagement or {}).get("comments"))
    ][:top_k]
    if not targets:
        return items
    if deadline is not None and (deadline - time.monotonic()) <= 1.0:
        return items

    qids = [
        str((item.metadata or {}).get("question_id") or item.item_id)
        for item in targets
        if str((item.metadata or {}).get("question_id") or item.item_id).isdigit()
    ]
    if not qids:
        return items

    try:
        timeout = 12.0 if deadline is None else min(12.0, max(2.0, deadline - time.monotonic()))
        by_qid = _fetch_answers_by_qid(qids, api_key=api_key, timeout=timeout)
        attached = 0
        for item in targets:
            qid = str((item.metadata or {}).get("question_id") or item.item_id)
            answers = by_qid.get(qid) or []
            if answers:
                item.metadata["top_comments"] = _remap_comments(
                    answers[:3],
                    score_keys=("score",),
                    excerpt_keys=("excerpt", "text"),
                )
                attached += 1
        _log(f"finalized answer enrichment for {attached} of {len(targets)} items")
    except Exception as exc:
        _log(f"finalization answer enrichment skipped: {exc}")
    return items
