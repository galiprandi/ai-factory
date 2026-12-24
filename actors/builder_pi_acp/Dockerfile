# MP-22 builder actor image: pi behind the pi-acp ACP adapter.
# Both programs are public npm packages pinned at image build time. Pi auth
# is never baked into the image; the runtime bind-mounts catalog-declared
# auth material read-only at job time.
FROM node:26-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates git curl python3 openssh-client jq less procps \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g @earendil-works/pi-coding-agent@1.6.1 pi-acp@0.0.36 \
    && npm cache clean --force
RUN git config --system safe.directory '*'
COPY actors/builder_devin/dumb_pipe_mcp.py /pipe/dumb_pipe_mcp.py
RUN chmod 0755 /pipe/dumb_pipe_mcp.py

ENTRYPOINT []
CMD ["pi-acp"]
