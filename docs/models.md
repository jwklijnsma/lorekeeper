# Models and tuning

lorekeeper uses two Ollama models: an **embedding model** for search and a **chat model** for
answers. They can run on different machines only if they share one `host`; pick the box
with the GPU.

## Embedding model

| Model | Dims | |
|---|---|---|
| `nomic-embed-text` | 768 | Default. Fast, good on English technical text, 8k context |
| `mxbai-embed-large` | 1024 | Better recall, slower |
| `bge-m3` | 1024 | Multilingual (Dutch notes next to English docs) |
| `snowflake-arctic-embed2` | 1024 | Multilingual, strong retrieval |

lorekeeper adds the task prefixes these models were trained with (`search_document:` /
`search_query:` for nomic, the query instruction for mxbai and arctic).

!!! warning "Changing the embedding model"
    Vectors from two models can't be mixed. lorekeeper refuses and asks for
    `lorekeeper index --rebuild`, which re-embeds everything.

## Chat model

Any instruct model works; it only has to follow "answer from the passages and cite them".
`qwen2.5:14b`, `qwen3:14b`, `llama3.1:8b`, `mistral-small` and `gemma3:12b` all do. Larger
models write better answers from many passages; 7-8B models are fine for lookups.

`num_ctx` (default 16384) must hold the passages: `top_k` × `chunk.size` characters is about
`8 × 1500 / 4 ≈ 3000` tokens plus the question and history, so 8192 is the minimum.

## Retrieval settings

```yaml
chunk:
  size: 1500        # characters per passage
  overlap: 200      # carried over between passages of one section
  embed_batch: 32   # passages per embedding request
retrieval:
  top_k: 8          # passages given to the model
  candidates: 50    # from each of vector and keyword search, before fusing
  max_per_doc: 3    # passages from one file, so one long page can't crowd out the rest
```

Smaller chunks find precise facts better; larger ones keep procedures together. After
changing `chunk`, run `lorekeeper index --rebuild`.

## Speed

The first index embeds everything: the OpenShift docs for one release are tens of
thousands of passages, which takes minutes on a GPU and much longer on a CPU. After that
only changed files are embedded. Search itself is in-process (numpy over an in-memory copy
of the vectors, stored as float16) and takes milliseconds; the answer is as fast as your
chat model.
