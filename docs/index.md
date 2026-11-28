# lorekeeper

*Keeps the lore of your platform: ask it anything your docs, repos and runbooks know.*

**A private AI knowledge base.** Point it at your OpenShift docs, Red Hat knowledge base
articles, git repositories, Ansible playbooks, Helm charts and homelab notes; ask questions;
get answers that cite the passages they are based on. Indexing and answering both run on
a local [Ollama](https://ollama.com) server, so nothing leaves your network.

![lorekeeper answering a question with cited sources](assets/screenshots/answer.png)

## What you get

- **Answers with sources.** Every claim is cited as `[1]`, `[2]`; click a citation to see
  the passage in its document, or open the original on GitHub/GitLab or the web.
- **Hybrid search.** Embeddings find what you *mean*; keyword search (SQLite FTS5) finds
  exact strings such as an error message, a CVE or `ansible.builtin.template`.
- **Structure-aware.** AsciiDoc and Markdown are split per section with their heading path,
  Ansible per play and task, Kubernetes and Helm YAML per resource.
- **Incremental.** Re-indexing only embeds files that changed and drops files that are gone.
- **One file.** The whole index is a single SQLite database. No vector DB to run.
- **CLI, chat, web UI and JSON API**, plus a container image and systemd units.

## How it works

```mermaid
flowchart LR
  S[Sources<br/>git · folders · web] --> X[Extract<br/>AsciiDoc · Markdown · HTML · PDF · YAML · code]
  X --> C[Chunk<br/>per section / task / resource]
  C --> E[Embed<br/>Ollama embed model]
  E --> DB[(index.db<br/>vectors + FTS5)]
  Q[Question] --> R[Hybrid search<br/>vectors + BM25, fused]
  DB --> R
  R --> L[Chat model<br/>answers from passages only]
  L --> A[Answer with citations]
```

Next: [install](getting-started/install.md) and the [quick start](getting-started/quickstart.md).
