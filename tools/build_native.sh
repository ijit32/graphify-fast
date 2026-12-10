#!/usr/bin/env bash
# Build graphify's native (Rust) extension.
#
# The crate lives in crates/graphify-native/ and exposes:
#   - graphify_native.collect_python_facts_raw: the Rust port of
#     graphify.extractors.resolution._collect_python_facts_raw
#   - graphify_native.python_local_bound_names_raw: the Rust port of
#     graphify.extractors.engine._python_local_bound_names (per-file precompute)
# The build drops a PyO3 abi3 extension into native/lib/, which
# graphify/_native.py adds to sys.path before falling back to the pure-Python
# implementation.
#
# Usage: tools/build_native.sh
# Needs: a Rust toolchain (rustup) and cargo. abi3 (abi3-py311) means no Python
# headers are required and the .so works on any CPython >= 3.11.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
crate="$here/crates/graphify-native"
out="$here/native/lib"

cd "$crate"
cargo build --release

mkdir -p "$out"
# Cargo writes lib<name>.so; Python imports a bare <name>.so.
cp -f "$crate/target/release/libgraphify_native.so" "$out/graphify_native.so"

echo "built $out/graphify_native.so"
