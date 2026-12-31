# AI Factory asset contract v1

This directory holds the minimal machine-readable asset contract and the first
conforming asset definitions. An **asset** is a versioned package (container
image plus repository code) together with its declared contract: identity,
human description, image build/reference, event types consumed, event types
emitted, required non-secret configuration keys and their container
environment mappings, resource needs, and lifecycle class.

MP-30 introduces this contract as the seed of the future factory asset
gallery. In v1 only internal factory actors (at minimum the MP-28 Reactor)
satisfy it; contract validity and architectural enablement remain distinct
judgments, and no community gallery or dynamic capability manifest exists yet.

## Artifacts

- [`asset-contract.v1.schema.json`](asset-contract.v1.schema.json) — JSON
  Schema (Draft 2020-12) that every asset definition must satisfy. The schema
  URN is exactly `urn:ai-factory:schema:asset-contract.v1`.
- [`assets.v1.json`](assets.v1.json) — the versioned repository artifact
  declaring the registered assets. The Provisioner loads this file at startup
  and rejects declarations referencing identities that are not registered
  here.

## Contract fields per asset

| Field | Meaning |
| --- | --- |
| `identity` | Lowercase kebab identity (`^[a-z][a-z0-9-]*$`). The declaration's `actor_type` references this identity. |
| `description` | Human description of the asset. |
| `image.name` | Base image repository name. Declarations must reference an image whose repository matches this name (same name, or a registry-qualified path ending in `/<name>`). |
| `image.dockerfile` | Repository path of the pinned, reproducible Dockerfile that builds the image. |
| `event_types_consumed` | Bus event types the asset consumes. Documentation surface in v1; not enforced mechanically by the Provisioner. |
| `event_types_emitted` | Bus event types the asset emits. Documentation surface in v1; not enforced mechanically by the Provisioner. |
| `required_config` | Required non-secret configuration keys. A declaration's `config` object must carry exactly these keys. |
| `config_env_mapping` | Maps each configuration key to the container environment variable the asset's entrypoint reads (`^[A-Z][A-Z0-9_]*$`). The Provisioner injects configuration exclusively through these environment variables. |
| `resource_needs.memory_mb` | Container memory limit in mebibytes. |
| `resource_needs.cpu_shares` | Optional container CPU shares. |
| `lifecycle_class` | Exactly `permanent` in v1: singleton permanent actors only. |

## Declaration-level extra_hosts

Desired-actor declarations (`ai_factory.provisioner.actor_declared.v1`) may
optionally carry `extra_hosts`: a strict-schema list of
`hostname:gateway-or-ip` mapping strings passed verbatim to `docker create`
as `--add-host` flags for the managed container. This is declaration data,
not asset-contract data: it is environment-specific (for this environment
`lenovo.local:host-gateway`, because the broker advertises the mDNS-only
`lenovo.local:9092`), and the Provisioner implementation hardcodes none of
it. Absence of the key produces no declaration-sourced add-host flags.

## No secrets in v1

The Provisioner injects no credentials into managed actors. Configuration
values are non-secret operational parameters only (for the Reactor: the bus
topic and the Kafka bootstrap servers). Any future credential-broker work is a
separate shaped increment and must not be improvised here.
