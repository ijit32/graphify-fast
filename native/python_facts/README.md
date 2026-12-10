# Rust port — `_collect_python_facts_raw`

Tracked copy of the fast-anything Rust port for
`graphify.extractors.resolution._collect_python_facts_raw`.

The Python AST walk was the hot half of `_augment_symbol_resolution_edges`
(≈3.9 s of a 22 s local pipeline on the `graphify/` corpus). This crate parses
each Python file with the same tree-sitter grammar and returns the same
path-free records, so the Python side keeps only module/path resolution.

## Build

```sh
tools/build_native.sh
```

`cargo build --release` + copy the PyO3 abi3 extension into `lib/`, which the
loader at the bottom of `graphify/extractors/resolution.py` adds to `sys.path`.

## Flags

- `FAST_ANYTHING_DISABLE=1` — fast-anything's switch; runs the Python original.
- `GRAPHIFY_NATIVE=0` — same effect, fork-specific.

Missing extension ⇒ automatic fallback to Python.

## Regenerating

This crate mirrors the fast-anything state in `.fast/ports/` (which is
git-ignored, along with its recordings):

```sh
fast-anything port graphify.extractors.resolution._collect_python_facts_raw
# edit .fast/ports/.../src/lib.rs, then:
fast-anything verify graphify.extractors.resolution._collect_python_facts_raw
cp .fast/ports/.../src/lib.rs native/python_facts/src/lib.rs
```

Verify before copying: the recorded replay is the correctness gate.
