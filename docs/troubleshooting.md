# Troubleshooting

Start with `lorekeeper doctor`: it checks the config, the index, SQLite FTS5, Ollama, both
models (with a test embedding), PDF support and every source path.

**`model 'x' not found`**
:   `ollama pull x` on the Ollama server, or set the name that `ollama list` shows.

**`cannot reach Ollama`**
:   Check `--host` / `OLLAMA_HOST`. From a container, Ollama on the host must listen on
    `0.0.0.0`, and the container needs `--add-host=host.docker.internal:host-gateway`.

**`the index was built with X, not Y ... lorekeeper index --rebuild`**
:   The embedding model changed. Rebuild, or set the old one back.

**An answer says the knowledge base has nothing, but the document is there**
:   Run `lorekeeper search` with the same words. If it isn't found: is the file included
    (`include`/`exclude`, `max_file_kb`, binary)? Was the source indexed after it was
    added (`lorekeeper sources` shows when)? If it is found but low, try a filter
    (`-s`, `-t`, `--kind`) or a larger `-k`.

**`401`/`403` for a web source**
:   The page needs a login; refresh the cookie in the source's `headers`.

**`git clone failed` for an SSH remote**
:   The key must work without a prompt: `GIT_SSH_COMMAND="ssh -i /path/key -o IdentitiesOnly=yes"`.
    In a container, mount the key and set that variable.

**PDFs are skipped**
:   `pip install 'lorekeeper[pdf]'`. Scanned PDFs without a text layer have nothing to index.

**The web UI says `unauthorized`**
:   Open `/?token=<LOREKEEPER_WEB_TOKEN>` once; the browser keeps a cookie for a year.

**Answers are in the wrong language**
:   The model answers in the language of the question. Small models drift; a bigger chat
    model helps.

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
