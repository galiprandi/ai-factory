# MP-26 goose ACP actor image.
#
# The goose-acp binary is downloaded and hash-verified by the companion
# build-image.sh script before entering this build context. No credential,
# provider secret, host auth state, or provider-specific configuration is
# baked into the image. Runtime authentication and provider configuration are
# injected as read-only catalog-declared mounts at job time.
FROM debian:bookworm-slim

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
    && rm -rf /var/lib/apt/lists/*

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
