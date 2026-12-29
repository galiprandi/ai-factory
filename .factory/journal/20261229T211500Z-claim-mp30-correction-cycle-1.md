---
type: claim
created_at: 2026-12-29T21:15:00Z
author: builder
tags: [mp30, provisioner, correction-cycle, real-docker-evidence, unmanaged-images, inspect-casing]
related: [20261226-114926Z-decision-control-plane-provisioning-vision]
supersedes: null
---

# MP-30 correction cycle 1 — substrate defect fixed, unmanaged-image inventory added; real-Docker evidence rerun blocked by a Docker-less correction container (claim, not acceptance evidence)

## Context

The MP-30 audit of commit `9d7c5bb` rejected the delivery with two gaps:

- **(A)** the required real-Docker isolated evidence artifact under
  `.factory/evidence/mp30/` did not exist, while README and the runbook
  claimed it did;
- **(B)** the operator inventory omitted unmanaged factory-relevant Docker
  **images** (pitch §3.8 requires containers AND images, discovered read-only
  by label/prefix).

A prior builder session on this same branch then ran the real-Docker harness,
hit a genuine product defect, and committed the two failure artifacts honestly
(`mp30-provisioner-harness-20261229-204036Z.json`,
`mp30-provisioner-harness-20261229-204231Z.json`) instead of fabricating a
pass. This cycle corrects that defect, closes gap (B), and records precisely
why gap (A) still cannot be closed from this correction container.

## Entry (builder implementation claim)

Corrections committed on this branch:

- **`4b4f0d5` — `docker inspect` absence detection is CLI-casing-insensitive.**
  Root cause of both harness failures: this Docker CLI reports a missing
  object as lowercase `error: no such object: <name>`, while
  `SubprocessDockerClient.inspect` matched only `No such object`. The first
  reconcile pass over an absent managed container raised `ProvisionerError`,
  and `_announce_degraded_failure` raised the same error again while trying to
  publish the degraded fact, killing the provisioner thread before any
  container could be created. Absence is now detected through
  `docker_stderr_reports_missing()` (case-insensitive across the casings seen
  in the wild: `No such object`, `no such object`, `No such container`,
  `no such image`); genuine daemon failures still fail closed loudly. Nine
  offline substrate tests pin the behavior with a deterministic
  `subprocess.run` double.
- **`9398694` — read-only unmanaged-image scan (gap B).**
  `DockerClient`/`SubprocessDockerClient` gained a read-only `list_images()`
  (`docker image ls --format json`); `operator_inventory()` gained
  `unmanaged_factory_images` (every local image whose repository carries the
  `ai-factory-` prefix — ephemeral job actor images, superseded actor
  versions, ad-hoc tooling — with id/repository/tag/ref/created-at; images
  pinned by the current desired state stay visible through the
  managed-instance rows and are not duplicated). The CLI inventory output,
  README, and runbook document containers AND images. The real-Docker harness
  now also asserts the image scan against live Docker (after the v2
  redeclaration the superseded v1 image must appear in
  `unmanaged_factory_images`, the desired v2 image must not). The Provisioner
  still never builds, pulls, tags, or removes any image.

Verification performed in this correction container:

- `./validate.sh`: **646 tests OK** (`skipped=11`), including the new cells
  (the audit container could not run it for missing third-party deps; this
  container installed the pinned `requirements.txt` versions locally and the
  full offline suite is green).
- Broker reachability for the eventual harness rerun: the Kafka broker is
  reachable and the isolated smoke topic `ai-factory.smoke.v1` exists with
  exactly one partition `[0]` (read-only metadata check).

**Gap (A) remains blocked by the environment, not by the code.** This
correction container has no `docker` binary, no `/var/run/docker.sock`, no
Docker API reachable on the local bridge (ports 2375/2376 scanned), and no
capabilities to run a daemon (uid 1000, `CapEff: 0`). The harness rerun was
attempted and fails closed exactly as designed at the `docker-available`
precondition, before any bus publication or Docker mutation; the honest
failure artifact is committed as
`mp30-provisioner-harness-20261229-210615Z.json`. The done-criteria
real-Docker evidence therefore still requires one harness run from a
Docker-capable environment; the defect that previously blocked that run is
now fixed and the harness is ready.

## Implications

- The next real-Docker harness run should produce the `status: pass` artifact
  with all eight steps passed; no code change is expected to be required.
- Operators reading `.factory/evidence/mp30/` see three failure artifacts by
  design: two record the now-fixed substrate defect, one records the
  Docker-less correction container. README and the runbook now state
  explicitly that every run writes its artifact honestly and that the
  done-criteria proof is a `status: pass` artifact.

## Evidence

- Commits `4b4f0d5`, `9398694` on the delivery branch (this cycle);
  `b96240d` (prior session defect evidence).
- `.factory/evidence/mp30/mp30-provisioner-harness-20261229-204036Z.json`,
  `...-204231Z.json` (defect), `...-210615Z.json` (Docker-less rerun
  attempt, fails closed at preflight).
- `./validate.sh` output in this container: `Ran 646 tests ... OK
  (skipped=11)` / `NO-NETWORK OFFLINE EVIDENCE: PASS`.
- Broker metadata check: 1 broker; `ai-factory.smoke.v1` present, partitions
  `[0]`, no error.
