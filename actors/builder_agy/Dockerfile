# MP-22 builder actor image: agy harness, driven over ACP stdio.
# The binary is copied from the host installation at build time and never
# committed. Authentication is never baked into the image; the runtime
# bind-mounts catalog-declared auth material read-only at job time.
FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates git curl python3 nodejs openssh-client jq less procps \
    && rm -rf /var/lib/apt/lists/*

COPY agy /usr/local/bin/agy
RUN chmod 0755 /usr/local/bin/agy
RUN git config --system safe.directory '*'
COPY actors/builder_devin/dumb_pipe_mcp.py /pipe/dumb_pipe_mcp.py
RUN chmod 0755 /pipe/dumb_pipe_mcp.py

ENTRYPOINT []
CMD ["agy", "acp", "--dangerously-skip-permissions"]
