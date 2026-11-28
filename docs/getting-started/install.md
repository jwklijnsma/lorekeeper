# Install

lorekeeper needs Python 3.10+, `git` and an Ollama server (local or on a GPU box).

=== "pip"

    ```bash
    git clone https://github.com/jwklijnsma/lorekeeper.git && cd lorekeeper
    pip install ".[pdf]"        # the pdf extra adds pypdf for PDF files
    ```

    Or a released wheel:

    ```bash
    pip install https://github.com/jwklijnsma/lorekeeper/releases/latest/download/lorekeeper-<version>-py3-none-any.whl
    ```

=== "Container"

    ```bash
    docker pull ghcr.io/jwklijnsma/lorekeeper
    ```

    See [Docker](../deploy/docker.md).

## Models

Pull one embedding model and one chat model on the Ollama server:

```bash
ollama pull nomic-embed-text     # 768 dims, fast, good for English technical text
ollama pull qwen2.5:14b          # answers
```

See [models and tuning](../models.md) for alternatives (multilingual, bigger, smaller).

Check everything:

```bash
lorekeeper doctor --host http://gpu-box:11434
```
