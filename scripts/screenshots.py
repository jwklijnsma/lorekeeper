#!/usr/bin/env python3
"""Regenerate the screenshots in docs/assets/screenshots/.

Indexes a small made-up knowledge base (the sample docs and repo from the tests) with a
fake Ollama, starts the real web UI and photographs it with Playwright in dark mode.
Nothing touches your network, your documents or a real model.

    pip install playwright && playwright install chromium
    python3 scripts/screenshots.py [--chrome PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

import mock_ollama
from conftest import DOCS, REPO, git_repo, write

OUT = ROOT / "docs" / "assets" / "screenshots"
QUESTION = "When do the Proxmox backups run and how do I restore a file?"
# Made-up hosts only: never use real project, host or company names here.
ANSWER = """Backups of all VMs on **pve01** run nightly at **02:00** to the Proxmox Backup Server `pbs01` [1].

Retention is set to:

- `keep-daily 7`
- `keep-weekly 4` [1]

To get single files back, use the restore command of the backup client [1]:

```
proxmox-backup-client restore vm/101/2026-11-27T02:00:00Z root.pxar /tmp/restore
```

DNS for the backup target comes from AdGuard Home, which forwards to the PowerDNS resolver [2]."""


class Handler(mock_ollama.Handler):
    """The test mock, with real-looking model names and answer."""

    def do_GET(self):
        if self.path == "/api/version":
            return self._json({"version": "0.12.6"})
        if self.path == "/api/tags":
            return self._json({"models": [{"name": "qwen2.5:14b"}, {"name": "nomic-embed-text:latest"}]})
        return super().do_GET()

    def do_POST(self):
        if self.path != "/api/chat":
            return super().do_POST()
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        reply = ANSWER if "backup" in body["messages"][-1]["content"].lower() else "Nothing on that."
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for word in reply.split(" "):
            self.wfile.write(json.dumps({"message": {"content": word + " "}, "done": False}).encode() + b"\n")
            time.sleep(0.005)
        self.wfile.write(json.dumps({"message": {"content": ""}, "done": True, "eval_count": 120,
                                     "eval_duration": 2_900_000_000}).encode() + b"\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", help="Chromium/Chrome binary (default: Playwright's)")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    tmp = Path(tempfile.gettempdir()) / "demo"     # shown in the UI as /tmp/demo/kb/...
    shutil.rmtree(tmp, ignore_errors=True)
    kb = tmp / "kb"
    write(kb / "docs", DOCS)
    git_repo(kb / "git" / "infra", REPO)

    ollama = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=ollama.serve_forever, daemon=True).start()
    cfg = tmp / "lorekeeper.yml"
    cfg.write_text(f"""ollama:
  host: http://127.0.0.1:{ollama.server_address[1]}
  chat_model: qwen2.5:14b
  embed_model: nomic-embed-text
data_dir: {tmp / "data"}
sources:
  - name: homelab
    type: dir
    path: {kb / "docs"}
    tags: [homelab]
  - name: git
    type: repos
    path: {kb / "git"}
    tags: [code, ansible, helm]
""")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOME": str(tmp)}
    env.pop("LOREKEEPER_WEB_TOKEN", None)
    lk = [sys.executable, "-m", "lorekeeper"]
    subprocess.run([*lk, "index", "-c", str(cfg)], check=True, env=env, stdout=subprocess.DEVNULL)
    port = 18770
    srv = subprocess.Popen([*lk, "serve", "-c", str(cfg), "--port", str(port)], env=env)
    base = f"http://127.0.0.1:{port}"
    OUT.mkdir(parents=True, exist_ok=True)

    def shot(page, name):
        time.sleep(0.6)
        page.screenshot(path=str(OUT / f"{name}.png"))
        print(f"  {(OUT / name).relative_to(ROOT)}.png")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=a.chrome) if a.chrome else p.chromium.launch()
            pg = browser.new_page(viewport={"width": 1360, "height": 860}, color_scheme="dark")
            for _ in range(50):
                try:
                    pg.goto(base + "/")
                    break
                except Exception:  # noqa: BLE001 - server not up yet
                    time.sleep(0.2)
            pg.wait_for_selector(".examples")
            shot(pg, "empty")

            pg.fill("textarea", QUESTION)
            pg.keyboard.press("Enter")
            pg.locator(".msg.bot .meta", has_text="passages").wait_for(timeout=30_000)
            shot(pg, "answer")

            pg.locator(".cards .card").first.click()
            pg.wait_for_selector(".chunk")
            shot(pg, "document")

            pg.keyboard.press("Escape")
            pg.get_by_text("Search only").click()
            pg.fill("textarea", "chrony")
            pg.keyboard.press("Enter")
            pg.wait_for_selector(".hit")
            shot(pg, "search")
            browser.close()
    finally:
        srv.terminate()
        ollama.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
