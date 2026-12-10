#!/usr/bin/env python3
"""Compare two graph.json files, or generate them, to prove the Rust port is faithful.

Two modes:

1. Compare two existing graphs (deterministic, no extraction):

    .venv/bin/python tools/ci_golden_diff.py --before a/graph.json --after b/graph.json

2. Generate both sides of the comparison for a corpus, then compare them:

    .venv/bin/python tools/ci_golden_diff.py --corpus graphify --generate

   The ``--generate`` mode runs the local pipeline (``tools/profile_entry.py``'s
   ``run_pipeline``) twice into fixed temp dirs: once with the native extension
   (``GRAPHIFY_NATIVE=1``) and once with the pure-Python fallback
   (``GRAPHIFY_NATIVE=0``). Each side runs in its own subprocess because
   ``graphify.extractors.resolution`` picks the implementation at import time.
   It fails if the native extension is not actually loaded, so a missing build
   cannot pass as a trivial Python-vs-Python comparison.

Comparison rules
----------------
* Nodes are keyed by ``id``. Their payload is every attribute except
  ``community`` (cluster numbering is not stable) and ``source_location``
  (line numbers legitimately move when the source is edited).
* Edges are keyed by ``(source, target, relation, context, confidence,
  source_file)`` and compared as a multiset per key (parallel edges with the
  same key must have the same payload multiset). ``community`` and
  ``source_location`` are ignored too.
* Nodes/edges whose ``source_file`` ends with one of the ``--ignore-source``
  suffixes are skipped. The default is the fork's loader file
  (``graphify/extractors/resolution.py``, also matched as
  ``extractors/resolution.py`` when the corpus root is ``graphify/``): it hosts
  the native fast-anything loader block, which is exactly the thing under test.

Exit code 0 on a match, 1 on any difference (up to 20 are printed), 2 when
generation cannot produce a native run. Everything runs in temp dirs the tool
creates and deletes, so it is safe to run locally and in CI.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_IGNORE_SOURCES = (
    "graphify/extractors/resolution.py",
    "extractors/resolution.py",
)

IGNORED_NODE_KEYS = frozenset({"community", "source_location"})
IGNORED_EDGE_KEYS = frozenset({"community", "source_location"})
EDGE_KEY_FIELDS = ("source", "target", "relation", "context", "confidence", "source_file")
MAX_PRINTED_DIFFS = 20


def _canon(value) -> str:
    """Stable string form for a JSON value (dict order and float repr included)."""
    return json.dumps(value, sort_keys=True, default=repr, ensure_ascii=False)


def _load_graph(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: expected a JSON object, got {type(data).__name__}")
    return data


def _edges_of(data: dict) -> list:
    # networkx node_link_data emits "links"; older hand-written graphs use "edges".
    links = data.get("links")
    if links is None:
        links = data.get("edges")
    return links or []


def _ignored(source_file, suffixes: tuple[str, ...]) -> bool:
    source = str(source_file or "").replace("\\", "/")
    for suffix in suffixes:
        suffix = suffix.replace("\\", "/").removeprefix("./")
        if not suffix:
            continue
        if source == suffix or source.endswith("/" + suffix):
            return True
    return False


def _node_payload(node: dict) -> dict:
    return {k: v for k, v in node.items() if k not in IGNORED_NODE_KEYS and k != "id"}


def _edge_key(edge: dict) -> tuple:
    return tuple(_canon(edge.get(field)) for field in EDGE_KEY_FIELDS)


def _edge_payload(edge: dict) -> dict:
    return {
        k: v
        for k, v in edge.items()
        if k not in IGNORED_EDGE_KEYS and k not in EDGE_KEY_FIELDS
    }


def _index_graph(data: dict, suffixes: tuple[str, ...]) -> dict:
    nodes: dict[str, str] = {}
    duplicate_nodes: list[str] = []
    skipped_nodes = 0
    for node in data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        if _ignored(node.get("source_file"), suffixes):
            skipped_nodes += 1
            continue
        node_id = _canon(node.get("id"))
        if node_id in nodes:
            duplicate_nodes.append(node.get("id"))
        nodes[node_id] = _canon(_node_payload(node))

    edges: dict[tuple, Counter] = {}
    skipped_edges = 0
    for edge in _edges_of(data):
        if not isinstance(edge, dict):
            continue
        if _ignored(edge.get("source_file"), suffixes):
            skipped_edges += 1
            continue
        edges.setdefault(_edge_key(edge), Counter())[_canon(_edge_payload(edge))] += 1

    return {
        "nodes": nodes,
        "edges": edges,
        "skipped_nodes": skipped_nodes,
        "skipped_edges": skipped_edges,
        "duplicate_nodes": duplicate_nodes,
    }


def _short(value: str, limit: int = 220) -> str:
    return value if len(value) <= limit else value[: limit - 3] + "..."


def _node_changes(before_id: str, before: str, after: str) -> str:
    try:
        before_obj = json.loads(before)
        after_obj = json.loads(after)
    except (TypeError, ValueError):
        return "payload changed"
    if not isinstance(before_obj, dict) or not isinstance(after_obj, dict):
        return "payload changed"
    keys = sorted(set(before_obj) | set(after_obj))
    changed = [
        f"{key}: {_short(_canon(before_obj.get(key)), 60)} -> {_short(_canon(after_obj.get(key)), 60)}"
        for key in keys
        if _canon(before_obj.get(key)) != _canon(after_obj.get(key))
    ]
    return "; ".join(changed)


def compare_graphs(
    before: dict,
    after: dict,
    *,
    suffixes: tuple[str, ...] = DEFAULT_IGNORE_SOURCES,
    max_diffs: int = MAX_PRINTED_DIFFS,
) -> tuple[int, list[str]]:
    """Return ``(total_differences, first max_diffs human-readable lines)``."""
    a = _index_graph(before, suffixes)
    b = _index_graph(after, suffixes)
    diffs: list[str] = []

    for node_id in sorted(set(a["nodes"]) - set(b["nodes"])):
        diffs.append(f"node only in before: {_short(node_id)}")
    for node_id in sorted(set(b["nodes"]) - set(a["nodes"])):
        diffs.append(f"node only in after:  {_short(node_id)}")
    for node_id in sorted(set(a["nodes"]) & set(b["nodes"])):
        if a["nodes"][node_id] != b["nodes"][node_id]:
            diffs.append(
                f"node changed: {_short(node_id)} [{_node_changes(node_id, a['nodes'][node_id], b['nodes'][node_id])}]"
            )

    for key in sorted(set(a["edges"]) - set(b["edges"])):
        diffs.append(f"edge only in before: {_short('/'.join(key))}")
    for key in sorted(set(b["edges"]) - set(a["edges"])):
        diffs.append(f"edge only in after:  {_short('/'.join(key))}")
    for key in sorted(set(a["edges"]) & set(b["edges"])):
        if a["edges"][key] != b["edges"][key]:
            extra_a = a["edges"][key] - b["edges"][key]
            extra_b = b["edges"][key] - a["edges"][key]
            diffs.append(
                "edge payload changed: "
                f"{_short('/'.join(key))} "
                f"(before x{sum(extra_a.values())}, after x{sum(extra_b.values())})"
            )

    for node_id in a["duplicate_nodes"]:
        diffs.append(f"duplicate node id in before: {_short(node_id)}")
    for node_id in b["duplicate_nodes"]:
        diffs.append(f"duplicate node id in after:  {_short(node_id)}")

    if len(diffs) > max_diffs:
        hidden = len(diffs) - max_diffs
        return len(diffs), diffs[:max_diffs] + [
            f"... and {hidden} more difference(s) not shown"
        ]
    return len(diffs), diffs


def _summarise(name: str, data: dict, suffixes: tuple[str, ...]) -> str:
    graph = _index_graph(data, suffixes)
    return (
        f"{name}: {len(graph['nodes'])} nodes, "
        f"{sum(sum(c.values()) for c in graph['edges'].values())} edges "
        f"(skipped {graph['skipped_nodes']} nodes / {graph['skipped_edges']} edges "
        "from ignored sources)"
    )


def _native_module() -> str:
    """Import graphify the normal way and report whether the Rust port is loaded."""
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
        raise SystemExit(f"could not import graphify: \n{proc.stdout}\n{proc.stderr}")
    return proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""


def _generate_side(corpus: Path, out_dir: Path, native: bool, workers: int) -> dict:
    """Run profile_entry.run_pipeline in a fresh subprocess with a fixed out_dir."""
    env = os.environ.copy()
    env.pop("FAST_ANYTHING_DISABLE", None)
    env["GRAPHIFY_NATIVE"] = "1" if native else "0"
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--run-side",
        "--corpus",
        str(corpus),
        "--out",
        str(out_dir),
        "--workers",
        str(workers),
    ]
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        label = "native" if native else "python"
        raise SystemExit(
            f"{label} pipeline run failed ({proc.returncode})\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return _load_graph(out_dir / "graph.json")


def _run_side(corpus: str, out_dir: str, workers: int) -> int:
    sys.path.insert(0, str(REPO_ROOT))
    from tools.profile_entry import run_pipeline

    run_pipeline(Path(corpus), workers=workers, out_dir=Path(out_dir))
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Compare two graph.json files (or generate native vs Python graphs and compare them)."
    )
    ap.add_argument("--corpus", default="graphify", help="corpus for --generate (default: graphify)")
    ap.add_argument("--before", type=Path, help="graph.json from the baseline run")
    ap.add_argument("--after", type=Path, help="graph.json from the candidate run")
    ap.add_argument(
        "--generate",
        action="store_true",
        help="build --corpus twice (native and GRAPHIFY_NATIVE=0) and compare those graphs",
    )
    ap.add_argument(
        "--ignore-source",
        action="append",
        default=None,
        metavar="SUFFIX",
        help=(
            "skip nodes/edges whose source_file ends with SUFFIX (repeatable); "
            f"default: {', '.join(DEFAULT_IGNORE_SOURCES)}"
        ),
    )
    ap.add_argument("--workers", type=int, default=1, help="extract() worker count for --generate")
    ap.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="keep generated graphs here instead of a temp dir (inspectable, not deleted)",
    )
    ap.add_argument("--max-diffs", type=int, default=MAX_PRINTED_DIFFS)
    # Internal: runs one side in-process so --generate gets a clean GRAPHIFY_NATIVE.
    ap.add_argument("--run-side", action=argparse.BooleanOptionalAction, default=False, help=argparse.SUPPRESS)
    ap.add_argument("--out", type=Path, default=None, help=argparse.SUPPRESS)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    suffixes = tuple(args.ignore_source) if args.ignore_source else DEFAULT_IGNORE_SOURCES

    if args.run_side:
        if args.out is None:
            raise SystemExit("--run-side requires --out")
        return _run_side(args.corpus, str(args.out), args.workers)

    if args.generate and (args.before or args.after):
        raise SystemExit("use either --generate or --before/--after, not both")

    if args.generate:
        module = _native_module()
        if module in ("", "graphify.extractors.resolution"):
            print(
                "error: the native extension is not loaded, so a comparison would be "
                "Python-vs-Python. Build it first: tools/build_native.sh",
                file=sys.stderr,
            )
            return 2
        print(f"native implementation: {module}")

        if args.work_dir is not None:
            work = args.work_dir.resolve()
            work.mkdir(parents=True, exist_ok=True)
            cleanup = False
        else:
            work = Path(tempfile.mkdtemp(prefix="graphify-golden-"))
            cleanup = True
        try:
            native_graph = _generate_side(Path(args.corpus), work / "native", True, args.workers)
            python_graph = _generate_side(Path(args.corpus), work / "python", False, args.workers)
        finally:
            if cleanup:
                shutil.rmtree(work, ignore_errors=True)
        before, after = python_graph, native_graph
        before_label, after_label = "python (GRAPHIFY_NATIVE=0)", "native (GRAPHIFY_NATIVE=1)"
    else:
        if not args.before or not args.after:
            raise SystemExit("provide both --before and --after, or use --generate --corpus PATH")
        before = _load_graph(args.before)
        after = _load_graph(args.after)
        before_label, after_label = str(args.before), str(args.after)

    print(_summarise("before", before, suffixes))
    print(_summarise("after ", after, suffixes))
    if suffixes:
        print(f"ignoring source_file suffixes: {', '.join(suffixes)}")
    print(f"comparing {before_label} against {after_label}")

    total, diffs = compare_graphs(before, after, suffixes=suffixes, max_diffs=args.max_diffs)
    if total:
        print(f"\nFAIL: {total} difference(s) (first {min(total, args.max_diffs)} shown):")
        for diff in diffs:
            print(f"  - {diff}")
        return 1

    print("\nOK: graphs match on node ids/attributes and edge keys/payloads "
          "(community and source_location ignored).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
