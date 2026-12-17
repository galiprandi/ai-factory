---
type: evidence
created_at: 2026-12-17T20:05:38Z
author: shaper
tags: [mp01, redpanda, kafka, builder-report]
related: [20261217-173934Z-decision-mp01-approved-bet.md]
supersedes: null
---

# MP-01 Builder completion report

## Context

MP-01 was handed to a Builder subagent after explicit user approval. This entry preserves the Builder's reported outcome. It is not an audit and does not certify implementation correctness.

## Entry

The Builder reported successful implementation of repository-owned Kafka operational tooling. No pre-existing files were modified. The implementation files remained untracked because the Builder did not create a commit.

Reported files:

- `.gitignore`
- `README.md`
- `requirements.txt`
- `scripts/kafka/common.py`
- `scripts/kafka/bootstrap.py`
- `scripts/kafka/verify.py`
- `scripts/kafka/smoke.py`
- `scripts/kafka/persistence_evidence.py`

Reported evidence highlights:

- explicit configuration uses `AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS`;
- missing broker URL configuration exits non-zero with a clear error;
- bootstrap explicitly created `ai-factory.events.v1`, `ai-factory.deadletter.v1`, and `ai-factory.smoke.v1`;
- repeated bootstrap exited zero and created no duplicate topics;
- verification reported all three required topics present and no unexpected factory topics;
- a unique smoke message was produced to and consumed from `ai-factory.smoke.v1` through explicitly configured `lenovo.local:9092`;
- event and dead-letter topic high watermarks remained at zero during smoke;
- unrelated topic names were unchanged before and after operations;
- persistence evidence reported the existing Redpanda Docker volume mounted at `/var/lib/redpanda/data` without restarting or mutating the service;
- malformed and unreachable broker configurations exited non-zero;
- a clean temporary Python environment installed dependencies and successfully ran verification.

The Builder reported no blocking ambiguity. It documented two interpretations:

1. “exactly those factory topics exist” means exactness within the `ai-factory` namespace, not exactness across the whole shared broker;
2. topics use one partition and replication factor one because the current laboratory broker is a single node.

Reported residual risks:

- three raw smoke messages now exist in `ai-factory.smoke.v1` because smoke was run repeatedly;
- no retention or cleanup policy exists for smoke messages;
- the shared broker has no verified ACL isolation;
- `lenovo.local:9092` remains machine-specific explicit configuration;
- persistence was evidenced through configuration inspection, not restart-based survival;
- the persistence detector identifies Redpanda by the official image and will fail clearly if that image changes.

## Implications

The implementation is ready for independent audit or user review, but the Shaper has not audited or certified it. A preservation decision is still needed because implementation files are untracked.

## Evidence

Builder subagent completion report for agent `c84b8efb`, including command outcomes, produced/consumed smoke offsets, topic metadata comparison, and persistence inspection output.
