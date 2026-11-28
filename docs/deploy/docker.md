# Docker

The image `ghcr.io/jwklijnsma/lorekeeper` (amd64 and arm64) runs the web UI on port 8770.
Ollama is not in it.

| Path in the container | |
|---|---|
| `/config/lorekeeper.yml` | The config (`LOREKEEPER_CONFIG`) |
| `/data` | `index.db` and git clones (`LOREKEEPER_DATA_DIR`); use a volume |
| `/repos`, `/docs` | Suggested mount points for what to index; read-only is fine |

In `lorekeeper.yml`, use the container paths (`path: /repos`, `path: /docs/homelab`).

```bash
docker run -d --name lorekeeper -p 127.0.0.1:8770:8770 \
  --add-host=host.docker.internal:host-gateway \
  -v ./lorekeeper.yml:/config/lorekeeper.yml:ro \
  -v lorekeeper-data:/data \
  -v ~/git:/repos:ro -v ~/Documents:/docs:ro \
  -e LOREKEEPER_WEB_TOKEN="$(openssl rand -hex 24)" \
  -e LOREKEEPER_REINDEX_EVERY=6h \
  ghcr.io/jwklijnsma/lorekeeper
```

Any other command runs once:

```bash
docker exec lorekeeper lorekeeper index
docker exec -it lorekeeper lorekeeper chat
```

Ollama runs on the host at `host.docker.internal:11434` by default; it must listen on more
than `127.0.0.1` (`OLLAMA_HOST=0.0.0.0` in its service). Elsewhere: `-e OLLAMA_HOST=http://gpu-box:11434`.

The container runs as UID 1000, group 0, and works with any UID (`--user`, OpenShift's
restricted SCC). For SSH git remotes mount a key and set `GIT_SSH_COMMAND`.
