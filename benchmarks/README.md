# Benchmarks

Baseline and regression harness for the `perf/fast` fork.

## Harness

| Script | Measures |
|---|---|
| `tools/profile_entry.py` | One in-process local pipeline pass: collect → extract → build → cluster → analyze → questions → report → json. Also the entry point for `fast-anything scan`. |
| `tools/bench_pipeline.py` | N cold (or warm) subprocess runs of `profile_entry.py`, per-stage mean/min/max. Optional `--cli` for real `graphify extract --code-only` end-to-end. |
| `tools/bench_semantic.py` | Semantic (LLM) pipeline with a controlled fake provider: fixed latency, valid empty extraction, call count, local overhead = wall − ideal concurrent network time. |

## Protocol

- Corpus > one repo: `tests/fixtures`, `graphify/` (source only), whole repo, 2 medium OSS repos, 1 monorepo >5k files.
- Profile runs use `--workers 1` so CPU is visible to `fast-anything scan`; wall-clock runs also use `--workers 0` (cpu_count) to measure the parallel ceiling.
- Record CPU model, core count, RAM, Python version, upstream commit in every baseline table.
- `bench_semantic.py` runs with `--sleep 0` (pure local overhead) and `--sleep 0.3` (scaling with concurrency).
- Daily/noisy-machine runs are not gates; CI regression job is the gate.

## Gates (from plan)

- No command regresses more than 2%.
- Local code-only: ≥1.5x end-to-end on a medium corpus (≥3x on the extraction stage).
- Semantic local overhead: ≥40% reduction.
- Warm semantic cache repeat: ≥5x.

## Recorded baselines

See `benchmarks/BASELINE.md`.
