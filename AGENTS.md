# AGENTS.md

This project has a graphify-fast knowledge graph at graphify-fast-out/.

Rules:
- When working on Graphify-fast itself, use the repository's existing Graphify-fast guidance. For codebase questions, prefer scoped graph queries where available; use the report for broad orientation. Do not use the graph as evidence when the task concerns the graph's correctness itself.
- If graphify-fast-out/wiki/index.md exists, navigate it instead of reading raw files
- After modifying code files in this session, run `graphify-fast update .` to keep the graph current (AST-only, no API cost)

## graphify-fast commands

- `/graphify-fast` - full pipeline on current directory
- `/graphify-fast <path>` - full pipeline on specific path
- `/graphify-fast <path> --update` - incremental re-extraction
- `/graphify-fast <path> --cluster-only` - rerun clustering
- `/graphify-fast <path> --no-viz` - skip visualization, just report + JSON
- `/graphify-fast <path> --html` - generate HTML visualization
- `/graphify-fast <path> --svg` - export graph.svg
- `/graphify-fast <path> --code-only` - index code only (no LLM, no API key)
- `/graphify-fast <path> --mode deep` - thorough extraction, richer INFERRED edges
- `/graphify-fast <path> --force` - full rebuild allowing graph shrink
- `/graphify-fast <path> --directed` - build directed graph

---

For general Graphify (upstream) usage, see the upstream AGENTS.md or visit https://github.com/Graphify-Labs/graphify.

This project is a performance‑optimized fork focused on M1–M5 speed‑up milestones (Rust ports, semantic cache, console script).