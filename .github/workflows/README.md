# Fork CI (perf/fast)

Fork-owned workflows:

| Workflow | Trigger | What it protects |
| --- | --- | --- |
| `ci.yml` | push/PR to `perf/fast` and `main`, manual | Python suite, Rust crate build/test, native-vs-Python golden graph |
| `nightly-bench.yml` | daily cron, manual | the Rust port's speed-up over the pure-Python fallback |
| `weekly-upstream-merge.yml` | weekly cron, manual | merges `upstream/v8` into `perf/fast`, runs the full suite + gates, then fast-forwards `main` |
| `publish-pypi.yml` | push of a `v*` tag | builds sdist+wheel and uploads `graphify-fast` to PyPI (`PYPI_TOKEN`) |

Unchanged upstream workflows: `pr-management.yml`, `welcome.yml`,
`release-graph.yml`. Upstream's `publish.yml` (trusted publishing for the
`graphifyy` package) was removed: its PyPI publisher is scoped to
`Graphify-Labs/graphify`, so it could never publish this fork.

`main` is a mirror of `perf/fast`: commit to `perf/fast` only, and the weekly
job fast-forwards `main` (a diverged `main` makes that job fail loudly instead
of being overwritten).

`ci.yml` here replaces the upstream multi-version (`v1`..`v8`) matrix and the
skillgen jobs; upstream keeps those at
`upstream/main:.github/workflows/ci.yml` (`git show upstream/main:.github/workflows/ci.yml`).

## The fork CI tools

`tools/ci_golden_diff.py` runs the local pipeline twice for a corpus — once with
the Rust extension (`GRAPHIFY_NATIVE=1`) and once with the fallback
(`GRAPHIFY_NATIVE=0`) — and diffs the two `graph.json` files:

* nodes are keyed by `id`, all attributes compared except `community` (cluster
  numbering is not stable) and `source_location` (line numbers move when source
  is edited);
* edges are keyed by `(source, target, relation, context, confidence,
  source_file)` and compared as a payload multiset per key;
* `--ignore-source SUFFIX` (repeatable) skips nodes/edges whose `source_file`
  ends with `SUFFIX`; the default is the loader file
  `graphify/extractors/resolution.py` (also matched as
  `extractors/resolution.py` for the `graphify` corpus root), because that file
  hosts the native loader under test.

It exits 0 on a match, 1 on a difference (up to 20 printed), 2 if the native
extension did not load — a missing build must not pass as a trivial
Python-vs-Python comparison. Compare two existing graphs with
`--before/--after`; generate both sides with `--generate --corpus PATH`.

`tools/ci_bench.py` runs the pipeline `--runs` times per path, alternating
native and Python, one fresh temp out-dir per run (cold cache, like
`tools/bench_pipeline.py` without `--warm`), and reports medians. It exits 1 if
the native median is not at least `--min-speedup` (default `1.03`) faster than
Python, or if it regresses by more than `--max-regression` (default `0.02`).
Three runs is the recommended minimum on shared runners; `--runs 1` is only for
smoke-testing the tool.

`tools/bench_semantic_cache.py` measures the semantic-cache payoff: it runs a
corpus cold (empty cache, fake provider that pays `--sleep` per call) and warm
(`check_semantic_cache` first, dispatching only the uncached remainder). A
healthy cache makes the warm run do **0 LLM calls**; the tool hard-fails if it
does not (fail closed), and gates the cold/warm wall ratio on `--min-speedup`
(default `5.0`). It runs in the nightly `native-speedup` job.

## Notes

* CI never creates or reads `.fast/` (gitignored); it builds the tracked crate
  with `tools/build_native.sh`, which writes `native/lib/` (also gitignored).
* The crate is looked up in `crates/graphify-native/` first, then
  `native/python_facts/`, so both packaging layouts work. If neither exists the
  Rust jobs are skipped rather than failed.
* `cargo clippy -D warnings` is not gated: the generated port has pre-existing
  `non_snake_case` and `collapsible_if` findings.
* Run everything locally with `.venv/bin/python ...`; nothing here needs
  `fast-anything`.
