#!/usr/bin/env python3
"""Repeatable baseline benchmark for graphify's local pipeline.

Runs tools/profile_entry.py in a fresh subprocess per iteration (cold cache by
default) and reports per-stage timings. Optionally also times the real CLI
`graphify extract <corpus> --code-only` end to end.

Usage:
    python tools/bench_pipeline.py <corpus> --runs 3 [--workers 1] [--warm] [--cli]
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PROFILE_ENTRY = REPO_ROOT / "tools" / "profile_entry.py"


def _run_profile(corpus: Path, workers: int, out_dir: Path) -> dict:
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
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise SystemExit(
            f"profile_entry failed ({proc.returncode})\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _run_cli(corpus: Path, out_dir: Path) -> float:
    cmd = [
        sys.executable,
        "-m",
        "graphify",
        "extract",
        str(corpus),
        "--code-only",
        "--out",
        str(out_dir),
    ]
    started = time.perf_counter()
    proc = subprocess.run(
        cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False
    )
    elapsed = time.perf_counter() - started
    if proc.returncode != 0:
        raise SystemExit(
            f"CLI failed ({proc.returncode})\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return round(elapsed, 4)


def _summary(values: list[float]) -> dict:
    return {
        "mean": round(statistics.fmean(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", nargs="?", default=".")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument(
        "--workers",
        type=int,
        default=1,
        help="extract() worker count for the profile runs; 1 = serial in-process",
    )
    ap.add_argument("--warm", action="store_true", help="reuse the extraction cache across runs")
    ap.add_argument("--cli", action="store_true", help="also time the real CLI end to end")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    corpus = Path(args.corpus).resolve()
    if not corpus.exists():
        raise SystemExit(f"corpus not found: {corpus}")

    shared_out = Path(tempfile.mkdtemp(prefix="graphify-bench-warm-"))
    results: list[dict] = []
    try:
        for i in range(args.runs):
            out_dir = shared_out if args.warm else Path(
                tempfile.mkdtemp(prefix="graphify-bench-cold-")
            )
            try:
                result = _run_profile(corpus, args.workers, out_dir)
            finally:
                if not args.warm:
                    import shutil

                    shutil.rmtree(out_dir, ignore_errors=True)
            results.append(result)
            print(f"run {i + 1}/{args.runs}: {result['total']:.3f}s", file=sys.stderr, flush=True)
    finally:
        import shutil

        shutil.rmtree(shared_out, ignore_errors=True)

    stages = sorted({name for r in results for name in r["stages"]})
    report: dict = {
        "corpus": str(corpus),
        "runs": args.runs,
        "workers": args.workers,
        "warm": args.warm,
        "files": results[0]["files"],
        "nodes": results[0]["nodes"],
        "edges": results[0]["edges"],
        "communities": results[0]["communities"],
        "stages": {
            name: _summary([r["stages"][name] for r in results if name in r["stages"]])
            for name in stages
        },
        "total": _summary([r["total"] for r in results]),
    }
    if args.cli:
        cli_tmp = Path(tempfile.mkdtemp(prefix="graphify-bench-cli-"))
        try:
            report["cli_e2e"] = _summary([_run_cli(corpus, cli_tmp) for _ in range(args.runs)])
        finally:
            import shutil

            shutil.rmtree(cli_tmp, ignore_errors=True)

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    print(f"corpus:  {report['corpus']}")
    print(f"files:   {report['files']}   graph: {report['nodes']} nodes, {report['edges']} edges")
    print(f"runs:    {report['runs']}   workers: {report['workers']}   warm cache: {report['warm']}")
    print()
    print(f"{'stage':<12}{'mean':>9}{'min':>9}{'max':>9}")
    for name in stages:
        s = report["stages"][name]
        print(f"{name:<12}{s['mean']:>9.3f}{s['min']:>9.3f}{s['max']:>9.3f}")
    s = report["total"]
    print(f"{'TOTAL':<12}{s['mean']:>9.3f}{s['min']:>9.3f}{s['max']:>9.3f}")
    if "cli_e2e" in report:
        s = report["cli_e2e"]
        print(f"{'CLI e2e':<12}{s['mean']:>9.3f}{s['min']:>9.3f}{s['max']:>9.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
