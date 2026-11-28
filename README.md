# lorekeeper

[![Docker](https://github.com/jwklijnsma/lorekeeper/actions/workflows/docker.yml/badge.svg)](https://github.com/jwklijnsma/lorekeeper/actions/workflows/docker.yml)
[![Docs](https://github.com/jwklijnsma/lorekeeper/actions/workflows/docs.yml/badge.svg)](https://jwklijnsma.github.io/lorekeeper/)

*Keeps the lore of your platform: ask it anything your docs, repos and runbooks know.*

A private AI knowledge base. Index your own material, ask questions, get answers with the
passages they came from. Everything runs on your hardware with a local Ollama model:
no document and no question leaves your network.

- **OpenShift documentation**: cloned straight from the AsciiDoc sources, per version branch.
- **Red Hat knowledge base**: articles you saved as HTML/PDF, or fetched with your portal login.
- **Git repositories**: one remote, or every repo in a folder (`.gitignore` is respected).
- **Ansible playbooks**: split per play and task, so an answer points at the task that does it.
- **Helm charts**: `Chart.yaml`, `values.yaml` and templates recognised per chart.
- **Homelab documentation**: Markdown, MkDocs, Obsidian, reStructuredText, plain text.

📖 **Documentation: <https://jwklijnsma.github.io/lorekeeper/>**

![lorekeeper answering a question with cited sources](docs/assets/screenshots/answer.png)

## How it works

1. `lorekeeper index` reads every source, splits the files into passages that keep their
   context (heading path, play/task name, Kubernetes kind) and embeds them with an Ollama
   embedding model. Only new and changed files are embedded again; deleted files drop out.
2. A question is matched two ways: **semantic search** on the embeddings and **keyword search**
   (SQLite FTS5/BM25) for exact terms like `oc adm certificate approve`, a CVE or
   `ansible.builtin.lineinfile`. The two rankings are merged.
3. The best passages go to your chat model with strict instructions: answer only from them,
   cite them as `[1]`, `[2]`, and say so when the documents don't cover it.

One SQLite file holds the index. No vector database, no extra services.

## Quick start

```bash
git clone https://github.com/jwklijnsma/lorekeeper.git && cd lorekeeper
pip install ".[pdf]"                   # Python 3.10+
ollama pull nomic-embed-text           # embeddings
ollama pull qwen2.5:14b                # answers; any instruct model works

lorekeeper init                           # writes lorekeeper.yml; edit the sources
lorekeeper doctor                         # checks Ollama, the models and the source paths
lorekeeper index                          # first run takes a while, later runs only do changes
lorekeeper ask "How do I approve pending CSRs for new worker nodes?"
lorekeeper serve --open                   # web UI on http://localhost:8770
```

## Commands

| Command | |
|---|---|
| `lorekeeper ask "question"` | Answer with sources (`--json`, `-s source`, `-t tag`, `--kind ansible`) |
| `lorekeeper chat` | Interactive, with follow-up questions |
| `lorekeeper search "terms"` | Show the passages a question finds, without the model |
| `lorekeeper index [-s name] [--rebuild]` | Index all or some sources |
| `lorekeeper serve` | Web UI and JSON API on port 8770 |
| `lorekeeper sources` / `stats` | What is configured and indexed |
| `lorekeeper forget name` | Drop a source from the index |
| `lorekeeper doctor` | Check config, Ollama, models, sources |
| `lorekeeper init` | Write a sample `lorekeeper.yml` |

## Configuration

```yaml
ollama:
  host: http://gpu-box:11434
  chat_model: qwen2.5:14b
  embed_model: nomic-embed-text

sources:
  - name: openshift-docs
    type: git
    url: https://github.com/openshift/openshift-docs.git
    branch: enterprise-4.18
    sparse: [networking, installing, nodes, storage]
    include: ["**/*.adoc"]
    tags: [openshift]

  - name: redhat-kb
    type: dir
    path: ~/Documents/redhat-kb        # saved articles (HTML or PDF)
    tags: [redhat]

  - name: git
    type: repos
    path: ~/git                        # every repository under it
    tags: [code]

  - name: homelab
    type: dir
    path: ~/Documents/homelab
    tags: [homelab]
```

Source types: `dir`, `git`, `repos`, `web`. Full reference:
[configuration](https://jwklijnsma.github.io/lorekeeper/reference/configuration/).

## Run it as a service

```bash
docker run -d -p 127.0.0.1:8770:8770 --add-host=host.docker.internal:host-gateway \
  -v ./lorekeeper.yml:/config/lorekeeper.yml:ro -v lorekeeper-data:/data \
  -v ~/git:/repos:ro -v ~/Documents:/docs:ro \
  -e LOREKEEPER_WEB_TOKEN="$(openssl rand -hex 24)" -e LOREKEEPER_REINDEX_EVERY=6h \
  ghcr.io/jwklijnsma/lorekeeper
```

Ready-made Podman Quadlet and Docker systemd units are in [`deploy/systemd/`](deploy/systemd/).

<details>
<summary>More screenshots</summary>

| | |
|---|---|
| ![Start page](docs/assets/screenshots/empty.png) | ![Source passage](docs/assets/screenshots/document.png) |
| Start page with source and tag filters | A cited passage in its document |
| ![Search only](docs/assets/screenshots/search.png) | |
| Search only: the raw passages, no model | |

</details>

## Development

```bash
make install   # editable install with pytest and PDF support
make test      # tests run against a fake Ollama; no GPU needed
make docs      # docs preview
```

Releases: `make release` (or merge a PR: `auto-release` cuts a patch release). See
[releasing](https://jwklijnsma.github.io/lorekeeper/development/releasing/).

Sibling projects: [ansreview](https://github.com/jwklijnsma/ansreview),
[helmreview](https://github.com/jwklijnsma/helmreview),
[docpipe](https://github.com/jwklijnsma/docpipe).

## License

MIT
