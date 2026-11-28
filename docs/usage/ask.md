# Ask, chat and search

## ask

```bash
lorekeeper ask "How do I add a worker node to a UPI cluster?"
echo "why does chronyd restart on every run?" | lorekeeper ask
```

The answer streams in, followed by the sources:

```text
Approve the node's certificate signing requests once it has booted [1]:

    oc get csr
    oc adm certificate approve <csr_name>

Sources
  [1] openshift-4.18 modules/installation-approve-csrs.adoc > Approving the CSRs
      https://github.com/openshift/openshift-docs/blob/enterprise-4.18/modules/installation-approve-csrs.adoc
```

| Option | |
|---|---|
| `-s, --source NAME` | Only this source (repeatable) |
| `-t, --tag TAG` | Only sources with this tag (repeatable) |
| `--kind KIND` | Only `markdown`, `asciidoc`, `html`, `pdf`, `ansible`, `helm`, `kubernetes`, `yaml`, `code`, `config`, `rst`, `text` |
| `-k N` | Number of passages for the model (default `retrieval.top_k`, 8) |
| `--json` | Answer, sources and token counts as JSON, for scripts |

When nothing matches, the model is told so and says the knowledge base has nothing on it,
instead of guessing. Anything it adds from general knowledge must be marked as such.

## chat

```bash
lorekeeper chat -t openshift
```

Follow-up questions ("and on 4.16?") are searched together with the previous question, and
the last turns go to the model. `/new` starts over; an empty line quits.

## search

```bash
lorekeeper search "oc adm certificate approve"
lorekeeper search --full --kind ansible "firewalld"
```

Shows the passages a question finds, with their score, without calling the chat model.
Useful to check that something is indexed and findable, and fast even on a CPU.
