# Changelog

All notable changes to **DevScout（技术斥候）** are documented in this file.

<!-- towncrier release notes start -->

## [1.0.0] - 2026-12-25

### Added
- Initial public release of **DevScout（技术斥候）**, co-developed by **koishi514-kami & Antigravity**.
- Out-of-the-box 12-channel bilingual developer & tutorial search matrix (Bilibili, Douyin, Juejin, V2EX, CSDN, SegmentFault, GitHub active repos + issues/PRs, Stack Overflow accepted answers, Hacker News, Lobste.rs, Reddit, dev.to) with zero API keys and zero third-party Python dependencies.
- Nonlinear recency decay (`tech_recency_score`), configurable `--time-weight` presets (`strict` / `latest` / `balanced` / `legacy` / `evergreen`), and mature-solution bonuses.
- Cross-agent Visual Settings Console (`devscout.py settings`), Antigravity native sidecar panel, and headless configuration CLI (`devscout.py config`).
- Multi-platform installer (`scripts/install_plugin.py`) and `npx skills add koishi514-kami/DevScout` support.
