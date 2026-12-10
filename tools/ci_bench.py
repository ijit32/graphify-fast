#!/usr/bin/env python3
"""Guard the Rust port's speed-up against the pure-Python fallback.

Runs the local pipeline (``tools/profile_entry.py``, the same entry point
``tools/bench_pipeline.py`` uses) ``--runs`` times per path, alternating
native (``GRAPHIFY_NATIVE=1``) and Python (``GRAPHIFY_NATIVE=0``) so slow drift
on the machine hits both sides roughly equally, and reports the median total
wall-clock of each path. A fresh temp out_dir is used per run, so every run is
a cold-cache extraction like ``tools/bench_pipeline.py`` without ``--warm``.

Pass criteria (defaults): the native median must be at least ``--min-speedup``
(1.03) times faster than the Python median, and must not be slower than the
Python median by more than ``--max-regression`` (2%). Both thresholds exist so
the tool is useful for both the "is the speed-up still there" nightly check and
the "did this change regress the native path" PR check. Medians of >= 3 runs
are recommended (and what the nightly workflow uses) because a single run on a
shared CI runner is noisy; ``--runs 1`` exists for smoke-testing the tool.

Usage:
    .venv/bin/python tools/ci_bench.py --corpus graphify --runs 3 --min-speedup 1.03

Exit 0 when both thresholds hold, 1 when they do not (or the native extension
is not loaded), 2 on a pipeline failure.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROFILE_ENTRY = REPO_ROOT / "tools" / "profile_entry.py"


def _run_once(corpus: Path, native: bool, workers: int) -> dict:
    """One cold-cache pipeline run in its own subprocess (env is read at import)."""
    out_dir = Path(tempfile.mkdtemp(prefix="graphify-ci-bench-"))
    env = os.environ.copy()
    env.pop("FAST_ANYTHING_DISABLE", None)
    env["GRAPHIFY_NATIVE"] = "1" if native else "0"
    cmd = [
        sys.executable,
        str(PROFILE_ENTRY),
        str(corpus),
        "--workers",
        str(workers),
        "--json",
        "--out",
        str(out_dir),
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=False
        )
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
    if proc.returncode != 0:
        raise SystemExit(
            f"pipeline run failed ({proc.returncode})\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        raise SystemExit(f"pipeline produced no JSON output\nstderr:\n{proc.stderr}")
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise SystemExit(f"could not parse pipeline JSON ({exc})\nlast line: {lines[-1]}")


def _native_module() -> str:
    code = (
        "from graphify.extractors import resolution as r\n"
        "print(getattr(r._collect_python_facts_raw, '__module__', ''))\n"
    )
    env = os.environ.copy()
    env.pop("FAST_ANYTHING_DISABLE", None)
    env["GRAPHIFY_NATIVE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"could not import graphify:\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""


def _fmt(seconds: float) -> str:
    return f"{seconds:.3f}s"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", nargs="?", default="graphify")
    ap.add_argument("--corpus", dest="corpus_opt", default=None, help="alias for the positional corpus")
    ap.add_argument("--runs", type=int, default=3, help="measured runs per path (>= 3 recommended)")
    ap.add_argument("--workers", type=int, default=1, help="extract() worker count (1 = in-process)")
    ap.add_argument("--min-speedup", type=float, default=1.03, help="required native speed-up over Python")
    ap.add_argument(
        "--max-regression",
        type=float,
        default=0.02,
        help="allowed native slowdown vs Python, as a fraction (0.02 = 2%%)",
    )
    ap.add_argument("--json", action="store_true", help="print one JSON object instead of a table")
    args = ap.parse_args(argv)

    corpus_arg = args.corpus_opt or args.corpus
    corpus = Path(corpus_arg).resolve()
    if not corpus.exists():
        raise SystemExit(f"corpus not found: {corpus}")
    if args.runs < 1:
        raise SystemExit("--runs must be >= 1")

    module = _native_module()
    if module in ("", "graphify.extractors.resolution"):
        print(
            "error: the native extension is not loaded, so there is no Rust path to "
            "measure. Build it first: tools/build_native.sh",
            file=sys.stderr,
        )
        return 1
    print(f"native implementation: {module}", file=sys.stderr)

    native_totals: list[float] = []
    python_totals: list[float] = []
    for i in range(args.runs):
        native_result = _run_once(corpus, True, args.workers)
        python_result = _run_once(corpus, False, args.workers)
        native_totals.append(float(native_result["total"]))
        python_totals.append(float(python_result["total"]))
        print(
            f"run {i + 1}/{args.runs}: native {_fmt(native_totals[-1])}  "
            f"python {_fmt(python_totals[-1])}",
            file=sys.stderr,
            flush=True,
        )

    native_median = statistics.median(native_totals)
    python_median = statistics.median(python_totals)
    speedup = python_median / native_median if native_median > 0 else float("inf")
    regression = (native_median / python_median - 1.0) if python_median > 0 else 0.0

    failures: list[str] = []
    if speedup < args.min_speedup:
        failures.append(
            f"native speed-up {speedup:.3f}x is below --min-speedup {args.min_speedup:.3f}x"
        )
    if regression > args.max_regression:
        failures.append(
            f"native path regressed {regression * 100:.2f}% vs Python, "
            f"above --max-regression {args.max_regression * 100:.2f}%"
        )

    report = {
        "corpus": str(corpus),
        "runs": args.runs,
        "workers": args.workers,
        "native_median": round(native_median, 4),
        "python_median": round(python_median, 4),
        "native_totals": [round(value, 4) for value in native_totals],
        "python_totals": [round(value, 4) for value in python_totals],
        "speedup": round(speedup, 4),
        "regression": round(regression, 6),
        "min_speedup": args.min_speedup,
        "max_regression": args.max_regression,
        "passed": not failures,
        "failures": failures,
    }

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"corpus:      {corpus}")
        print(f"runs:        {args.runs} per path (median), workers={args.workers}")
        print(f"native (Rust): median {_fmt(native_median)}  runs {[round(v, 3) for v in native_totals]}")
        print(f"python:        median {_fmt(python_median)}  runs {[round(v, 3) for v in python_totals]}")
        print(f"speed-up:    {speedup:.3f}x (required >= {args.min_speedup:.3f}x)")
        print(f"regression:  {regression * 100:+.2f}% (allowed <= {args.max_regression * 100:.2f}%)")
        if failures:
            print("\nFAIL:")
            for failure in failures:
                print(f"  - {failure}")
        else:
            print("\nOK: the native path is within threshold.")

    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
