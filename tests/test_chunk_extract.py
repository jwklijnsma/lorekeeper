from lorekeeper.chunk import chunk
from lorekeeper.config import Source, expand
from lorekeeper.extract import detect_kind, extract, html_to_text
from lorekeeper.sources import link_template, matches, web_base


def test_markdown_headings_become_breadcrumbs():
    text = "# Guide\n\nintro " * 1 + "\n\n## Setup\n\n" + "step one. " * 40 + "\n\n### Detail\n\n" + "x " * 200
    cs = chunk(text, "markdown", size=400, overlap=50)
    assert any(c.heading == "Guide > Setup > Detail" for c in cs)
    assert all(len(c.text) <= 460 for c in cs)


def test_heading_inside_code_fence_is_not_a_heading():
    text = "# Real\n\n```bash\n# not a heading\necho hi\n```\n"
    cs = chunk(text, "markdown")
    assert [c.heading for c in cs] == ["Real"]


def test_ansible_split_per_task():
    text = "- name: one\n  ansible.builtin.ping:\n\n- name: two\n  ansible.builtin.ping:\n" * 30
    cs = chunk(text, "ansible", size=300, overlap=0)
    assert len(cs) > 1 and cs[0].heading == "one"


def test_kinds():
    assert detect_kind("roles/x/tasks/main.yml", "- name: a") == "ansible"
    assert detect_kind("site.yml", "- hosts: all\n  roles: []") == "ansible"
    assert detect_kind("k/deploy.yaml", "apiVersion: v1\nkind: Pod\n") == "kubernetes"
    assert detect_kind("c/templates/x.yaml", "a: 1", {"c"}) == "helm"
    assert detect_kind("docs/a.adoc", "") == "asciidoc"
    assert detect_kind(".github/workflows/ci.yml", "on: push") == "yaml"


def test_asciidoc_cleanup():
    ex = extract("a.adoc", b"= Title\n:toc:\n// secret comment\n\n== Part\n\nBody on {product-title}.\n")
    assert ex.title == "Title" and "secret" not in ex.text and ":toc:" not in ex.text
    assert "OpenShift Container Platform" in ex.text


def test_html_prefers_main_and_skips_nav():
    html = ("<html><head><title>T</title></head><body><nav>menu menu</nav><main><h1>Solution</h1>"
            "<p>" + "Restart the kubelet on the node. " * 10 + "</p><pre>systemctl restart kubelet</pre></main>"
            "<footer>cookie</footer></body></html>")
    text, title = html_to_text(html)
    assert title == "Solution" and "menu" not in text and "cookie" not in text
    assert "```\nsystemctl restart kubelet" in text


def test_binary_is_skipped():
    assert extract("x.bin.txt", b"\x00\x01\x02") is None


def test_globs():
    assert matches("a/b/c.md", ["**/*.md"]) and matches("c.md", ["**/*.md"])
    assert not matches("a/node_modules/x.md", ["**/*.md"]) is False  # include matches, exclude is separate
    assert matches("a/node_modules/x.js", ["**/node_modules/**"])


def test_git_links():
    assert web_base("git@github.com:jwklijnsma/infra.git") == "https://github.com/jwklijnsma/infra"
    assert web_base("https://gitlab.example.nl/g/r.git") == "https://gitlab.example.nl/g/r"
    assert link_template("https://gitlab.x/g/r", "main") == "https://gitlab.x/g/r/-/blob/main/{path}"


def test_env_expansion(monkeypatch):
    monkeypatch.setenv("TOK", "abc")
    assert expand({"h": ["${TOK}", "${NOPE:-dflt}", "${NOPE}"]}) == {"h": ["abc", "dflt", ""]}


def test_source_validation():
    import pytest
    with pytest.raises(ValueError):
        Source.from_dict({"name": "x", "type": "git"})
    with pytest.raises(ValueError):
        Source.from_dict({"name": "x", "type": "dir", "path": "/", "bogus": 1})
    assert Source.from_dict({"name": "w", "urls": "https://a"}).type == "web"
