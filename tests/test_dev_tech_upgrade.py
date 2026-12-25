"""Unit tests for the developer-specialized devscout upgrade.

Covers:
1. Non-linear tech recency curve (`dates.tech_recency_score`) & `signals.freshness`
2. Configurable time-order weighting (`rerank.set_time_order_weight`, `_final_score`)
   and mature solution bonus (`_mature_solution_bonus`)
3. Douyin URL parsing (`/video/`, `/note/`, share links), 19-digit Snowflake
   timestamp decoding, `_ROUTER_DATA` keyless hydration, `@file` input, and
   `shortform_envelope` `douyin_posts` validation
4. Bilibili dual-type (`video` + `article`) parsing and favorites/saves normalization
5. Stack Overflow, CSDN, SegmentFault, Lobste.rs, and GitHub active repositories
   parsing + normalization
6. Bilingual developer query planning (`planner.py`), default developer channel
   matrix (`pipeline.diagnose`), and end-to-end mock pipeline execution
"""

from __future__ import annotations

import datetime as dt
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "devscout" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from lib import (  # noqa: E402
    bilibili,
    csdn,
    dates,
    douyin,
    github,
    lobsters,
    normalize,
    pipeline,
    planner,
    relevance,
    render,
    report_checklist,
    rerank,
    schema,
    segmentfault,
    shortform_envelope,
    signals,
    stackoverflow,
)


class _FakeHTTPResponse(io.BytesIO):
    def __init__(self, body: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(body.encode("utf-8"))
        self.headers = headers or {}

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False


class TechRecencyAndTimeWeightTests(unittest.TestCase):
    def tearDown(self) -> None:
        rerank.set_time_order_weight("latest")

    def test_tech_recency_score_nonlinear_monotonic_decay(self) -> None:
        ref = "2026-04-15"
        d0 = dates.tech_recency_score("2026-04-15", max_days=30, reference_date=ref)
        d2 = dates.tech_recency_score("2026-04-13", max_days=30, reference_date=ref)
        d6 = dates.tech_recency_score("2026-04-09", max_days=30, reference_date=ref)
        d12 = dates.tech_recency_score("2026-04-03", max_days=30, reference_date=ref)
        d22 = dates.tech_recency_score("2026-03-24", max_days=30, reference_date=ref)
        d28 = dates.tech_recency_score("2026-03-18", max_days=30, reference_date=ref)
        d31 = dates.tech_recency_score("2026-03-15", max_days=30, reference_date=ref)

        self.assertEqual(d0, 100)
        self.assertGreaterEqual(d2, 93)
        self.assertGreaterEqual(d6, 82)
        self.assertTrue(d0 > d2 > d6 > d12 > d22 > d28 > d31)
        self.assertLessEqual(d28, 20)
        self.assertEqual(d31, 0)

    def test_signals_freshness_tech_latest_vs_evergreen(self) -> None:
        old_date = (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=25)).isoformat()
        item = schema.SourceItem(
            item_id="so-1",
            source="stackoverflow",
            title="Shader uniform buffer guide",
            body="Detailed tutorial",
            url="https://stackoverflow.com/questions/1",
            published_at=old_date,
        )
        tech_score = signals.freshness(item, "tech_latest")
        evergreen_score = signals.freshness(item, "evergreen_ok")
        self.assertLess(tech_score, 30)
        self.assertGreater(evergreen_score, tech_score + 20)

    def test_time_weight_presets_and_newer_tutorial_ranking(self) -> None:
        self.assertAlmostEqual(rerank.parse_time_order_weight("latest"), 0.25)
        self.assertAlmostEqual(rerank.parse_time_order_weight("strict"), 0.35)
        self.assertAlmostEqual(rerank.parse_time_order_weight("balanced"), 0.18)
        self.assertAlmostEqual(rerank.parse_time_order_weight("legacy"), 0.10)
        self.assertAlmostEqual(rerank.parse_time_order_weight("evergreen"), 0.08)
        self.assertAlmostEqual(rerank.parse_time_order_weight("0.30"), 0.30)

        today = dt.datetime.now(dt.timezone.utc).date()
        fresh_date = (today - dt.timedelta(days=2)).isoformat()
        stale_date = (today - dt.timedelta(days=26)).isoformat()

        fresh_item = schema.SourceItem(
            item_id="1",
            source="bilibili",
            title="Godot 4.4 Shader 最新实战教程",
            body="完整演示 Godot 4.4 Shader 新语法与性能优化",
            url="https://www.bilibili.com/video/BV1fresh",
            published_at=fresh_date,
        )
        stale_item = schema.SourceItem(
            item_id="2",
            source="bilibili",
            title="Godot 4 Shader 基础入门",
            body="上个月的入门视频",
            url="https://www.bilibili.com/video/BV1stale",
            published_at=stale_date,
        )
        noise_item = schema.SourceItem(
            item_id="3",
            source="bilibili",
            title="今日游戏杂谈 vlog",
            body="无关闲聊",
            url="https://www.bilibili.com/video/BV1noise",
            published_at=today.isoformat(),
        )

        fresh_tutorial = schema.Candidate(
            candidate_id="c-fresh",
            item_id="1",
            source="bilibili",
            sources=["bilibili"],
            title=fresh_item.title,
            url=fresh_item.url,
            snippet=fresh_item.body,
            subquery_labels=["primary"],
            native_ranks={"primary:bilibili": 2},
            local_relevance=0.78,
            freshness=dates.tech_recency_score(fresh_date),
            engagement=35,
            source_quality=0.84,
            rrf_score=0.02,
            rerank_score=78.0,
            source_items=[fresh_item],
        )
        older_popular = schema.Candidate(
            candidate_id="c-stale",
            item_id="2",
            source="bilibili",
            sources=["bilibili"],
            title=stale_item.title,
            url=stale_item.url,
            snippet=stale_item.body,
            subquery_labels=["primary"],
            native_ranks={"primary:bilibili": 1},
            local_relevance=0.78,
            freshness=dates.tech_recency_score(stale_date),
            engagement=75,
            source_quality=0.84,
            rrf_score=0.02,
            rerank_score=78.0,
            source_items=[stale_item],
        )
        offtopic_today = schema.Candidate(
            candidate_id="c-noise",
            item_id="3",
            source="bilibili",
            sources=["bilibili"],
            title=noise_item.title,
            url=noise_item.url,
            snippet=noise_item.body,
            subquery_labels=["primary"],
            native_ranks={"primary:bilibili": 3},
            local_relevance=0.05,
            freshness=100,
            engagement=60,
            source_quality=0.84,
            rrf_score=0.01,
            rerank_score=12.0,
            source_items=[noise_item],
        )

        rerank.set_time_order_weight("latest")
        score_fresh = rerank._final_score(fresh_tutorial)
        score_older = rerank._final_score(older_popular)
        score_noise = rerank._final_score(offtopic_today)

        self.assertGreater(score_fresh, score_older)
        self.assertGreater(score_older, score_noise)

        # Mature solution bonus elevates accepted Stack Overflow solutions & active repos.
        so_item = schema.SourceItem(
            item_id="so-accepted",
            source="stackoverflow",
            title="Fix Godot 4 shader uniform array precision",
            body="Accepted solution",
            url="https://stackoverflow.com/questions/999",
            published_at=fresh_date,
            engagement={"score": 18, "answers": 4},
            metadata={"has_accepted_answer": True, "is_mature_solution": True},
        )
        so_candidate = schema.Candidate(
            candidate_id="c-so",
            item_id="so-accepted",
            source="stackoverflow",
            sources=["stackoverflow"],
            title=so_item.title,
            url=so_item.url,
            snippet=so_item.body,
            subquery_labels=["primary"],
            native_ranks={"primary:stackoverflow": 1},
            local_relevance=0.78,
            freshness=dates.tech_recency_score(fresh_date),
            engagement=35,
            source_quality=0.92,
            rrf_score=0.02,
            rerank_score=78.0,
            source_items=[so_item],
        )
        self.assertGreater(rerank._mature_solution_bonus(so_candidate), 2.5)
        self.assertEqual(rerank._mature_solution_bonus(offtopic_today), 0.0)


class DouyinModuleTests(unittest.TestCase):
    def test_parse_douyin_url_and_snowflake_timestamp(self) -> None:
        expected_ts = 1775001600  # 2026-04-01 00:00:00 UTC
        aweme_id = str((expected_ts << 32) | 98765)

        cases = [
            (f"https://www.douyin.com/video/{aweme_id}?ug_source=copy", "video"),
            (f"https://www.douyin.com/note/{aweme_id}", "note"),
            (f"https://m.douyin.com/share/note/{aweme_id}?iid=1", "note"),
            (f"https://www.iesdouyin.com/share/video/{aweme_id}/", "video"),
            (f"https://www.douyin.com/discover?modal_id={aweme_id}", "video"),
        ]
        for raw_url, expected_kind in cases:
            parsed = douyin.parse_douyin_url(raw_url)
            self.assertIsNotNone(parsed, raw_url)
            kind, aid = parsed
            self.assertEqual(aid, aweme_id)
            self.assertEqual(kind, expected_kind)
            self.assertIn(aweme_id, douyin.canonical_douyin_url(kind, aid))

        self.assertIsNone(douyin.parse_douyin_url("https://example.com/video/1234567890123456789"))
        self.assertEqual(douyin.timestamp_from_aweme_id(aweme_id), float(expected_ts))
        self.assertEqual(douyin.date_from_aweme_id(aweme_id), "2026-04-01")

    def test_hydrate_router_data_and_file_input(self) -> None:
        expected_ts = 1775174400  # 2026-04-03 00:00:00 UTC
        aweme_id = str((expected_ts << 32) | 42)
        router_payload = {
            "loaderData": {
                "video_(id)/page": {
                    "videoInfoRes": {
                        "item_list": [
                            {
                                "aweme_id": aweme_id,
                                "desc": "3分钟搞懂 Claude Code MCP 配置实战 #程序员 #AI编程",
                                "create_time": expected_ts,
                                "author": {"nickname": "全栈老李"},
                                "text_extra": [
                                    {"hashtag_name": "程序员"},
                                    {"hashtag_name": "AI编程"},
                                ],
                                "statistics": {
                                    "digg_count": 1280,
                                    "comment_count": 96,
                                    "collect_count": 840,
                                    "share_count": 310,
                                },
                            }
                        ]
                    }
                }
            }
        }
        fake_html = (
            "<html><body><script>"
            f"window._ROUTER_DATA = {json.dumps(router_payload, ensure_ascii=False)}"
            "</script></body></html>"
        )
        with mock.patch.object(
            douyin.http, "open_request", return_value=_FakeHTTPResponse(fake_html)
        ):
            hydrated = douyin.hydrate_aweme("video", aweme_id)

        self.assertIsNotNone(hydrated)
        self.assertEqual(hydrated["author"], "全栈老李")
        self.assertEqual(hydrated["date"], "2026-04-03")
        self.assertEqual(hydrated["engagement"]["likes"], 1280)
        self.assertEqual(hydrated["engagement"]["saves"], 840)
        self.assertIn("AI编程", hydrated["hashtags"])

        items = normalize.normalize_source_items(
            "douyin", [hydrated], "2026-03-20", "2026-04-15"
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].engagement["saves"], 840)
        self.assertEqual(items[0].author, "全栈老李")

        with tempfile.TemporaryDirectory() as tmpdir:
            url_file = Path(tmpdir) / "douyin_urls.txt"
            url_file.write_text(
                f"https://www.douyin.com/video/{aweme_id}\n"
                f"https://www.douyin.com/note/{aweme_id}\n",
                encoding="utf-8",
            )
            loaded = douyin.read_douyin_urls_input(f"@{url_file}")
            self.assertEqual(len(loaded), 2)

            env_file = Path(tmpdir) / "shortform.json"
            env_file.write_text(
                json.dumps(
                    {
                        "schema": "devscout-shortform-urls/1",
                        "topic": "Claude Code MCP",
                        "urls": [
                            {"url": f"https://www.douyin.com/note/{aweme_id}"},
                            {"url": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AbCdEf123"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            envelope = shortform_envelope.read(str(env_file), "Claude Code MCP")
            self.assertEqual(len(envelope.douyin_posts), 2)


class NewDeveloperChannelsTests(unittest.TestCase):
    def test_bilibili_video_and_article_dual_search(self) -> None:
        stamp = int(dt.datetime(2026, 4, 10, 12, 0, tzinfo=dt.timezone.utc).timestamp())

        def fake_request(method, url, **kwargs):
            if "/finger/spi" in url:
                return {"code": 0, "data": {"b_3": "buvid3_test", "b_4": "buvid4_test"}}
            if "search_type=video" in url:
                return {
                    "code": 0,
                    "data": {
                        "result": [
                            {
                                "bvid": "BV1Godot44",
                                "aid": 1001,
                                "mid": 77,
                                "author": "技术UP主",
                                "title": "<em>Godot</em> 4.4 2D光影<em>Shader</em>保姆级<em>教程</em>",
                                "description": "从零实现法线贴图与水波反射教程",
                                "pubdate": stamp,
                                "play": 36000,
                                "like": 2100,
                                "favorites": 1850,
                                "review": 140,
                                "video_review": 320,
                                "duration": "18:24",
                                "tag": "Godot,Shader,游戏开发",
                            }
                        ]
                    },
                }
            if "search_type=article" in url:
                return {
                    "code": 0,
                    "data": {
                        "result": [
                            {
                                "id": 889900,
                                "mid": 88,
                                "category_name": "游戏开发",
                                "title": "<em>Godot</em> <em>Shader</em> 性能排查<em>教程</em>笔记",
                                "desc": "详解 uniform 分支开销与渲染批次合并",
                                "pub_time": stamp,
                                "view": 4200,
                                "like": 310,
                                "reply": 28,
                            }
                        ]
                    },
                }
            return {"code": 0, "data": {"result": []}}

        with mock.patch.object(bilibili.http, "request", side_effect=fake_request):
            res = bilibili.search_bilibili(
                "Godot Shader 教程", "2026-03-20", "2026-04-15", depth="default"
            )

        rows = res["items"]
        urls = {r["url"] for r in rows}
        self.assertIn("https://www.bilibili.com/video/BV1Godot44", urls)
        self.assertIn("https://www.bilibili.com/read/cv889900", urls)

        norm = normalize.normalize_source_items("bilibili", rows, "2026-03-20", "2026-04-15")
        self.assertEqual(len(norm), 2)
        video_item = next(i for i in norm if "BV1Godot44" in i.url)
        self.assertEqual(video_item.engagement["favorites"], 1850)

    def test_stackoverflow_search_cjk_strip_and_enrichment(self) -> None:
        stamp = int(dt.datetime(2026, 4, 8, 9, 0, tzinfo=dt.timezone.utc).timestamp())
        seen_queries: list[str] = []

        def fake_se_get(url, params, **kwargs):
            if "/search/advanced" in url:
                seen_queries.append(str(params.get("q") or ""))
                return {
                    "items": [
                        {
                            "question_id": 79001,
                            "title": "How to pass array of vectors to Godot 4 canvas_item shader?",
                            "link": "https://stackoverflow.com/questions/79001/how-to-pass-array",
                            "creation_date": stamp,
                            "last_activity_date": stamp,
                            "score": 14,
                            "answer_count": 2,
                            "view_count": 640,
                            "is_answered": True,
                            "accepted_answer_id": 79002,
                            "tags": ["godot", "glsl", "shader", "godot4"],
                            "owner": {"display_name": "shader_dev"},
                        }
                    ],
                    "has_more": False,
                }
            if "/answers" in url:
                return {
                    "items": [
                        {
                            "answer_id": 79002,
                            "question_id": 79001,
                            "is_accepted": True,
                            "score": 21,
                            "body": "<p>Use <code>global uniform</code> or a 1D sampler2D texture buffer.</p>",
                            "owner": {"display_name": "godot_maintainer"},
                        }
                    ]
                }
            return {"items": []}

        with mock.patch.object(stackoverflow, "_se_get", side_effect=fake_se_get):
            res = stackoverflow.search_stackoverflow(
                "Godot 4 shader 教程", "2026-03-20", "2026-04-15"
            )
            items = normalize.normalize_source_items(
                "stackoverflow", res["items"], "2026-03-20", "2026-04-15"
            )

        # Verify mixed CJK query had Chinese characters stripped for StackExchange API
        self.assertTrue(seen_queries)
        self.assertEqual(seen_queries[0], "Godot shader")
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0].metadata.get("has_accepted_answer"))
        top_comments = items[0].metadata.get("top_comments") or []
        self.assertEqual(len(top_comments), 1)
        self.assertIn("采纳方案", top_comments[0]["excerpt"])

    def test_csdn_segmentfault_lobsters_and_github_active_repos(self) -> None:
        # 1. CSDN canonical URL & saves normalization
        csdn_payload = {
            "result_vos": [
                {
                    "id": "147000111",
                    "title": "<em>LangGraph</em> 多智能体状态持久化实战<em>教程</em>",
                    "description": "本文完整演示 LangGraph SqliteSaver 与 PostgresSaver 在生产环境的配置与断点续跑方案。",
                    "url": "https://blog.csdn.net/dev_alice/article/details/147000111?spm=1001.2101",
                    "author": "dev_alice",
                    "create_time_str": "2026-04-11",
                    "view": "3200",
                    "digg": "85",
                    "comment": "12",
                    "collections": "140",
                }
            ]
        }
        with mock.patch.object(csdn.http, "request", return_value=csdn_payload):
            csdn_res = csdn.search_csdn("LangGraph 教程", "2026-03-20", "2026-04-15")
        csdn_rows = csdn_res["items"]
        self.assertEqual(len(csdn_rows), 1)
        self.assertEqual(csdn_rows[0]["url"], "https://blog.csdn.net/dev_alice/article/details/147000111")
        csdn_norm = normalize.normalize_source_items("csdn", csdn_rows, "2026-03-20", "2026-04-15")
        self.assertEqual(len(csdn_norm), 1)
        self.assertEqual(csdn_norm[0].engagement["saves"], 140)

        # 2. SegmentFault SSR HTML parsing
        sf_html = """
        <ul class="list-group">
          <li class="list-group-item">
            <a href="/a/1190000046123456"><h5>LangGraph 生产级工作流编排踩坑指南</h5></a>
            <div class="text-truncate-1">详细介绍 LangGraph 状态图循环控制、流式输出与超时重试策略。</div>
            <span>2026-04-09</span>
            <i class="fa-thumbs-up"></i><span>32</span>
          </li>
        </ul>
        """
        with mock.patch.object(
            segmentfault.http,
            "open_request",
            side_effect=lambda *a, **kw: _FakeHTTPResponse(sf_html),
        ):
            sf_res = segmentfault.search_segmentfault("LangGraph", "2026-03-20", "2026-04-15")
        sf_rows = sf_res["items"]
        self.assertEqual(len(sf_rows), 1)
        self.assertEqual(sf_rows[0]["url"], "https://segmentfault.com/a/1190000046123456")
        sf_norm = normalize.normalize_source_items("segmentfault", sf_rows, "2026-03-20", "2026-04-15")
        self.assertEqual(len(sf_norm), 1)

        # 3. Lobste.rs tag mapping & JSON story parsing
        tags = lobsters._infer_lobsters_tags("Rust async tokio performance")
        self.assertIn("rust", tags)
        lob_story = [
            {
                "short_id": "abc123",
                "title": "Structured Concurrency Patterns in Rust Tokio",
                "url": "https://example.dev/rust-tokio-patterns",
                "short_id_url": "https://lobste.rs/s/abc123",
                "created_at": "2026-04-10T10:30:00.000-05:00",
                "score": 47,
                "comment_count": 19,
                "description_plain": "Practical Rust Tokio cancellation safety lessons.",
                "submitter_user": "ferris",
                "tags": ["rust", "programming"],
            }
        ]
        with mock.patch.object(lobsters, "_fetch_feed", return_value=lob_story):
            lob_res = lobsters.search_lobsters("Rust Tokio", "2026-03-20", "2026-04-15")
        lob_rows = lob_res["items"]
        self.assertEqual(len(lob_rows), 1)
        lob_norm = normalize.normalize_source_items("lobsters", lob_rows, "2026-03-20", "2026-04-15")
        self.assertEqual(len(lob_norm), 1)

        # 4. GitHub active repositories search
        gh_repo_payload = {
            "items": [
                {
                    "id": 556677,
                    "full_name": "langchain-ai/langgraph-example",
                    "html_url": "https://github.com/langchain-ai/langgraph-example",
                    "description": "Production multi-agent workflow starter template with LangGraph",
                    "stargazers_count": 680,
                    "forks_count": 92,
                    "open_issues_count": 8,
                    "language": "Python",
                    "topics": ["langgraph", "agents", "tutorial"],
                    "pushed_at": "2026-04-12T08:00:00Z",
                    "created_at": "2026-02-10T08:00:00Z",
                    "owner": {"login": "langchain-ai"},
                }
            ]
        }
        with mock.patch.object(github, "_fetch_json", return_value=gh_repo_payload):
            repo_rows = github.search_active_repositories(
                "LangGraph", "2026-03-20", "2026-04-15", token="fake-token"
            )
        self.assertEqual(len(repo_rows), 1)
        self.assertTrue(repo_rows[0]["metadata"]["is_active_repo"])
        self.assertTrue(repo_rows[0]["metadata"]["is_mature_solution"])
        gh_norm = normalize.normalize_source_items("github", repo_rows, "2026-03-20", "2026-04-15")
        self.assertEqual(len(gh_norm), 1)
        self.assertTrue(gh_norm[0].metadata.get("is_active_repo"))


class PlannerAndPipelineIntegrationTests(unittest.TestCase):
    def test_default_developer_sources_and_bilingual_plan(self) -> None:
        diag = pipeline.diagnose({}, requested_sources=None, safe=True)
        avail = set(diag["available_sources"])
        expected_dev_channels = {
            "reddit",
            "hackernews",
            "github",
            "stackoverflow",
            "devto",
            "lobsters",
            "bilibili",
            "douyin",
            "juejin",
            "v2ex",
            "csdn",
            "segmentfault",
        }
        self.assertTrue(expected_dev_channels.issubset(avail), f"Missing: {expected_dev_channels - avail}")
        self.assertNotIn("polymarket", avail)

        plan = planner.plan_query(
            topic="Godot 4 shader 教程",
            available_sources=sorted(expected_dev_channels),
            requested_sources=None,
            depth="default",
            provider=None,
            model=None,
        )
        self.assertEqual(plan.freshness_mode, "tech_latest")
        self.assertEqual(plan.intent, "how_to")
        labels = [sq.label for sq in plan.subqueries]
        self.assertIn("primary", labels)
        self.assertIn("global-tech", labels)

        primary_sq = next(sq for sq in plan.subqueries if sq.label == "primary")
        global_sq = next(sq for sq in plan.subqueries if sq.label == "global-tech")
        self.assertIn("bilibili", primary_sq.sources)
        self.assertIn("douyin", primary_sq.sources)
        self.assertNotIn("lobsters", primary_sq.sources)
        self.assertEqual(global_sq.search_query, "Godot 4 shader")
        self.assertIn("stackoverflow", global_sq.sources)
        self.assertIn("lobsters", global_sq.sources)

        # Pure Chinese technical topic maps to English technical keywords for global lanes.
        cn_plan = planner.plan_query(
            topic="大模型 向量数据库 选型 教程",
            available_sources=sorted(expected_dev_channels),
            requested_sources=None,
            depth="default",
            provider=None,
            model=None,
        )
        cn_global = next((sq for sq in cn_plan.subqueries if sq.label == "global-tech"), None)
        self.assertIsNotNone(cn_global)
        self.assertIn("LLM", cn_global.search_query)
        self.assertIn("vector database", cn_global.search_query)

    def test_chinese_low_signal_filtering_and_bilingual_synonyms(self) -> None:
        # Unrelated tutorial should be capped below floor even when sharing "教程".
        off_topic = relevance.token_overlap_relevance("Godot 4 shader 教程", "Python 零基础入门教程")
        self.assertLessEqual(off_topic, relevance.GENERIC_ONLY_CAP)

        # Bilingual synonym matching ("着色器" <-> "shader").
        syn_score = relevance.token_overlap_relevance("Godot shader 教程", "Godot 2D 着色器实战指南")
        self.assertGreaterEqual(syn_score, 0.45)

    def test_window_days_and_finalization_enrichment_safety(self) -> None:
        self.assertEqual(dates.window_days("2026-04-01", "2026-04-15"), 14)
        self.assertEqual(dates.window_days("2026-01-01", "2026-04-01"), 90)
        self.assertEqual(dates.window_days(None, None, default=30), 30)

        # Stack Overflow & Lobsters enrich_source_items exist and safely skip already-enriched items.
        so_item = schema.SourceItem(
            item_id="12345",
            source="stackoverflow",
            title="FastAPI async dependency error",
            body="body",
            url="https://stackoverflow.com/questions/12345",
            author="dev_alice",
            container="stackoverflow.com",
            engagement={"score": 5, "answers": 2},
            metadata={"question_id": 12345},
        )
        with mock.patch.object(
            stackoverflow,
            "_fetch_answers_by_qid",
            return_value={
                "12345": [
                    {
                        "author": "maintainer",
                        "excerpt": "[✓ 采纳方案] Use yield inside async context manager.",
                        "score": 12,
                        "is_accepted": True,
                        "url": "https://stackoverflow.com/a/999",
                    }
                ]
            },
        ):
            stackoverflow.enrich_source_items([so_item])
        self.assertTrue(so_item.metadata.get("top_comments"))

        lob_item = schema.SourceItem(
            item_id="xyz789",
            source="lobsters",
            title="Async Rust lessons",
            body="body",
            url="https://lobste.rs/s/xyz789",
            author="ferris",
            container="lobste.rs",
            engagement={"points": 20, "comments": 4},
            metadata={"short_id": "xyz789"},
        )
        with mock.patch.object(
            lobsters,
            "_fetch_story_comments",
            return_value=[{"author": "eng2", "excerpt": "Avoid holding mutex across await.", "score": 8, "url": "https://lobste.rs/s/xyz789#c_1"}],
        ):
            lobsters.enrich_source_items([lob_item])
        self.assertTrue(lob_item.metadata.get("top_comments"))

    def test_douyin_out_of_window_feedback_and_actor_display(self) -> None:
        old_ts = 1743465600  # 2025-04-01 UTC
        old_id = str((old_ts << 32) | 77)
        res = douyin.search_douyin(
            "Claude Code 教程",
            "2026-03-20",
            "2026-04-15",
            config={"_douyin_urls": [f"https://www.douyin.com/video/{old_id}"]},
        )
        self.assertEqual(res["items"], [])
        outcome = res.get("_source_outcome") or {}
        self.assertIn("Filtered 1 supplied Douyin URL", outcome.get("detail", ""))

        # Real creator name takes precedence over bare domain container.
        dy_item = schema.SourceItem(
            item_id=old_id,
            source="douyin",
            title="Claude Code 实战",
            body="desc",
            url=f"https://www.douyin.com/video/{old_id}",
            author="全栈老李",
            container="www.douyin.com",
        )
        self.assertEqual(render._raw_actor(dy_item), "全栈老李")

        # Dev register checklist aligns with developer brief structure.
        checklist = report_checklist.build("## Ranked Evidence Clusters", register="dev")
        self.assertIn("developer technical brief", checklist)
        self.assertNotIn("I'm now an expert on", checklist)

    def test_stackoverflow_recently_active_solution_in_window(self) -> None:
        old_created = int(dt.datetime(2025, 1, 10, tzinfo=dt.timezone.utc).timestamp())
        recent_activity = int(dt.datetime(2026, 4, 12, tzinfo=dt.timezone.utc).timestamp())
        se_payload = {
            "items": [
                {
                    "question_id": 778899,
                    "title": "How to fix FastAPI lifespan shutdown leak in Python 3.13",
                    "tags": ["python", "fastapi"],
                    "creation_date": old_created,
                    "last_activity_date": recent_activity,
                    "is_answered": True,
                    "accepted_answer_id": 889900,
                    "answer_count": 3,
                    "score": 14,
                    "view_count": 2100,
                    "owner": {"display_name": "pydev"},
                }
            ]
        }
        with mock.patch.object(stackoverflow, "_se_get", return_value=se_payload), mock.patch.object(
            stackoverflow, "_fetch_answers_by_qid", return_value={}
        ):
            res = stackoverflow.search_stackoverflow("FastAPI lifespan", "2026-03-20", "2026-04-15")
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["date"], "2026-04-12")
        self.assertIn("近期更新解答", res["items"][0]["text"])
        self.assertTrue(res["items"][0]["metadata"]["recently_updated_solution"])

    def test_mock_pipeline_end_to_end_with_new_sources(self) -> None:
        report = pipeline.run(
            topic="Godot 4 shader 教程",
            config={"_time_weight_mode": "latest"},
            depth="default",
            mock=True,
        )
        self.assertTrue(len(report.ranked_candidates) > 0)
        by_source = report.items_by_source
        for src in ("bilibili", "douyin", "stackoverflow", "csdn", "segmentfault", "lobsters", "juejin", "v2ex"):
            self.assertIn(src, by_source, f"Expected mock items for {src}")
            self.assertGreater(len(by_source[src]), 0, f"Empty mock items for {src}")

    def test_douyin_shipin_tuwen_paths_bom_and_unresolved_diagnostics(self) -> None:
        expected_ts = 1775174400  # 2026-04-03 UTC
        aweme_id = str((expected_ts << 32) | 55)
        self.assertEqual(
            douyin.parse_douyin_url(f"https://www.douyin.com/shipin/{aweme_id}"),
            ("video", aweme_id),
        )
        self.assertEqual(
            douyin.parse_douyin_url(f"https://www.douyin.com/tuwen/{aweme_id}/"),
            ("note", aweme_id),
        )

        # UTF-8 BOM file input works cleanly on Windows PowerShell.
        with tempfile.TemporaryDirectory() as tmpdir:
            bom_file = Path(tmpdir) / "urls_bom.txt"
            bom_file.write_bytes(
                ("\ufeff" + f"https://www.douyin.com/shipin/{aweme_id}\n").encode("utf-8")
            )
            loaded = douyin.read_douyin_urls_input(f"@{bom_file}")
            self.assertEqual(loaded, [f"https://www.douyin.com/shipin/{aweme_id}"])

        # Unresolved supplied URLs surface explicit diagnostic reason instead of silent drop.
        with mock.patch.object(
            douyin,
            "_resolve_redirect_detail",
            return_value=(None, "redirect target not a Douyin post (www.douyin.com/search/test)"),
        ), mock.patch.object(
            douyin, "_discover_from_configured_apis", return_value=[]
        ):
            res = douyin.search_douyin(
                "Blender 穿模",
                "2026-03-20",
                "2026-04-15",
                config={
                    "_douyin_urls": ["https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"]
                },
                deadline=0.0,  # skip Tier 3 network in unit test
            )
        self.assertEqual(res["items"], [])
        detail = (res.get("_source_outcome") or {}).get("detail", "")
        self.assertIn("could not be resolved", detail)
        self.assertIn("www.douyin.com/search/test", detail)

    def test_github_bilingual_topical_floor_keeps_english_hits_drops_spam(self) -> None:
        raw_items = [
            {
                "id": 101,
                "html_url": "https://github.com/ahujasid/blender-mcp/issues/42",
                "title": "Fix animation clipping and mesh penetration in Blender MCP",
                "body": "BVHTree overlap check for animation frames",
                "created_at": "2026-04-10T10:00:00Z",
                "state": "open",
                "comments": 4,
                "reactions": {"total_count": 9},
                "labels": [],
                "user": {"login": "dev1"},
            },
            {
                "id": 102,
                "html_url": "https://github.com/qa-helpdesk-7/tickets/issues/999",
                "title": "PROMO CODE $5000 CLAIM NOW",
                "body": "blender animation clipping spam",
                "created_at": "2026-04-10T10:00:00Z",
                "state": "open",
                "comments": 0,
                "reactions": {"total_count": 50},
                "labels": [],
                "user": {"login": "spammer"},
            },
        ]
        envelope = {
            "items": raw_items,
            "context": {
                "core": "blender ai mcp animation clipping penetration",
                "from_date": "2026-03-20",
                "to_date": "2026-04-15",
                "count": 10,
            },
        }
        kept = github.parse_github_response(envelope, topic="Blender AI 3D动画自动解决穿模")
        self.assertEqual([it["url"] for it in kept], ["https://github.com/ahujasid/blender-mcp/issues/42"])

    def test_diagnose_has_github_requires_authenticated_token(self) -> None:
        with mock.patch.object(pipeline, "which", side_effect=lambda cmd: "/usr/bin/gh" if cmd == "gh" else None), \
                mock.patch.object(github, "has_stored_auth", return_value=False):
            diag_unauth = pipeline.diagnose({}, requested_sources=["github"], safe=True)
        self.assertFalse(diag_unauth["has_github"])
        self.assertTrue(diag_unauth["external_commands"]["gh"])

        with mock.patch.object(pipeline, "which", side_effect=lambda cmd: "/usr/bin/gh" if cmd == "gh" else None), \
                mock.patch.object(github, "has_stored_auth", return_value=True):
            diag_auth = pipeline.diagnose({}, requested_sources=["github"], safe=True)
        self.assertTrue(diag_auth["has_github"])

        # Verify has_stored_auth reads gh hosts.yml without spawning subprocesses.
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict("os.environ", {"GH_CONFIG_DIR": tmpdir, "GITHUB_TOKEN": "", "GH_TOKEN": ""}, clear=False), \
                    mock.patch.object(github.env, "read_secret_env", return_value=None):
                self.assertFalse(github.has_stored_auth())
                (Path(tmpdir) / "hosts.yml").write_text(
                    "github.com:\n    user: octocat\n    git_protocol: https\n",
                    encoding="utf-8",
                )
                self.assertTrue(github.has_stored_auth())

    def test_stackoverflow_evergreen_accepted_fallback_and_normalize_passthrough(self) -> None:
        classic_ts = int(dt.datetime(2023, 5, 14, tzinfo=dt.timezone.utc).timestamp())

        def fake_se_get(url, params, **kwargs):
            if "/search/advanced" in url:
                # Narrow 30-day window returns 0; evergreen fallback (no fromdate) returns classic accepted Q&A.
                if params.get("fromdate") is not None:
                    return {"items": []}
                return {
                    "items": [
                        {
                            "question_id": 654321,
                            "title": "Using BVHTree overlap in Blender Python to detect mesh intersection",
                            "tags": ["blender", "python", "bmesh"],
                            "creation_date": classic_ts,
                            "last_activity_date": classic_ts,
                            "is_answered": True,
                            "accepted_answer_id": 654322,
                            "answer_count": 3,
                            "score": 42,
                            "view_count": 18000,
                            "owner": {"display_name": "mesh_guru"},
                        }
                    ]
                }
            if "/answers" in url:
                return {
                    "items": [
                        {
                            "answer_id": 654322,
                            "question_id": 654321,
                            "is_accepted": True,
                            "score": 51,
                            "body": "<p>Transform mesh with <code>matrix_world</code> then call <code>bvh1.overlap(bvh2)</code>.</p>",
                            "owner": {"display_name": "bmesh_dev"},
                        }
                    ]
                }
            return {"items": []}

        with mock.patch.object(stackoverflow, "_se_get", side_effect=fake_se_get):
            res = stackoverflow.search_stackoverflow(
                "Blender python BVHTree mesh intersection animation collision",
                "2026-03-20",
                "2026-04-15",
            )
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["date"], "2023-05-14")
        self.assertTrue(res["items"][0]["metadata"]["evergreen_fallback"])
        self.assertIn("已采纳经典解答", res["items"][0]["text"])

        norm = normalize.normalize_source_items(
            "stackoverflow", res["items"], "2026-03-20", "2026-04-15"
        )
        self.assertEqual(len(norm), 1)
        self.assertEqual(norm[0].published_at, "2023-05-14")

    def test_plan_cli_accepts_utf8_bom_stdin_and_file(self) -> None:
        import devscout as cli

        plan_payload = {
            "intent": "how_to",
            "freshness_mode": "tech_latest",
            "cluster_mode": "workflow",
            "subqueries": [
                {
                    "label": "cn",
                    "search_query": "Blender 穿模",
                    "ranking_query": "Blender 穿模 修复",
                    "sources": ["bilibili"],
                    "weight": 1.0,
                }
            ],
        }
        comp_payload = {"Blender": {"context": "3d animation"}}
        bom_plan_bytes = ("\ufeff" + json.dumps(plan_payload, ensure_ascii=False)).encode("utf-8")
        bom_comp_bytes = ("\ufeff" + json.dumps(comp_payload, ensure_ascii=False)).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmpdir:
            plan_path = Path(tmpdir) / "plan_bom.json"
            comp_path = Path(tmpdir) / "comp_bom.json"
            plan_path.write_bytes(bom_plan_bytes)
            comp_path.write_bytes(bom_comp_bytes)

            parsed_comp = cli.parse_competitors_plan(str(comp_path))
            self.assertIn("blender", parsed_comp)

            # Verify --plan file and --plan - stdin with UTF-8 BOM both pass --preflight cleanly.
            with mock.patch.object(
                sys, "argv", ["devscout.py", "Blender 穿模", "--plan", str(plan_path), "--preflight", "--emit=json"]
            ), mock.patch("sys.stdout", new_callable=io.StringIO):
                rc_file = cli.main()
            self.assertEqual(rc_file, 0)

            fake_stdin = mock.Mock()
            fake_stdin.buffer = io.BytesIO(bom_plan_bytes)
            with mock.patch.object(
                sys, "argv", ["devscout.py", "Blender 穿模", "--plan", "-", "--preflight", "--emit=json"]
            ), mock.patch("sys.stdin", fake_stdin), mock.patch("sys.stdout", new_callable=io.StringIO):
                rc_stdin = cli.main()
            self.assertEqual(rc_stdin, 0)


if __name__ == "__main__":
    unittest.main()
