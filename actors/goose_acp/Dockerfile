# MP-26 goose ACP actor image.
#
# The goose-acp binary is downloaded and hash-verified by the companion
# build-image.sh script before entering this build context. No credential,
# provider secret, host auth state, or provider-specific configuration is
# baked into the image. Runtime authentication and provider configuration are
# injected as read-only catalog-declared mounts at job time.
# Base pinned by digest (mirrors the upstream goose image practice) so the
# same Dockerfile always reproduces the same base layers.
FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        curl \
        python3 \
        openssh-client \
        jq \
        less \
        procps \
        chromium \
        fonts-liberation \
        ripgrep \
        unzip \
        libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# Local operational scaffold: several target repositories (including Sudoku)
# require Node for validation, project-local skill installation can require
# npx, and UI work can require browser evidence. Keep Node pinned and
# checksum-verified. npm/npx are wrapped so
# their temporary files default to the larger ephemeral home filesystem instead
# of the intentionally small /tmp tmpfs used by actor jobs.
# Operator decision 2026-12-26: baseline Node LTS bumped from 22.24.0 to the
# current 26.x LTS line (v26.15.1, checksum-verified) per explicit user request;
# ripgrep and unzip added to the shared dev baseline.
ARG NODE_VERSION=26.15.1
ARG NODE_SHA256=1866b4e5a0116e006cdffd40c32980429760613406df18fa5e8900efd0a662cd
RUN curl -fsSL --retry 2 -o /tmp/node.tar.gz "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.gz" \
    && echo "${NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/node.tar.gz -C /opt \
    && rm /tmp/node.tar.gz \
    && ln -s "/opt/node-v${NODE_VERSION}-linux-x64" /opt/node-current \
    && ln -s /opt/node-current/bin/node /usr/local/bin/node \
    && printf '%s\n' '#!/bin/sh' 'export TMPDIR="${TMPDIR:-$HOME/.tmp}"' 'mkdir -p "$TMPDIR"' 'exec /opt/node-current/bin/npm "$@"' > /usr/local/bin/npm \
    && printf '%s\n' '#!/bin/sh' 'export TMPDIR="${TMPDIR:-$HOME/.tmp}"' 'mkdir -p "$TMPDIR"' 'exec /opt/node-current/bin/npx "$@"' > /usr/local/bin/npx \
    && chmod 0755 /usr/local/bin/npm /usr/local/bin/npx

COPY goose-acp /usr/local/bin/goose-acp
RUN chmod 0755 /usr/local/bin/goose-acp \
    && git config --system safe.directory '*' \
    && useradd --create-home --shell /bin/bash builder

# The mediated MCP channel v1 dumb pipe: exactly one tool, request_human_help.
# All validation and publishing happens host-side; this script only forwards.
COPY actors/builder_devin/dumb_pipe_mcp.py /pipe/dumb_pipe_mcp.py
RUN chmod 0755 /pipe/dumb_pipe_mcp.py

ENTRYPOINT []
CMD ["goose-acp"]
