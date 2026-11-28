# Commands

Global options for every command except `init`: `-c/--config`, `--host`, `--model`,
`--embed-model`, `--data-dir`.

| Command | |
|---|---|
| `lorekeeper init [path] [--force]` | Write a sample config |
| `lorekeeper index [-s NAME]... [--rebuild]` | Index all or some sources; `--rebuild` drops the index first |
| `lorekeeper ask [filters] [--json] QUESTION` | Answer from the index (question may come on stdin) |
| `lorekeeper chat [filters]` | Interactive questions with follow-ups |
| `lorekeeper search [filters] [--full] [--json] TERMS` | Passages only, no model |
| `lorekeeper sources [--json]` | Configured sources with document/passage counts and last index time |
| `lorekeeper stats [--json]` | Index size, embedding model, documents per kind |
| `lorekeeper forget NAME...` | Remove sources from the index |
| `lorekeeper doctor` | Check config, Ollama, models, FTS5, PDF support, source paths |
| `lorekeeper serve [--bind] [--port 8770] [--open] [--reindex-every 6h] [--no-auth]` | Web UI and API |

Filters: `-s/--source NAME`, `-t/--tag TAG`, `--kind KIND` (all repeatable), `-k N`.

Exit codes: `0` ok, `1` nothing found (`search`) or a failed check (`doctor`), `2` an error.
