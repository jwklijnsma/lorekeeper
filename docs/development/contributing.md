# Contributing

```bash
make install    # pip install -e ".[dev,pdf]"
make test       # pytest against a fake Ollama (tests/mock_ollama.py), no GPU needed
make serve      # web UI
make docs       # docs preview on :8000
```

## Layout

| | |
|---|---|
| `src/lorekeeper/config.py` | `lorekeeper.yml`, sources, environment |
| `src/lorekeeper/sources.py` | Listing files: folders, git clones, repo folders, web pages |
| `src/lorekeeper/extract.py` | Text, title and kind per file (AsciiDoc, HTML, PDF, YAML ...) |
| `src/lorekeeper/chunk.py` | Structure-aware splitting |
| `src/lorekeeper/store.py` | SQLite index: vectors, FTS5, hybrid search |
| `src/lorekeeper/indexer.py` | Incremental indexing |
| `src/lorekeeper/rag.py` | Retrieval, prompt, streamed answer |
| `src/lorekeeper/cli.py` | Commands |
| `src/lorekeeper/web/` | `serve`: API and the static UI (plain JS, no build step) |

The web UI is three static files in `src/lorekeeper/web/static/`; edit and reload.

Pull requests run the tests, build the image and smoke-test it (index, ask, web UI against
the fake Ollama), and lint with reviewdog (ruff, shellcheck, hadolint, yamllint, actionlint).
