# Baseline — 2026-12-09

Environment: Intel i5-4570S (4 cores / 4 threads, 2.90 GHz), 7.7 GiB RAM,
Linux 6.8.0-124, Python 3.11.15, upstream `v8` `10e7522e` (0.9.129).
Cold extraction cache for every run. `GRAPHIFY_MAX_WORKERS` unset.

## Local pipeline, `graphify/` (250 files, 6304 nodes, 12122 edges, 388 communities)

| stage | workers=1 mean (2 runs) | workers=0 (cpu_count) mean (2 runs) |
|---|---:|---:|
| collect | 0.039 | 0.039 |
| extract | **27.326** | **12.773** |
| build | 0.307 | 0.304 |
| cluster | 0.218 | 0.243 |
| analyze | 0.072 | 0.072 |
| questions | 0.298 | 0.273 |
| report | 0.042 | 0.043 |
| json | 0.314 | 0.297 |
| **total** | **28.615** | **14.043** |

## Local pipeline, whole repo (1400 files, 30121 nodes, 65179 edges)

| stage | workers=1 (1 run) | workers=0 (1 run) |
|---|---:|---:|
| collect | 0.199 | 0.200 |
| extract | **69.619** | **32.786** |
| build | 1.984 | 1.883 |
| cluster | 1.530 | 1.454 |
| analyze | 0.454 | 0.438 |
| questions | 1.086 | 1.028 |
| report | 0.252 | 0.245 |
| json | 1.657 | 1.581 |
| **total** | **76.782** | **39.616** |

## Local pipeline, `docs/` (34 files, 930 nodes, 959 edges, 33 communities)

workers=1: extract 0.367, build 0.034, cluster 0.016, analyze 0.003,
**questions 1.989**, report 0.009, json 0.032, total 2.475.

`suggest_questions` spends ~2s on a 930-node doc graph — larger than extraction
on that corpus. Candidate outside the original list.

## CLI end-to-end

`python -m graphify extract graphify --code-only --out <tmp>`: **16.281 s**
(1 run). Faster than the serial profile because the CLI extraction default uses
`cpu_count` workers. Startup + full pipeline included.

## OSS corpora (workers=0, 1 run each)

| corpus | files | nodes | extract | total |
|---|---:|---:|---:|---:|
| pallets/flask (shallow) | 104 | 2336 | 1.876 | 2.407 |
| pallets/jinja (shallow) | 73 | 2624 | 2.302 | 2.926 |

Monorepo >5k files: deferred (needs a dedicated corpus checkout and ~10 min
serial runtime on this host).

## Semantic path, fake provider

`tools/bench_semantic.py`, valid empty extraction, `--concurrency 4`.

| corpus | files | calls | fake latency | wall | ideal network | local overhead |
|---|---:|---:|---:|---:|---:|---:|
| `docs/` | 30 | 7 | 0.0 s | 0.239 s | 0.000 s | **0.239 s** |
| `docs/` | 30 | 7 | 0.3 s | 0.855 s | 0.525 s | **0.330 s** |
| repo docs | 60 | 13 | 0.0 s | 0.637 s | 0.000 s | **0.637 s** |

### Warm semantic-cache payoff

A fully-cached corpus makes **0 LLM calls** (M2b's "cache-hit >=5x" goal).
`tools/bench_semantic_cache.py` runs a corpus cold (empty cache, fake provider
paying `--sleep`/call) and warm (`check_semantic_cache` first, dispatching only
the uncached remainder):

| corpus | files | cold calls | warm calls | warm served | cold wall | warm wall | payoff |
|---|---:|---:|---:|---:|---:|---:|---:|
| `graphify/` | 40 | 60 | 0 | 40/40 | ~9.1 s | ~0.05 s | ~170-400x |

The ~hundreds-of-x payoff at a simulated 0.3 s/call is the network the cache
removes; the durable invariant is `warm_calls == 0` (gated in
`nightly-bench.yml` and pinned by `tests/test_semantic_cache_warm_skips_calls.py`).

## Conclusions

1. `extract` is ~95% of local pipeline time. All speed work must touch it.
2. Extraction parallelizes ~2x on this 4-core box, not 4x.
3. Build/cluster/analyze are already cheap at this scale; revisit at >5k files.
4. `questions` is a real outlier on doc-heavy graphs.
5. Semantic local overhead is small per 30-60 docs (~0.2-0.6 s); the fake
   provider understates real per-call parsing cost. Re-baseline with recorded
   real responses before claiming LLM-stage numbers.

## Reproduce

```sh
.venv/bin/python tools/bench_pipeline.py graphify --runs 2 --workers 1
.venv/bin/python tools/bench_pipeline.py graphify --runs 2 --workers 0
.venv/bin/python tools/bench_pipeline.py . --runs 1 --workers 1
.venv/bin/python tools/bench_pipeline.py . --runs 1 --workers 0
.venv/bin/python tools/bench_pipeline.py graphify --runs 1 --workers 1 --cli
.venv/bin/python tools/bench_semantic.py docs --sleep 0 --concurrency 4 --runs 2
.venv/bin/python tools/bench_semantic.py . --sleep 0 --concurrency 4 --max-files 60 --runs 2
.venv/bin/python tools/bench_semantic_cache.py --corpus graphify --runs 3 --min-speedup 5 --json
```
