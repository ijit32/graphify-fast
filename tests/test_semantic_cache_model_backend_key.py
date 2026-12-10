"""Semantic cache identity: the producing model and backend are part of the key.

A semantic entry is LLM output, so replaying one produced by a different model
(or a different backend) silently mixes extraction vintages in one graph. The
cache therefore stamps the resolved (model, backend) onto each entry and fails
closed: an entry written under one identity — or one predating stamping — is a
MISS for an identity-aware reader. Callers that name no identity keep the
historical unrestricted behavior.
"""

from __future__ import annotations

from pathlib import Path

from graphify.cache import (
    check_semantic_cache,
    load_cached,
    save_semantic_cache,
)

PROMPT = "PROMPT V1"
OTHER_PROMPT = "PROMPT V2"
MODEL_A = "model-a"
MODEL_B = "model-b"
BACKEND_A = "backend-a"
BACKEND_B = "backend-b"


def _doc(root: Path) -> Path:
    doc = root / "doc.md"
    doc.write_text("# Doc\n\nSome content about widgets.\n", encoding="utf-8")
    return doc


def _save(root: Path, *, marker: str = "n1", prompt: str = PROMPT,
          mode: str | None = None, **identity: str) -> int:
    return save_semantic_cache(
        [{"id": marker, "label": marker, "source_file": "doc.md"}],
        [],
        root=root,
        mode=mode,
        prompt=prompt,
        **identity,
    )


def _hit(root: Path, *, prompt: str = PROMPT, mode: str | None = None,
         **identity: str) -> bool:
    _, _, _, uncached = check_semantic_cache(
        [str(_doc(root))], root=root, mode=mode, prompt=prompt, **identity
    )
    return not uncached


def _load(root: Path, *, prompt: str = PROMPT, kind: str = "semantic",
          **identity: str) -> dict | None:
    return load_cached(
        _doc(root), root=root, kind=kind, prompt=prompt, **identity
    )


def test_same_content_prompt_mode_model_and_backend_hits(tmp_path):
    _doc(tmp_path)
    assert _save(tmp_path, model=MODEL_A, backend=BACKEND_A) == 1

    assert _hit(tmp_path, model=MODEL_A, backend=BACKEND_A)
    cached = _load(tmp_path, model=MODEL_A, backend=BACKEND_A)
    assert cached is not None
    assert [n["id"] for n in cached["nodes"]] == ["n1"]
    # Stamps are bookkeeping, not extraction content: they must not leak into
    # the payload callers see.
    assert "_semantic_model" not in cached
    assert "_semantic_backend" not in cached


def test_different_model_misses(tmp_path):
    _doc(tmp_path)
    assert _save(tmp_path, model=MODEL_A, backend=BACKEND_A) == 1

    assert not _hit(tmp_path, model=MODEL_B, backend=BACKEND_A)
    assert _load(tmp_path, model=MODEL_B, backend=BACKEND_A) is None
    # The miss must not have consumed or overwritten the other model's entry.
    assert _hit(tmp_path, model=MODEL_A, backend=BACKEND_A)


def test_different_backend_misses(tmp_path):
    _doc(tmp_path)
    assert _save(tmp_path, model=MODEL_A, backend=BACKEND_A) == 1

    assert not _hit(tmp_path, model=MODEL_A, backend=BACKEND_B)
    assert _load(tmp_path, model=MODEL_A, backend=BACKEND_B) is None
    assert _hit(tmp_path, model=MODEL_A, backend=BACKEND_A)


def test_unstamped_entry_misses_when_identity_requested(tmp_path):
    """Fail closed: an entry with no model/backend stamp cannot satisfy a caller
    that names one, because the producing model is unknowable."""
    _doc(tmp_path)
    assert _save(tmp_path) == 1

    assert not _hit(tmp_path, model=MODEL_A, backend=BACKEND_A)
    assert _load(tmp_path, model=MODEL_A, backend=BACKEND_A) is None


def test_unstamped_entry_still_hits_without_identity(tmp_path):
    """Legacy compatibility: callers that omit the new args keep hitting the
    historical unstamped entry."""
    _doc(tmp_path)
    assert _save(tmp_path) == 1

    assert _hit(tmp_path)
    cached = _load(tmp_path)
    assert cached is not None
    assert [n["id"] for n in cached["nodes"]] == ["n1"]


def test_identity_stamped_entry_still_hits_without_identity(tmp_path):
    """Callers that omit the new args keep the historical unrestricted read, so
    an entry written by a stamping caller (llm.py checkpoints) is not lost to an
    unrelated legacy reader."""
    _doc(tmp_path)
    assert _save(tmp_path, model=MODEL_A, backend=BACKEND_A) == 1

    assert _hit(tmp_path)
    assert _load(tmp_path) is not None


def test_prompt_change_still_misses(tmp_path):
    """Regression: the prompt fingerprint namespace keeps working alongside the
    model/backend identity."""
    _doc(tmp_path)
    assert _save(tmp_path, prompt=PROMPT, model=MODEL_A, backend=BACKEND_A) == 1

    assert not _hit(tmp_path, prompt=OTHER_PROMPT, model=MODEL_A, backend=BACKEND_A)
    assert _hit(tmp_path, prompt=PROMPT, model=MODEL_A, backend=BACKEND_A)


def test_mode_isolation_still_holds(tmp_path):
    """Regression: standard and deep namespaces never share an entry, even for
    the same content, prompt and identity."""
    _doc(tmp_path)
    assert _save(tmp_path, mode=None, model=MODEL_A, backend=BACKEND_A) == 1

    assert not _hit(tmp_path, mode="deep", model=MODEL_A, backend=BACKEND_A)
    assert _load(tmp_path, kind="semantic-deep", model=MODEL_A, backend=BACKEND_A) is None
    assert _hit(tmp_path, mode=None, model=MODEL_A, backend=BACKEND_A)


def test_llm_checkpoint_is_stamped_with_the_resolved_identity(tmp_path, monkeypatch):
    """llm.py resolves the backend default and stamps checkpoints with it, so
    the final save / next read (which resolve the same default) hit it."""
    from unittest.mock import patch

    from graphify import llm

    monkeypatch.delenv("GRAPHIFY_NO_INCREMENTAL_CACHE", raising=False)
    doc = _doc(tmp_path)

    def endpoint(files, **kwargs):
        return {
            "nodes": [{"id": "n1", "source_file": str(llm.unit_path(files[0]))}],
            "edges": [],
            "hyperedges": [],
            "input_tokens": 1,
            "output_tokens": 1,
            "finish_reason": "stop",
            "model": "fixture",
        }

    with patch.object(llm, "extract_files_direct", endpoint):
        llm.extract_corpus_parallel(
            [doc], backend="openai", root=tmp_path,
            max_concurrency=1, token_budget=100_000, max_retry_depth=0,
        )

    resolved_model = llm._default_model_for_backend("openai")
    assert _hit(
        tmp_path, prompt=llm._extraction_system(),
        model=resolved_model, backend="openai",
    )
    # A different model does not replay the checkpoint.
    assert not _hit(
        tmp_path, prompt=llm._extraction_system(),
        model=f"{resolved_model}-other", backend="openai",
    )
