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
