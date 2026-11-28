import json

from lorekeeper.cli import main, make_client
from lorekeeper.config import load
from lorekeeper.indexer import Indexer
from lorekeeper.rag import RAG
from lorekeeper.store import Store


def setup(cfg_path):
    cfg = load(str(cfg_path))
    store = Store(cfg.db_path)
    client = make_client(cfg)
    return cfg, store, client


def test_index_is_incremental(kb, tmp_path):
    cfg, store, client = setup(kb)
    res = Indexer(cfg, store, client, log=lambda m: None).run()
    by = {r.name: r for r in res}
    assert by["homelab"].added == 2
    assert by["git"].added >= 5 and not by["git"].errors
    kinds = store.stats()["kinds"]
    assert {"markdown", "ansible", "helm", "asciidoc"} <= set(kinds)

    # nothing changed -> nothing embedded
    res = Indexer(cfg, store, client, log=lambda m: None).run()
    assert all(r.added == r.updated == 0 for r in res)

    # change one, delete one
    (tmp_path / "docs/homelab/dns.md").unlink()
    (tmp_path / "docs/homelab/backup.md").write_text("# Backups\n\nNow nightly at 03:00 to pbs02.\n")
    r = Indexer(cfg, store, client, log=lambda m: None).run(["homelab"])[0]
    assert (r.updated, r.removed, r.unchanged) == (1, 1, 0)


def test_hybrid_search_and_filters(kb):
    cfg, store, client = setup(kb)
    Indexer(cfg, store, client, log=lambda m: None).run()
    rag = RAG(cfg, store, client)
    hits = rag.retrieve("which role installs chrony")
    assert hits and "chrony" in hits[0].path
    hits = rag.retrieve("oc adm certificate approve")
    assert hits[0].path.endswith("install.adoc")
    assert all(h.source == "homelab" for h in rag.retrieve("backup", tags=["homelab"]))
    assert all(h.kind == "helm" for h in rag.retrieve("replicaCount", kinds=["helm"]))


def test_ask_cites_sources(kb):
    cfg, store, client = setup(kb)
    Indexer(cfg, store, client, log=lambda m: None).run()
    ans = RAG(cfg, store, client).ask("When do the Proxmox backups run?")
    assert "[1]" in ans.text and ans.hits[0].path == "homelab/backup.md"
    assert ans.citations()[0]["n"] == 1


def test_cli_end_to_end(kb, capsys):
    assert main(["index", "-c", str(kb)]) == 0
    capsys.readouterr()
    assert main(["ask", "-c", str(kb), "--json", "pbs01", "retention"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sources"][0]["path"] == "homelab/backup.md"
    assert main(["sources", "-c", str(kb)]) == 0
    assert main(["search", "-c", str(kb), "metricsPort"]) == 0
    assert "values.yaml" in capsys.readouterr().out
    assert main(["doctor", "-c", str(kb)]) in (0, 1)


def test_embed_model_change_needs_rebuild(kb, capsys):
    assert main(["index", "-c", str(kb)]) == 0
    cfg, store, _ = setup(kb)
    store.set_meta("embed_model", "other-model")
    (cfg.sources[0].local_path / "homelab/new.md").write_text("# New\n\nfresh text\n")
    assert main(["index", "-c", str(kb), "-s", "homelab"]) == 2
    assert "--rebuild" in capsys.readouterr().err
    assert main(["index", "-c", str(kb), "--rebuild"]) == 0


def test_git_source_clones(tmp_path, ollama):
    from conftest import REPO, git_repo
    remote = git_repo(tmp_path / "remote", REPO)
    cfg_path = tmp_path / "c.yml"
    cfg_path.write_text(f"""
ollama: {{host: "{ollama}", chat_model: mock-chat, embed_model: mock-embed}}
data_dir: {tmp_path / "data"}
sources:
  - name: infra
    type: git
    url: file://{remote}
    branch: main
    include: ["**/*.yml", "**/*.yaml"]
""")
    cfg, store, client = setup(cfg_path)
    r = Indexer(cfg, store, client, log=lambda m: None).run()[0]
    assert r.added == 5 and not r.errors     # the .adoc is not included
    r = Indexer(cfg, store, client, log=lambda m: None).run()[0]
    assert r.unchanged == 5
