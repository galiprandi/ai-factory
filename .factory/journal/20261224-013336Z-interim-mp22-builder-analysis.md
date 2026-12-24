# Interim preservation: MP-22 first builder exploration (stopped pre-production)

The MP-22 builder was stopped during exploration with zero changes. Two architectural findings preserved:

1. **Runtime hardcodes devin-specific auth injection**: `runtime.py docker_args` bind-mounts `~/.local/share/devin/credentials.toml` + sets `DEVIN_MODEL` env for all git-delivery jobs. Generalizing auth injection per-harness is required — and the need for that generalization is itself measurable thesis evidence (the agnosticism was incomplete in exactly one identifiable place).
2. **Catalog uniqueness constraint**: `load_actor_catalog` fails closed if two actors react to the same event type — alternative builders cannot coexist with builder.devin.v1 in one catalog. Harness selection is therefore a deploy-time catalog choice (separate catalog files per harness = zero machinery modification, consistent with the thesis; the uniqueness invariant itself is reportable as a design finding).

## Matrix scope confirmation (user)

User confirmed the approved matrix suffices: 3 harnesses x builder role validates the thesis — if they can build, the transport works, and auditor/merger use the same ACP mechanism.
