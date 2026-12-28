---
type: evidence
created_at: 2026-12-28T12:30:00Z
author: operator
tags: [mp29, merge, correction-loop, activation-gap, queue]
---

# Evidence: MP-29 merged; chrome simplification submitted; activation gap surfaced

1. MP-29 merged to `galiprandi/ai-factory` main as commit `c7f78031690a` after
   user approval; resolution published at bus offset 277. Operator targeted
   verification of the diff before recommending: all pitch-required test cells
   present including negative guards, policies strengthened, no prohibited
   machinery.
2. Chrome simplification MP (user-approved BET) submitted to intake as
   `189bd8ce-fb8a-4fe2-8c7e-ec8b2536bd10` at offset 278.
3. ACTIVATION GAP surfaced explicitly: the running factory machinery is the
   local `penguin` checkout, which diverges from advancing origin/main. MP-29
   merged code does not automatically activate in the running dispatcher —
   the correction-loop capability exists on origin/main but not in the live
   process. The operator sync/deployment model improvement item is now
   blocking capability activation, not just hygiene. This strengthens the case
   for attacking it in the next improvement session, ideally inside the
   MP-30/provisioner direction where deployment becomes a managed concern.
