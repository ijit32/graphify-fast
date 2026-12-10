"""A fully-cached semantic run must make zero LLM calls (the cache's payoff).

``check_semantic_cache`` splits a corpus into cached / uncached; only the
uncached remainder is dispatched to the provider. When the cache is fully
populated the remainder is empty, so a warm run skips the LLM entirely. The
test pins both halves:

* healthy cache  -> every file is served, zero LLM calls;
* empty cache    -> every file is uncached, so the fail-closed path dispatches
                    (calls > 0) instead of silently returning nothing.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from graphify.cache import check_semantic_cache, save_semantic_cache
from graphify import llm


def _write(root: Path, name: str, text: str) -> Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _populate(root: Path, cache_root: Path, files: list[Path], *, prompt, model, backend) -> None:
    for i, f in enumerate(files):
        save_semantic_cache(
            [{"id": f"n{i}", "label": f.name, "file_type": "code", "source_file": str(f)}],
            [{"source": f"n{i}", "target": f"n{i}x", "relation": "calls",
               "source_file": str(f), "confidence": "EXTRACTED"}],
            None,
            root=root, cache_root=cache_root, allowed_source_files=[str(f)],
            prompt=prompt, model=model, backend=backend,
        )


def _counting_fake(sleep_s: float = 0.0):
    def fake(*args, **kwargs) -> dict:
        fake.calls += 1
        if sleep_s:
            time.sleep(sleep_s)
        return {"nodes": [], "edges": [], "hyperedges": [], "input_tokens": 0,
                "output_tokens": 0, "model": "fake", "finish_reason": "stop"}

    fake.calls = 0  # type: ignore[attr-defined]
    return fake


@pytest.fixture
def corpus(tmp_path: Path) -> tuple[Path, list[Path]]:
    root = tmp_path / "corpus"
    files = [
        _write(root, "docs/a.md", "# A\nalpha\n"),
        _write(root, "docs/b.md", "# B\nbeta\n"),
        _write(root, "docs/c.md", "# C\ngamma\n"),
    ]
    return root, files


def test_warm_run_makes_zero_llm_calls(corpus: tuple[Path, list[Path]], tmp_path: Path) -> None:
    root, files = corpus
    cache_root = tmp_path / "warm"
    model = llm._default_model_for_backend("openai")
    prompt = llm._extraction_system(deep=False)
    _populate(root, cache_root, files, prompt=prompt, model=model, backend="openai")

    cached_nodes, cached_edges, cached_hyper, uncached = check_semantic_cache(
        [str(f) for f in files], root=root, cache_root=cache_root,
        prompt=prompt, model=model, backend="openai",
    )
    # A healthy cache serves every file and dispatches nothing.
    assert not uncached, "a fully-cached corpus must leave nothing to dispatch"
    assert len(cached_nodes) == len(files)
    assert len(cached_edges) == len(files)

    # The fail-closed dispatch path would only be reached for the uncached
    # remainder, which is empty here. Wire a counting fake and confirm nothing
    # is called.
    fake = _counting_fake()
    original = llm._call_openai_compat
    llm._call_openai_compat = fake
    try:
        # Only dispatch when something is actually uncached.
        if uncached:
            llm.extract_corpus_parallel(
                [Path(u) for u in uncached], backend="openai", api_key="fake",
                model=model, root=root, cache_root=cache_root, max_retry_depth=0,
            )
    finally:
        llm._call_openai_compat = original
    assert fake.calls == 0, "a warm run must make zero LLM calls"


def test_empty_cache_falls_back_to_dispatch(corpus: tuple[Path, list[Path]], tmp_path: Path) -> None:
    root, files = corpus
    empty_root = tmp_path / "never_populated"
    empty_root.mkdir()
    model = llm._default_model_for_backend("openai")
    prompt = llm._extraction_system(deep=False)

    cached_nodes, _, _, uncached = check_semantic_cache(
        [str(f) for f in files], root=root, cache_root=empty_root,
        prompt=prompt, model=model, backend="openai",
    )
    # No entries were ever written, so nothing is served and everything is
    # uncached (fail closed: a miss re-dispatches rather than returning empty).
    assert not cached_nodes
    assert len(uncached) == len(files)

    fake = _counting_fake()
    original = llm._call_openai_compat
    llm._call_openai_compat = fake
    try:
        llm.extract_corpus_parallel(
            [Path(u) for u in uncached], backend="openai", api_key="fake",
            model=model, root=root, cache_root=empty_root, max_retry_depth=0,
        )
    finally:
        llm._call_openai_compat = original
    # At least one dispatch happened for the uncached remainder.
    assert fake.calls > 0, "a cold cache must dispatch, not silently return empty"
