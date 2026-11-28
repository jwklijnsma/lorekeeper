"""Enumerate the files of a source: a folder, a git remote, a folder of repos, web pages."""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import requests

from lorekeeper.config import DEFAULT_EXCLUDE, DEFAULT_INCLUDE, Source


@dataclass
class SourceFile:
    rel: str                       # path inside the source (a URL for web sources)
    read: Callable[[], bytes]
    url: str = ""                  # clickable link, if known
    content_type: str = ""
    size: int = 0
    meta: dict = field(default_factory=dict)   # filled by read() for web pages


class SourceError(RuntimeError):
    pass


# ---------------------------------------------------------------------------- globs
@lru_cache(maxsize=512)
def _glob_re(pattern: str) -> re.Pattern:
    i, out = 0, ""
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile(out + r"\Z")


def matches(rel: str, patterns: list[str]) -> bool:
    return any(_glob_re(p).match(rel) for p in patterns)


def selected(rel: str, src: Source) -> bool:
    include = src.include or DEFAULT_INCLUDE
    exclude = DEFAULT_EXCLUDE + list(src.exclude)
    return matches(rel, include) and not matches(rel, exclude)


# ---------------------------------------------------------------------------- git
def _git(*args: str, cwd: Path | None = None, timeout: int = 1800) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, env=env)
    except FileNotFoundError as exc:
        raise SourceError("git is not installed") from exc
    if r.returncode != 0:
        raise SourceError(f"git {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()[:400]}")
    return r.stdout


def is_git_tree(path: Path) -> bool:
    return (path / ".git").exists()


def git_files(root: Path) -> list[str]:
    out = _git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=root)
    return [f for f in out.split("\0") if f]


def web_base(remote: str) -> str:
    """git@github.com:me/repo.git or https://gitlab.x/g/r.git -> https://host/me/repo"""
    remote = remote.strip()
    m = re.match(r"^(?:ssh://)?git@([^:/]+)[:/](.+?)(?:\.git)?/?$", remote)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    if remote.startswith(("https://", "http://")):
        u = urlparse(remote)
        path = re.sub(r"\.git/?$", "", u.path)
        return f"https://{u.hostname or ''}{path}"
    return ""


def link_template(base: str, branch: str) -> str:
    if not base or not branch:
        return ""
    sep = "/-/blob/" if "gitlab" in base else "/blob/"
    return f"{base}{sep}{branch}/{{path}}"


def sync_git(src: Source, data_dir: Path, log: Callable[[str], None] = print) -> Path:
    dest = data_dir / "git" / src.name
    if (dest / ".git").exists():
        log(f"{src.name}: updating {src.url}")
        _git("remote", "set-url", "origin", src.url, cwd=dest)
        ref = src.branch or "HEAD"
        _git("fetch", "--depth", "1", "origin", ref, cwd=dest)
        _git("reset", "--hard", "-q", "FETCH_HEAD", cwd=dest)
        _git("clean", "-fdq", cwd=dest)
    else:
        log(f"{src.name}: cloning {src.url}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        args = ["clone", "--depth", "1", "-q"]
        if src.branch:
            args += ["--branch", src.branch]
        if src.sparse:
            args += ["--filter=blob:none", "--sparse"]
        _git(*args, src.url, str(dest))
    if src.sparse:
        _git("sparse-checkout", "set", *src.sparse, cwd=dest)
    return dest


# ---------------------------------------------------------------------------- local files
def _local_files(root: Path, src: Source, prefix: str = "", link: str = "") -> Iterator[SourceFile]:
    if not root.is_dir():
        raise SourceError(f"{root} does not exist or is not a folder")
    if is_git_tree(root):
        rels = git_files(root)
    else:
        rels = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in (
                "node_modules", "__pycache__", "venv")]
            for f in filenames:
                rels.append(os.path.relpath(os.path.join(dirpath, f), root).replace(os.sep, "/"))
    limit = src.max_file_kb * 1024
    for rel in sorted(rels):
        full = prefix + rel
        if not selected(rel, src) and not selected(full, src):
            continue
        p = root / rel
        try:
            st = p.stat()
        except OSError:
            continue
        if not p.is_file() or st.st_size == 0 or (st.st_size > limit and not rel.lower().endswith(".pdf")):
            continue
        url = link.replace("{path}", rel) if link else ""
        yield SourceFile(full, (lambda p=p: p.read_bytes()), url=url, size=st.st_size)


def _repo_link(repo: Path) -> str:
    try:
        remote = _git("remote", "get-url", "origin", cwd=repo, timeout=30).strip()
        branch = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo, timeout=30).strip()
    except SourceError:
        return ""
    return link_template(web_base(remote), branch if branch != "HEAD" else "")


def find_repos(root: Path, depth: int = 3) -> list[Path]:
    repos: list[Path] = []

    def walk(p: Path, d: int):
        if is_git_tree(p):
            repos.append(p)
            return
        if d == 0:
            return
        try:
            kids = sorted(k for k in p.iterdir() if k.is_dir() and not k.name.startswith("."))
        except OSError:
            return
        for k in kids:
            walk(k, d - 1)

    walk(root, depth)
    return repos


# ---------------------------------------------------------------------------- web
def _sitemap_urls(session: requests.Session, url: str, limit: int, seen: set[str]) -> list[str]:
    if url in seen or len(seen) > 50:
        return []
    seen.add(url)
    r = session.get(url, timeout=60)
    r.raise_for_status()
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text)
    if "<sitemapindex" in r.text:
        out: list[str] = []
        for loc in locs:
            out += _sitemap_urls(session, loc, limit - len(out), seen)
            if len(out) >= limit:
                break
        return out[:limit]
    return locs[:limit]


def _web_files(src: Source, log: Callable[[str], None]) -> Iterator[SourceFile]:
    session = requests.Session()
    session.headers["User-Agent"] = "lorekeeper (+https://github.com/jwklijnsma/lorekeeper)"
    session.headers.update({k: v for k, v in (src.headers or {}).items() if v})
    urls = list(src.urls)
    for sm in src.sitemap:
        try:
            urls += _sitemap_urls(session, sm, src.max_pages, set())
        except requests.RequestException as exc:
            log(f"{src.name}: sitemap {sm}: {exc}")
    seen: set[str] = set()
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        if len(seen) > src.max_pages:
            log(f"{src.name}: stopped at max_pages={src.max_pages}")
            break
        meta: dict = {}

        def read(url=url, cache=meta) -> bytes:
            if "data" not in cache:
                if src.delay:
                    time.sleep(src.delay)
                r = session.get(url, timeout=60)
                if r.status_code in (401, 403):
                    raise SourceError(f"{url}: {r.status_code} (needs a login? set headers in the source)")
                r.raise_for_status()
                cache["data"] = r.content
                cache["content_type"] = r.headers.get("Content-Type", "")
            return cache["data"]

        yield SourceFile(url, read, url=url, meta=meta)


# ---------------------------------------------------------------------------- entry point
def iter_files(src: Source, data_dir: Path, log: Callable[[str], None] = print) -> Iterator[SourceFile]:
    if src.type == "dir":
        root = src.local_path
        link = src.link or (_repo_link(root) if is_git_tree(root) else "")
        yield from _local_files(root, src, link=link)
    elif src.type == "git":
        root = sync_git(src, data_dir, log)
        link = src.link or link_template(web_base(src.url), src.branch or _default_branch(root))
        yield from _local_files(root, src, link=link)
    elif src.type == "repos":
        root = src.local_path
        if not root.is_dir():
            raise SourceError(f"{root} does not exist or is not a folder")
        repos = find_repos(root)
        log(f"{src.name}: {len(repos)} git repositories under {root}")
        for repo in repos:
            rel_repo = os.path.relpath(repo, root).replace(os.sep, "/")
            link = src.link.replace("{repo}", rel_repo) if src.link else _repo_link(repo)
            try:
                yield from _local_files(repo, src, prefix=rel_repo + "/", link=link)
            except SourceError as exc:
                log(f"{src.name}: {rel_repo}: {exc}")
    elif src.type == "web":
        yield from _web_files(src, log)
    else:  # pragma: no cover - validated in config
        raise SourceError(f"unknown source type {src.type}")


def _default_branch(root: Path) -> str:
    try:
        b = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=root, timeout=30).strip()
        return "" if b == "HEAD" else b
    except SourceError:
        return ""


def helm_roots(rels: list[str]) -> set[str]:
    roots = set()
    for r in rels:
        if r == "Chart.yaml" or r.endswith("/Chart.yaml"):
            roots.add(r[: -len("/Chart.yaml")] if "/" in r else "")
    return roots
