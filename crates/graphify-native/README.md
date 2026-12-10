# graphify-native

Native (Rust) accelerator for graphify, built with PyO3. It exposes

```python
graphify_native.collect_python_facts_raw(source_text: str) -> dict | None
```

the Rust port of `graphify.extractors.resolution._collect_python_facts_raw`.
That function parses one Python file with the same tree-sitter grammar as the
Python binding and returns the same path-free, JSON-shaped records (`bodies`,
`imports`, `local_scopes`, `uses`); the Python side keeps all module/path
resolution. The pure-Python implementation remains as the fallback.

## Build

```sh
tools/build_native.sh
```

The script runs `cargo build --release` in this crate, then copies
`target/release/libgraphify_native.so` to `native/lib/graphify_native.so`.
`graphify/_native.py` appends `<repo>/native/lib` to `sys.path`, imports the
extension, and returns the callable. `target/` and the copied `.so` are
git-ignored, so a fresh clone rebuilds them.

This is an internal fork: packaging uses the normal setuptools backend
(`pyproject.toml`) and the cargo+copy script above instead of maturin. The
extension is optional - installing the wheel never requires Rust. Requires a
Rust toolchain to build; `abi3-py311` means no Python headers and one `.so`
works on CPython >= 3.11.

Deps: `tree-sitter 0.25`, `tree-sitter-python 0.25` (same grammar as the Python
binding), `pyo3 0.30` (`extension-module`, `abi3-py311`).

## Flags

Checked on every call by `graphify._native.get_collect_python_facts_raw()`:

- `FAST_ANYTHING_DISABLE=1` - fast-anything's switch; runs the Python original.
- `GRAPHIFY_NATIVE=0` - same effect, fork-specific.

Missing extension, import error, ABI mismatch, or a missing function all return
`None`, which makes `resolution.py` keep the Python function. There is no
import-time failure.

Loader order: `graphify_native` from `native/lib`, then the legacy
fast-anything module `fa_graphify_extractors_resolution__collect_python_facts_raw`
from `.fast/lib`, then pure Python.

## Regenerating

This crate started as the fast-anything port of
`graphify.extractors.resolution._collect_python_facts_raw`. The `.fast/`
directory (ports + recordings) is git-ignored:

```sh
fast-anything port graphify.extractors.resolution._collect_python_facts_raw
# edit .fast/ports/.../src/lib.rs, then:
fast-anything verify graphify.extractors.resolution._collect_python_facts_raw
cp .fast/ports/.../src/lib.rs crates/graphify-native/src/lib.rs
```

Keep `#[pyfunction] collect_python_facts_raw`, the `graphify_native`
`#[pymodule]`, and the returned record shape intact - `graphify/_native.py` and
`resolution.py` depend on them. Verify before copying: the recorded replay is
the correctness gate. The `ci_golden_diff.py` and `ci_bench.py` tools compare
the native path against the pure-Python one and detect the extension via the
loaded function's `__module__`.
