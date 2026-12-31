"""Regression coverage for named components of a cross-language build plan."""

from unittest.mock import patch

from lib import fusion, github, pipeline, rerank, schema


def _repo(slug, stars, *, date="2026-03-01", archived=False):
    return {
        "full_name": slug, "description": "JavaScript audio analysis",
        "stargazers_count": stars, "pushed_at": date + "T00:00:00Z",
        "archived": archived,
    }


def _search(query, repos, ranking_query=""):
    with patch.object(github, "_fetch_json", return_value={"items": repos}):
        return github.search_active_repositories(
            query, "2023-01-01", "2026-03-01", depth="quick", token="test",
            ranking_query=ranking_query,
        )


def test_named_components_survive_local_reranking_of_a_chinese_build_request():
    topic = "做个跟着音乐跳动的粒子星系，重拍时从一个点炸成银河。"
    queries = [
        schema.SubQuery("audio", "Meyda", "JavaScript web audio analysis onsets FFT Meyda audio features", ["github"]),
        schema.SubQuery("gpu", "three.js", "Three.js webgl javascript 3d galaxy particles GPU Points", ["github"]),
    ]
    plan = schema.QueryPlan("how_to", "evergreen_ok", "workflow", topic, queries, {})
    streams = {}
    for query, slug in zip(queries, ["meyda/meyda", "mrdoob/three.js"]):
        repos = [_repo(slug, 1500, date="2024-07-15"), _repo(slug + "-demo", 50)]
        rows = _search(query.search_query, repos)
        items = pipeline._normalize_score_dedupe(
            "github", rows, "2023-01-01", "2026-03-01", plan.freshness_mode, query.ranking_query,
        )
        streams[query.label, "github"] = items
    ranked = rerank.rerank_candidates(
        topic=topic, plan=plan, candidates=fusion.weighted_rrf(streams, plan, pool_limit=15),
        provider=None, model=None, shortlist_size=12,
    )
    visible = rerank.prune_fallback_entity_misses(ranked, topic=topic)
    assert {item.url for item in visible} == {
        "https://github.com/meyda/meyda", "https://github.com/mrdoob/three.js",
    }


def test_exact_project_survives_cap_without_exempting_forks_or_stale_results():
    repos = [_repo(f"user{i}/meyda-demo", 2000) for i in range(7)]
    repos += [
        _repo("old/meyda", 9000, date="2022-12-31"),
        _repo("archived/meyda", 8000, archived=True),
        _repo("copy/meyda", 40),
        _repo("meyda/meyda", 1500, date="2024-07-15"),
    ]
    rows = _search("meyda", repos)
    assert len(rows) == 6
    assert rows[0]["container"] == "meyda/meyda"
    assert not any(row["container"] in {"old/meyda", "archived/meyda"} for row in rows)
    for query, expected in [("meyda", ["meyda/meyda"]), ("meyda tutorial", [])]:
        rows = _search(query, repos[-4:])
        assert [r["container"] for r in rows if r["metadata"].get("grounding_exempt")] == expected


def test_capability_search_scores_recency_over_requested_window():
    repos = [_repo("org/audio-engine", 2500, date="2026-01-15")]
    repos += [_repo(f"user{i}/audio-demo", 5) for i in range(6)]
    rows = _search("audio analysis", repos)
    assert rows[0]["container"] == "org/audio-engine"
    assert not any(row["metadata"].get("grounding_exempt") for row in rows)


def test_platform_match_gets_one_slot_without_bypassing_relevance_checks():
    demos = [dict(_repo(f"user{i}/audio-demo", 2000), language="Python",
                  description="Audio analysis") for i in range(6)]
    browser = dict(_repo("org/audio-web", 12, date="2023-03-01"), language="JavaScript")
    rows = _search("audio analysis", demos + [browser], "JavaScript audio analysis")
    assert len(rows) == 6
    assert rows[-1]["container"] == "org/audio-web"
    assert not rows[-1]["metadata"].get("grounding_exempt")
