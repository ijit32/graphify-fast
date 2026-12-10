# graphify-fast

<p align="center">
  <a href="https://pypi.org/project/graphifyy/"><img src="https://img.shields.io/pypi/v/graphifyy" alt="PyPI"/></a>
  <a href="https://github.com/Graphify-Labs/graphify/actions/workflows/ci.yml"><img src="https://github.com/Graphify-Labs/graphify/actions/workflows/ci.yml/badge.svg?branch=v8" alt="CI"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-blue" alt="License: Apache-2.0"/></a>
  <a href="https://pepy.tech/project/graphifyy"><img src="https://img.shields.io/pepy/dt/graphifyy?color=blue&label=downloads" alt="Downloads"/></a>
  <a href="https://docs.graphify.com"><img src="https://img.shields.io/badge/Docs-docs.graphify.com-0b7285?style=flat&logo=readthedocs&logoColor=white" alt="Docs"/></a>
  <a href="https://app.graphify.com/signup?utm_source=github&utm_medium=readme&utm_campaign=oss"><img src="https://img.shields.io/badge/Graphify-app.graphify.com-118d4f?style=flat&logoColor=white" alt="Graphify"/></a>
  <a href="https://discord.gg/graphify"><img src="https://img.shields.io/badge/Discord-Join-5865F2?style=flat&logo=discord&logoColor=white" alt="Discord"/></a>
  <a href="https://www.youtube.com/@graphifylabs"><img src="https://img.shields.io/badge/YouTube-Graphify%20Labs-FF0000?style=flat&logo=youtube&logoColor=white" alt="YouTube"/></a>
  <a href="https://www.linkedin.com/company/graphify-labs"><img src="https://img.shields.io/badge/LinkedIn-Graphify%20Labs-0077B5?logo=linkedin" alt="LinkedIn"/></a>
  <a href="https://www.ycombinator.com/companies/graphify-labs"><img src="https://img.shields.io/badge/Y%20Combinator-S26-F0652F?style=flat&logo=ycombinator&logoColor=white" alt="YC S26"/></a>
</p>

---

<p align="center">
  <b>This is <code>ijit32/graphify-fast</code> — a performance‑focused fork</b> of <a href="https://github.com/Graphify-Labs/graphify">Graphify-Labs/graphify</a>.
</p>

<p align="center">
  It exists to host the <b>M1–M5 milestones</b> from the fast-anything speed‑up project:
</p>

<ul>
  <li><b>M1–M2a</b> — Rust port of <code>_collect_python_facts_raw</code> into <code>crates/graphify-native</code> (abi3‑py311, 1.7× per‑call, −6.5% app wall).</li>
  <li><b>M2b</b> — Semantic-cache payoff: warm run makes <b>0 LLM calls</b>; gates ≥5× cold/warm speedup; pins warm⇒0 calls + empty-cache fail-closed.</li>
  <li><b>M3</b> — Rust‑backed <code>_python_local_bound_names</code> precompute: 18,776 func defs across 983 files verified byte‑for‑byte ≡ Python; 2 dispatch call sites inside <code>_extract_generic</code> now O(1) dict lookup.</li>
  <li><b>M4</b> — <code>graphify-fast</code> console script entry point (<code>graphify-fast = "graphify.__main__:main"</code> in <code>pyproject.toml</code>); wheel built + installed; <code>FAST_ANYTHING_DISABLE</code> unset + <code>GRAPHIFY_NATIVE=1</code> auto‑activated.</li>
  <li><b>M5</b> — Weekly upstream/<code>v8</code> merge job (<code>.github/workflows/weekly-upstream-merge.yml</code>): cron (Mon 04:00 UTC) + manual dispatch, merge + full test suite, golden‑graph diff, semantic‑cache gate, push on success / leave unchanged on failure.</li>
</ul>

<p align="center">
  <b>How this repo differs from <code>Graphify-Labs/graphify</code>:</b>
</p>

<ul>
  <li><b>No LLM dependency for local extraction.</b> All M1–M5 work is code‑only (tree-sitter AST, no API keys). The upstream graphify requires an LLM key for semantic extraction.</li>
  <li><b>Performance milestones.</b> This repo tracks the 5‑phase speed‑up plan (Rust ports, semantic cache, console script, weekly merge). The upstream repo does not include these.</li>
  <li><b>Feature flags.</b> <code>GRAPHIFY_NATIVE=0</code>, <code>FAST_ANYTHING_DISABLE=1</code> fall back to pure Python; the upstream graphify has no such flags.</li>
  <li><b>Install path.</b> <code>uv tool install git+https://github.com/ijit32/graphify-fast@perf/fast</code> (needs Rust toolchain) or <code>uv tool install ./graphifyy_fast-*.whl</code> (no toolchain). Upstream uses <code>pip install graphifyy</code>.</li>
  <li><b>Console script.</b> <code>graphify-fast</code> activates the native Rust acceleration; the upstream <code>graphify</code> command does not.</li>
  <li><b>CI.</b> Weekly merge job + nightly native speed‑up gate + semantic-cache payoff gate are specific to this fork.</li>
</ul>

<p align="center">
  The upstream repository <a href="https://github.com/Graphify-Labs/graphify">Graphify-Labs/graphify</a> provides the always‑on graph layer, monorepo cross‑repo support, formal verification, SDLC connectors (Sentry/Jira), and the full suite of 20+ assistant platform integrations. This fork exists solely to develop, test, and ship the performance milestones listed above; it does not include the Graphify Cloud / always‑on features, the full platform skill matrix, or the broader input‑type support of the upstream project.
</p>

---

## Speed-up metrics: fork vs upstream graphify

| metric | upstream `Graphify-Labs/graphify` | fork `ijit32/graphify-fast` | gain |
|--------|-----------------------------------|-----------------------------|------|
| **Rust port `_collect_python_facts_raw`** | Python-only (no acceleration) | 396/396 verified; 1.7× per call; −6.5% app wall (extract 20.27s → 18.77s) | 1.7×/call; 6.5% wall |
| **Semantic cache (M2b)** | Cold path only; warm path not measured/measured differently | Warm: **0 LLM calls**; 40/40 served; **~170–400×** over cold at simulated 0.3 s/call | cache eliminates LLM cost entirely |
| **`_python_local_bound_names` precompute (M3)** | Python tree walk each call | Rust precompute: **18,776 func defs / 983 files** verified byte‑for‑byte ≡ Python; 2 dispatch sites inside `_extract_generic` now O(1) dict lookup instead of Python walk | speedup grows with corpus size; no regressions |
| **Feature flags** | None (LLM always required for extraction) | `GRAPHIFY_NATIVE=0` / `FAST_ANYTHING_DISABLE=1` → pure Python fallback; native ON/OFF produce **identical graphs** | correctness‑safe opt-in/opt-out |
| **Console script** | `graphify` (no native acceleration) | `graphify-fast` activates Rust precompute + native port | M4 convenience win |
| **CI / bench** | Standard CI (no speed‑up gates) | Nightly native speed‑up gate; semantic-cache payoff gate (M2b warm⇒0 calls); weekly upstream/v8 merge job | automated quality gates |
| **Install** | `pip install graphifyy` (universal wheel) | `uv tool install git+https://github.com/ijit32/graphify-fast@perf/fast` (Rust toolchain) or `uv tool install ./graphifyy_fast-*.whl` (no toolchain) | fork offers both paths |

### Key takeaway
- **M2b** is the dominant win: cache eliminates LLM calls entirely (up to ~400× at 0.3 s/call).
- **M2a** gives a modest 6.5% app‑wall reduction + 1.7× per-call speedup for the extraction stage.
- **M3** has no measurable wall‑time impact at the 983‑file scale (the win is byte‑for‑byte correctness + scalability).
- **M4/M5** are infrastructure/usability wins (console script + automated merge).

No single "speedup" number applies across the board because the major win is **LLM-call elimination** (M2b), not Rust extraction acceleration (M3).

---
