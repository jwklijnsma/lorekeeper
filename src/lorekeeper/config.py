"""Configuration: lorekeeper.yml plus environment overrides.

Lookup order for the file: --config, $LOREKEEPER_CONFIG, ./lorekeeper.yml,
~/.config/lorekeeper/lorekeeper.yml. Every string may use ${VAR} or ${VAR:-default}, so
tokens and cookies stay out of the file.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

SOURCE_TYPES = ("dir", "git", "repos", "web")

DEFAULT_INCLUDE = [
    # documentation
    "**/*.md", "**/*.markdown", "**/*.adoc", "**/*.asciidoc", "**/*.rst", "**/*.txt",
    "**/*.html", "**/*.htm", "**/*.pdf",
    # infrastructure as code
    "**/*.yml", "**/*.yaml", "**/*.j2", "**/*.tpl", "**/*.tf", "**/*.hcl",
    "**/*.cfg", "**/*.ini", "**/*.conf", "**/*.toml", "**/*.json",
    "**/Dockerfile", "**/Containerfile", "**/Makefile", "**/Jenkinsfile",
    "**/*.container", "**/*.service",
    # code
    "**/*.py", "**/*.sh", "**/*.bash", "**/*.go", "**/*.rs", "**/*.js", "**/*.ts",
    "**/*.java", "**/*.php", "**/*.rb", "**/*.ps1", "**/*.sql",
]

DEFAULT_EXCLUDE = [
    "**/.git/**", "**/node_modules/**", "**/vendor/**", "**/.venv/**", "**/venv/**",
    "**/__pycache__/**", "**/dist/**", "**/build/**", "**/site/**", "**/.cache/**",
    "**/*.min.js", "**/*.min.css", "**/package-lock.json", "**/yarn.lock",
    "**/poetry.lock", "**/go.sum", "**/Cargo.lock", "**/.lorekeeper/**",
]

SAMPLE = """\
# lorekeeper configuration. `lorekeeper index` reads every source below, `lorekeeper ask` answers
# from them. Strings may use ${VAR} / ${VAR:-default} for secrets.

ollama:
  host: ${OLLAMA_HOST:-http://localhost:11434}
  chat_model: qwen2.5:14b          # answers; any instruct model
  embed_model: nomic-embed-text    # search; `ollama pull nomic-embed-text`
  num_ctx: 16384

# index.db and git clones live here
data_dir: ~/.local/share/lorekeeper

retrieval:
  top_k: 8            # chunks given to the model
  max_per_doc: 3      # at most this many chunks from one file

sources:
  # OpenShift documentation, straight from the AsciiDoc sources.
  - name: openshift-docs
    type: git
    url: https://github.com/openshift/openshift-docs.git
    branch: enterprise-4.18
    sparse: [networking, installing, nodes, storage, security, authentication, post_installation_configuration]
    include: ["**/*.adoc"]
    tags: [openshift, redhat]

  # Red Hat knowledge base articles you saved (HTML or PDF, "Save page as" works).
  - name: redhat-kb
    type: dir
    path: ~/Documents/redhat-kb
    tags: [redhat]

  # Or fetch articles directly. The portal needs your login for most solutions:
  # copy the Cookie header from your browser into REDHAT_COOKIE.
  # - name: redhat-kb-web
  #   type: web
  #   urls:
  #     - https://access.redhat.com/solutions/6984045
  #   headers:
  #     Cookie: ${REDHAT_COOKIE:-}
  #   tags: [redhat]

  # Every git repository in a folder (respects .gitignore). Ansible playbooks and Helm
  # charts in them are recognised and chunked per play/task and per template.
  - name: git
    type: repos
    path: ~/git
    tags: [code]

  # A single repo straight from a remote.
  # - name: infra
  #   type: git
  #   url: git@github.com:jwklijnsma/infra.git
  #   branch: main
  #   tags: [homelab, ansible]

  # Homelab documentation (MkDocs, Obsidian, plain Markdown ...).
  - name: homelab
    type: dir
    path: ~/Documents/homelab
    tags: [homelab]
"""


def expand(value):
    """Expand ${VAR} and ${VAR:-default} in strings, recursively."""
    if isinstance(value, str):
        def repl(m):
            name, default = m.group(1), m.group(3)
            return os.environ.get(name) or (default if default is not None else "")
        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(:-([^}]*))?\}", repl, value)
    if isinstance(value, list):
        return [expand(v) for v in value]
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    return value


@dataclass
class Source:
    name: str
    type: str
    path: str = ""
    url: str = ""
    branch: str = ""
    sparse: list[str] = field(default_factory=list)
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    link: str = ""          # template for a clickable link, {path} = file path in the source
    urls: list[str] = field(default_factory=list)
    sitemap: list[str] = field(default_factory=list)
    headers: dict = field(default_factory=dict)
    max_pages: int = 500
    delay: float = 0.0
    max_file_kb: int = 1024
    enabled: bool = True

    @classmethod
    def from_dict(cls, d: dict) -> Source:
        if not isinstance(d, dict) or not d.get("name"):
            raise ValueError(f"every source needs a name: {d!r}")
        t = d.get("type") or ("git" if d.get("url", "").endswith(".git") else
                              "web" if d.get("urls") or d.get("sitemap") else "dir")
        if t not in SOURCE_TYPES:
            raise ValueError(f"source {d['name']}: unknown type {t!r} (one of {', '.join(SOURCE_TYPES)})")
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"source {d['name']}: unknown keys {sorted(unknown)}")
        s = cls(**{**d, "type": t})
        for key in ("sparse", "include", "exclude", "tags", "urls", "sitemap"):
            v = getattr(s, key)
            if isinstance(v, str):
                setattr(s, key, [v])
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", s.name):
            raise ValueError(f"source name {s.name!r}: use letters, digits, . _ -")
        if t in ("dir", "repos") and not s.path:
            raise ValueError(f"source {s.name}: type {t} needs a path")
        if t == "git" and not s.url:
            raise ValueError(f"source {s.name}: type git needs a url")
        if t == "web" and not (s.urls or s.sitemap):
            raise ValueError(f"source {s.name}: type web needs urls or sitemap")
        return s

    @property
    def local_path(self) -> Path:
        return Path(os.path.expanduser(self.path)).resolve()


@dataclass
class Config:
    host: str = "http://localhost:11434"
    chat_model: str = "qwen2.5:14b"
    embed_model: str = "nomic-embed-text"
    api_key: str = ""
    num_ctx: int = 16384
    temperature: float = 0.2
    timeout: int = 600
    keep_alive: str = "30m"
    data_dir: str = "~/.local/share/lorekeeper"
    chunk_size: int = 1500
    chunk_overlap: int = 200
    embed_batch: int = 32
    top_k: int = 8
    candidates: int = 50
    max_per_doc: int = 3
    sources: list[Source] = field(default_factory=list)
    path: Path | None = None

    @property
    def data(self) -> Path:
        p = Path(os.path.expanduser(self.data_dir))
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        return self.data / "index.db"

    def source(self, name: str) -> Source:
        for s in self.sources:
            if s.name == name:
                return s
        raise KeyError(f"no source named {name!r} (have: {', '.join(s.name for s in self.sources) or 'none'})")


def find_config(explicit: str | None = None) -> Path | None:
    candidates = [explicit, os.environ.get("LOREKEEPER_CONFIG"), "lorekeeper.yml",
                  "~/.config/lorekeeper/lorekeeper.yml"]
    for c in candidates:
        if c:
            p = Path(os.path.expanduser(c))
            if p.is_file():
                return p.resolve()
            if c == explicit:
                raise FileNotFoundError(f"config file not found: {c}")
    return None


def load(path: str | None = None) -> Config:
    cfg = Config()
    p = find_config(path)
    raw: dict = {}
    if p:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"{p}: expected a mapping at the top level")
        raw = expand(raw)
        cfg.path = p
    ol = raw.get("ollama") or {}
    for key in ("host", "chat_model", "embed_model", "api_key", "num_ctx", "temperature",
                "timeout", "keep_alive"):
        if key in ol:
            setattr(cfg, key, ol[key])
    if "data_dir" in raw:
        cfg.data_dir = str(raw["data_dir"])
    ch = raw.get("chunk") or {}
    cfg.chunk_size = int(ch.get("size", cfg.chunk_size))
    cfg.chunk_overlap = int(ch.get("overlap", cfg.chunk_overlap))
    cfg.embed_batch = int(ch.get("embed_batch", cfg.embed_batch))
    rt = raw.get("retrieval") or {}
    for key in ("top_k", "candidates", "max_per_doc"):
        if key in rt:
            setattr(cfg, key, int(rt[key]))
    seen = set()
    for d in raw.get("sources") or []:
        s = Source.from_dict(d)
        if s.name in seen:
            raise ValueError(f"source name {s.name!r} is used twice")
        seen.add(s.name)
        cfg.sources.append(s)

    # Environment wins over the file (handy in containers).
    env = os.environ
    cfg.host = env.get("OLLAMA_HOST", cfg.host) if "host" not in ol else cfg.host
    if env.get("LOREKEEPER_OLLAMA_HOST"):
        cfg.host = env["LOREKEEPER_OLLAMA_HOST"]
    cfg.chat_model = env.get("LOREKEEPER_MODEL", cfg.chat_model)
    cfg.embed_model = env.get("LOREKEEPER_EMBED_MODEL", cfg.embed_model)
    cfg.api_key = env.get("OLLAMA_API_KEY", cfg.api_key)
    cfg.data_dir = env.get("LOREKEEPER_DATA_DIR", cfg.data_dir)
    if not cfg.host.startswith(("http://", "https://")):
        cfg.host = "http://" + cfg.host
    return cfg
