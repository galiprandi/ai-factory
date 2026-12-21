# MP-15 auditor actor image: Devin CLI harness, driven over ACP stdio.
#
# Same harness lineage as the MP-14 builder image (static-pie Devin CLI binary
# copied into the build context by actors/auditor_devin/build-image.sh from
# the host's local installation at build time; the binary is proprietary and
# is never committed to the repository).
#
# The auditor differs from the builder in role, not in containment: it reads
# the audit input (pitch, diff, repository state) mounted at /work, may
# execute the code inside the container as evidence-for-judgment, and writes
# exactly one verdict artifact. It has no credentials and no bus access.
#
# Authentication is NEVER baked into this image. At job runtime the dispatcher
# bind-mounts the host's local auth material read-only into the container home.
FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        curl \
        python3 \
        nodejs \
        openssh-client \
        jq \
        less \
        procps \
    && rm -rf /var/lib/apt/lists/*

COPY devin /usr/local/bin/devin
RUN chmod 0755 /usr/local/bin/devin

# The audit workdir is cloned host-side and therefore owned by the host user;
# inside the container git would otherwise refuse it as "dubious ownership".
# The workdir is scan-verified credential-free before use, so a system-wide
# safe.directory is acceptable inside this ephemeral image.
RUN git config --system safe.directory '*'

# The mediated MCP channel v1 dumb pipe: exactly one tool, request_human_help.
# All validation and publishing happens host-side; this script only forwards.
COPY actors/auditor_devin/dumb_pipe_mcp.py /pipe/dumb_pipe_mcp.py
RUN chmod 0755 /pipe/dumb_pipe_mcp.py

ENTRYPOINT []
CMD ["devin", "acp", "--model", "swe-2-1-medium"]
