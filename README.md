# graphify-fast

A performance‑optimized fork of [Graphify-Labs/graphify](https://github.com/Graphify-Labs/graphify) — installed as `graphify-fast` to avoid conflicting with the upstream `graphify` command.

<p align="center">
  <a href="https://pypi.org/project/graphifyy/"><img src="https://img.shields.io/pypi/v/graphifyy" alt="PyPI"/></a>
  <a href="https://github.com/Graphify-Labs/graphify/actions/workflows/ci.yml"><img src="https://github.com/Graphify-Labs/graphify/actions/workflows/ci.yml/badge.svg?branch=v8" alt="CI"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache%202.0-blue" alt="License: Apache-2.0"/></a>
  <a href="https://pepy.tech/project/graphifyy"><img src="https://img.shields.io/pepy/dt/graphifyy?color=blue&label=downloads" alt="Downloads"/></a>
  <a href="https://docs.graphify.com"><img src="https://img.shields.io/badge/Docs-docs.graphify.com-0b7285?style=flat&logo=readthedocs&logoColor=white" alt="Docs"/></a>
</p>

---

## Why this repo exists

The upstream `graphify` command is the official tool for building knowledge graphs from code, docs, and media. This fork provides an **alternative entry point** (`graphify-fast`) that activates native Rust acceleration before graphify's main pipeline runs, giving users a faster extraction path without modifying their workflow.

| Situation | Use |
|-----------|-----|
| You want native Rust acceleration without changing your workflow | `graphify-fast .` instead of `graphify .` |
| You need to toggle the Rust port on/off | `FAST_ANYTHING_DISABLE=1` or `GRAPHIFY_NATIVE=0` unsets the port; unsetting both activates it |
| You want a separate install that doesn't shadow upstream `graphify` | `uv tool install graphify-fast` (or the wheel) |

## Key differences from upstream `graphify`

| Aspect | `graphify-fast` | `graphify` (upstream) |
|--------|----------------|----------------------|
| **Native acceleration** | Rust port active by default (`GRAPHIFY_NATIVE=1`, `FAST_ANYTHING_DISABLE` unset) | Pure Python; no Rust acceleration |
| **Feature flags** | `GRAPHIFY_NATIVE=0` / `FAST_ANYTHING_DISABLE=1` → fall back to Python | No flags — LLM always required for semantic extraction |
| **Install** | `uv tool install graphify-fast` (or `graphify-fast` wheel) | `pip install graphifyy` (universal wheel) |
| **Console script** | `graphify-fast` command | `graphify` command |
| **CI / gates** | Nightly native speed‑up gate + semantic‑cache payoff gate | Standard CI only |
| **Graph output** | Identical to upstream (native ON/OFF produce same graph) | N/A |

## Install

```bash
# Recommended: isolated install with Rust acceleration
uv tool install graphify-fast

# Alternative: no Rust toolchain needed
uv tool install graphifyy   # installs graphify (upstream)
# Then: uv tool install ./graphifyy_fast-0.9.129-py3-none-any.whl  # adds graphify-fast

# After install, in your AI assistant:
/graphify-fast .
# Or from command line:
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

*This fork does not include Graphify Cloud / always‑on features, the full 20+ assistant platform skill matrix, or the broader input‑type support of the upstream project. It provides a performance‑optimized install path for users who want Rust acceleration without modifying their existing `graphify` setup.*