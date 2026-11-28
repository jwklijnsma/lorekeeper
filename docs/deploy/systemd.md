# systemd service

Three ready-made units are in
[`deploy/systemd/`](https://github.com/jwklijnsma/lorekeeper/tree/main/deploy/systemd):

| File | |
|---|---|
| `lorekeeper.container` | Podman Quadlet, rootless (recommended) |
| `lorekeeper-rootful.container` | Podman Quadlet as root |
| `lorekeeper-docker.service` | Plain Docker under systemd |
| `lorekeeper.env.example` | Settings: models, Ollama URL, re-index interval |

## Rootless Podman (RHEL, Fedora)

```bash
openssl rand -hex 24 | tr -d '\n' | podman secret create lorekeeper-token -
mkdir -p ~/.config/containers/systemd ~/.config/lorekeeper
cp deploy/systemd/lorekeeper.container ~/.config/containers/systemd/
install -m 600 deploy/systemd/lorekeeper.env.example ~/.config/lorekeeper/lorekeeper.env
cp examples/lorekeeper.yml ~/.config/lorekeeper/lorekeeper.yml     # edit: paths /repos and /docs
systemctl --user daemon-reload
systemctl --user start lorekeeper
loginctl enable-linger "$USER"
systemctl --user enable --now podman-auto-update.timer    # daily image updates
```

It mounts `~/git` at `/repos` and `~/Documents` at `/docs`, read-only. Open
`http://localhost:8770/?token=<token>`:

```bash
podman secret inspect --showsecret --format '{{.SecretData}}' lorekeeper-token
```

The env file sets `LOREKEEPER_REINDEX_EVERY=6h`. Logs: `journalctl --user -u lorekeeper -f`.

### Secrets for sources

Cookies and tokens referenced as `${VAR}` in `lorekeeper.yml` come from the environment. As a
Podman secret:

```bash
printf %s 'rh_sso_session=...' | podman secret create lorekeeper-redhat-cookie -
# and uncomment the Secret=lorekeeper-redhat-cookie line in lorekeeper.container
```
