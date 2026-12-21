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

### Token login off with single sign-on
While single sign-on (OIDC) is on, the login page shows only the SSO button: the token box, the `?token=` link and the
token cookie are off. Scripts and CI keep working with `Authorization: Bearer <token>`.

### Limit where the token works
| Variable | Default | Meaning |
|---|---|---|
| `LOREKEEPER_API_ALLOWED_IPS` | *(empty: any address)* | Comma-separated IPs/CIDRs, e.g. `192.168.1.10, 10.0.0.0/8`. When set, a request that authenticates with the token from any other address is refused. An entry that is not an address or network is ignored and logged; a list with only such entries lets nobody in. A single sign-on session is not checked. |
| `LOREKEEPER_TRUST_PROXY` | `0` | `1` behind a reverse proxy: the client address is then the **last** `X-Forwarded-For` entry (the one your proxy added). Only set it when every request passes through such a proxy. |
