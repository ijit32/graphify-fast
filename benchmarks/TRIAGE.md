# Triage — Phase 1

fast-anything 1.8.1, node v24.16.0, repo `perf/fast` at `10e7522e` + harness
commits, Python 3.11.15 (`.venv`), i5-4570S / 4 cores.

## Scan commands

```sh
# local pipeline, serial so scan sees the CPU
fast-anything scan -- .venv/bin/python -m tools.profile_entry graphify --workers 1

# semantic pipeline, fake provider, no network
fast-anything scan -- .venv/bin/python -m tools.semantic_entry docs \
  --iterations 3 --max-files 80 --concurrency 1
```

Operational note: run entry scripts with `python -m tools.<name>`. Running
`python tools/<name>.py` makes fast-anything treat `tools/` as the app folder and
every `graphify.*` function reports `✗ can't be imported from the app's folder`.

## Local scan (250 files, 46.5 s under profiler)

| # | function | total | self | calls | verdict |
|---|---|---:|---:|---:|---|
| 1 | `graphify.extract.extract_python` | 61.9% | 0.0% | 112 | time in callees |
| 2 | `extractors.engine._python_local_bound_names` | 20.8% | 0.0% | 5,064 | time in callees |
| 3 | **`extractors.resolution._augment_symbol_resolution_edges`** | **16.9%** | 0.0% | 1 | **✓ port it** |
| 4 | `engine._nested_function_declarations` | 4.9% | 4.0% | 969,119 | ✓ but 969k calls |
| 5 | `cache._save_cached_on_disk` | 2.1% | 0.0% | 249 | I/O |
| 6 | `engine._python_global_names` | 2.3% | 0.0% | 3,264 | time in callees |
| 7 | `resolution.run_language_resolvers` | 1.9% | 0.0% | 2 | too small |
| 8 | `engine._python_local_import_names` | 1.9% | 0.1% | 19,039 | too small |
| 9 | `engine._python_property_reads` | 1.8% | 1.4% | 112 | too small |

fast-anything recommends:

```
fast-anything port graphify.extractors.resolution._augment_symbol_resolution_edges
```

Its helpers (`_apply_symbol_resolution_facts`, `_collect_js_reexport_context`,
`_collect_js_symbol_resolution_facts`) are ported together with it.

### Reading

- `_augment_symbol_resolution_edges` is the only function marked `✓ port it`
  with real share (16.9% of the whole run, once per run). It is a corpus-level
  list transform, so the JSON boundary is amortized. Primary Rust target.
- `_nested_function_declarations` is 4-5% and called 969k times. It is marked ✓
  but is a per-node micro function: a JSON hop per call would erase the win.
  REJECT as a direct port; port its caller/outer loop or leave in Python.
- `extract_python` is 61.9% total but "time is in callees" — the expensive work
  is the engine walk, not this wrapper.
- Tree-sitter parse is C; only Python node-walking can move to Rust. Per-file
  extractor port stays a later, higher-risk option.

## Docs corpus scan (34 files, 2.2 s)

| # | function | total | self | calls | verdict |
|---|---|---:|---:|---:|---|
| 1 | **`analyze._accumulate_by_level`** | **27.6%** | **12.6%** | 1 | ✓ port it, already uses numpy |
| 2 | `cache._save_cached_on_disk` | 4.8% | 0.0% | 34 | I/O |
| 3 | `analyze._is_file_node` | 1.5% | 0.7% | 3,821 | too small |
| 4 | `paths.is_absolute_any_platform` | 1.4% | 0.1% | 1,923 | too small |
| 5 | `analyze._is_contains_only_ast_node` | 1.2% | 0.3% | 1,724 | too small |

Confirms the `suggest_questions` outlier: its centrality helper
`_accumulate_by_level` is 27.6% of a doc-graph run. Marked ✓, but it already
uses numpy and is called once, so a Rust port needs to beat numpy to be worth
the boundary; treat as secondary.

## Semantic scan (fake provider, 80 docs, 1.5 s)| # | function | total | self | calls | verdict |
|---|---|---:|---:|---:|---|
| 1 | `llm._pack_chunks_by_tokens` | 38.3% | 0.1% | 3 | time in callees |
| 2 | `llm._get_tokenizer` | 18.2% | 0.0% | 1 | time in callees |
| 3 | `file_slice.unit_source_text` | 7.9% | 0.1% | 750 | time in callees |
| 4 | `llm._wrap_untrusted` | 7.3% | 0.1% | 285 | time in callees |
| 5 | `file_slice.read_slice_text` | 6.0% | 0.1% | 546 | time in callees |
| 6 | `llm._resolve_under_root` | 3.4% | 0.0% | 285 | time in callees |

No portable target. Cost is tokenizer setup + repeated file reads/token
estimation inside chunk packing.

## Decisions

1. **Rust track (M2a) starts with `_augment_symbol_resolution_edges`** and its
   helpers. `fast-anything port` it, verify, bench, and only then look at a
   second target.
2. **REJECT** `_nested_function_declarations` as a direct port (969k calls ⇒
   per-call JSON cost). Revisit only if its caller is ported as a unit.
3. **Semantic track (Phase 3) priority changes**: `_get_tokenizer` init and
   `_pack_chunks_by_tokens` are the measured local overhead, so token counting
   memoization + tokenizer lazy init come before cache-key work. Wrapping and
   slice reads (`_wrap_untrusted`, `unit_source_text`, `read_slice_text`) are
   the next bucket.
4. **`suggest_questions` outlier** (1.99 s on a 931-node doc graph) does not
   appear in the code-corpus scan. Re-profile it on a doc-heavy corpus before
   scheduling; it may be a Python-only fix (memoize candidate scoring), not a
   Rust port.
5. Fake-provider semantic numbers understate real parsing; re-baseline with
   recorded real responses before quoting LLM-stage gains.

---

# Rust port — `extractors.resolution._collect_python_facts_raw`

## Why not `_augment_symbol_resolution_edges` itself

Re-profiled after the Python optimizations. The wrapper is 12–17% *total* but
**0.0% self**: every second is in tree-sitter callees.

| callee | total | note |
|---|---:|---|
| `_collect_python_symbol_resolution_facts` | 7.55 s | |
| └ `_collect_python_facts_for_path` | 7.34 s | 112 calls |
|   ├ `_walk_python_tree` | 3.91 s | 3.1M Python-side node visits |
|   └ `Parser.parse` | 1.48 s | C, not portable |
| `_resolve_cross_file_imports` | 1.39 s | re-parses trees |
| `_apply_symbol_resolution_facts` | 0.20 s | pure data, too small |
| `_collect_js_symbol_resolution_facts` | 0.02 s | |

`_resolve_cross_file_imports` and the fact collectors all take tree-sitter
`Node`s (and mutate closure state), which fast-anything cannot record — its
boundary is plain JSON data in **and** out. Porting the wrapper alone therefore
saves nothing.

## What was ported

Split the Python work at its natural boundary:

- **New pure function `_collect_python_facts_raw(source_text) -> dict`** — parses
  the source, walks the tree once, and returns path-free records (`bodies`,
  `imports`, `local_scopes`, `uses`). No filesystem, no `Path`. This is the
  JSON-portable unit.
- `_collect_python_facts_for_path` keeps the on-disk module resolution
  (`_resolve_python_module_path`, namespace packages, submodule probing) and
  builds `_SymbolResolutionFacts` from the raw records.

The refactor is behaviour-preserving: for 59 of 60 sampled files the serialized
facts are byte-identical (the 60th is the edited file), and the whole
`graphify/` graph is identical outside `extractors/resolution.py`
(6074 nodes / 12388 edges compared by id, ignoring community numbering).

## Port result

- Crate: `crates/graphify-native/` (tracked; started as the fast-anything port in
  `.fast/ports/...`). Python module: `graphify_native.collect_python_facts_raw`.
- Deps: `tree-sitter 0.25`, `tree-sitter-python 0.25` (same grammar as the
  Python binding 0.25.2 / 0.25.0), PyO3 0.30 `abi3-py311`.
- `fast-anything verify`: **396/396** replay cases match (90 recorded + 22 held
  out + 84 edge + 200 derived).
- Micro per call: **20.1 ms → 11.5 ms (1.7×)**.
- Whole app (`fast-anything bench`, 4-core i5-4570S): **median −6.47% wall**,
  CPU **1.068×**.
- Tests: 13,468 passed with the port enabled; fallback
  (`FAST_ANYTHING_DISABLE=1` / `GRAPHIFY_NATIVE=0`) also passes.

## Build

```sh
tools/build_native.sh        # cargo build --release + copy the abi3 .so to native/lib/
```

`graphify/_native.py` looks in `native/lib` (the built crate) and `.fast/lib`
(legacy fast-anything layout), and falls back to Python if neither imports.

---

# M2b — Semantic cache payoff (2026-12-10)

The semantic cache is keyed on the whole parent-file content hash + resolved
(model, backend) identity + prompt fingerprint + mode namespace. A sliced
document's results are merged back and cached under the parent key, so no
separate slice-bound hash is needed.

The "cache-hit path >=5x" goal is measured, not assumed, by
`tools/bench_semantic_cache.py`: a fully-cached corpus makes **0 LLM calls**
and runs ~hundreds of times faster than the equivalent cold run at a simulated
provider latency. Gated in `nightly-bench.yml` (`--min-speedup 5`).

| corpus | files | cold calls | warm calls | cold wall | warm wall | payoff |
|---|---:|---:|---:|---:|---:|---:|
| graphify/ | 40 | 60 | 0 | ~9.1 s | ~0.03 s | ~200-400x |

- Durable invariant: `tests/test_semantic_cache_warm_skips_calls.py` pins
  "warm => 0 calls" and "empty cache => fail-closed dispatch (calls > 0)".
- `_target_file_present` is deliberately re-statted on every hit (a renamed or
  deleted import target must make a warm hit a miss — see
  `test_cache_stale_import_target.py`), so it is not memoized.
