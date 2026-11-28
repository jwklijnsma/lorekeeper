"""Split documents into chunks that keep their context.

Prose is split on headings (Markdown, AsciiDoc, reStructuredText, converted HTML) and
every chunk remembers its heading path ("Installing > Prerequisites"). Ansible YAML is
split per play / task, Kubernetes and Helm YAML per document, code on blank lines.
Sections that are still too long are packed paragraph by paragraph, with a small overlap.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Chunk:
    heading: str
    text: str


HEADING_PATTERNS = {
    "markdown": re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$"),
    "html": re.compile(r"^(#{1,6})\s+(.+?)\s*$"),
    "pdf": re.compile(r"^(#{2})\s+(Page \d+)\s*$"),
    "asciidoc": re.compile(r"^(={1,6})\s+(.+?)\s*$"),
}


def _sections_by_heading(text: str, kind: str) -> list[tuple[str, str]]:
    pat = HEADING_PATTERNS.get(kind)
    if kind == "rst":
        return _rst_sections(text)
    if pat is None:
        return [("", text)]
    sections: list[tuple[str, str]] = []
    stack: list[str] = []
    buf: list[str] = []
    fence = False
    heading = ""
    for line in text.splitlines():
        s = line.strip()
        if (kind == "asciidoc" and s in ("----", "....")) or (kind != "asciidoc" and s.startswith("```")):
            fence = not fence
        m = None if fence else pat.match(line)
        if m:
            if "".join(buf).strip():
                sections.append((heading, "\n".join(buf).strip()))
            level = len(m.group(1))
            del stack[level - 1:]
            stack += [""] * (level - 1 - len(stack))
            stack.append(m.group(2).strip())
            heading = " > ".join(s for s in stack if s)
            buf = [line]
        else:
            buf.append(line)
    if "".join(buf).strip():
        sections.append((heading, "\n".join(buf).strip()))
    return sections or [("", text)]


def _rst_sections(text: str) -> list[tuple[str, str]]:
    lines = text.splitlines()
    sections, buf, heading = [], [], ""
    i = 0
    while i < len(lines):
        if i + 1 < len(lines) and lines[i].strip() and re.fullmatch(r"[=\-~^*#+]{3,}", lines[i + 1].strip()) \
                and len(lines[i + 1].strip()) >= len(lines[i].strip()) * 0.6:
            if "".join(buf).strip():
                sections.append((heading, "\n".join(buf).strip()))
            heading = lines[i].strip()
            buf = [lines[i], lines[i + 1]]
            i += 2
            continue
        buf.append(lines[i])
        i += 1
    if "".join(buf).strip():
        sections.append((heading, "\n".join(buf).strip()))
    return sections or [("", text)]


def _yaml_blocks(text: str, kind: str) -> list[tuple[str, str]]:
    """Kubernetes/Helm: one block per --- document. Ansible: one per top-level list item."""
    docs = re.split(r"^---\s*$", text, flags=re.MULTILINE)
    out: list[tuple[str, str]] = []
    for doc in docs:
        if not doc.strip():
            continue
        if kind == "ansible":
            items = re.split(r"(?m)^(?=- )", doc)
            for item in items:
                if not item.strip():
                    continue
                m = re.search(r"^-?\s*name:\s*['\"]?(.+?)['\"]?\s*$", item, re.MULTILINE)
                out.append((m.group(1) if m else "", item.rstrip()))
        else:
            m = re.search(r"^kind:\s*(\S+)", doc, re.MULTILINE)
            n = re.search(r"^\s{2}name:\s*([^\s{]\S*)", doc, re.MULTILINE)   # not {{ .Release.Name }}
            label = " ".join(x for x in (m and m.group(1), n and n.group(1)) if x)
            out.append((label, doc.strip()))
    return out or [("", text)]


def _pack(heading: str, text: str, size: int, overlap: int) -> list[Chunk]:
    if len(text) <= size:
        return [Chunk(heading, text)]
    paras = re.split(r"\n\s*\n", text)
    pieces: list[str] = []
    for p in paras:
        while len(p) > size:                       # one giant paragraph / code block
            cut = p.rfind("\n", 0, size)
            if cut < size // 3:
                cut = p.rfind(" ", 0, size)
            if cut < size // 3:
                cut = size
            pieces.append(p[:cut])
            p = p[cut:].lstrip("\n")
        if p.strip():
            pieces.append(p)
    chunks: list[Chunk] = []
    cur = ""
    for p in pieces:
        if cur and len(cur) + len(p) + 2 > size:
            chunks.append(Chunk(heading, cur.strip()))
            tail = cur[-overlap:] if overlap else ""
            if tail:   # start the overlap on a line, else a word, boundary
                nl = tail.find("\n")
                sp = tail.find(" ")
                if 0 <= nl < len(tail) * 3 // 4:
                    tail = tail[nl + 1:]
                elif 0 <= sp < len(tail) // 2:
                    tail = tail[sp + 1:]
            cur = (tail + "\n\n" + p) if tail else p
        else:
            cur = (cur + "\n\n" + p) if cur else p
    if cur.strip():
        chunks.append(Chunk(heading, cur.strip()))
    return chunks


def _merge_small(chunks: list[Chunk], size: int, minimum: int) -> list[Chunk]:
    """Join tiny neighbouring chunks (a heading with one line under it)."""
    out: list[Chunk] = []
    for c in chunks:
        if out and len(out[-1].text) < minimum and len(out[-1].text) + len(c.text) + 2 <= size:
            prev = out[-1]
            out[-1] = Chunk(prev.heading or c.heading, prev.text + "\n\n" + c.text)
        else:
            out.append(c)
    return out


def chunk(text: str, kind: str, size: int = 1500, overlap: int = 200) -> list[Chunk]:
    text = text.replace("\r\n", "\n").strip()
    if not text:
        return []
    if kind in ("ansible", "kubernetes", "helm", "yaml"):
        sections = _yaml_blocks(text, "ansible" if kind == "ansible" else "k8s") \
            if kind != "yaml" else [("", text)]
    elif kind in HEADING_PATTERNS or kind == "rst":
        sections = _sections_by_heading(text, kind)
    else:
        sections = [("", text)]
    chunks: list[Chunk] = []
    for heading, body in sections:
        chunks.extend(_pack(heading, body, size, overlap))
    return _merge_small(chunks, size, minimum=max(200, size // 6))
