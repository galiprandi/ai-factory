# Evidence: UI builder toolchain constraint and scoped infrastructure hotfix

Timestamp: 2026-12-26T18:12Z
Type: evidence / operational scaffold

## Evidence

The Impeccable Sudoku UI pitch entered the factory correctly:

- submission `8d8fcda5-0383-4d03-87d2-d137557dcb4e`
- gatekeeper verdict `buildable` (`336aa1f8-6ba3-4931-a843-9387d1fda805`)
- build trigger `4fe883bf-3554-48fa-ae43-8757ba0fa4c8`

The first two builder attempts then failed as ACP protocol errors after deterministic environment friction:

- the goose actor image has no `node`, `npm`, or `npx`;
- Sudoku `validate.sh` itself requires `node`;
- the user-approved Impeccable installation path requires `npx skills add pbakaus/impeccable ...`;
- `/tmp` is a 16 MiB tmpfs, while even the Node tarball exceeds it;
- installing Node under the 256 MiB container-home tmpfs leaves too little space for the shallow Impeccable clone;
- a measured shallow clone of `pbakaus/impeccable` is about 125 MiB, while the installed skill itself is only about 2.3 MiB;
- attempt evidence: `.factory/dispatcher-state/stress-mobile/job-logs/4fe883bf-3554-48fa-ae43-8757ba0fa4c8-attempt-1-b3f5ecfb.checkpoint.json` and `...-attempt-2-f1bc15ff.checkpoint.json`.

This is infrastructure operational friction, not a Sudoku product defect and not a semantic builder failure. Retrying the same environment is futile because every fresh builder rediscovers the same constraint.

## Scoped hotfix decision

A minimal local infrastructure scaffold is justified because the approved product work is blocked by the factory actor environment itself. The scaffold is limited to the local goose actor image build recipe:

1. install a pinned, checksum-verified Node.js runtime into the image;
2. wrap `npm`/`npx` so their temporary directory defaults to container home rather than the 16 MiB `/tmp` tmpfs;
3. preserve the original local image under a rollback tag before rebuilding the operational tag.

This is not a product fix, not a manual implementation of the UI, not a pushed runtime change, and not a substitute for the formal improvement session. The formal actor-toolchain improvement remains registered in `.factory/improvement-backlog.md` and must later replace or ratify this scaffold through the factory lifecycle.

## Hotfix verification

The local image was rebuilt as `ai-factory-goose-acp:1.64.0`; the pre-hotfix image remains tagged `ai-factory-goose-acp:1.64.0-pre-node-hotfix` for rollback. In a runtime-equivalent scratch container (`--read-only`, 16 MiB `/tmp`, 256 MiB container home, unprivileged user), the exact approved command `npx -y skills add pbakaus/impeccable --bypass-audit --copy --yes` completed successfully, produced `.agents/skills/impeccable` and `skills-lock.json`, and left `/tmp` empty.

The dispatcher had died with its watcher before the resolution was consumed. Both were restarted; resolution event `3b626486-f587-41bc-a417-08016ffe7e9b` (offset 253) was then applied and the original build trigger was re-dispatched.

This remains an operational scaffold. The formal toolchain/provisioning improvement must decide the durable contract for actor language runtimes, temporary storage, image provenance, and rollback.

## Browser capability follow-on

After the Node scaffold unblocked installation, the builder reached the visual-evidence requirement and exposed a second deterministic toolchain gap: the actor image contains no Chromium and no Chromium runtime libraries. The builder downloaded more than 700 MiB of Playwright artifacts into the product workdir, then hit missing shared libraries (`libglib`, NSS, X11/XCB, pango, and others) because the read-only unprivileged container cannot install system packages.

This is the same class of factory infrastructure failure: the approved pitch requires visual evidence, while the actor environment cannot provide a browser. The remediation is to extend the same local image scaffold with Debian's package-managed Chromium runtime and baseline fonts. While the image was being rebuilt, the in-flight builder independently assembled a userland library bundle inside its disposable workdir and proved screenshots could be captured, so the running attempt was not interrupted. The rebuilt image therefore protects future attempts rather than rewriting the current one. Validation in a read-only unprivileged container with correctly owned home tmpfs: `chromium --headless --no-sandbox --disable-gpu --disable-dev-shm-usage --dump-dom about:blank` returned `<html><head></head><body></body></html>` with status 0. New image id `sha256:5681ed0b7d3a6fa2bc65566e1a079692a5519dc4ef1537b704ecdd1f6bb0d76a`; preserved fallback tag `ai-factory-goose-acp:1.64.0-node-only-hotfix`. The formal actor-toolchain improvement must replace this broad local scaffold with a proper capability-specific image or sidecar contract.

## PID ceiling rescue

At 21:25Z the running builder reported 244 of 256 cgroup PIDs in use and then saturated the limit: Docker observed `pids=254`, and even `docker exec` could not start because `runc` hit `Resource temporarily unavailable`. This was not a product failure; Chromium's thread/process footprint is incompatible with the catalog's 256 PID ceiling when CDP-driven evidence collection is active.

As a reversible operational rescue, only the already-running container `ai-factory-job-4fe883bf-3554-48fa-ae43-8757ba0fa4c8-attempt-1-ae3c819d` was updated with `docker update --pids-limit 1024`. No product files or delivery state were edited. The container immediately remained alive and active. A catalog-level scaffold for future builder/auditor launches must be evaluated separately; the formal toolchain/provisioning improvement remains the correct place to choose capability-specific resource contracts.

## Catalog PID scaffold

Follow-on evaluation confirmed that future builder and auditor launches would hit the same ceiling even with the browser-capable image, because the dispatcher reconstructs containers from the catalog and cannot inherit the one-off `docker update`. As a minimal reversible local scaffold, `contracts/actors/actor-catalog.v1.json` now raises only `builder.goose.v1` and `auditor.goose.v1` from `pids_limit: 256` to `1024`; merger, gatekeeper, and fixture limits are unchanged. This is not the formal resource-class design. It exists so already-approved UI work can be built and independently audited without repeating a known infrastructure saturation failure.

## Dispatcher reload limitation

The catalog scaffold is not hot-reloaded by the already-running dispatcher: `ActorDispatcher` loads `self.catalog` once at process construction. Therefore future launches from the current process may still use the old 256 PID ceiling even though the catalog file is corrected. The operational plan is not to restart the dispatcher while it owns the in-flight builder; if the next auditor/builder container launches under the old ceiling, rescue it with the same reversible `docker update --pids-limit 1024` until the dispatcher is naturally restarted or the formal provisioning/config-reload improvement lands.

## PID 1 zombie reaping scaffold

Inspection of the rescued builder container showed the deeper cause of PID saturation: 206 zombie processes were already accumulated, parented to PID 1 (`goose-acp`). Chrome/chromecrashpad processes dominated, but git/node/pkill zombies also existed. Because the ACP process itself is container PID 1 and does not reap arbitrary grandchildren, every unreaped child permanently consumes the cgroup PID budget; raising the ceiling only delays saturation.

Docker provides the correct minimal operational primitive: `--init` inserts `docker-init` as PID 1 to forward signals and reap zombies. A runtime-equivalent smoke test confirmed `docker-init` becomes PID 1. The local runtime scaffold now adds `--init` to generic actor container launches and the offline runtime test asserts it. Like the catalog change, this does not mutate the already-running dispatcher or container; it protects future launches after a deliberate dispatcher restart and remains scaffolding until the formal provisioning/toolchain improvement validates the durable contract.

## Dispatcher death, restart, and second re-dispatch

At approximately 22:00Z the first re-dispatched builder disappeared before semantic completion: both the dispatcher and the ad-hoc watcher were dead, the attached `docker run` client vanished, and the `--rm` job container was removed. The checkpoint still says `outcome=running`; this is interrupted incomplete work, not a builder failure and not completion. The retained workdir preserves evidence up through commit `a2d8c66` (pass 5) but no product state was manually harvested or pushed.

The watcher was restarted as transient user service `ai-factory-stress-mobile-dispatcher-watch.service` rather than another shell-bound `nohup` process. Because no job container was active, this was a safe deliberate restart point and the new dispatcher loaded the local runtime/catalog scaffolds. Startup reconciliation exposed a recovery defect: the interrupted redispatch generation was folded back into the already-resolved intervention `04d856a9-73f4-4ac7-859a-5169c90d95c9` and marked `escalated`, even though resolution `3b626486-f587-41bc-a417-08016ffe7e9b` had opened a newer generation. No automatic retry occurred.

Operator resolution `e791406d-8874-482e-bfb8-9225b5dbd23f` (bus offset 254) approved a fresh re-dispatch of the original trigger. The dispatcher applied it as `redispatch_count=2` and launched job `4fe883bf-3554-48fa-ae43-8757ba0fa4c8-attempt-1-82dd3d28`. Docker inspection verifies the intended scaffold is active for this new attempt: `init=true`, `pids=1024`, image `ai-factory-goose-acp:1.64.0` (the browser-capable locally rebuilt image). This is the first empirical use of the combined Node/Chromium/PID/init scaffold.

## First combined-scaffold runtime evidence

Early in job `4fe883bf-3554-48fa-ae43-8757ba0fa4c8-attempt-1-82dd3d28`, the operational difference is already measurable: the new workdir was only about 4.3 MiB after Impeccable installation/pass 1, no `.tmpdir` or multi-hundred-MiB Playwright browser cache appeared inside the delivery workdir, `/home/builder/.cache/ms-playwright` was absent, and the process table stayed near a dozen live tasks because `docker-init` is reaping children. The builder still has to create its own measurement harness and remains text-only, but the repeated browser/runtime bootstrap failure mode is gone.

## Builder timeout scaffold (22:56Z)

The running 12-pass Impeccable build evidences a structural mismatch: pass 6 of
12 committed at T+46 minutes against the flat catalog `timeout_seconds=3600`.
Because the runtime enforces the timeout inside the ACP drive loop
(`ai_factory_runtime/runtime.py` `asyncio.wait_for(drive_agent(), ...)`) and a
timed-out retry restarts from a fresh clone, a timeout would discard all
committed pass work.

Local scaffold, consistent with the PID-ceiling precedent: builder catalog
`timeout_seconds` raised 3600 -> 7200 in
`contracts/actors/actor-catalog.v1.json`. The running dispatcher does not
hot-reload the catalog (registered friction), so the new value only takes
effect if the dispatcher process restarts before a future launch. Operator
contingency plan if the current attempt times out: the failure path schedules
an automatic retry with 60s backoff; within that window the dispatcher is
restarted (clean, no in-flight job) so the retry attempt launches with the
raised ceiling. Auditors/merger/gatekeeper keep their existing timeouts; the
increase is builder-only because only builders execute long multi-pass method
workloads. The systemic fix (per-workload timeout classes or resumable
pass-based work) is registered in `.factory/improvement-backlog.md`.
