"""Douyin (抖音) tutorial video & tech image-note discovery + keyless hydration.

Architecture designed for high-reliability developer tutorial retrieval:
1. Multi-format Douyin URL & ID support:
   - ``www.douyin.com/video/<aweme_id>`` (短视频教程)
   - ``www.douyin.com/note/<aweme_id>`` (图文教程 / 架构速查卡)
   - ``m.douyin.com/share/video/<aweme_id>`` / ``share/note/<aweme_id>``
   - ``www.iesdouyin.com/share/video/<aweme_id>`` / ``share/note/<aweme_id>``
   - ``v.douyin.com/<code>`` short links and Google/Vertex grounding redirect
     URLs (``vertexaisearch.cloud.google.com/grounding-api-redirect/...``),
     resolved via a strict non-following single-hop HEAD check whose target
     MUST belong to ``*.douyin.com`` or ``*.iesdouyin.com``.
2. Exact publish-timestamp decoding from Douyin's 19-digit Snowflake
   ``aweme_id`` (``int(aweme_id) >> 32`` = Unix epoch seconds). Stale items
   outside the window are filtered *before* network hydration, and every item
   receives an accurate ``YYYY-MM-DD`` date for time-weighted ranking.
3. Zero-login metadata hydration via ``https://www.iesdouyin.com/share/video/<id>/``
   (``window._ROUTER_DATA``), extracting full tutorial outline (``desc``),
   ``#hashtags``, creator ``nickname``, exact ``create_time``, and real
   engagement stats: ``likes`` (``digg_count``), ``saves`` (``collect_count`` —
   the #1 quality indicator for Douyin tutorials), ``comments``
   (``comment_count``), and ``shares`` (``share_count``).
4. Three-tier URL discovery ladder:
   - Tier 1: Host WebSearch URLs passed via ``--douyin-urls`` (or
     ``_douyin_urls`` in config), leveraging the agent host's native search.
   - Tier 2: Configured web search APIs (Serper, Brave API, Exa, SearXNG).
   - Tier 3: Keyless web search floor (``site:douyin.com``), gracefully
     reporting rate-limits when throttled without crashing the run.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import dates, health, http, log, signals
from .relevance import token_overlap_relevance

KEEP_LIMIT = {"quick": 10, "default": 18, "deep": 28}
HYDRATE_LIMIT = {"quick": 8, "default": 16, "deep": 24}
SEARCH_RELEVANCE_FLOOR = 0.20
SEARCH_BUDGET_SECONDS = 28.0
TEXT_LIMIT = 500

_MIN_ID_TS = datetime.datetime(2017, 1, 1, tzinfo=datetime.timezone.utc).timestamp()

_DOUYIN_HOSTS = frozenset({
    "douyin.com",
    "www.douyin.com",
    "m.douyin.com",
    "iesdouyin.com",
    "www.iesdouyin.com",
})
_SHORT_REDIRECT_HOSTS = frozenset({
    "v.douyin.com",
    "vertexaisearch.cloud.google.com",
})

_AWEME_PATH_RE = re.compile(
    r"^/(?:(?:share/)?(?P<kind>video|shipin|note|tuwen))/(?P<id>\d{15,22})/?$"
)
_AWEME_ANY_RE = re.compile(
    r"https?://(?:www\.|m\.)?(?:ies)?douyin\.com/(?:share/)?(?P<kind>video|shipin|note|tuwen)/(?P<id>\d{15,22})"
)
_MODAL_ID_RE = re.compile(r"(?:^|[?&])modal_id=(?P<id>\d{15,22})(?:&|$)")
_ROUTER_DATA_RE = re.compile(
    r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>",
    re.DOTALL,
)
_HASHTAG_RE = re.compile(r"#([^\s#@]{1,40})")

_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _log(msg: str) -> None:
    log.source_log("Douyin", msg, tty_only=False)


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _clean(value: Any) -> str:
    raw = re.sub(r"<[^>]*>", "", str(value or ""))
    return " ".join(html.unescape(raw).split())


def timestamp_from_aweme_id(aweme_id: str | int | None) -> float | None:
    """Decode Unix epoch seconds from a 19-digit Douyin Snowflake aweme_id."""
    text = str(aweme_id or "").strip()
    if not text.isdecimal() or len(text) < 18:
        return None
    ts = float(int(text) >> 32)
    max_ts = time.time() + 2 * 86400
    if ts < _MIN_ID_TS or ts > max_ts:
        return None
    return ts


def date_from_aweme_id(aweme_id: str | int | None) -> str | None:
    """Decode UTC YYYY-MM-DD date from a Douyin aweme_id, or None."""
    ts = timestamp_from_aweme_id(aweme_id)
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d")


def parse_douyin_url(url: str) -> tuple[str, str] | None:
    """Extract ``(kind, aweme_id)`` from a Douyin video/note/share/modal URL.

    ``kind`` is ``'video'`` or ``'note'``. Returns None for non-post URLs.
    """
    if not isinstance(url, str) or not url.strip():
        return None
    cleaned = urllib.parse.unquote(url.strip())
    try:
        parts = urllib.parse.urlsplit(cleaned)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    if host not in _DOUYIN_HOSTS:
        return None
    match = _AWEME_PATH_RE.match(parts.path or "")
    if match:
        raw_kind = match.group("kind")
        kind = "note" if raw_kind in ("note", "tuwen") else "video"
        return kind, match.group("id")
    modal = _MODAL_ID_RE.search(parts.query or "")
    if modal:
        kind = "note" if "/note" in (parts.path or "") else "video"
        return kind, modal.group("id")
    return None


def canonical_douyin_url(kind: str, aweme_id: str) -> str:
    segment = "note" if kind == "note" else "video"
    return f"https://www.douyin.com/{segment}/{aweme_id}"


def _resolve_redirect_detail(url: str, timeout: float = 6.0) -> tuple[tuple[str, str] | None, str]:
    """Resolve a Douyin direct URL, shortlink, or grounding redirect with failure reason."""
    direct = parse_douyin_url(url)
    if direct is not None:
        return direct, ""
    if not isinstance(url, str) or not url.strip():
        return None, "empty url"
    try:
        parts = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return None, "malformed url"
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or host not in _SHORT_REDIRECT_HOSTS:
        return None, f"unsupported host ({host or 'unknown'})"
    if host == "vertexaisearch.cloud.google.com" and not (parts.path or "").startswith("/grounding-api-redirect/"):
        return None, "unsupported vertexaisearch path"

    req = urllib.request.Request(
        url.strip(),
        method="HEAD",
        headers={"User-Agent": _MOBILE_UA},
    )
    location = ""
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            location = resp.headers.get("Location") or ""
            if not location:
                return None, f"HTTP {getattr(resp, 'status', 200)} without Location header"
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            location = exc.headers.get("Location") or ""
        else:
            return None, f"HTTP {exc.code}"
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if not location:
        return None, "empty redirect Location"
    parsed = parse_douyin_url(location)
    if parsed is None:
        try:
            lp = urllib.parse.urlsplit(location)
            target_hint = f"{lp.hostname or ''}{lp.path or ''}"[:80]
        except ValueError:
            target_hint = location[:80]
        return None, f"redirect target not a Douyin post ({target_hint})"
    return parsed, ""


def resolve_redirect_to_douyin(url: str, timeout: float = 6.0) -> tuple[str, str] | None:
    """Safely resolve a single-hop shortlink or grounding redirect to a Douyin post.

    Never follows redirect chains automatically and never reads response bodies
    from non-Douyin hosts (SSRF-safe).
    """
    resolved, _ = _resolve_redirect_detail(url, timeout=timeout)
    return resolved


def _in_window_with_slack(day: str | None, start: str | None, end: str | None, slack_days: int = 1) -> bool:
    if not day:
        return True
    try:
        d = datetime.date.fromisoformat(day)
        if start and d < datetime.date.fromisoformat(start) - datetime.timedelta(days=slack_days):
            return False
        if end and d > datetime.date.fromisoformat(end) + datetime.timedelta(days=slack_days):
            return False
    except ValueError:
        return True
    return True


def _in_exact_window(day: str | None, start: str | None, end: str | None) -> bool:
    if not day:
        return False
    if start and day < start:
        return False
    if end and day > end:
        return False
    return True


def hydrate_aweme(
    kind: str,
    aweme_id: str,
    *,
    timeout: float = 10.0,
    deadline: float | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any] | None:
    """Hydrate full Douyin tutorial metadata from public iesdouyin share SSR."""
    if cancel is not None and cancel.is_set():
        return None
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            return None
        timeout = min(timeout, remaining)

    share_segment = "note" if kind == "note" else "video"
    share_url = f"https://www.iesdouyin.com/share/{share_segment}/{aweme_id}/"
    req = urllib.request.Request(
        share_url,
        headers={
            "User-Agent": _MOBILE_UA,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9",
        },
    )
    try:
        with http.open_request(req, timeout=timeout) as resp:
            body = resp.read(512 * 1024).decode("utf-8", errors="replace")
    except Exception as exc:
        _log(f"iesdouyin hydrate failed for {aweme_id}: {exc}")
        return None

    match = _ROUTER_DATA_RE.search(body)
    if not match:
        return None
    try:
        router_data = json.loads(match.group(1))
    except ValueError:
        return None

    loader = router_data.get("loaderData")
    if not isinstance(loader, dict):
        return None

    item_info: dict[str, Any] | None = None
    for val in loader.values():
        if isinstance(val, dict) and isinstance(val.get("videoInfoRes"), dict):
            item_list = val["videoInfoRes"].get("item_list")
            if isinstance(item_list, list) and item_list and isinstance(item_list[0], dict):
                item_info = item_list[0]
                break
    if not item_info:
        return None

    desc = str(item_info.get("desc") or "").strip()
    clean_desc = _clean(desc)
    author_obj = item_info.get("author") if isinstance(item_info.get("author"), dict) else {}
    stats_obj = item_info.get("statistics") if isinstance(item_info.get("statistics"), dict) else {}

    create_ts = _int(item_info.get("create_time"))
    day = dates.timestamp_to_date(create_ts) if create_ts else date_from_aweme_id(aweme_id)

    hashtags: list[str] = []
    for extra in item_info.get("text_extra") or []:
        if isinstance(extra, dict) and extra.get("hashtag_name"):
            tag = str(extra["hashtag_name"]).strip()
            if tag and tag not in hashtags:
                hashtags.append(tag)
    for tag in _HASHTAG_RE.findall(desc):
        if tag not in hashtags:
            hashtags.append(tag)

    # Split first sentence / line as concise title when desc is multi-line tutorial outline.
    first_line = desc.splitlines()[0].strip() if desc else ""
    title = _clean(first_line) or clean_desc[:100]
    if len(title) > 110:
        title = title[:107] + "..."

    actual_kind = "note" if item_info.get("images") else kind
    return {
        "id": aweme_id,
        "kind": actual_kind,
        "url": canonical_douyin_url(actual_kind, aweme_id),
        "title": title,
        "text": clean_desc[:TEXT_LIMIT],
        "date": day or "",
        "author": _clean(author_obj.get("nickname") or author_obj.get("unique_id")),
        "hashtags": hashtags[:10],
        "engagement": {
            "likes": _int(stats_obj.get("digg_count")),
            "comments": _int(stats_obj.get("comment_count")),
            "saves": _int(stats_obj.get("collect_count")),
            "shares": _int(stats_obj.get("share_count")),
            "views": _int(stats_obj.get("play_count")),
        },
    }


def _discover_from_configured_apis(
    query: str,
    config: dict[str, Any],
    *,
    start: str | None,
    end: str | None,
    limit: int,
    deadline: float | None,
    cancel: threading.Event | None,
) -> list[dict[str, Any]]:
    """Use configured search APIs (Serper / Exa / Brave / SearXNG) when present."""
    rows: list[dict[str, Any]] = []
    search_q = f"site:douyin.com {query}"
    plain_q = f"{query} 抖音 教程 douyin.com"

    try:
        if config.get("SERPER_API_KEY"):
            data = http.request(
                "POST",
                "https://google.serper.dev/search",
                headers={"X-API-KEY": str(config["SERPER_API_KEY"])},
                json_data={"q": plain_q, "num": min(20, limit), "tbs": "qdr:m"},
                timeout=12,
                deadline_monotonic=deadline,
                cancel=cancel,
                retries=1,
            )
            for r in (data.get("organic") or []) if isinstance(data, dict) else []:
                if isinstance(r, dict) and r.get("link"):
                    rows.append({"url": r["link"], "title": r.get("title", ""), "snippet": r.get("snippet", ""), "date": r.get("date")})
        elif config.get("EXA_API_KEY"):
            body: dict[str, Any] = {
                "query": query,
                "numResults": min(20, limit),
                "includeDomains": ["douyin.com"],
                "contents": {"text": False},
            }
            if start:
                body["startPublishedDate"] = f"{start}T00:00:00.000Z"
            data = http.request(
                "POST",
                "https://api.exa.ai/search",
                headers={"x-api-key": str(config["EXA_API_KEY"])},
                json_data=body,
                timeout=15,
                deadline_monotonic=deadline,
                cancel=cancel,
                retries=1,
            )
            for r in (data.get("results") or []) if isinstance(data, dict) else []:
                if isinstance(r, dict) and r.get("url"):
                    rows.append({"url": r["url"], "title": r.get("title", ""), "date": r.get("publishedDate")})
        elif config.get("BRAVE_API_KEY"):
            from . import grounding
            items, _ = grounding.brave_search(
                search_q, ("1970-01-01", "2099-12-31"), str(config["BRAVE_API_KEY"]),
                count=min(20, limit), freshness="pm",
                deadline_monotonic=deadline, cancel=cancel,
            )
            for it in items:
                if isinstance(it, dict) and it.get("url"):
                    rows.append(it)
    except Exception as exc:
        _log(f"API discovery error: {exc}")
    return rows


def _local_keep_rank(
    item: dict[str, Any],
    reference_date: str | None,
    *,
    max_days: int = 30,
) -> tuple[float, float]:
    eng = item.get("engagement") or {}
    # Saves (收藏) + likes + comments carry primary tutorial quality on Douyin.
    eng_mix = (
        0.38 * signals.log1p_safe(eng.get("likes", 0))
        + 0.34 * signals.log1p_safe(eng.get("saves", 0))
        + 0.18 * signals.log1p_safe(eng.get("comments", 0))
        + 0.10 * signals.log1p_safe(eng.get("views", 0) or eng.get("shares", 0))
    )
    eng_norm = min(1.0, eng_mix / 11.0)
    rec = dates.tech_recency_score(item.get("date"), max_days=max_days, reference_date=reference_date) / 100.0
    rel = float(item.get("relevance") or 0.0)
    combined = (0.40 * rel) + (0.40 * rec) + (0.20 * eng_norm)
    return (combined, rec)


def read_douyin_urls_input(raw_spec: str) -> list[str]:
    """Parse ``--douyin-urls`` argument (comma/newline URLs, or path/@path to JSON/text file)."""
    spec = (raw_spec or "").strip()
    if spec.startswith("@"):
        spec = spec[1:].strip()
    if not spec:
        return []
    urls: list[str] = []
    if not spec.startswith(("http://", "https://")) and "\n" not in spec and "," not in spec:
        try:
            with open(spec, "r", encoding="utf-8-sig") as fh:
                content = fh.read(512 * 1024)
            try:
                payload = json.loads(content.lstrip("\ufeff"))
                if isinstance(payload, list):
                    for entry in payload:
                        if isinstance(entry, str):
                            urls.append(entry.strip())
                        elif isinstance(entry, dict) and isinstance(entry.get("url"), str):
                            urls.append(entry["url"].strip())
                elif isinstance(payload, dict):
                    for entry in payload.get("urls") or []:
                        if isinstance(entry, str):
                            urls.append(entry.strip())
                        elif isinstance(entry, dict) and isinstance(entry.get("url"), str):
                            urls.append(entry["url"].strip())
            except ValueError:
                for line in content.splitlines():
                    line = line.lstrip("\ufeff").strip()
                    if line.startswith(("http://", "https://")):
                        urls.append(line)
            return [u for u in urls if u]
        except OSError as exc:
            _log(f"could not read --douyin-urls file {spec!r}: {exc}")
            return []

    for token in re.split(r"[\s,]+", spec):
        tok = token.strip()
        if tok.startswith(("http://", "https://")):
            urls.append(tok)
    return urls


def search_douyin(
    topic: str,
    start: str | None,
    end: str | None,
    *,
    depth: str = "default",
    search_query: str | None = None,
    config: dict[str, Any] | None = None,
    deadline: float | None = None,
    cancel: Any = None,
) -> dict[str, Any]:
    """Discover, Snowflake-date-filter, and hydrate Douyin tutorial videos & notes."""
    cfg = config or {}
    query = " ".join((search_query or topic or "").replace('"', " ").split())
    if not query:
        return {"items": []}

    source_deadline = time.monotonic() + SEARCH_BUDGET_SECONDS
    effective_deadline = min(deadline, source_deadline) if deadline is not None else source_deadline
    relevance_target = topic or query
    hydrate_cap = HYDRATE_LIMIT.get(depth, HYDRATE_LIMIT["default"])
    span_days = dates.window_days(start, end)

    # Candidate map: aweme_id -> {"kind": ..., "fallback_row": ...}
    candidates: dict[str, dict[str, Any]] = {}
    out_of_window_days: list[str] = []

    def _register_candidate(kind: str, aweme_id: str, fallback_row: dict[str, Any] | None = None) -> None:
        if aweme_id in candidates:
            return
        decoded_day = date_from_aweme_id(aweme_id)
        if not _in_window_with_slack(decoded_day, start, end, slack_days=1):
            if decoded_day:
                out_of_window_days.append(decoded_day)
            return
        candidates[aweme_id] = {
            "kind": kind,
            "decoded_day": decoded_day,
            "fallback_row": fallback_row or {},
        }

    # Tier 1: Host-provided Douyin URLs (--douyin-urls or --shortform-urls envelope)
    host_urls: list[str] = list(cfg.get("_douyin_urls") or [])
    envelope = cfg.get("_shortform_envelope")
    if envelope is not None and hasattr(envelope, "douyin_posts"):
        host_urls.extend(getattr(envelope, "douyin_posts") or [])

    unresolved_reasons: list[str] = []
    if host_urls:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(host_urls))) as pool:
            futs = {pool.submit(_resolve_redirect_detail, u): u for u in host_urls[:40]}
            for fut in concurrent.futures.as_completed(futs):
                resolved, reason = fut.result()
                if resolved is not None:
                    _register_candidate(resolved[0], resolved[1], {"url": futs[fut]})
                elif reason:
                    unresolved_reasons.append(reason)
        if unresolved_reasons and not candidates and not out_of_window_days:
            unique_reasons = list(dict.fromkeys(unresolved_reasons))[:3]
            _log(
                f"Failed to resolve {len(unresolved_reasons)}/{len(host_urls[:40])} supplied Douyin URL(s): "
                + "; ".join(unique_reasons)
            )

    # Tier 2: Configured Search APIs
    if len(candidates) < hydrate_cap and time.monotonic() < effective_deadline:
        api_rows = _discover_from_configured_apis(
            query, cfg, start=start, end=end, limit=20,
            deadline=effective_deadline, cancel=cancel,
        )
        for row in api_rows:
            parsed = parse_douyin_url(str(row.get("url") or ""))
            if parsed is not None:
                _register_candidate(parsed[0], parsed[1], row)

    # Tier 3: Keyless web search floor (when still empty)
    keyless_outcome: dict[str, Any] | None = None
    if not candidates and time.monotonic() < effective_deadline:
        from .web_search_keyless import EMPTY, OK, SKIPPED, THROTTLED, keyless_search

        def _accept(row: dict[str, Any]) -> bool:
            if not isinstance(row, dict):
                return False
            parsed = parse_douyin_url(str(row.get("url") or ""))
            if parsed is None:
                return False
            decoded = date_from_aweme_id(parsed[1]) or dates.iso_day(row.get("date"))
            return _in_window_with_slack(decoded, start, end, slack_days=1)

        rows, artifact = keyless_search(
            f"site:douyin.com {query}",
            (start or "1970-01-01", end or "2099-12-31"),
            cfg,
            20,
            deadline_monotonic=effective_deadline,
            cancel=cancel,
            accept_result=_accept,
        )
        for row in rows:
            parsed = parse_douyin_url(str(row.get("url") or ""))
            if parsed is not None:
                _register_candidate(parsed[0], parsed[1], row)

        if not candidates:
            if outcome := artifact.get("_source_outcome"):
                keyless_outcome = outcome
            else:
                rungs = artifact.get("keyless_rungs", {})
                tried = set(rungs.values()) - {SKIPPED}
                if not tried or not tried <= {EMPTY, OK}:
                    keyless_outcome = {
                        "state": health.RATE_LIMITED if THROTTLED in tried else health.UNREACHABLE,
                        "detail": (
                            f"Douyin keyless web discovery throttled ({rungs}); "
                            "pass host WebSearch results via --douyin-urls for full iesdouyin hydration"
                        ),
                        "attempted": bool(tried),
                    }

    if not candidates:
        if out_of_window_days and host_urls:
            newest_oow = max(out_of_window_days)
            detail = (
                f"Filtered {len(out_of_window_days)} supplied Douyin URL(s) outside "
                f"[{start or '..'}..{end or '..'}] via Snowflake timestamp "
                f"(newest: {newest_oow}); widen --days or supply fresher Douyin URLs"
            )
            _log(detail)
            return {
                "items": [],
                "_source_outcome": {
                    "state": health.NO_RESULTS,
                    "detail": detail,
                    "attempted": True,
                },
            }
        if keyless_outcome:
            if unresolved_reasons and host_urls:
                sample = "; ".join(list(dict.fromkeys(unresolved_reasons))[:2])
                keyless_outcome = dict(keyless_outcome)
                keyless_outcome["detail"] = (
                    f"Supplied {len(host_urls[:40])} Douyin URL(s) could not be resolved ({sample}); "
                    + str(keyless_outcome.get("detail") or "")
                )
            return {"items": [], "_source_outcome": keyless_outcome}
        if unresolved_reasons and host_urls:
            sample = "; ".join(list(dict.fromkeys(unresolved_reasons))[:2])
            detail = f"Supplied {len(host_urls[:40])} Douyin URL(s) could not be resolved ({sample})"
            return {
                "items": [],
                "_source_outcome": {
                    "state": health.NO_RESULTS,
                    "detail": detail,
                    "attempted": True,
                },
            }
        return {"items": []}

    # Order candidates newest-first by decoded Snowflake timestamp before hydration!
    ordered_ids = sorted(
        candidates.keys(),
        key=lambda aid: candidates[aid].get("decoded_day") or "",
        reverse=True,
    )[:hydrate_cap]

    hydrated_map: dict[str, dict[str, Any]] = {}
    if time.monotonic() < effective_deadline:
        workers = min(6, len(ordered_ids))
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
        futs = {
            http.submit_with_context(
                executor,
                hydrate_aweme,
                candidates[aid]["kind"],
                aid,
                deadline=effective_deadline,
                cancel=cancel,
            ): aid
            for aid in ordered_ids
        }
        wait_timeout = max(1.0, effective_deadline - time.monotonic())
        try:
            for fut in concurrent.futures.as_completed(futs, timeout=wait_timeout):
                aid = futs[fut]
                try:
                    res = fut.result()
                    if res:
                        hydrated_map[aid] = res
                except Exception:
                    pass
        except concurrent.futures.TimeoutError:
            _log("hydration hit deadline; keeping hydrated items collected so far")
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    kept_items: list[dict[str, Any]] = []
    for aid in ordered_ids:
        entry = candidates[aid]
        hyd = hydrated_map.get(aid)
        fb = entry["fallback_row"]
        if hyd:
            day = hyd["date"] or entry["decoded_day"] or dates.iso_day(fb.get("date")) or ""
            title = hyd["title"]
            text = hyd["text"]
            author = hyd["author"]
            url = hyd["url"]
            kind = hyd["kind"]
            engagement = hyd["engagement"]
            hashtags = hyd["hashtags"]
        else:
            day = entry["decoded_day"] or dates.iso_day(fb.get("date")) or ""
            title = _clean(fb.get("title"))
            text = _clean(fb.get("snippet") or fb.get("description"))[:TEXT_LIMIT]
            author = _clean(fb.get("author"))
            kind = entry["kind"]
            url = canonical_douyin_url(kind, aid)
            engagement = {
                "likes": _int(fb.get("likes")),
                "comments": _int(fb.get("comments")),
                "saves": _int(fb.get("saves")),
                "shares": 0,
                "views": _int(fb.get("views")),
            }
            hashtags = []

        if not _in_exact_window(day, start, end):
            continue
        if not title and not text:
            continue

        rel = token_overlap_relevance(
            relevance_target,
            " ".join([title, text, " ".join(hashtags)]),
            hashtags=hashtags or None,
        )
        # Host-selected Douyin URLs were already retrieved specifically for the
        # topic; apply a forgiving lexical floor when hydrated hashtags/desc use
        # synonyms or mixed Chinese/English abbreviations.
        floor = 0.12 if host_urls else SEARCH_RELEVANCE_FLOOR
        if rel < floor:
            continue

        tag_label = "[抖音图文] " if kind == "note" else "[抖音视频] "
        display_text = text if text.startswith("[抖音") else (tag_label + text)[:TEXT_LIMIT]

        kept_items.append({
            "id": aid,
            "url": url,
            "title": title or display_text[:100],
            "text": display_text,
            "date": day,
            "author": author,
            "engagement": engagement,
            "relevance": round(max(rel, 0.25 if hyd else rel), 3),
            "why_relevant": f"Douyin {kind} ({'iesdouyin hydrated' if hyd else 'search snippet'})",
            "metadata": {
                "kind": kind,
                "hashtags": hashtags,
                "hydrated": bool(hyd),
                "source_url": url,
            },
        })

    kept_items.sort(key=lambda it: _local_keep_rank(it, end, max_days=span_days), reverse=True)
    kept_items = kept_items[: KEEP_LIMIT.get(depth, KEEP_LIMIT["default"])]
    _log(
        f"search '{query}': kept {len(kept_items)} items "
        f"(candidates={len(candidates)}, hydrated={len(hydrated_map)}, out_of_window={len(out_of_window_days)})"
    )
    return {"items": kept_items}
