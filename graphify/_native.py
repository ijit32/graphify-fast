"""Loader for graphify's optional native (Rust) extension.

The Rust crate in ``crates/graphify-native`` exposes the hot Python AST walk
(``_collect_python_facts_raw``) as ``graphify_native.collect_python_facts_raw``.
``tools/build_native.sh`` builds it and copies the abi3 extension into
``native/lib/``; this module puts that directory on ``sys.path`` and returns the
callable when it can be imported.

Loading is best-effort by design: a missing/disabled/mismatched extension must
never break importing ``graphify``. Callers fall back to the pure-Python
implementation when this returns ``None``.

Flags (checked on every call, not at import time):

- ``FAST_ANYTHING_DISABLE`` set to a non-empty value - disable the port.
- ``GRAPHIFY_NATIVE=0`` - same, fork-specific.

A legacy layout is still honored: fast-anything's port root (``.fast/lib``)
contains the long-named module
``fa_graphify_extractors_resolution__collect_python_facts_raw``.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any, Callable

_REPO_ROOT = Path(__file__).resolve().parent.parent

# Built extension from tools/build_native.sh first, then fast-anything's copy.
_LIB_DIRS = (
    _REPO_ROOT / "native" / "lib",
    _REPO_ROOT / ".fast" / "lib",
)

# (module name, attribute) tried in order.
_CANDIDATES = (
    ("graphify_native", "collect_python_facts_raw"),
    (
        "fa_graphify_extractors_resolution__collect_python_facts_raw",
        "_collect_python_facts_raw",
    ),
)

# The per-file local-bound-names precompute (engine._python_local_bound_names).
# There is no legacy fast-anything layout for it yet, so only the tracked crate
# is a source.
_LOCAL_BOUND_NAMES_CANDIDATES = (
    ("graphify_native", "python_local_bound_names_raw"),
)

CollectFacts = Callable[[str], dict[str, Any] | None]
LocalBoundNames = Callable[[str], "dict[tuple[int, int], dict[str, list[str]]] | None"]


def native_enabled() -> bool:
    """Whether the native port may be used given the current environment."""
    if os.environ.get("FAST_ANYTHING_DISABLE"):
        return False
    if os.environ.get("GRAPHIFY_NATIVE", "1") == "0":
        return False
    return True


def _add_lib_dirs() -> None:
    for lib in _LIB_DIRS:
        try:
            if lib.is_dir():
                entry = str(lib)
                if entry not in sys.path:
                    sys.path.append(entry)
        except OSError:
            continue


def get_collect_python_facts_raw() -> CollectFacts | None:
    """Return the native ``collect_python_facts_raw`` callable, or ``None``.

    Returns ``None`` when the port is disabled, the extension is not built, or
    the imported module does not expose a callable with the expected name.
    """
    if not native_enabled():
        return None

    _add_lib_dirs()
    for module_name, attr in _CANDIDATES:
        try:
            module = importlib.import_module(module_name)
            fn = getattr(module, attr)
        except Exception:  # ImportError, OSError, AttributeError, ABI mismatch...
            continue
        if callable(fn):
            return fn
    return None


def get_python_local_bound_names_raw() -> LocalBoundNames | None:
    """Return the native ``python_local_bound_names_raw`` callable, or ``None``.

    Same disable semantics as :func:`get_collect_python_facts_raw`: returns
    ``None`` when the port is disabled, the extension is not built, or the
    imported module does not expose a callable with the expected name. The
    Python caller then falls back to the pure-Python walk.
    """
    if not native_enabled():
        return None

    _add_lib_dirs()
    for module_name, attr in _LOCAL_BOUND_NAMES_CANDIDATES:
        try:
            module = importlib.import_module(module_name)
            fn = getattr(module, attr)
        except Exception:  # ImportError, OSError, AttributeError, ABI mismatch...
            continue
        if callable(fn):
            return fn
    return None
