#!/usr/bin/env python3
"""Measure graphify's local overhead around semantic (LLM) extraction.

Replaces the provider call with a controlled fake that sleeps for a fixed
latency and returns a valid empty extraction. Everything else runs for real
(chunk packing, prompt building, JSON parsing, merging, concurrency).

Reported `local_overhead_s` = wall - ideal concurrent time (calls / concurrency
* latency). That is the Python work a faster implementation can remove.

Usage:
    python tools/bench_semantic.py <corpus> --sleep 0.3 --concurrency 4 --runs 3
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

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


def _fake_call(calls: list[float], sleep_s: float):
    def fake(*args, **kwargs) -> dict:
        calls.append(1.0)
        if sleep_s:
            time.sleep(sleep_s)
        user_message = kwargs.get("user_message")
        if user_message is None and len(args) >= 4:
            user_message = args[3]
        text = user_message if isinstance(user_message, str) else ""
        return {
            "nodes": [],
            "edges": [],
            "hyperedges": [],
            "input_tokens": len(text) // 4,
            "output_tokens": 0,
            "model": kwargs.get("model") or "fake",
            "finish_reason": "stop",
        }

    return fake


def _one_run(
    *,
    files: list[Path],
    corpus: Path,
    sleep_s: float,
    concurrency: int,
    token_budget: int,
) -> dict:
    from graphify import llm

    calls: list[float] = []
    original = llm._call_openai_compat
    llm._call_openai_compat = _fake_call(calls, sleep_s)
    was_run_env = os.environ.get("GRAPHIFY_MAX_RETRIES")
    os.environ["GRAPHIFY_MAX_RETRIES"] = "0"
    try:
        started = time.perf_counter()
        result = llm.extract_corpus_parallel(
            files,
            backend="openai",
            api_key="fake",
            model="fake-model",
            root=corpus,
            token_budget=token_budget,
            max_concurrency=concurrency,
            max_retry_depth=0,
            cache_root=None,
        )
        wall = round(time.perf_counter() - started, 4)
    finally:
        llm._call_openai_compat = original
        if was_run_env is None:
            os.environ.pop("GRAPHIFY_MAX_RETRIES", None)
        else:
            os.environ["GRAPHIFY_MAX_RETRIES"] = was_run_env

    n_calls = len(calls)
    ideal = round((n_calls / max(concurrency, 1)) * sleep_s, 4)
    return {
        "wall_s": wall,
        "calls": n_calls,
        "ideal_network_s": ideal,
        "local_overhead_s": round(wall - ideal, 4),
        "nodes": len(result.get("nodes", [])),
        "edges": len(result.get("edges", [])),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", nargs="?", default=".")
    ap.add_argument("--sleep", type=float, default=0.0, help="fake provider latency per call (s)")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--token-budget", type=int, default=60_000)
    ap.add_argument("--max-files", type=int, default=30)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    corpus = Path(args.corpus).resolve()
    if not corpus.exists():
        raise SystemExit(f"corpus not found: {corpus}")

    files = collect_docs(corpus, args.max_files)
    if not files:
        raise SystemExit(f"no docs found under {corpus}")

    runs = [
        _one_run(
            files=files,
            corpus=corpus,
            sleep_s=args.sleep,
            concurrency=args.concurrency,
            token_budget=args.token_budget,
        )
        for _ in range(args.runs)
    ]
    report = {
        "corpus": str(corpus),
        "files": len(files),
        "sleep_s": args.sleep,
        "concurrency": args.concurrency,
        "runs": args.runs,
        "calls": runs[0]["calls"],
        "wall_s": {
            "mean": round(statistics.fmean(r["wall_s"] for r in runs), 4),
            "min": min(r["wall_s"] for r in runs),
            "max": max(r["wall_s"] for r in runs),
        },
        "ideal_network_s": runs[0]["ideal_network_s"],
        "local_overhead_s": {
            "mean": round(statistics.fmean(r["local_overhead_s"] for r in runs), 4),
            "min": min(r["local_overhead_s"] for r in runs),
            "max": max(r["local_overhead_s"] for r in runs),
        },
    }

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    print(f"corpus:      {report['corpus']}")
    print(f"files:       {report['files']}   calls: {report['calls']}   concurrency: {args.concurrency}")
    print(f"fake latency:{args.sleep:g}s/call   ideal network: {report['ideal_network_s']:.3f}s")
    print(
        "wall:        "
        f"{report['wall_s']['mean']:.3f}s (min {report['wall_s']['min']:.3f}, max {report['wall_s']['max']:.3f})"
    )
    print(
        "local:       "
        f"{report['local_overhead_s']['mean']:.3f}s (min {report['local_overhead_s']['min']:.3f}, max {report['local_overhead_s']['max']:.3f})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
