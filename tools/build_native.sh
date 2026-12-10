#!/usr/bin/env bash
# Build the tracked Rust port of graphify.extractors.resolution._collect_python_facts_raw.
#
# The crate lives in native/python_facts/ (a copy of the fast-anything port in
# .fast/ports/, kept in git so a fresh clone can rebuild it). Building drops a
# PyO3 abi3 extension into native/python_facts/lib/, which the loader at the
# bottom of graphify/extractors/resolution.py adds to sys.path.
#
# Usage: tools/build_native.sh
# Needs: Rust toolchain (rustup) and the .venv's Python headers for abi3? No:
# abi3-py310 is a stable ABI, so no Python headers are required.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
crate="$here/native/python_facts"
out="$crate/lib"

cd "$crate"
cargo build --release

mkdir -p "$out"
# Cargo writes lib<name>.so; Python imports a bare <name>.so.
cp -f target/release/libfa_graphify_extractors_resolution__collect_python_facts_raw.so \
      "$out/fa_graphify_extractors_resolution__collect_python_facts_raw.so"

echo "built $out/fa_graphify_extractors_resolution__collect_python_facts_raw.so"
