# Quick start

## 1. Write a config

```bash
lorekeeper init            # ./lorekeeper.yml; or ~/.config/lorekeeper/lorekeeper.yml
```

Keep the sources you want, delete the rest. A minimal one:

```yaml
ollama:
  host: http://localhost:11434
  chat_model: qwen2.5:14b
  embed_model: nomic-embed-text

sources:
  - name: homelab
    type: dir
    path: ~/Documents/homelab
  - name: git
    type: repos
    path: ~/git
```

## 2. Index

```bash
lorekeeper index
```

```text
12:01:02 homelab: 214 files to check
12:01:40 homelab: 214 files, 214 new, 0 changed, 0 removed, 0 unchanged, 1312 chunks embedded in 38s
12:01:40 git: 23 git repositories under /home/jw/git
...
```

The next run only embeds what changed. Re-index one source with `-s homelab`.

## 3. Ask

```bash
lorekeeper ask "Which role configures chrony, and which servers does it use?"
lorekeeper ask -t openshift "How do I approve pending CSRs?"
lorekeeper chat                      # follow-up questions keep context
lorekeeper search "metricsPort"      # just the passages, no model
```

## 4. The web UI

```bash
lorekeeper serve --open
```

![Start page](../assets/screenshots/empty.png)

Filter by source, tag or kind in the sidebar; **Update index** re-indexes in the background.
