#!/usr/bin/env python3
"""Run graphify's semantic pipeline with a controlled fake provider.

Purpose: give `fast-anything scan` a runnable, network-free workload that
exercises chunk packing, prompt building, response parsing and result merging
inside `graphify.llm.extract_corpus_parallel`.

The fake provider returns a deterministic extraction derived from the prompt
text, so merge/validation paths see realistic nodes and edges instead of an
empty result.

Usage:
    python tools/semantic_entry.py <corpus> [--iterations 2] [--sleep 0]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_DOC_SUFFIXES = {".md", ".txt", ".rst"}
_NOISE_DIRS = {".git", ".venv", "node_modules", "graphify-out", "dist", "build"}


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


def _synthetic_extraction(text: str) -> dict:
    """Deterministic node/edge payload sized to the prompt."""
    digest = hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()[:12]
    count = max(1, min(24, len(text) // 4000))
    nodes = [
        {
            "id": f"fake_{digest}_{i}",
            "label": f"Concept {digest[:6]} {i}",
            "source_file": "synthetic.md",
            "source_location": f"L{i + 1}",
            "file_type": "document",
            "rationale": "synthetic node for pipeline timing",
        }
        for i in range(count)
    ]
    edges = [
        {
            "source": nodes[i]["id"],
            "target": nodes[(i + 1) % count]["id"],
            "relation": "relates to",
            "confidence": "EXTRACTED",
            "rationale": "synthetic edge for pipeline timing",
        }
        for i in range(count - 1)
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "hyperedges": [],
        "input_tokens": len(text) // 4,
        "output_tokens": 40 * count,
        "model": "fake-model",
        "finish_reason": "stop",
    }


def _install_fake_provider(sleep_s: float, calls: list[int]):
    from graphify import llm

    def fake(*args, **kwargs) -> dict:
        calls.append(1)
        if sleep_s:
            time.sleep(sleep_s)
        message = kwargs.get("user_message")
        if message is None and len(args) >= 4:
            message = args[3]
        return _synthetic_extraction(message if isinstance(message, str) else "")

    llm._call_openai_compat = fake
    return fake


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("corpus", nargs="?", default=".")
    ap.add_argument("--iterations", type=int, default=2)
    ap.add_argument("--max-files", type=int, default=40)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--token-budget", type=int, default=60_000)
    ap.add_argument("--sleep", type=float, default=0.0)
    args = ap.parse_args(argv)

    corpus = Path(args.corpus).resolve()
    files = collect_docs(corpus, args.max_files)
    if not files:
        raise SystemExit(f"no docs found under {corpus}")

    from graphify import llm

    calls: list[int] = []
    _install_fake_provider(args.sleep, calls)
    started = time.perf_counter()
    totals = {"nodes": 0, "edges": 0}
    for _ in range(args.iterations):
        result = llm.extract_corpus_parallel(
            files,
            backend="openai",
            api_key="fake",
            model="fake-model",
            root=corpus,
            token_budget=args.token_budget,
            max_concurrency=args.concurrency,
            max_retry_depth=0,
            cache_root=None,
        )
        totals["nodes"] += len(result.get("nodes", []))
        totals["edges"] += len(result.get("edges", []))

    elapsed = round(time.perf_counter() - started, 4)
    print(
        f"semantic_entry: files={len(files)} iterations={args.iterations} "
        f"calls={len(calls)} nodes={totals['nodes']} edges={totals['edges']} "
        f"elapsed={elapsed:.3f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
