#!/usr/bin/env python3
"""Benchmark graphify's semantic-cache payoff: a warm (fully-cached) corpus run
must make zero LLM calls and stay at least N times faster than the equivalent
cold run.

It reuses tools/bench_semantic.py's fake-provider technique — a controllable
sleep standing in for real network latency — but adds a real semantic-cache
round trip against a throwaway cache_root, so the payoff is measured end to
end, not assumed:

  cold  -- extract_corpus_parallel over the corpus with an empty cache; the
           fake LLM pays `--sleep` per call, so wall includes the simulated
           network. This is the cost of first touching a corpus.
  warm  -- check_semantic_cache first (every file now cached), then dispatch
           only the uncached remainder. Healthy cache => 0 LLM calls; wall is
           pure local work.

Two numbers matter:

  warm_calls == 0        hard invariant — a warm corpus must not re-extract.
                         If the cache is broken this is > 0 and the run fails
                         (fail closed), regardless of timing.
  cold_wall / warm_wall  the payoff ratio. Gated by `--min-speedup` (default
                         5.0): a fully-cached run should be at least 5x faster
                         than a cold one at a representative provider latency.

Nothing needs a real API key; the fake provider is patched in-process.

Usage:
    python tools/bench_semantic_cache.py <corpus> [--sleep 0.3] [--runs 3]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Same corpus selection rules as tools/bench_semantic.py: splittable doc types,
# skipping VCS/build noise.
_DOC_SUFFIXES = {".md", ".txt", ".rst", ".pdf"}
_NOISE_DIRS = {".git", ".venv", "node_modules", "graphify-out", "graphify-benchmark", "dist", "build"}


def collect_docs(corpus: Path, limit: int) -> list[Path]:
    files: list[Path] = []
    for path in sorted(corpus.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _DOC_SUFFIXES:
            continue
        if any(part in _NOISE_DIRS for part in path.parts):
            continue
        files.append(path)
        if len(files) >= limit:
            break
    return files


class _CallCounter:
    """Shared LLM-call tally: the fake provider appends one tick per call."""

    def __init__(self) -> None:
        self.count = 0

    def __call__(self, *args, **kwargs) -> dict:
        self.count += 1
        if self.sleep_s:
            time.sleep(self.sleep_s)
        # finish_reason "stop" (not "hollow") so the chunk is accepted without the
        # hollow-response retry path, which would add backoff sleeps and skew the
        # timing. Content is empty: the cold path is timing-only, and its cache
        # writes are irrelevant to the gate (the warm cache is populated separately
        # by _populate). No bogus source_file, so no "skipped group" warning.
        return {
            "nodes": [],
            "edges": [],
            "hyperedges": [],
            "input_tokens": 0,
            "output_tokens": 0,
            "model": "fake",
            "finish_reason": "stop",
        }


def _populate(cache_root: Path, corpus: Path, files: list[Path], *, prompt, model, backend) -> None:
    """Write one deterministic semantic entry per file so the warm run is fully cached."""
    from graphify.cache import save_semantic_cache

    for i, f in enumerate(files):
        nodes = [{"id": f"n{i}", "label": f.name, "file_type": "code", "source_file": str(f)}]
        edges = [{"source": f"n{i}", "target": f"n{i}x", "relation": "calls",
                  "source_file": str(f), "confidence": "EXTRACTED"}]
        save_semantic_cache(
            nodes, edges, None,
            root=corpus, cache_root=cache_root,
            allowed_source_files=[str(f)],
            prompt=prompt, model=model, backend=backend,
        )


def _cold_run(corpus: Path, files: list[Path], cache_root: Path, *, sleep_s: float,
              concurrency: int, token_budget: int, prompt, model, backend) -> tuple[float, int]:
    """extract_corpus_parallel against an empty cache; the fake LLM pays `sleep_s`."""
    from graphify import llm

    counter = _CallCounter()
    counter.sleep_s = sleep_s
    original = llm._call_openai_compat
    llm._call_openai_compat = counter
    was_env = os.environ.get("GRAPHIFY_MAX_RETRIES")
    os.environ["GRAPHIFY_MAX_RETRIES"] = "0"
    try:
        started = time.perf_counter()
        llm.extract_corpus_parallel(
            files,
            backend="openai",
            api_key="fake",
            model=model,
            root=corpus,
            token_budget=token_budget,
            max_concurrency=concurrency,
            max_retry_depth=0,
            cache_root=cache_root,
        )
        wall = time.perf_counter() - started
    finally:
        llm._call_openai_compat = original
        if was_env is None:
            os.environ.pop("GRAPHIFY_MAX_RETRIES", None)
        else:
            os.environ["GRAPHIFY_MAX_RETRIES"] = was_env
    return wall, counter.count


def _warm_run(corpus: Path, files: list[Path], cache_root: Path, *, sleep_s: float,
              concurrency: int, token_budget: int, prompt, model, backend) -> tuple[float, int, int]:
    """check_semantic_cache, then dispatch only the uncached remainder.

    Returns (wall, lllm_calls, hits). A healthy fully-cached cache yields
    calls == 0 and hits == len(files).
    """
    from graphify.cache import check_semantic_cache
    from graphify import llm

    paths = [str(f) for f in files]
    started = time.perf_counter()
    cached_nodes, cached_edges, cached_hyper, uncached = check_semantic_cache(
        paths, root=corpus, cache_root=cache_root, prompt=prompt, model=model, backend=backend,
    )
    hits = len(paths) - len(uncached)

    calls = 0
    if uncached:
        # Fail-closed path: the cache missed, so re-extract the remainder. Only
        # reached when the cache is incomplete/broken, so it is not the healthy
        # number the gate asserts on.
        counter = _CallCounter()
        counter.sleep_s = sleep_s
        original = llm._call_openai_compat
        llm._call_openai_compat = counter
        was_env = os.environ.get("GRAPHIFY_MAX_RETRIES")
        os.environ["GRAPHIFY_MAX_RETRIES"] = "0"
        try:
            llm.extract_corpus_parallel(
                [Path(u) for u in uncached],
                backend="openai", api_key="fake", model=model, root=corpus,
                token_budget=token_budget, max_concurrency=concurrency,
                max_retry_depth=0, cache_root=cache_root,
            )
        finally:
            llm._call_openai_compat = original
            if was_env is None:
                os.environ.pop("GRAPHIFY_MAX_RETRIES", None)
            else:
                os.environ["GRAPHIFY_MAX_RETRIES"] = was_env
        calls = counter.count

    # The warm "local work" is what a cached corpus actually does: the cache
    # check plus merging the cached fragments. Merge the cached buckets the way
    # cli.py does so the timing reflects the real warm path.
    merged = {"nodes": list(cached_nodes), "edges": list(cached_edges), "hyperedges": list(cached_hyper)}
    _ = merged
    wall = time.perf_counter() - started
    return wall, calls, hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", nargs="?", default=".", help="corpus directory (positional; --corpus alias below)")
    ap.add_argument("--corpus", dest="corpus_opt", default=None, help="alias for the positional corpus")
    ap.add_argument("--sleep", type=float, default=0.3, help="fake provider latency per LLM call (s)")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--token-budget", type=int, default=4000, help="small => more chunks => more cold calls")
    ap.add_argument("--max-files", type=int, default=40)
    ap.add_argument("--runs", type=int, default=3, help="timed runs per path (odd recommended for a median)")
    ap.add_argument("--min-speedup", type=float, default=5.0, help="required cold/warm wall ratio (0 disables)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    from graphify.llm import _extraction_system, _default_model_for_backend

    corpus = Path(args.corpus_opt or args.corpus).resolve()
    if not corpus.exists():
        raise SystemExit(f"corpus not found: {corpus}")
    files = collect_docs(corpus, args.max_files)
    if not files:
        raise SystemExit(f"no docs found under {corpus}")

    model = _default_model_for_backend("openai")
    prompt = _extraction_system(deep=False)
    backend = "openai"

    tmp = Path(tempfile.mkdtemp(prefix="graphify-semcache-"))
    cold_root = tmp / "cold"
    warm_root = tmp / "warm"
    cold_root.mkdir()
    warm_root.mkdir()
    _populate(warm_root, corpus, files, prompt=prompt, model=model, backend=backend)

    cold_walls: list[float] = []
    warm_walls: list[float] = []
    cold_calls = warm_calls = warm_hits = 0
    try:
        for _ in range(max(1, args.runs)):
            cw, cc = _cold_run(corpus, files, cold_root, sleep_s=args.sleep,
                               concurrency=args.concurrency, token_budget=args.token_budget,
                               prompt=prompt, model=model, backend=backend)
            ww, wc, hits = _warm_run(corpus, files, warm_root, sleep_s=args.sleep,
                                     concurrency=args.concurrency, token_budget=args.token_budget,
                                     prompt=prompt, model=model, backend=backend)
            cold_walls.append(cw)
            warm_walls.append(ww)
            cold_calls = cc  # deterministic: same corpus => same call count every run
            warm_calls = wc
            warm_hits = hits
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    cold_median = statistics.median(cold_walls)
    warm_median = statistics.median(warm_walls)
    speedup = cold_median / warm_median if warm_median > 0 else float("inf")

    failures: list[str] = []
    if warm_hits != len(files):
        failures.append(f"only {warm_hits}/{len(files)} files served from cache; a populated cache must serve every file")
    if warm_calls != 0:
        failures.append(f"warm run made {warm_calls} LLM call(s); a fully-cached corpus must make 0 (cache miss/fail-closed)")
    if args.min_speedup > 0 and speedup < args.min_speedup:
        failures.append(f"payoff {speedup:.2f}x is below --min-speedup {args.min_speedup:.2f}x")

    report = {
        "corpus": str(corpus),
        "files": len(files),
        "runs": args.runs,
        "sleep_s": args.sleep,
        "concurrency": args.concurrency,
        "cold_calls": cold_calls,
        "warm_calls": warm_calls,
        "warm_hits": warm_hits,
        "cold_wall_s": round(cold_median, 4),
        "warm_wall_s": round(warm_median, 4),
        "speedup": round(speedup, 4),
        "min_speedup": args.min_speedup,
        "passed": not failures,
        "failures": failures,
    }

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if not failures else 1

    print(f"corpus:      {corpus}   files: {len(files)}   runs: {args.runs} (median)")
    print(f"fake latency:{args.sleep:g}s/call   concurrency: {args.concurrency}   token budget: {args.token_budget}")
    print(f"cold:        {cold_median:.3f}s  ({cold_calls} LLM calls)")
    print(f"warm:        {warm_median:.3f}s  ({warm_calls} LLM calls, {warm_hits}/{len(files)} served from cache)")
    print(f"payoff:      {speedup:.2f}x (required >={args.min_speedup:g}x)")
    if failures:
        print("\nFAIL:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("\nOK: warm run makes 0 LLM calls and the payoff is within threshold.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
