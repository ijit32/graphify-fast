# graphify-fast

A performance‑optimized fork of [Graphify-Labs/graphify](https://github.com/Graphify-Labs/graphify), published on PyPI as `graphify-fast` (upstream is `graphifyy`).

---

## Why this repo exists

The upstream `graphify` command is the official tool for building knowledge graphs from code, docs, and media. This fork carries a native Rust extension for the hot AST walk: when the extension is built it is used automatically, and when it is missing or disabled extraction falls back to the pure‑Python implementation.

| Situation | Use |
|-----------|-----|
| You want the native Rust path | Build `tools/build_native.sh` in a source checkout, then install that checkout (see [Install](#install)) |
| You need to toggle the Rust port on/off | `FAST_ANYTHING_DISABLE=1` or `GRAPHIFY_NATIVE=0` disables it; unsetting both enables it |
| You just want the CLI from PyPI | `uv tool install graphify-fast` (pure‑Python fallback) |

## Key differences from upstream `graphify`

| Aspect | `graphify-fast` | `graphify` (upstream) |
|--------|----------------|----------------------|
| **Native acceleration** | Optional Rust extension (`native/lib/graphify_native*.so`); active when built, pure‑Python fallback otherwise | Pure Python; no Rust acceleration |
| **Feature flags** | `GRAPHIFY_NATIVE=0` / `FAST_ANYTHING_DISABLE=1` force the Python fallback | No flags |
| **Install** | `uv tool install graphify-fast` (PyPI, universal pure‑Python wheel) | `pip install graphifyy` (universal wheel) |
| **Console script** | `graphify` and `graphify-fast` (same CLI) | `graphify` |
| **CI / gates** | Nightly native speed‑up gate + semantic‑cache payoff gate | Standard CI only |
| **Graph output** | Identical to upstream (native ON/OFF produce same graph) | N/A |

## Install

```bash
# From PyPI: pure-Python wheel, no Rust toolchain needed.
# Installs both `graphify` and `graphify-fast` console scripts.
uv tool install graphify-fast

# With native Rust acceleration: build the extension in a source checkout,
# then install that checkout so `native/lib` sits next to the package.
git clone https://github.com/ijit32/graphify-fast
cd graphify-fast
tools/build_native.sh
uv tool install --editable .

# In your AI assistant (the skill is triggered as /graphify):
/graphify .

# Or from the command line:
graphify-fast .
```

## Usage

```bash
# Build a graph for the current folder
graphify-fast .

# Code-only mode (skip docs/images; no LLM key needed)
graphify-fast . --code-only

# Re-extract only changed files
graphify-fast . --update

# Community detection only (no re‑extraction)
graphify-fast . --cluster-only
```

## Verification

The native port produces **identical graphs** to the pure‑Python fallback:

- `GRAPHIFY_NATIVE=1` and `FAST_ANYTHING_DISABLE=0` (default) → Rust path
- `GRAPHIFY_NATIVE=0` or `FAST_ANYTHING_DISABLE=1` → Python path
- Both paths output the same `graph.json` structure, same nodes/edges (community numbering may differ)

## License

[Apache-2.0](LICENSE)

---

*This fork does not include Graphify Cloud / always‑on features, the full 20+ assistant platform skill matrix, or the broader input‑type support of the upstream project. It provides a performance‑optimized extraction path for users who want Rust acceleration without changing their workflow.*
