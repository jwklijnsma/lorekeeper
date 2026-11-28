# syntax=docker/dockerfile:1
#
# lorekeeper: a private AI knowledge base on a local Ollama model, with the web UI.
#
#   docker run -d -p 127.0.0.1:8770:8770 \
#     --add-host=host.docker.internal:host-gateway \
#     -v ./lorekeeper.yml:/config/lorekeeper.yml:ro \
#     -v lorekeeper-data:/data \
#     -v ~/git:/repos:ro -v ~/Documents/homelab:/docs/homelab:ro \
#     -e LOREKEEPER_WEB_TOKEN="$(openssl rand -hex 24)" ghcr.io/jwklijnsma/lorekeeper
#
#   docker run --rm -v ... ghcr.io/jwklijnsma/lorekeeper index      # one-shot (re-)index
#
# In lorekeeper.yml, point `path:` at the paths inside the container (/repos, /docs/...).
# Ollama is not in this image; point OLLAMA_HOST at it (default: the Docker host).

ARG PYTHON_VERSION=3.12

# ---------------------------------------------------------------- build
FROM python:${PYTHON_VERSION}-slim AS build

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# hadolint ignore=DL3013
RUN pip install ".[pdf]" && lorekeeper --version

# ---------------------------------------------------------------- runtime
FROM python:${PYTHON_VERSION}-slim

ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="lorekeeper" \
      org.opencontainers.image.description="Private AI knowledge base: ask your docs, repos, playbooks and charts, answered by a local Ollama model" \
      org.opencontainers.image.source="https://github.com/jwklijnsma/lorekeeper" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"

# - git: git and repos sources; tini: a proper PID 1 (signals, zombies).
# - safe.directory: mounted repos belong to the host user, and git would refuse them.
# - /data (index + clones) and $HOME are writable for any UID (docker --user, OpenShift).
# hadolint ignore=DL3008
RUN apt-get update \
 && apt-get install -y --no-install-recommends git tini ca-certificates openssh-client \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*' \
 && useradd --uid 1000 --gid 0 --home-dir /home/lorekeeper --create-home --shell /usr/sbin/nologin lorekeeper \
 && chmod 1777 /home/lorekeeper \
 && mkdir -p /data /config /repos /docs \
 && chgrp 0 /data /config && chmod 0775 /data /config

COPY --from=build /opt/venv /opt/venv

ENV PATH=/opt/venv/bin:$PATH \
    HOME=/home/lorekeeper \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LOREKEEPER_CONFIG=/config/lorekeeper.yml \
    LOREKEEPER_DATA_DIR=/data \
    OLLAMA_HOST=http://host.docker.internal:11434

USER 1000:0
WORKDIR /data
VOLUME ["/data"]
EXPOSE 8770

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8770/healthz', timeout=4)"]

STOPSIGNAL SIGINT
ENTRYPOINT ["tini", "--", "lorekeeper"]
CMD ["serve", "--bind", "0.0.0.0", "--port", "8770"]
