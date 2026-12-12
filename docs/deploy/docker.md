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

## Single sign-on (OIDC)

With an OpenID Connect provider such as authentik, the browser logs in there instead of with
the access token. Create an OAuth2/OIDC application (confidential client, redirect URI
`<public URL>/auth/callback`, scopes `openid profile email`) and set:

| Variable | Value |
|---|---|
| `LOREKEEPER_OIDC_ISSUER` | issuer URL, e.g. `https://auth.example.com/application/o/lorekeeper/` |
| `LOREKEEPER_OIDC_CLIENT_ID` | client ID |
| `LOREKEEPER_OIDC_CLIENT_SECRET` | client secret, or `LOREKEEPER_OIDC_CLIENT_SECRET_FILE` with a path |
| `LOREKEEPER_PUBLIC_URL` | the URL users open, e.g. `https://lorekeeper.example.com` |
| `LOREKEEPER_OIDC_ALLOWED_GROUPS` | optional: comma-separated groups (`groups` claim) that may log in |
| `LOREKEEPER_OIDC_SESSION_HOURS` | optional, default 12 |

A browser without a session goes to `/auth/login` and comes back logged in (HttpOnly,
SameSite=Lax session cookie); `/auth/logout` ends it. The access token keeps working for
scripts (`Authorization: Bearer`) and the `/?token=` link; `/?local=1` shows the token form.
Sessions live in memory, so after a restart the next visit logs in again. The login is the
authorization code flow with PKCE, `state` and `nonce`; issuer, audience, expiry and nonce of
the ID token are checked.
