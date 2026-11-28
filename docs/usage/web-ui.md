# Web UI

```bash
lorekeeper serve --open                     # http://localhost:8770
LOREKEEPER_WEB_TOKEN=$(openssl rand -hex 24) lorekeeper serve --bind 0.0.0.0
```

![An answer with cited sources](../assets/screenshots/answer.png)

- **Ask** streams the answer. Citations `[1]` jump to their source card; cards the answer
  does not cite fade back. Code blocks have a copy button.
- Click a card to see the passage highlighted in its whole document, with a link to the
  original.
- **Search only** shows the raw passages without the model.
- The sidebar filters by **tag**, **source** and **kind**, shows what is indexed and when,
  and **Update index** runs an incremental index in the background with a live log.
- **New chat** clears the conversation; otherwise follow-up questions keep context.

![A cited passage in its document](../assets/screenshots/document.png)

## Access

Without `LOREKEEPER_WEB_TOKEN` the UI is open to anyone who can reach the port, so `serve`
refuses to listen on anything but localhost then (override with `--no-auth`, e.g. behind
an authenticating proxy). With a token, open `http://host:8770/?token=<token>` once; the
browser keeps a cookie. Put TLS in front (Traefik, nginx, an OpenShift route) for remote use.

## Scheduled re-indexing

```bash
lorekeeper serve --reindex-every 6h         # or LOREKEEPER_REINDEX_EVERY=6h
```
