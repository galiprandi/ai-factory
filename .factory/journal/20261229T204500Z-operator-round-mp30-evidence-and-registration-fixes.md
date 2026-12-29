# Operator round: MP-30 harness evidence, registration format lesson, zombie resolution

## MP-30 harness evidence produced — the machinery working end to end

The MP-30 builder escalated correctly: real-Docker harness evidence cannot be produced inside the build container (no docker-in-docker). Operator executed the harness on host. Result: FAIL — and the failure is exactly the evidence the practice exists for:

1. **Provisioner defect (real)**: `SubprocessDockerClient.inspect` treats absent containers as fatal because docker on a real host emits `no such object` lowercase while the code checks `No such object`/`No such container` case-sensitively. Absent-container is the normal initial state before first reconciliation — the provisioner dies at startup instead of creating. Offline tests with mocked docker cannot see this; only real-environment evidence can.
2. **Harness setup gaps**: the harness never builds the reactor images it declares; default actor bootstrap 29092 wrong for this host (broker on 9092); run 1 left unretracted declaration 184e8e62 in smoke topic contaminating reruns.

Evidence committed to the PR branch (b96240d) and the escalation resolved with guidance + re-dispatch approval (offset 338). Correction path is now the factory's job, per factory-native-remediation doctrine — no manual operator fix.

## Registration format lesson (operator error, second instance)

MP-32/33/34 first registration used `--target-repository https://github.com/galiprandi/ai-factory`; mechanical routing validation requires owner/repo form (`galiprandi/ai-factory`). Result: mechanical not-buildable at the gate with `agent_tokens: 0` — cheap failure, zero builder compute burned, but chain death all the same. Re-registered correctly as v2 (released 20:44 in priority order 32/33/34). Lesson for the registration discipline: copy the exact target-repository string from a known-good registration (MP-30/MP-31 used `galiprandi/ai-factory`); better, the reactor CLI should validate mechanically at registration time — candidate backlog item.

## Zombie chrome-v1 chain resolved

The 12:46 uncertain gatekeeper escalation was a reconciliation redispatch of the original chrome chain — already shipped (68df1aa9). Resolved as abandoned without resubmission (offset 351). Third instance of the reconciliation-redispatch defect evidence.
