#!/usr/bin/env python3
"""Profile graphify's local (no-LLM) pipeline in one process.

This is the entry point both for `fast-anything scan` (one process, no
ProcessPool children to hide CPU in) and for tools/bench_pipeline.py.

Stages mirror the code-only CLI path: collect -> extract -> build -> cluster ->
analyze -> questions -> report -> json.

Usage:
    python tools/profile_entry.py <corpus> [--workers N] [--json]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def run_pipeline(
    corpus: Path,
    *,
    workers: int = 1,
    out_dir: Path | None = None,
    include_report: bool = True,
) -> dict:
    """Run the local pipeline once and return stage timings plus graph stats."""
    from graphify.analyze import god_nodes, surprising_connections, suggest_questions
    from graphify.build import build_from_json
    from graphify.cluster import cluster, score_all
    from graphify.export import to_json
    from graphify.extract import collect_files, extract
    from graphify.report import generate

    corpus = corpus.resolve()
    if not corpus.exists():
        raise SystemExit(f"corpus not found: {corpus}")

    scratch = Path(tempfile.mkdtemp(prefix="graphify-bench-"))
    out = out_dir or scratch
    out.mkdir(parents=True, exist_ok=True)

    stages: dict[str, float] = {}
    started = time.perf_counter()

    def mark(name: str, since: float) -> float:
        now = time.perf_counter()
        stages[name] = round(now - since, 4)
        return now

    t = time.perf_counter()
    paths = collect_files(corpus)
    t = mark("collect", t)
    if not paths:
        raise SystemExit(f"no extractable files under {corpus}")

    t = time.perf_counter()
    raw = extract(
        paths,
        cache_root=out / "cache",
        root=corpus,
        parallel=workers != 1,
        max_workers=None if workers <= 0 else workers,
    )
    t = mark("extract", t)

    t = time.perf_counter()
    G = build_from_json(raw, root=str(corpus))
    t = mark("build", t)

    t = time.perf_counter()
    communities = cluster(G, cache_dir=out)
    t = mark("cluster", t)

    t = time.perf_counter()
    cohesion = score_all(G, communities)
    gods = god_nodes(G)
    surprises = surprising_connections(G, communities)
    t = mark("analyze", t)

    t = time.perf_counter()
    questions = suggest_questions(G, communities, {})
    t = mark("questions", t)

    report_chars = 0
    if include_report:
        t = time.perf_counter()
        report = generate(
            G,
            communities,
            cohesion,
            {},
            gods,
            surprises,
            {"warning": "benchmark harness: file stats not collected"},
            {"input_tokens": 0, "output_tokens": 0},
            str(corpus),
            suggested_questions=questions,
        )
        report_chars = len(report)
        t = mark("report", t)

    t = time.perf_counter()
    to_json(
        G,
        communities,
        str(out / "graph.json"),
        force=True,
        original_links=raw.get("links") or raw.get("edges") or [],
    )
    t = mark("json", t)

    total = round(time.perf_counter() - started, 4)
    if out_dir is None:
        shutil.rmtree(scratch, ignore_errors=True)

    return {
        "corpus": str(corpus),
        "files": len(paths),
        "nodes": G.number_of_nodes(),
        "edges": G.number_of_edges(),
        "communities": len(communities),
        "report_chars": report_chars,
        "workers": workers,
        "stages": stages,
        "total": total,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", nargs="?", default=".")
    ap.add_argument(
        "--workers",
        type=int,
        default=1,
        help="extract() worker count; 1 = in-process (fast-anything can see it), 0 = cpu_count",
    )
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--no-report", action="store_true")
    ap.add_argument("--json", action="store_true", help="print one JSON object instead of a table")
    args = ap.parse_args(argv)

    result = run_pipeline(
        Path(args.corpus),
        workers=args.workers,
        out_dir=args.out,
        include_report=not args.no_report,
    )

    if args.json:
        print(json.dumps(result, sort_keys=True))
        return 0

    print(f"corpus:  {result['corpus']}")
    print(f"files:   {result['files']}")
    print(f"graph:   {result['nodes']} nodes, {result['edges']} edges, {result['communities']} communities")
    print(f"workers: {result['workers']}")
    for name, seconds in result["stages"].items():
        print(f"  {name:<10} {seconds:8.3f}s")
    print(f"  {'total':<10} {result['total']:8.3f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
