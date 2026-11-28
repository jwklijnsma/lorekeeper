import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import mock_ollama


@pytest.fixture(scope="session")
def ollama():
    url, srv = mock_ollama.start()
    yield url
    srv.shutdown()


def write(root: Path, files: dict[str, str]):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")


DOCS = {
    "homelab/backup.md": """
        # Backups

        ## Proxmox Backup Server

        All VMs on node04 are backed up nightly to the Proxmox Backup Server pbs01 at 02:00.
        Retention is keep-daily 7 and keep-weekly 4.

        ## Restore

        Use `proxmox-backup-client restore` to get single files back.
        """,
    "homelab/dns.md": """
        # DNS

        AdGuard Home runs on two LXC containers and forwards to the PowerDNS resolver.
        """,
}

REPO = {
    "site.yml": """
        - name: Configure time
          hosts: all
          roles:
            - chrony
        """,
    "roles/chrony/tasks/main.yml": """
        - name: Install chrony
          ansible.builtin.package:
            name: chrony
            state: present

        - name: Template chrony.conf
          ansible.builtin.template:
            src: chrony.conf.j2
            dest: /etc/chrony.conf
          notify: restart chronyd
        """,
    "charts/ingress/Chart.yaml": """
        apiVersion: v2
        name: ingress
        version: 1.2.0
        """,
    "charts/ingress/values.yaml": """
        replicaCount: 2
        controller:
          hostNetwork: false
          metricsPort: 10254
        """,
    "charts/ingress/templates/deployment.yaml": """
        apiVersion: apps/v1
        kind: Deployment
        metadata:
          name: {{ .Release.Name }}
        spec:
          replicas: {{ .Values.replicaCount }}
        """,
    "docs/install.adoc": """
        = Installing a cluster
        :toc:
        // a comment that must not be indexed

        == Adding worker nodes

        Approve the pending CSRs with `oc adm certificate approve` after the new worker boots.
        """,
}


def git_repo(path: Path, files: dict[str, str]) -> Path:
    write(path, files)
    run = lambda *a: subprocess.run(["git", *a], cwd=path, check=True, capture_output=True)
    run("init", "-q", "-b", "main")
    run("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return path


@pytest.fixture
def kb(tmp_path, ollama):
    """A config with a docs folder and a folder of repos, pointing at the mock Ollama."""
    write(tmp_path / "docs", DOCS)
    git_repo(tmp_path / "git" / "infra", REPO)
    cfg = tmp_path / "lorekeeper.yml"
    cfg.write_text(textwrap.dedent(f"""
        ollama:
          host: {ollama}
          chat_model: mock-chat
          embed_model: mock-embed
        data_dir: {tmp_path / "data"}
        sources:
          - name: homelab
            type: dir
            path: {tmp_path / "docs"}
            tags: [homelab]
          - name: git
            type: repos
            path: {tmp_path / "git"}
            tags: [code]
        """))
    return cfg
