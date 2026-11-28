# Git repositories, Ansible and Helm

## A folder of repositories

```yaml
- name: git
  type: repos
  path: ~/git
  tags: [code]
```

Every git repository up to three levels under `path` is indexed with `git ls-files`, so
`.gitignore` is respected and build output stays out. Paths in answers look like
`infra/roles/chrony/tasks/main.yml`. Links point at the file on GitHub or GitLab, worked
out from the `origin` remote and the checked-out branch.

## One remote

```yaml
- name: infra
  type: git
  url: git@gitlab.example.nl:platform/infra.git
  branch: main
  tags: [ansible]
```

lorekeeper keeps a shallow clone in its data directory and fetches on every index run. For
SSH remotes the key must be usable without a prompt (an agent, or a deploy key). For HTTPS
with a token: `url: https://oauth2:${GITLAB_TOKEN}@gitlab.example.nl/platform/infra.git`.

## Ansible

YAML is recognised as Ansible when it sits in `roles/`, `tasks/`, `handlers/`, `defaults/`,
`vars/`, `group_vars/`, `host_vars/` or `playbooks/`, uses `hosts:` in a play, or calls
`ansible.builtin.*` / collection modules. It is split per play or task, and the task's
`name:` becomes the heading, so "how is chronyd restarted" lands on the handler itself.
Jinja2 templates (`*.j2`) count as Ansible too.

## Helm

A folder with a `Chart.yaml` is a chart: its `values.yaml` and `templates/` are kind `helm`.
Templates and Kubernetes manifests are split per `---` resource, labelled with
`kind` and `metadata.name`.

## Filters

```bash
lorekeeper ask --kind ansible "which roles open firewall ports?"
lorekeeper ask --kind helm "what does replicaCount default to in the ingress chart?"
lorekeeper ask -s git "where do we set the NTP servers?"
```

## Included files

By default: docs (`md`, `adoc`, `rst`, `txt`, `html`, `pdf`), YAML, Jinja2, Terraform, config
files, Dockerfiles, Makefiles, Quadlet units and common code (`py`, `sh`, `go`, `js`, `ts`, ...).
Lock files, `node_modules`, `vendor`, build output and files over 1 MB are skipped. Override
with `include`, `exclude` and `max_file_kb` per source.
