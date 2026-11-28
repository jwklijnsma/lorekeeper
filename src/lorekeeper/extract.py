"""Turn a file (or fetched page) into plain text, a title and a kind.

Kinds steer chunking and can be used as a filter (`--kind ansible`):
markdown, asciidoc, rst, html, pdf, text, ansible, helm, kubernetes, yaml, code, config.
"""

from __future__ import annotations

import io
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath

CODE_EXT = {".py", ".sh", ".bash", ".go", ".rs", ".js", ".ts", ".java", ".php", ".rb",
            ".ps1", ".sql", ".tf", ".hcl"}
CONFIG_EXT = {".cfg", ".ini", ".conf", ".toml", ".json", ".container", ".service"}
ANSIBLE_DIRS = {"tasks", "handlers", "defaults", "vars", "meta", "playbooks", "group_vars",
                "host_vars"}


class Extracted:
    __slots__ = ("kind", "text", "title")

    def __init__(self, text: str, title: str, kind: str):
        self.text, self.title, self.kind = text, title, kind


# ---------------------------------------------------------------------------- kind
def detect_kind(rel: str, text: str, helm_roots: set[str] | None = None) -> str:
    p = PurePosixPath(rel)
    ext = p.suffix.lower()
    name = p.name
    parts = set(p.parts[:-1])
    if ext in (".md", ".markdown"):
        return "markdown"
    if ext in (".adoc", ".asciidoc"):
        return "asciidoc"
    if ext == ".rst":
        return "rst"
    if ext in (".html", ".htm"):
        return "html"
    if ext == ".pdf":
        return "pdf"
    if helm_roots and any(r == "" or rel == r or rel.startswith(r + "/") for r in helm_roots):
        if ext in (".yaml", ".yml", ".tpl", ".txt") or name in ("Chart.yaml", "values.yaml"):
            return "helm"
    if name in ("Chart.yaml", "values.yaml") or ("templates" in parts and ext == ".tpl"):
        return "helm"
    if ext in (".yml", ".yaml", ".j2"):
        if ext == ".j2" or parts & ANSIBLE_DIRS or "roles" in parts:
            return "ansible"
        if re.search(r"^-\s+(name:.*\n\s+)?hosts:", text, re.MULTILINE) or re.search(
                r"^\s+(ansible\.builtin\.|community\.|ansible\.posix\.)", text, re.MULTILINE):
            return "ansible"
        if re.search(r"^apiVersion:", text, re.MULTILINE) and re.search(r"^kind:", text, re.MULTILINE):
            return "kubernetes"
        return "yaml"
    if ext in CODE_EXT or name in ("Dockerfile", "Containerfile", "Makefile", "Jenkinsfile"):
        return "code"
    if ext in CONFIG_EXT:
        return "config"
    return "text"


# ---------------------------------------------------------------------------- html
class _HTMLText(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe",
            "button", "aside"}
    BLOCK = {"p", "div", "section", "article", "main", "table", "tr", "ul", "ol", "dl",
             "blockquote", "br", "hr", "dt", "dd", "figure"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.main: list[str] | None = None   # text inside <main>/<article>, if any
        self._main_depth = 0
        self.skip = 0
        self.pre = 0
        self.title = ""
        self._in_title = False
        self.h1 = ""
        self._in_h1 = False

    def _emit(self, s: str):
        self.out.append(s)
        if self._main_depth and self.main is not None:
            self.main.append(s)

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
            return
        if tag == "title":
            self._in_title = True
        if tag in ("main", "article"):
            if self.main is None:
                self.main = []
            self._main_depth += 1
        if self.skip:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self._emit("\n\n" + "#" * int(tag[1]) + " ")
            if tag == "h1" and not self.h1:
                self._in_h1 = True
        elif tag == "pre":
            self.pre += 1
            self._emit("\n```\n")
        elif tag == "li":
            self._emit("\n- ")
        elif tag in ("td", "th"):
            self._emit(" | ")
        elif tag in self.BLOCK:
            self._emit("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "title":
            self._in_title = False
        if tag in ("main", "article") and self._main_depth:
            self._main_depth -= 1
        if self.skip:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self._emit("\n")
            self._in_h1 = False
        elif tag == "pre":
            self.pre = max(0, self.pre - 1)
            self._emit("\n```\n")
        elif tag in self.BLOCK:
            self._emit("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.skip:
            return
        if self._in_h1:
            self.h1 += data
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
        self._emit(data)


def html_to_text(html: str) -> tuple[str, str]:
    p = _HTMLText()
    try:
        p.feed(html)
        p.close()
    except Exception:   # noqa: BLE001 - malformed HTML: keep what was parsed
        pass
    body = "".join(p.main if p.main and len("".join(p.main).strip()) > 200 else p.out)
    body = re.sub(r"[ \t]+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    title = (p.h1 or p.title).strip()
    title = re.sub(r"\s+", " ", title)
    return body, title


# ---------------------------------------------------------------------------- pdf
def pdf_to_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF support needs pypdf: pip install 'lorekeeper[pdf]'") from exc
    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages, 1):
        t = (page.extract_text() or "").strip()
        if t:
            pages.append(f"## Page {i}\n\n{t}")
    return "\n\n".join(pages)


# ---------------------------------------------------------------------------- asciidoc
def clean_asciidoc(text: str) -> str:
    out = []
    in_comment = False
    for line in text.splitlines():
        if line.strip() == "////":
            in_comment = not in_comment
            continue
        if in_comment or line.startswith("//"):
            continue
        if re.match(r"^:[\w!-]+:", line):          # attribute definitions
            continue
        if re.match(r"^(ifdef|ifndef|ifeval|endif|include|image)::", line):   # preprocessor, media
            continue
        if re.match(r"^\[(id=|role=|discrete|NOTE|TIP|IMPORTANT|WARNING|CAUTION)?[^\]]*\]$", line) \
                and not re.match(r"^\[(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]$", line):
            continue                                   # block anchors/attributes
        line = re.sub(r"\{product-title\}", "OpenShift Container Platform", line)
        line = re.sub(r"\{product-version\}", "4", line)
        out.append(line)
    return "\n".join(out)


# ---------------------------------------------------------------------------- main
def first_heading(text: str, kind: str) -> str:
    pat = {"markdown": r"^#\s+(.+)$", "asciidoc": r"^=\s+(.+)$", "html": r"^#\s+(.+)$",
           "pdf": None}.get(kind)
    if pat:
        m = re.search(pat, text, re.MULTILINE)
        if m:
            return m.group(1).strip()
    if kind == "rst":
        m = re.search(r"^(.+)\n[=#*-]{3,}\s*$", text, re.MULTILINE)
        if m:
            return m.group(1).strip()
    if kind == "ansible":
        m = re.search(r"^-?\s*name:\s*['\"]?(.+?)['\"]?\s*$", text, re.MULTILINE)
        if m:
            return m.group(1)
    return ""


def extract(rel: str, data: bytes, helm_roots: set[str] | None = None,
            content_type: str = "") -> Extracted | None:
    """Return the text of a file, or None when it is binary or empty."""
    ext = PurePosixPath(rel).suffix.lower()
    if ext == ".pdf" or content_type.startswith("application/pdf") or data[:5] == b"%PDF-":
        text = pdf_to_text(data)
        return Extracted(text, PurePosixPath(rel).stem, "pdf") if text.strip() else None
    if b"\x00" in data[:8192]:
        return None
    text = data.decode("utf-8", errors="replace")
    if ext in (".html", ".htm") or "html" in content_type or (
            not ext and text.lstrip()[:15].lower().startswith(("<!doctype html", "<html"))):
        body, title = html_to_text(text)
        return Extracted(body, title or PurePosixPath(rel).stem, "html") if body.strip() else None
    kind = detect_kind(rel, text, helm_roots)
    if kind == "asciidoc":
        title = first_heading(text, kind)
        text = clean_asciidoc(text)
    else:
        title = first_heading(text, kind)
    if not text.strip():
        return None
    return Extracted(text, title or PurePosixPath(rel).name, kind)
