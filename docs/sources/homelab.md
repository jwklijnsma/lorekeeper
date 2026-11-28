# Homelab documentation

Any folder of notes works: MkDocs `docs/`, an Obsidian vault, a NetBox export, README files.

```yaml
- name: homelab
  type: dir
  path: ~/Documents/homelab
  tags: [homelab]
```

If the folder is a git repository, `git ls-files` decides what is indexed; otherwise
everything matching the include patterns, skipping hidden folders.

Markdown is split per section; each passage carries its heading path
(`Backups > Proxmox Backup Server`), which is also what the model sees as context.

!!! tip
    Use tags to ask only your own notes: `lorekeeper ask -t homelab "how is DNS set up?"`.
    If your homelab docs live in a repo that is already under a `repos` source, you don't
    need a separate source; use `-s git` or a `--kind markdown` filter instead.
