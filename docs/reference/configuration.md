# Configuration

lorekeeper reads the first of: `--config`, `$LOREKEEPER_CONFIG`, `./lorekeeper.yml`,
`~/.config/lorekeeper/lorekeeper.yml`. `lorekeeper init` writes a commented example. Any string may
use `${VAR}` or `${VAR:-default}`.

```yaml
ollama:
  host: http://localhost:11434
  chat_model: qwen2.5:14b
  embed_model: nomic-embed-text
  api_key: ""            # for an Ollama behind an authenticating proxy
  num_ctx: 16384
  temperature: 0.2
  timeout: 600           # seconds of silence before giving up
  keep_alive: 30m

data_dir: ~/.local/share/lorekeeper   # index.db and git clones

chunk:
  size: 1500
  overlap: 200
  embed_batch: 32

retrieval:
  top_k: 8
  candidates: 50
  max_per_doc: 3

sources: [...]
```

## Sources

Every source has a unique `name` (letters, digits, `.`, `_`, `-`) and a `type`.

| Key | Types | |
|---|---|---|
| `type` | all | `dir`, `git`, `repos` or `web` (guessed when left out) |
| `path` | dir, repos | Folder; `~` works |
| `url` | git | Clone URL (https, ssh, `file://`) |
| `branch` | git | Branch or tag; default: the remote's default |
| `sparse` | git | Only check out these folders |
| `include` | dir, git, repos | Glob patterns (`**/*.adoc`); default: docs, YAML, config, code |
| `exclude` | dir, git, repos | Extra patterns to skip, on top of the built-in ones |
| `max_file_kb` | dir, git, repos | Skip larger files (default 1024; PDFs are exempt) |
| `link` | dir, git, repos | Link template, `{path}` = file path (`{repo}` for repos); default: worked out from the git remote |
| `urls` | web | Pages to fetch |
| `sitemap` | web | Sitemap(s) to take page URLs from |
| `headers` | web | HTTP headers, e.g. `Cookie: ${REDHAT_COOKIE}` |
| `max_pages` | web | Stop after this many pages (default 500) |
| `delay` | web | Seconds between requests |
| `tags` | all | Labels for `--tag` filters |
| `enabled` | all | `false` skips it in `lorekeeper index` |

## Environment

| Variable | |
|---|---|
| `LOREKEEPER_CONFIG` | Config file |
| `LOREKEEPER_DATA_DIR` | Overrides `data_dir` |
| `OLLAMA_HOST` | Ollama URL when the config sets none |
| `LOREKEEPER_OLLAMA_HOST` | Ollama URL, wins over the config |
| `LOREKEEPER_MODEL`, `LOREKEEPER_EMBED_MODEL` | Override the models |
| `OLLAMA_API_KEY` | Bearer token for Ollama |
| `LOREKEEPER_WEB_TOKEN` | Access token for `serve` |
| `LOREKEEPER_BIND`, `LOREKEEPER_PORT` | Defaults for `serve --bind/--port` |
| `LOREKEEPER_REINDEX_EVERY` | Default for `serve --reindex-every` (`30m`, `6h`, `1d`) |
| `LOREKEEPER_ACCESS_LOG` | Log every HTTP request |
| `NO_COLOR` | No colours in the terminal |

## Behind an OpenAI-compatible gateway (LiteLLM)

Point `ollama_host` at a URL that **ends in `/v1`** and lorekeeper speaks the OpenAI API instead of
Ollama's own: `/v1/models` and a streamed `/v1/chat/completions`
(and `/v1/embeddings`) with `response_format: json_schema`. That is
how it runs behind [LiteLLM](https://docs.litellm.ai/) in front of one or more Ollama servers,
with a key per app, failover between servers and usage per key.

```bash
OLLAMA_HOST=https://aigw.example.org/v1
OLLAMA_API_KEY=sk-...          # the gateway key for this app (Bearer token)
```

- Model names are the gateway's model names; with LiteLLM in front of Ollama use the Ollama tags
  (`qwen3-coder:30b`) as `model_name`, with the `ollama_chat/` provider.
- `num_ctx` and `keep_alive` are sent along; LiteLLM's `ollama_chat` provider hands them to Ollama.
- What only Ollama itself can tell (loaded models, VRAM share) is not available through a gateway.
- Without `/v1` nothing changes: lorekeeper talks to Ollama directly, and `api_key` stays an optional
  Bearer token for an auth proxy.

