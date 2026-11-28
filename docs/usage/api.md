# JSON API

Everything the UI does is available over HTTP. With a token, send
`Authorization: Bearer <LOREKEEPER_WEB_TOKEN>`. POST requests need the header `X-Lorekeeper: 1`.

| Method | Path | |
|---|---|---|
| GET | `/healthz` | Liveness, no auth |
| GET | `/api/info` | Version, models, Ollama status, sources with counts, current index job |
| POST | `/api/ask` | Ask; answers as server-sent events |
| POST | `/api/search` | Passages only |
| GET | `/api/docs/{id}` | A document with all its passages |
| POST | `/api/index` | Start an index run: `{"sources": ["git"], "rebuild": false}` |
| GET | `/api/job` | The current or last index run with its log |
| POST | `/api/job/cancel` | Stop the running index run |

## Ask

```bash
curl -N -H "Authorization: Bearer $TOKEN" -H "X-Lorekeeper: 1" -H "Content-Type: application/json" \
  -d '{"question": "how is DNS set up?", "tags": ["homelab"]}' http://localhost:8770/api/ask
```

Body: `question`, and optionally `history` (`[{"role": "user"|"assistant", "content": ...}]`),
`sources`, `tags`, `kinds`, `k`. The response is `text/event-stream`:

```text
event: sources
data: [{"n": 1, "source": "homelab", "path": "dns.md", "heading": "DNS", "url": "", ...}]

event: token
data: "AdGuard Home runs on "

event: done
data: {"eval_count": 160, "eval_duration": 3900000000, "seconds": 4.1}
```

An `error` event (`{"error": "..."}`) replaces `done` when something fails.

## Search

```bash
curl -H "Authorization: Bearer $TOKEN" -H "X-Lorekeeper: 1" -H "Content-Type: application/json" \
  -d '{"query": "metricsPort", "kinds": ["helm"]}' http://localhost:8770/api/search
```
