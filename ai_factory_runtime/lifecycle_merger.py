"""MP-16/17 merger lifecycle handler, extracted verbatim from the dispatcher.

Pure mechanical extraction behind the common lifecycle-handler interface
(LIFECYCLE_HANDLERS): the exact method text of the historical
``Dispatcher._run_merger_lifecycle`` and ``Dispatcher._finalize_merger_record``
moved into module-level functions taking the dispatcher as their first
parameter. No behavior change: merger risk arbitration semantics,
correction-loop logic, reconciliation, and every failure mapping are byte
identical to the pre-extraction implementation. The single documented
deviation from byte-identity is the global-sync prologue line at each
outermost function entry, preserving the exact pre-extraction call-time
global resolution semantics through the dispatcher module namespace (see
``_sync_dispatcher_globals``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any

    from ai_factory_runtime.catalog import ActorEntry
    from ai_factory_runtime.runtime import JobResult

def run_merger_lifecycle(
    dispatcher,
    actor: ActorEntry,
    triggering_event: dict[str, Any],
    *,
    attempt: int,
    record: dict[str, Any] | None = None,
) -> tuple[JobResult, dict[str, Any] | None]:
    """MP-16/17 merger lifecycle: deterministic preconditions -> stochastic
    risk arbitration -> mechanical verdict validation -> merge execution or
    exactly-one escalation.

    Preconditions are deterministic and non-negotiable, never
    agent-mediated: the merger agent only ever runs when an audit.completed
    pass verdict AND green check states hold for the SAME commit in the
    SAME causal chain. Missing/stale/failing signals mean the merger never
    fires: failing checks feed the shared bounded correction loop,
    pending/missing/unknown checks reschedule a bounded re-verification,
    and cross-chain correlation defects close the chain unmerged. Nothing
    stochastic exists in this choreography; the only stochastic element is
    the arbiter agent's risk judgment inside its container.
    """
    _sync_dispatcher_globals(globals())

    event_key = str(triggering_event["id"])
    job_id = f"{event_key}-attempt-{attempt}-{uuid.uuid4().hex[:8]}"
    started = dispatcher._now()

    def pre_failure(outcome: str, error: str) -> tuple[JobResult, None]:
        log_path = dispatcher._write_lifecycle_failure_log(job_id, actor, triggering_event, attempt, outcome, error)
        finished = dispatcher._now()
        return JobResult(
            job_id=job_id,
            outcome=outcome,
            exit_code=None,
            error=error,
            log_path=log_path,
            started_at=started,
            finished_at=finished,
        ), None

    def success_result(extra_fields: dict[str, Any] | None = None) -> JobResult:
        finished = dispatcher._now()
        dispatcher.config.job_log_root.mkdir(parents=True, exist_ok=True)
        log_path = dispatcher.config.job_log_root / f"{job_id}.json"
        document: dict[str, Any] = {
            "schema_version": 1,
            "job_id": job_id,
            "outcome": "exited",
            "exit_code": 0,
            "error": None,
            "actor_catalog_identity": actor.catalog_identity,
            "actor_identity": actor.actor_urn,
            "triggering_event_id": event_key,
            "attempt": attempt,
            "lifecycle_stage": "merger-preconditions",
        }
        if extra_fields:
            document.update(extra_fields)
        log_path.write_text(
            json.dumps(document, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return JobResult(
            job_id=job_id,
            outcome="exited",
            exit_code=0,
            error=None,
            log_path=log_path,
            started_at=started,
            finished_at=finished,
        )

    # Gate 0: the merger only ever reacts to pass verdicts. Rejects are
    # the semantic correction loop's input, handled by the audit outcome
    # choreography; the merger chain closes without firing.
    if triggering_event.get("data", {}).get("verdict") != "pass":
        dispatcher.log(
            "merger-not-fired",
            triggering_event_id=event_key,
            reason="audit-verdict-not-pass",
            verdict=triggering_event.get("data", {}).get("verdict"),
        )
        return success_result(), {"merger_outcome": "noop", "reason": "audit-verdict-not-pass"}

    try:
        secret = load_pat_secret()
    except SecretUnavailableError as error:
        return pre_failure("secret-unavailable", str(error))

    # Gate 1: same-commit same-chain correlation. Correlation defects are
    # terminal for this chain — never a merge, never a retry loop.
    try:
        scanned = dispatcher._scan_bus_events()
        documents = [
            getattr(item, "document", item)
            for item in scanned
            if isinstance(getattr(item, "document", item), dict)
        ]
        correlation = verify_pass_correlation(triggering_event, documents)
    except MergerError as error:
        dispatcher.log(
            "merger-not-fired",
            triggering_event_id=event_key,
            reason="correlation-failed",
            error=str(error),
        )
        return success_result(), {"merger_outcome": "noop", "reason": f"correlation-failed: {error}"}
    except Exception as error:
        return pre_failure("correlation-error", f"bus replay failed: {type(error).__name__}: {error}")

    implementation_event = correlation["implementation_event"]
    pitch_event = correlation["pitch_event"]
    implementation_count = int(correlation["implementation_count"])
    commit = str(correlation["commit"])
    repository = str(implementation_event.get("data", {}).get("repository", "") or "")
    branch = str(implementation_event.get("data", {}).get("branch", "") or "")

    # Additive correction-class budget accounting. The chain class is a pure
    # function of the causal bus facts: chains carrying a semantic audit
    # reject keep the shared budget; chains driven exclusively by mechanical
    # integration feedback (merge-conflict class) get the extended budget.
    from ai_factory_runtime.audit import analyze_correction_chain

    try:
        chain_analysis = analyze_correction_chain(implementation_event, documents)
    except Exception:
        # A chain that cannot be analyzed keeps the pre-existing conservative
        # shared budget; absence of classification never loosens any budget.
        chain_analysis = {
            "chain_class": "semantic",
            "has_semantic_reject": True,
            "max_implementation_runs": MAX_IMPLEMENTATION_RUNS,
        }
    chain_class = str(chain_analysis["chain_class"])
    max_implementation_runs = int(chain_analysis["max_implementation_runs"])
    # The pinned merge head starts as the audited commit. A successful
    # mechanical reconciliation moves ONLY the mechanical integration point
    # forward to the reconciled head; every causal-chain verification (audit
    # correlation, verdict commit binding, merge-time re-verification of the
    # audit chain) stays anchored at the audited commit — the same-commit
    # causal chain requirements are unchanged.
    pinned_head = commit
    # Reconciliation continuity across bounded re-verification passes: when a
    # prior pass already reconciled and pushed the branch, the record carries
    # the additive ``mechanical_reconciliation`` state (dispatcher-local,
    # additive, never a mutation of pre-existing fields). The reconciled head
    # is then the pinned integration point from the start — without it the
    # re-check pass would classify the PR as foreign-head and the pinned
    # merge could never converge.
    record_reconciliation = (record or {}).get("mechanical_reconciliation")
    if (
        isinstance(record_reconciliation, dict)
        and str(record_reconciliation.get("audited_commit", "")) == commit
        and str(record_reconciliation.get("reconciled_head", "") or "")
    ):
        pinned_head = str(record_reconciliation["reconciled_head"])
        dispatcher.log(
            "merger-mechanical-reconciliation-restored",
            triggering_event_id=event_key,
            audited_commit=commit,
            reconciled_head=pinned_head,
        )
    redispatches_spent = 0
    if chain_class == "merge-conflict":
        redispatches_spent = count_merge_conflict_redispatches(
            documents, str(pitch_event.get("id", ""))
        )

    def conflict_correction_outcome(
        *,
        result: JobResult | None,
        findings: str,
        evidence: dict[str, Any],
        base_branch: str,
        log_extra: dict[str, Any] | None = None,
    ) -> tuple[JobResult, dict[str, Any] | None]:
        """MP-29: a classified merge conflict feeds the bounded Builder correction loop.

        The correction continues the SAME branch and pull request with
        integration-specific feedback (original pitch, audited commit,
        branch, current base branch, precise conflict evidence) and is
        bounded by the shared implementation budget. A semantic audit
        pass never authorizes merging the later corrected commit: the
        correction produces a NEW implementation completion that needs its
        own independent audit and repository validation, and the merger's
        same-commit/same-chain gates stay authoritative. Budget exhaustion
        publishes exactly one rich intervention and terminates — there is
        no unbounded conflict retry loop.
        """

        if implementation_count < max_implementation_runs:
            # MP-39: the reconciliation facts travel inside the correction
            # findings so the corrector knows EXACTLY which hunks the
            # deterministic reconciler classified as semantic (or why the
            # verified reconciliation did not happen). Rendering is
            # deterministic and evidence-only — no semantic resolution
            # advice, just the machine facts.
            from ai_factory_runtime.merger import render_reconciliation_evidence_section

            reconciliation_section = render_reconciliation_evidence_section(evidence)
            if reconciliation_section:
                findings = findings + "\n\n" + reconciliation_section
            correction = {
                "findings": findings,
                "feedback_kind": "merge-conflict",
                "audit_event_id": triggering_event["id"],
                "implementation_event_id": implementation_event["id"],
                "branch": branch,
                "base_branch": base_branch,
                "commit": commit,
                "cycle": implementation_count,
                "causation_event": triggering_event,
                "conflict_evidence": dict(evidence),
                # Additive observability fields: the correction class and the
                # class-specific budget that applies. Existing consumers only
                # read the pre-existing keys, so this never breaks backward
                # compatibility.
                "correction_class": chain_class,
                "max_implementation_runs": max_implementation_runs,
            }
            dispatcher.log(
                "merger-conflict-correction-dispatch",
                triggering_event_id=event_key,
                correction_cycle=implementation_count,
                continuation_branch=branch,
                base_branch=base_branch,
                commit=commit,
                conflict_source=str(evidence.get("source", "unknown")),
                correction_class=chain_class,
                max_implementation_runs=max_implementation_runs,
            )
            return (result if result is not None else success_result(extra_fields=log_extra)), {
                "merger_outcome": "correction",
                "correction": correction,
                "pitch_event": pitch_event,
            }

        # Budget exhausted. Merge-conflict-class chains get exactly one
        # bounded automatic re-dispatch of the original triggering event
        # before any human escalation: the conflict is mechanical branch
        # aging, so re-driving the original work once is a legitimate second
        # chance. Only exhaustion of that second chance escalates.
        if chain_class == "merge-conflict" and redispatches_spent < MAX_MERGE_CONFLICT_REDISPATCHES:
            dispatcher.log(
                "merger-conflict-auto-redispatch",
                triggering_event_id=event_key,
                implementation_count=implementation_count,
                max_implementation_runs=max_implementation_runs,
                redispatches_spent=redispatches_spent,
                branch=branch,
                base_branch=base_branch,
                commit=commit,
            )
            return (result if result is not None else success_result(extra_fields=log_extra)), {
                "merger_outcome": "redispatch",
                "pitch_event": pitch_event,
                "reason": "merge-conflict-budget-exhausted-auto-redispatch",
                "redispatches_spent": redispatches_spent,
                "conflict_evidence": dict(evidence),
            }

        # Both budgets spent: exactly one escalation, terminal. The reason
        # states enriched context: the correction budget AND the automatic
        # re-dispatch budget were both exhausted.
        redispatch_note = (
            f" Additionally the bounded automatic re-dispatch budget was spent "
            f"({redispatches_spent} of at most {MAX_MERGE_CONFLICT_REDISPATCHES} automatic re-dispatch(es) of the "
            "original triggering event already consumed by this chain)."
            if chain_class == "merge-conflict"
            else ""
        )
        request = construct_event(
            type=INTERVENTION_REQUESTED,
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=triggering_event,
            subject=f"merge-conflict-budget-exhausted/{implementation_event['id']}",
            data={
                "summary": "Merge-conflict correction budget exhausted: branch still conflicted after maximum builder runs",
                "context": (
                    f"Implementation chain rooted at pitch {pitch_event['id']} exhausted its {chain_class}-class correction budget: "
                    f"{implementation_count} builder runs (maximum {max_implementation_runs}) and the delivery branch "
                    f"at commit {commit} still cannot integrate with the base branch {base_branch}. Both validation "
                    f"signals passed for that commit; the failure is mechanical integration staleness, not a semantic "
                    f"or validation defect. Conflict evidence: {findings[:2000]} "
                    f"Branch: {branch}. Repository: {repository}.{redispatch_note} "
                    "Both budgets were spent: the correction-cycle budget and the bounded automatic re-dispatch "
                    "budget are exhausted, so no further automated corrections or re-dispatches will be attempted."
                ),
                "options": [
                    "integrate the base branch into the delivery branch manually as a human decision, then re-enter the chain",
                    "close the pull request as superseded and reshape the pitch for a fresh delivery",
                    "abandon this work item",
                ],
            },
        )
        request, metadata, created = dispatcher.publish_intervention_event_once(request)
        log_fields = {
            "triggering_event_id": event_key,
            "implementation_count": implementation_count,
            "intervention_request_id": request["id"],
            "branch": branch,
            "base_branch": base_branch,
            "commit": commit,
        }
        if created:
            log_fields.update({"topic": metadata.topic, "partition": metadata.partition, "offset": metadata.offset})
        else:
            log_fields["publication"] = "deduplicated-existing-causal-intervention"
        dispatcher.log("merger-conflict-budget-exhausted", **log_fields)
        extra: dict[str, Any] = {
            "merger_outcome": "escalated",
            "escalation_reason": "merge-conflict-budget-exhausted",
            "intervention_request_id": request["id"],
            "conflict_evidence": dict(evidence),
        }
        if log_extra:
            extra.update(log_extra)
        return (result if result is not None else success_result(extra_fields=extra)), {
            "merger_outcome": "escalated",
            "intervention_request": request,
            "reason": "merge-conflict-budget-exhausted",
        }

    reconciliation_cycle_guard = {"attempted": False}

    def mechanical_reconciliation_outcome(
        *,
        evidence: dict[str, Any],
        base_branch: str,
        log_extra: dict[str, Any] | None = None,
    ) -> tuple[JobResult, dict[str, Any] | None] | None:
        """Attempt purely mechanical branch-aging reconciliation before correction.

        When the delivery branch base differs from the current base-branch
        tip, the conflict may be pure branch aging (sibling chains merged
        meanwhile). The deterministic delivery layer merges the base branch
        into the delivery branch inside an ephemeral workdir — no agent
        involvement, no history rewriting — and pushes the reconciled branch
        when the merge applies cleanly. Returns the lifecycle outcome when
        the reconciliation concludes the step, or None when the merger must
        fall through to the builder correction loop (the merge conflicted:
        genuinely semantic, or reconciliation was impossible in a way that
        only the builder can resolve).
        MP-39 boundedness: AT MOST ONE mechanical reconciliation per merge
        arbitration cycle. The two invocation sites (pre-arbitration
        mergeability gate and merge-time race fallback) are mutually
        exclusive by control flow, and the closure guard below enforces the
        bound mechanically so no future edit can introduce a reconciliation
        loop inside one cycle: a second attempt degrades loudly to bounded
        re-verification instead of reconciling again.
        """

        if reconciliation_cycle_guard["attempted"]:
            dispatcher.log(
                "merger-mechanical-reconciliation-second-attempt-refused",
                triggering_event_id=event_key,
                commit=commit,
                branch=branch,
            )
            return ("terminal", (success_result(extra_fields=log_extra), {
                "merger_outcome": "recheck",
                "reason": "mechanical-reconciliation-already-attempted-this-cycle",
                "commit": commit,
            }), None)
        reconciliation_cycle_guard["attempted"] = True

        def publish_reconciliation_fact(
            *,
            classification: str,
            outcome: str,
            summary: str,
            extra_data: dict[str, Any] | None = None,
        ) -> dict[str, Any] | None:
            """Publish the truthful causal reconciliation fact for this attempt.

            Contract-validated, causally rooted in the triggering audit pass
            of this arbitration cycle. Publication failure is loud bus
            infrastructure failure in the log but never blocks the merge
            path: the fact is observability, and the correction/merge
            machinery itself stays deterministic. The reconciliation receipt
            still travels in the dispatcher-local record either way.
            """

            data: dict[str, Any] = {
                "repository": repository,
                "branch": branch,
                "base_branch": base_branch,
                "audited_commit": commit,
                "classification": classification,
                "outcome": outcome,
                "summary": summary,
            }
            if extra_data:
                data.update(extra_data)
            fact = construct_event(
                type=MERGE_RECONCILIATION_RECORDED,
                source=DISPATCHER_SOURCE,
                actor=DISPATCHER_ACTOR,
                caused_by=triggering_event,
                subject=f"merge-reconciliation/{implementation_event['id']}",
                data=data,
            )
            try:
                dispatcher._publish_and_observe(fact)
            except Exception as error:
                dispatcher.log(
                    "merger-reconciliation-fact-publication-failed",
                    triggering_event_id=event_key,
                    error=f"{type(error).__name__}: {error}",
                    outcome=outcome,
                )
                return None
            dispatcher.log(
                "merger-reconciliation-fact-published",
                triggering_event_id=event_key,
                reconciliation_fact_id=fact["id"],
                classification=classification,
                outcome=outcome,
            )
            return fact

        try:
            reconciliation = attempt_mechanical_reconciliation(
                repository=repository,
                branch=branch,
                base_branch=base_branch,
                workdir_root=dispatcher.config.workdir_root,
                job_id=job_id,
                secret=secret,
            )
        except (AdapterError, DeliveryError, MergerError) as error:
            # Transport/mechanical failure of the reconciliation attempt
            # itself is ambiguity, never a conflict and never a clean merge:
            # degrade to bounded re-verification, the existing loud path for
            # mechanical ambiguity.
            dispatcher.log(
                "merger-mechanical-reconciliation-failed",
                triggering_event_id=event_key,
                error=str(error),
                commit=commit,
                branch=branch,
                base_branch=base_branch,
            )
            publish_reconciliation_fact(
                classification="unclassifiable",
                outcome="machinery-failed",
                summary=(
                    "The deterministic mechanical reconciliation machinery itself failed "
                    f"(transport/mechanical error: {str(error)[:600]}); nothing was mutated, "
                    "the failure is ambiguity and degrades to bounded re-verification."
                ),
            )
            return ("terminal", (success_result(extra_fields=log_extra), {
                "merger_outcome": "recheck",
                "reason": f"mechanical-reconciliation-failed: {error}",
                "commit": commit,
            }), None)
        outcome = str(reconciliation.get("outcome"))
        if outcome == "semantic-conflict":
            semantic_hunks = list(reconciliation.get("semantic_hunks", []))
            dispatcher.log(
                "merger-mechanical-reconciliation-conflicted",
                triggering_event_id=event_key,
                commit=commit,
                branch=branch,
                base_branch=base_branch,
                semantic_hunk_count=len(semantic_hunks),
                detail=str(reconciliation.get("detail", ""))[:400],
            )
            publish_reconciliation_fact(
                classification="semantic",
                outcome="semantic-conflict",
                summary=(
                    "The deterministic mechanical reconciliation classified the merge conflict as "
                    f"SEMANTIC: {len(semantic_hunks)} conflicted hunk(s) fall outside the explicit "
                    "mechanically-resolvable definition (same-region overlapping edits or non-textual "
                    "conflicts). Nothing was mutated; the conflict routes into the agent correction "
                    "loop with the exact semantic-hunk evidence attached."
                ),
                extra_data={
                    "semantic_hunks": semantic_hunks[:50],
                    **(
                        {"base_tip_sha": str(reconciliation["base_tip_sha"])}
                        if reconciliation.get("base_tip_sha")
                        else {}
                    ),
                },
            )
            return ("correction", None, reconciliation)
        if outcome == "verification-failed":
            # Truthful facts: the reconciled tree failed the repository
            # validation gate, so the reconciliation DID NOT happen — nothing
            # was pushed, the branch is untouched. The failure is mechanical
            # evidence the correction loop consumes.
            dispatcher.log(
                "merger-mechanical-reconciliation-verification-failed",
                triggering_event_id=event_key,
                commit=commit,
                branch=branch,
                base_branch=base_branch,
                error=str(reconciliation.get("verification_error", ""))[:400],
            )
            publish_reconciliation_fact(
                classification=str(reconciliation.get("conflict_classification", "clean")),
                outcome="verification-failed",
                summary=(
                    "The deterministic mechanical reconciliation produced a merged tree but the tree "
                    "FAILED the repository validation gate before any push; the reconciliation did not "
                    "happen and the delivery branch is untouched. Verification evidence: "
                    f"{str(reconciliation.get('verification_error', ''))[:600]}"
                ),
                extra_data={
                    "verification_error": str(reconciliation.get("verification_error", ""))[:4000],
                    **(
                        {"base_tip_sha": str(reconciliation["base_tip_sha"])}
                        if reconciliation.get("base_tip_sha")
                        else {}
                    ),
                },
            )
            return ("correction", None, reconciliation)
        if outcome == "unresolvable":
            dispatcher.log(
                "merger-mechanical-reconciliation-unresolvable",
                triggering_event_id=event_key,
                commit=commit,
                branch=branch,
                base_branch=base_branch,
            )
            publish_reconciliation_fact(
                classification=str(reconciliation.get("conflict_classification", "mechanical")),
                outcome="unresolvable",
                summary=(
                    "The deterministic mechanical classification resolved every conflict hunk but the "
                    "resolution application could not produce a clean tree (leftover conflict markers or "
                    "drifted hunk content); the reconciliation did not happen, nothing was pushed."
                ),
                extra_data={"detail": str(reconciliation.get("detail", ""))[:1500]},
            )
            return ("correction", None, reconciliation)
        if outcome == "already-current":
            # The branch already carries the current base tip: the conflict
            # is not branch aging a mechanical merge could repair. The
            # machine mergeability state may simply not have recomputed yet
            # after upstream movement; bounded re-verification is the honest
            # degradation — never a merge, never a correction.
            dispatcher.log(
                "merger-mechanical-reconciliation-not-stale",
                triggering_event_id=event_key,
                commit=commit,
                branch=branch,
                base_branch=base_branch,
            )
            publish_reconciliation_fact(
                classification="already-current",
                outcome="already-current",
                summary=(
                    "The deterministic mechanical reconciliation found the delivery branch already "
                    "integrates the current base-branch tip; no staleness existed that a mechanical "
                    "merge could repair, nothing was mutated."
                ),
            )
            return ("terminal", (success_result(extra_fields=log_extra), {
                "merger_outcome": "recheck",
                "reason": "mechanical-reconciliation-branch-not-stale",
                "commit": commit,
            }), reconciliation)
        # outcome == "reconciled": the updated branch was pushed at its new
        # head. Re-observe repository checks at the reconciled commit: green
        # means the mechanical integration is validated and the merger
        # proceeds with the causal chain requirements unchanged — the audit
        # correlation stays anchored at the audited commit, while the
        # delivery head the merge pins becomes the reconciled commit.
        # Anything else means the new head's own validation story must play
        # out — never merged on stale or inconclusive evidence.
        new_head = str(reconciliation.get("head_sha", ""))
        dispatcher.log(
            "merger-mechanical-reconciliation-applied",
            triggering_event_id=event_key,
            prior_commit=commit,
            reconciled_head=new_head,
            branch=branch,
            base_branch=base_branch,
        )
        publish_reconciliation_fact(
            classification=str(reconciliation.get("conflict_classification", "clean")),
            outcome="reconciled",
            summary=(
                "The deterministic mechanical reconciliation merged the current base branch into the "
                "stale delivery branch, the merged tree PASSED the repository validation gate before "
                "pushing, and the verified reconciled branch was pushed as one ordinary forward merge "
                "commit — no agent involvement, no history rewriting, no correction budget consumed."
            ),
            extra_data={
                "reconciled_head": new_head,
                **(
                    {"base_tip_sha": str(reconciliation["base_tip_sha"])}
                    if reconciliation.get("base_tip_sha")
                    else {}
                ),
                **(
                    {"resolutions": reconciliation["resolutions"][:50]}
                    if reconciliation.get("resolutions")
                    else {}
                ),
                **(
                    {"verification": {
                        "validated": bool(reconciliation["verification"].get("validated")),
                        "command": str(reconciliation["verification"].get("command", "unknown")),
                        "exit_code": int(reconciliation["verification"].get("exit_code", 0)),
                        **(
                            {"output_tail": str(reconciliation["verification"].get("output_tail", ""))[-1500:]}
                            if reconciliation["verification"].get("output_tail")
                            else {}
                        ),
                    }}
                    if reconciliation.get("verification")
                    else {}
                ),
            },
        )
        try:
            fresh_report = read_check_states(repo=repository, commit=new_head, secret=secret)
        except AdapterError as error:
            return ("terminal", (success_result(extra_fields=log_extra), {
                "merger_outcome": "recheck",
                "reason": f"post-reconciliation-check-read-failed: {error}",
                "commit": new_head,
                "audited_commit": commit,
                "reconciliation": reconciliation,
            }), reconciliation)
        if fresh_report["state"] != CHECK_STATE_PASS:
            # The reconciled commit is not green yet — most commonly because
            # CI has not run or not finished for a commit pushed seconds ago.
            # Bounded re-verification, exactly as for any other inconclusive
            # validation state.
            return ("terminal", (success_result(extra_fields=log_extra), {
                "merger_outcome": "recheck",
                "reason": f"post-reconciliation-check-state-{fresh_report['state']}",
                "commit": new_head,
                "audited_commit": commit,
                "reconciliation": reconciliation,
            }), reconciliation)
        return ("proceed", new_head, reconciliation)

    # Gate 2: already-merged terminality. A merge.completed fact anywhere
    # in this same causal chain is terminal reality. Replayed or duplicated
    # audit passes must never re-enter arbitration, retry merge execution,
    # or manufacture escalation spam for work that is already integrated.
    existing_merge = find_already_integrated_merge(pitch_event=pitch_event, events=documents)
    if existing_merge is not None:
        dispatcher.log(
            "merger-already-integrated-terminal",
            triggering_event_id=event_key,
            merge_event_id=existing_merge["id"],
            commit=existing_merge.get("data", {}).get("commit"),
            merge_commit=existing_merge.get("data", {}).get("merge_commit"),
        )
        return success_result(), {
            "merger_outcome": "already-merged",
            "merge_event": existing_merge,
        }

    # Gate 3: repository-owned validation state for the same commit, read
    # through the credentialed boundary. API/network ambiguity degrades to
    # bounded re-verification, never to a merge.
    try:
        check_report = read_check_states(repo=repository, commit=commit, secret=secret)
    except AdapterError as error:
        dispatcher.log(
            "merger-check-read-transient-failure",
            triggering_event_id=event_key,
            error=str(error),
        )
        return success_result(), {
            "merger_outcome": "recheck",
            "reason": f"check-read-transient-failure: {error}",
            "commit": commit,
        }

    state = check_report["state"]
    if state != CHECK_STATE_PASS:
        dispatcher.log(
            "merger-checks-not-green",
            triggering_event_id=event_key,
            check_state=state,
            commit=commit,
            signal_count=check_report.get("signal_count"),
        )
    if state == CHECK_STATE_PASS:
        pass  # green path below
    elif state == CHECK_STATE_FAIL:
        # Check-fail correction loop: mechanical failure feedback feeds a
        # Builder correction dispatch on the SAME branch/PR, sharing the
        # bounded correction budget with semantic audit rejects.
        try:
            failure_output = fetch_check_failure_output(repo=repository, commit=commit, secret=secret)
        except AdapterError as error:
            failure_output = (
                "check output fetch failed transiently; failing checks were: "
                + ", ".join(
                    signal["name"]
                    for signal in check_report.get("signals", [])
                    if signal.get("classification") == CHECK_STATE_FAIL
                )
                + f" (fetch error: {error})"
            )
        if not failure_output.strip():
            failure_output = "repository validation failed but produced no fetched output; inspect the failing checks"
        if implementation_count < MAX_IMPLEMENTATION_RUNS:
            correction = {
                "findings": failure_output,
                "feedback_kind": "ci-failure",
                "audit_event_id": triggering_event["id"],
                "implementation_event_id": implementation_event["id"],
                "branch": branch,
                "cycle": implementation_count,
                "causation_event": triggering_event,
            }
            dispatcher.log(
                "merger-ci-correction-dispatch",
                triggering_event_id=event_key,
                correction_cycle=implementation_count,
                continuation_branch=branch,
                commit=commit,
            )
            return success_result(), {
                "merger_outcome": "correction",
                "correction": correction,
                "pitch_event": pitch_event,
            }
        # Shared budget exhausted: exactly one escalation, terminal.
        request = construct_event(
            type=INTERVENTION_REQUESTED,
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=triggering_event,
            subject=f"ci-correction-budget-exhausted/{implementation_event['id']}",
            data={
                "summary": "Correction budget exhausted: repository validation still failing after maximum builder runs",
                "context": (
                    f"Implementation chain rooted at pitch {pitch_event['id']} exhausted its shared correction budget: "
                    f"{implementation_count} builder runs (maximum {MAX_IMPLEMENTATION_RUNS}) and the repository validation "
                    f"still fails for commit {commit}. The semantic audit passed; the failure is mechanical. "
                    f"Latest validation failure output: {failure_output[:2000]} "
                    f"Branch: {branch}. Repository: {repository}. "
                    "The correction loop is bounded and shared with semantic audit rejects; no further automated corrections will be attempted."
                ),
                "options": [
                    "inspect the pull request and the validation failure manually, then correct or close it as a human decision",
                    "reshape the pitch and approve a fresh one",
                    "abandon this work item",
                ],
            },
        )
        request, metadata, created = dispatcher.publish_intervention_event_once(request)
        log_fields = {
            "triggering_event_id": event_key,
            "implementation_count": implementation_count,
            "intervention_request_id": request["id"],
        }
        if created:
            log_fields.update({"topic": metadata.topic, "partition": metadata.partition, "offset": metadata.offset})
        else:
            log_fields["publication"] = "deduplicated-existing-causal-intervention"
        dispatcher.log("merger-ci-correction-budget-exhausted", **log_fields)
        return success_result(), {
            "merger_outcome": "escalated",
            "intervention_request": request,
            "reason": "ci-correction-budget-exhausted",
        }
    else:
        # pending / missing / unknown: validation is never mergeable in
        # these states, but CI legitimately takes time. Bounded re-verification.
        return success_result(), {
            "merger_outcome": "recheck",
            "reason": f"check-state-{state}",
            "commit": commit,
        }

    # MP-29 Gate 4: deterministic integration state of the open pull
    # request for the same audited commit, read BEFORE the stochastic risk
    # arbiter runs. A merge conflict is mechanical feedback that the
    # delivery branch no longer integrates with the base branch — it is
    # not a risk question and not a transient retry, so a conflicted
    # branch never reaches arbitration and never re-attempts the same
    # unchanged merge. GitHub computes ``mergeable`` asynchronously, so
    # ``None`` degrades to bounded re-verification (never a merge, never a
    # correction).
    def current_base_branch(pr_state: dict[str, Any] | None) -> str:
        """Current base branch for the conflict context. Never fatal here.

        The pull request's own base ref is the current base branch of the
        delivery thread; the pitch's routing block is the authoritative
        declaration of the base branch the correction must integrate, and
        that block is validated where it is actually consumed (merger
        input acquisition and correction delivery both fail closed on a
        malformed block). A gate-time read of it is best-effort context
        only, so a routing defect surfaces in the existing loud paths
        instead of being masked or duplicated here.
        """

        if isinstance(pr_state, dict):
            base = str(pr_state.get("base_ref", "") or "")
            if base:
                return base
        try:
            return str(
                parse_routing_block(str(pitch_event.get("data", {}).get("pitch_text", ""))).base_branch
            )
        except RoutingBlockError:
            return "unknown"

    try:
        pr_state = read_open_pr_state(repo=repository, branch=branch, secret=secret)
    except AdapterError as error:
        dispatcher.log(
            "merger-pr-state-read-transient-failure",
            triggering_event_id=event_key,
            error=str(error),
        )
        return success_result(), {
            "merger_outcome": "recheck",
            "reason": f"pr-state-read-transient-failure: {error}",
            "commit": commit,
        }
    classification = classify_open_pr_mergeability(pr_state=pr_state, expected_commit=commit)
    base_branch = current_base_branch(pr_state)
    mergeability = str(classification["mergeability"])
    dispatcher.log(
        "merger-mergeability-classified",
        triggering_event_id=event_key,
        mergeability=mergeability,
        pr_number=classification.get("pr_number"),
        machine_mergeable=classification.get("mergeable"),
        pr_head_sha=classification.get("pr_head_sha"),
        commit=commit,
        base_branch=base_branch,
    )
    if mergeability == MERGEABILITY_UNKNOWN:
        # mergeable=null: GitHub has not computed the state yet. Bounded
        # re-verification — never merged, never corrected.
        return success_result(extra_fields={"mergeability": classification}), {
            "merger_outcome": "recheck",
            "reason": "mergeability-pending-recomputation",
            "commit": commit,
            "mergeability": classification,
        }
    if mergeability == MERGEABILITY_CONFLICT:
        # mergeable=false for the audited commit: a merge conflict. Before
        # any builder involvement, attempt purely mechanical reconciliation:
        # when the delivery branch base merely differs from the current base
        # tip because sibling chains merged meanwhile, the integration is
        # mechanical branch aging and never needs a model cycle. Only a
        # conflicted mechanical merge — the genuinely semantic case — routes
        # into the existing bounded Builder correction loop.
        reconciliation_step = mechanical_reconciliation_outcome(
            evidence={},
            base_branch=base_branch,
            log_extra={"mergeability": classification},
        )
        if reconciliation_step is not None and reconciliation_step[0] == "terminal":
            return reconciliation_step[1]
        if reconciliation_step is not None and reconciliation_step[0] == "proceed":
            # The mechanical merge applied cleanly, the reconciled branch was
            # pushed, and repository checks re-observed at the reconciled
            # commit are green. The causal chain requirements are unchanged —
            # the audit correlation stays anchored at the audited commit —
            # while the delivery head the remainder of the lifecycle pins is
            # the reconciled commit. This mirrors the pre-existing
            # foreign-head allowance (the audit already certifies the branch
            # content; the merger integrates the branch).
            pinned_head = str(reconciliation_step[1])
            conflict_evidence = None
        else:
            conflict_evidence = {
                "source": "pre-arbitration-mergeability-gate",
                "repository": repository,
                "branch": branch,
                "base_branch": base_branch,
                "commit": commit,
                "pr_number": classification.get("pr_number"),
                "pr_head_sha": classification.get("pr_head_sha"),
                "machine_mergeable": classification.get("mergeable"),
                "http_status": None,
                "detail": (
                    "GitHub machine mergeability for the audited commit is mergeable=false: "
                    "the delivery branch no longer integrates with the base branch"
                ),
            }
            # MP-39: the reconciliation facts travel WITH the correction so
            # the corrector knows exactly which hunks are semantic — never
            # re-deriving, never guessing. The mechanical reconciliation
            # receipt (third tuple element) carries the exact semantic-hunk
            # evidence when the deterministic classification rejected the
            # merge as semantic, or the verification failure evidence when
            # the reconciled tree did not pass the gate.
            reconciliation_receipt = reconciliation_step[2] if reconciliation_step is not None else None
            if isinstance(reconciliation_receipt, dict):
                if reconciliation_receipt.get("semantic_hunks"):
                    conflict_evidence["reconciliation_semantic_hunks"] = reconciliation_receipt["semantic_hunks"]
                    conflict_evidence["reconciliation_outcome"] = str(reconciliation_receipt.get("outcome", ""))
                elif reconciliation_receipt.get("outcome") == "verification-failed":
                    conflict_evidence["reconciliation_outcome"] = "verification-failed"
                    conflict_evidence["reconciliation_verification_error"] = str(
                        reconciliation_receipt.get("verification_error", "")
                    )[:2000]
                elif reconciliation_receipt.get("outcome") == "unresolvable":
                    conflict_evidence["reconciliation_outcome"] = "unresolvable"
                    conflict_evidence["reconciliation_detail"] = str(
                        reconciliation_receipt.get("detail", "")
                    )[:1000]
        if conflict_evidence is not None:
            dispatcher.log(
                "merger-merge-conflict-classified",
                triggering_event_id=event_key,
                conflict_source=conflict_evidence["source"],
                commit=commit,
                pr_number=conflict_evidence["pr_number"],
                base_branch=base_branch,
                implementation_count=implementation_count,
            )
            return conflict_correction_outcome(
                result=None,
                findings=render_merge_conflict_findings(
                    repository=repository,
                    branch=branch,
                    base_branch=base_branch,
                    commit=commit,
                    pr_number=classification.get("pr_number"),
                    pr_head_sha=classification.get("pr_head_sha"),
                    machine_mergeable=classification.get("mergeable"),
                    http_status=None,
                    detail=str(conflict_evidence["detail"]),
                ),
                evidence=conflict_evidence,
                base_branch=base_branch,
                log_extra={"mergeability": classification},
            )
        # Mechanical reconciliation applied cleanly: fall through to risk
        # arbitration with the reconciled commit as the pinned merge head.
        # The re-check below re-reads the PR state for the NEW head, so the
        # machine mergeability witness is re-verified after the push rather
        # than trusted from the pre-reconciliation read.
        try:
            pr_state = read_open_pr_state(repo=repository, branch=branch, secret=secret)
        except AdapterError as error:
            dispatcher.log(
                "merger-pr-state-read-transient-failure",
                triggering_event_id=event_key,
                error=str(error),
            )
            return success_result(), {
                "merger_outcome": "recheck",
                "reason": f"pr-state-read-transient-failure: {error}",
                "commit": commit,
            }
        reclassified = classify_open_pr_mergeability(pr_state=pr_state, expected_commit=pinned_head)
        dispatcher.log(
            "merger-mergeability-reclassified-after-reconciliation",
            triggering_event_id=event_key,
            mergeability=reclassified.get("mergeability"),
            pr_head_sha=reclassified.get("pr_head_sha"),
            commit=commit,
        )
        if reclassified.get("mergeability") != MERGEABILITY_CLEAN:
            # The reconciled head is not yet machine-clean: bounded
            # re-verification. Never merged on a stale read, never corrected
            # — the mechanical integration already succeeded.
            return success_result(), {
                "merger_outcome": "recheck",
                "reason": f"post-reconciliation-mergeability-{reclassified.get('mergeability')}",
                "commit": pinned_head,
            }
    if mergeability == MERGEABILITY_ABSENT_PR:
        # No open PR thread for the delivery branch. The merge-time path
        # already refuses loudly on this; the gate logs it for
        # observability and invents no state.
        dispatcher.log(
            "merger-open-pr-absent",
            triggering_event_id=event_key,
            branch=branch,
            commit=commit,
        )
    elif mergeability != MERGEABILITY_CLEAN:
        # Any other value — a PR head that is not the audited commit, or a
        # future/unknown classification — is ambiguity about the audited
        # commit's integration state, never a merge. The pre-existing loud
        # paths keep owning these cases: the pinned merge refuses, and for
        # a foreign head the newer commit's own causal chain gets its own
        # merger pass. The classification is logged so the drift is
        # observable before arbitration runs.
        dispatcher.log(
            "merger-open-pr-head-mismatch",
            triggering_event_id=event_key,
            branch=branch,
            mergeability=mergeability,
            audited_commit=commit,
            pr_head_sha=classification.get("pr_head_sha"),
        )
    # MERGEABILITY_CLEAN is the only remaining state: proceed to risk
    # arbitration below.

    # Green path: both witnesses agree on the same commit in the same
    # chain. Only now does the stochastic risk arbiter run — unless a
    # prior dispatcher incarnation already captured its verdict.
    #
    # MP-21 audit correction — checkpoint-first post-capture recovery:
    # the deterministic gates above always re-verify live, but the
    # stochastic arbitration itself is never re-executed when durable
    # evidence proves its result was already captured. Death after
    # capture but before registration resumes only the mechanical steps.
    recovered = dispatcher._find_recoverable_session_execution(
        event_key=event_key,
        lifecycle_kind="merger",
        context_loader=merger_context_from_checkpoint,
        verdict_filename=MERGE_VERDICT_FILENAME,
    )
    lifecycle_state: dict[str, Any]
    if recovered is not None:
        context, result, lifecycle_state, lifecycle_path = recovered
        job_id = result.job_id
        lifecycle_state["recovered_by_attempt"] = attempt
        lifecycle_state["recovery_prior_stage"] = lifecycle_state.get("lifecycle_stage")
        dispatcher.log(
            "merger-job-post-session-recovered",
            triggering_event_id=event_key,
            attempt=attempt,
            recovered_job_id=job_id,
            lifecycle_stage=lifecycle_state.get("lifecycle_stage"),
            workdir=str(context.workdir),
        )
    else:
        try:
            context = prepare_merger_input(
                audit_event=triggering_event,
                pitch_event=pitch_event,
                implementation_event=implementation_event,
                implementation_count=implementation_count,
                check_report=check_report,
                job_id=job_id,
                workdir_root=dispatcher.config.workdir_root,
                secret=secret,
            )
        except RoutingBlockError as error:
            return pre_failure("routing-invalid", str(error))
        except (AdapterError, MergerError, DeliveryError) as error:
            return pre_failure("prepare-failed", str(error))
        lifecycle_path = dispatcher._lifecycle_checkpoint_path(job_id)
        lifecycle_state = {
            "schema_version": 1,
            "lifecycle_kind": "merger",
            "job_id": job_id,
            "triggering_event_id": event_key,
            "attempt": attempt,
            "session_context": merger_context_checkpoint(context),
            "stage_history": [],
        }

    def mark_lifecycle(stage: str, **fields: Any) -> None:
        lifecycle_state.update(fields)
        prior_stage = lifecycle_state.get("lifecycle_stage")
        history = lifecycle_state.setdefault("stage_history", [])
        if isinstance(history, list) and prior_stage is not None and prior_stage != stage:
            history.append({"stage": prior_stage, "observed_before_unix": lifecycle_state.get("updated_at_unix")})
        lifecycle_state["lifecycle_stage"] = stage
        lifecycle_state["updated_at_unix"] = dispatcher._now()
        write_json_atomic(lifecycle_path, lifecycle_state)

    if recovered is not None:
        mark_lifecycle("merger-recovery-started")
    else:
        # The lifecycle checkpoint — with the full serialized recovery
        # context — is durable BEFORE the container runs, so a violent
        # death at any later point can resume mechanically.
        mark_lifecycle("merger-input-prepared")
        mediator = HelpRequestMediator(
            publisher=dispatcher.publisher,
            triggering_event=triggering_event,
            actor_urn=actor.actor_urn,
        )
        mediator_port = mediator.start()
        mediator_url = f"http://host.docker.internal:{mediator_port}/help"
        dispatcher.log(
            "merger-job-prepared",
            triggering_event_id=event_key,
            attempt=attempt,
            job_id=job_id,
            repository=context.repository,
            commit=context.commit,
            implementation_count=implementation_count,
        )
        try:
            result = dispatcher.runtime.run_job(
                actor,
                triggering_event,
                attempt=attempt,
                delivery=context,
                mediator_url=mediator_url,
                job_id=job_id,
                progress_callback=dispatcher._heartbeat_progress,
            )
        finally:
            mediator.stop()
    if not recovered and mediator.requests:
        dispatcher.log(
            "merger-help-requests-mediated",
            triggering_event_id=event_key,
            job_id=job_id,
            requests=mediator.requests,
        )
        cleanup_merger_input(context)
        return replace(
            result,
            outcome="agent-escalated",
            error=f"agent escalated through request_human_help: {mediator.requests[0]['summary'][:200]}",
            mediated_escalation_id=mediator.requests[0]["event_id"],
        ), None
    mark_lifecycle("merger-runtime-returned", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
    if not job_execution_succeeded(result):
        mark_lifecycle("merger-runtime-failed", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
        cleanup_merger_input(context)
        return result, None

    # Mechanical verdict validation — malformed verdicts are non-delivery
    # failures feeding the unchanged retry/escalation machinery.
    document, read_error = read_merge_verdict_artifact(context.workdir)
    if document is None:
        cleanup_merger_input(context)
        return replace(result, outcome="non-delivery", error=read_error), None
    valid, reason = validate_merge_verdict_artifact(document, expected_commit=context.commit)
    if not valid:
        cleanup_merger_input(context)
        return replace(result, outcome="non-delivery", error=f"invalid merge verdict artifact: {reason}"), None
    mark_lifecycle("merger-verdict-validated", verdict=document["verdict"])

    if document["verdict"] == "escalate-human":
        # Exactly one intervention request with the risk context — terminal.
        rationale = document["rationale"].strip()
        request = construct_event(
            type=INTERVENTION_REQUESTED,
            source=RUNTIME_SOURCE,
            actor=actor.actor_urn,
            caused_by=triggering_event,
            subject=f"merger-escalation/{implementation_event['id']}",
            data={
                "summary": "Merger risk arbitration escalates integration to a human",
                "context": (
                    f"The merger — the factory's last auditor — evaluated the verified delivery at commit {commit} "
                    f"(branch {branch}, repository {context.repository}) and judged it NOT a simple safe change. "
                    f"Both validation signals pass; the escalation is a risk-arbitration decision, not a validation failure. "
                    f"Arbiter rationale: {rationale}"
                ),
                "options": [
                    "review the pull request and merge it manually as a human decision",
                    "request changes or close the pull request",
                    "abandon this work item",
                ],
            },
        )
        mark_lifecycle("merger-escalation-publication-started")
        request, metadata, created = dispatcher.publish_intervention_event_once(request)
        log_fields = {
            "triggering_event_id": event_key,
            "job_id": job_id,
            "intervention_request_id": request["id"],
            "commit": commit,
        }
        if created:
            log_fields.update({"topic": metadata.topic, "partition": metadata.partition, "offset": metadata.offset})
        else:
            log_fields["publication"] = "deduplicated-existing-causal-intervention"
        dispatcher.log("merger-escalated-to-human", **log_fields)
        mark_lifecycle("merger-escalation-published", intervention_request_id=request["id"])
        receipt_path = result.log_path.with_suffix(".merger.json")
        receipt_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "job_id": job_id,
                    "merger": {
                        "verdict": "escalate-human",
                        "rationale": rationale,
                        "commit": commit,
                        "repository": context.repository,
                        "branch": branch,
                        "intervention_request_id": request["id"],
                        "check_state": check_report["state"],
                        "prepare_receipt": context.prepare_receipt,
                    },
                },
                ensure_ascii=True,
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        cleanup_merger_input(context)
        return result, {
            "merger_outcome": "escalated",
            "intervention_request": request,
            "reason": "arbiter-escalate-human",
        }

    # auto-merge verdict: merge-time re-verification of BOTH signals, never
    # cached. The chain correlation is re-walked from a fresh bus replay
    # and the check states are re-read live; only then does the merge run.
    try:
        rescan = dispatcher._scan_bus_events()
        redocuments = [
            getattr(item, "document", item)
            for item in rescan
            if isinstance(getattr(item, "document", item), dict)
        ]
        reverified = verify_pass_correlation(triggering_event, redocuments)
        if str(reverified["commit"]) != commit:
            raise MergerError(
                f"merge-time re-verification commit drift: {reverified['commit']} != {commit}"
            )
        # Check-state re-verification reads the pinned merge head: after a
        # clean mechanical reconciliation the head is the reconciled commit
        # whose checks were already green; the audited commit's chain
        # verification above is untouched.
        fresh_report = read_check_states(repo=repository, commit=pinned_head, secret=secret)
    except MergerError as error:
        cleanup_merger_input(context)
        return success_result(), {"merger_outcome": "noop", "reason": f"merge-time-reverification-failed: {error}"}
    except AdapterError as error:
        cleanup_merger_input(context)
        return replace(result, outcome="merge-failed", error=f"merge-time check re-read failed: {error}"), None
    if fresh_report["state"] != CHECK_STATE_PASS:
        cleanup_merger_input(context)
        dispatcher.log(
            "merge-time-reverification-not-green",
            triggering_event_id=event_key,
            check_state=fresh_report["state"],
            commit=commit,
        )
        return success_result(), {
            "merger_outcome": "recheck",
            "reason": f"merge-time-check-state-{fresh_report['state']}",
            "commit": commit,
        }

    try:
        pr = find_pr_for_merge_recovery(repo=repository, branch=branch, secret=secret)
    except AdapterError as error:
        cleanup_merger_input(context)
        return replace(result, outcome="merge-failed", error=f"pull request lookup failed: {error}"), None
    if pr is None:
        cleanup_merger_input(context)
        return replace(
            result,
            outcome="merge-failed",
            error=f"no pull request found for branch {branch}; cannot merge",
        ), None

    merge_window_path = result.log_path.with_suffix(".merge-window.json")
    merge_window = {
        "schema_version": 1,
        "job_id": job_id,
        "triggering_event_id": event_key,
        "repository": repository,
        "branch": branch,
        "commit": commit,
        "pr_number": pr.get("number"),
        "pr_state_before_merge": pr.get("state"),
        "stage": "merge-terminality-read",
        "updated_at_unix": dispatcher._now(),
    }
    write_json_atomic(merge_window_path, merge_window)
    if pr.get("state") != "open":
        if pr.get("merged") and pr.get("head_sha") == commit:
            # Kill-after-merge-before-publication recovery: the live
            # GitHub terminal state is the witness. No second mutation is
            # attempted; publication below is the only missing fact.
            merge = {
                "merged": True,
                "already_merged": True,
                "merge_commit": pr.get("merge_commit_sha"),
                "pr_number": pr.get("number"),
                "pr_url": pr.get("url"),
                "branch": branch,
                "base_ref": pr.get("base_ref"),
                "merged_head_sha": commit,
                "merge_method": "squash",
                "message": "already merged; recovered from live GitHub terminal state",
            }
            merge_window.update({"stage": "merge-already-terminal-live-github", "merge": merge, "updated_at_unix": dispatcher._now()})
            write_json_atomic(merge_window_path, merge_window)
        else:
            cleanup_merger_input(context)
            return replace(
                result,
                outcome="merge-failed",
                error=(
                    f"pull request #{pr.get('number')} for branch {branch} is not open "
                    f"(state={pr.get('state')}, merged={pr.get('merged')}); cannot merge"
                ),
            ), None
    else:
        merge_window.update({"stage": "merge-execution-started", "updated_at_unix": dispatcher._now()})
        write_json_atomic(merge_window_path, merge_window)
        try:
            merge = merge_pr(
                repo=repository,
                pr_number=int(pr["number"]),
                expected_head_sha=pinned_head,
                secret=secret,
            )
        except MergeConflictError as error:
            # MP-29 race fallback: mergeability was clean or unknown at
            # gate time, yet the actual merge API call refused with
            # conflict evidence (for example HTTP 405 with a
            # merge-conflict message). That outcome is a merge conflict,
            # not a retryable generic failure: the same unchanged merge can
            # never succeed. Route into the bounded correction loop with
            # the refusal evidence; the arbiter's verdict never authorizes
            # merging the later corrected commit.
            conflict_evidence = dict(error.evidence)
            conflict_evidence["source"] = "merge-time-refusal"
            merge_window.update(
                {
                    "stage": "merge-conflict-classified",
                    "conflict": conflict_evidence,
                    "updated_at_unix": dispatcher._now(),
                }
            )
            write_json_atomic(merge_window_path, merge_window)
            cleanup_merger_input(context)
            dispatcher.log(
                "merger-merge-conflict-classified",
                triggering_event_id=event_key,
                conflict_source=conflict_evidence["source"],
                commit=commit,
                pr_number=conflict_evidence.get("pr_number"),
                base_branch=base_branch,
                implementation_count=implementation_count,
            )
            # Before any builder involvement, attempt purely mechanical
            # reconciliation: the refusal may be pure branch aging caused by
            # sibling chains merging between arbitration and merge time.
            reconciliation_step = mechanical_reconciliation_outcome(
                evidence=conflict_evidence,
                base_branch=base_branch,
            )
            if reconciliation_step is not None and reconciliation_step[0] == "terminal":
                return reconciliation_step[1]
            if reconciliation_step is not None and reconciliation_step[0] == "proceed":
                # The mechanical merge applied cleanly and the reconciled
                # branch is pushed with green checks re-observed at the
                # reconciled commit. The merger proceeds with the same-commit
                # causal chain requirements unchanged: the merge-time
                # re-verification already passed for the audited causal chain
                # and the checks are green at the reconciled head. The pinned
                # merge integrates the reconciled head.
                pinned_head = str(reconciliation_step[1])
                merge_window.update({"stage": "merge-execution-after-mechanical-reconciliation", "reconciled_head": pinned_head, "updated_at_unix": dispatcher._now()})
                write_json_atomic(merge_window_path, merge_window)
                try:
                    merge = merge_pr(
                        repo=repository,
                        pr_number=int(pr["number"]),
                        expected_head_sha=pinned_head,
                        secret=secret,
                    )
                except MergeConflictError as retry_error:
                    retry_evidence = dict(retry_error.evidence)
                    retry_evidence["source"] = "merge-time-refusal-after-reconciliation"
                    return conflict_correction_outcome(
                        result=result,
                        findings=render_merge_conflict_findings(
                            repository=repository,
                            branch=branch,
                            base_branch=base_branch,
                            commit=commit,
                            pr_number=retry_evidence.get("pr_number"),
                            pr_head_sha=retry_evidence.get("commit"),
                            machine_mergeable=retry_evidence.get("machine_mergeable"),
                            http_status=retry_evidence.get("http_status"),
                            detail=str(retry_error),
                        ),
                        evidence=retry_evidence,
                        base_branch=base_branch,
                    )
                except AdapterError as retry_error:
                    merge_window.update({"stage": "merge-execution-failed-or-uncertain", "error": str(retry_error), "updated_at_unix": dispatcher._now()})
                    write_json_atomic(merge_window_path, merge_window)
                    return replace(result, outcome="merge-failed", error=str(retry_error)), None
                merge_window.update({"stage": "merge-execution-returned", "merge": merge, "updated_at_unix": dispatcher._now()})
                write_json_atomic(merge_window_path, merge_window)
                # fall through to the shared merge-completion publication below
                # with ``merge`` bound and the pinned head recorded.
            else:
                merge_time_receipt = reconciliation_step[2] if reconciliation_step is not None else None
                if isinstance(merge_time_receipt, dict):
                    if merge_time_receipt.get("semantic_hunks"):
                        conflict_evidence["reconciliation_semantic_hunks"] = merge_time_receipt["semantic_hunks"]
                        conflict_evidence["reconciliation_outcome"] = str(merge_time_receipt.get("outcome", ""))
                    elif merge_time_receipt.get("outcome") == "verification-failed":
                        conflict_evidence["reconciliation_outcome"] = "verification-failed"
                        conflict_evidence["reconciliation_verification_error"] = str(
                            merge_time_receipt.get("verification_error", "")
                        )[:2000]
                    elif merge_time_receipt.get("outcome") == "unresolvable":
                        conflict_evidence["reconciliation_outcome"] = "unresolvable"
                        conflict_evidence["reconciliation_detail"] = str(
                            merge_time_receipt.get("detail", "")
                        )[:1000]
                return conflict_correction_outcome(
                result=result,
                findings=render_merge_conflict_findings(
                    repository=repository,
                    branch=branch,
                    base_branch=base_branch,
                    commit=commit,
                    pr_number=conflict_evidence.get("pr_number"),
                    pr_head_sha=conflict_evidence.get("commit"),
                    machine_mergeable=conflict_evidence.get("machine_mergeable"),
                    http_status=conflict_evidence.get("http_status"),
                    detail=str(error),
                ),
                evidence=conflict_evidence,
                base_branch=base_branch,
            )
        except AdapterError as error:
            merge_window.update({"stage": "merge-execution-failed-or-uncertain", "error": str(error), "updated_at_unix": dispatcher._now()})
            write_json_atomic(merge_window_path, merge_window)
            cleanup_merger_input(context)
            return replace(result, outcome="merge-failed", error=str(error)), None
        else:
            if merge_window.get("stage") != "merge-execution-returned":
                merge_window.update({"stage": "merge-execution-returned", "merge": merge, "updated_at_unix": dispatcher._now()})
                write_json_atomic(merge_window_path, merge_window)

    merge_window.update({"stage": "merge-completion-publication-started", "updated_at_unix": dispatcher._now()})
    write_json_atomic(merge_window_path, merge_window)
    completion = construct_event(
        type=MERGE_COMPLETED,
        source=RUNTIME_SOURCE,
        actor=actor.actor_urn,
        caused_by=triggering_event,
        subject=f"merge/{event_key}",
        data={
            "repository": repository,
            "summary": (
                "Merger risk arbitration verdict auto-merge: validated squash merge of "
                f"pull request #{merge['pr_number']} ({merge['pr_url']}) from branch {branch} "
                f"at verified commit {commit} into the base branch as merge commit "
                f"{merge['merge_commit']}. Both signals re-verified at merge time: "
                "audit pass same-commit same-chain, repository validation green. "
                f"Arbiter rationale: {document['rationale'].strip()[:400]}"
            ),
            "branch": branch,
            "merge_commit": str(merge["merge_commit"] or ""),
            "commit": commit,
            "pr_number": int(merge["pr_number"]),
            "pr_url": str(merge["pr_url"] or ""),
            **(
                {
                    # Additive observability fields: present only when a
                    # mechanical reconciliation moved the integration point
                    # forward from the audited commit. Existing consumers
                    # reading ``commit`` are unaffected.
                    "merged_head_sha": pinned_head,
                    "mechanically_reconciled": True,
                }
                if pinned_head != commit
                else {}
            ),
            **(
                {"acp_session_metadata": result.acp_session_metadata}
                if result.acp_session_metadata is not None
                else {}
            ),
        },
    )
    try:
        dispatcher._publish_and_observe(completion)
    except Exception as error:
        merge_window.update({"stage": "merge-completion-publication-failed", "error": f"{type(error).__name__}: {error}", "updated_at_unix": dispatcher._now()})
        write_json_atomic(merge_window_path, merge_window)
        cleanup_merger_input(context)
        return replace(
            result,
            outcome="completion-emission-failed",
            error=f"merge executed but merge.completed publication failed: {type(error).__name__}: {error}",
        ), None
    merge_window.update({"stage": "merge-completion-published", "completion_event_id": completion["id"], "updated_at_unix": dispatcher._now()})
    write_json_atomic(merge_window_path, merge_window)
    receipt_path = result.log_path.with_suffix(".merger.json")
    receipt_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "job_id": job_id,
                "completion_event_id": completion["id"],
                "merger": {
                    "verdict": "auto-merge",
                    "rationale": document["rationale"].strip(),
                    "commit": commit,
                    "repository": repository,
                    "branch": branch,
                    "pr_number": merge["pr_number"],
                    "pr_url": merge["pr_url"],
                    "merge_commit": merge["merge_commit"],
                    "merge_method": merge["merge_method"],
                    "check_state_at_merge_time": fresh_report["state"],
                    "implementation_count": implementation_count,
                    "pitch_event_id": pitch_event["id"],
                    "prepare_receipt": context.prepare_receipt,
                    "credential_rescan": {"token_occurrences": 0, "scanned": True},
                },
            },
            ensure_ascii=True,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    dispatcher.log(
        "merge-completed",
        triggering_event_id=event_key,
        job_id=job_id,
        completion_event_id=completion["id"],
        commit=commit,
        merge_commit=merge["merge_commit"],
        pr_number=merge["pr_number"],
    )
    cleanup_merger_input(context)
    return result, {
        "merger_outcome": "merged",
        "completion": completion,
        "merge": merge,
    }

def finalize_merger_record(
    dispatcher,
    record: dict[str, Any],
    receipt: dict[str, Any],
    attempt: int,
) -> str:
    """Terminal/dispatch transitions for merger outcomes.

    The merger record itself is the correlation state representation:
    green-path merges and escalations terminate it; check-fail corrections
    TRANSFORM it into a builder correction dispatch on the same causal
    key (the audit pass event), which keeps the correction completion
    causally chained and the shared budget accounting intact; pending or
    missing validation reschedules a bounded re-verification.
    """
    _sync_dispatcher_globals(globals())

    outcome = str(receipt["merger_outcome"])
    event_id = str(record["event_id"])
    if outcome == "already-merged":
        merge_event = receipt["merge_event"]
        dispatcher.store.update_record(
            event_id,
            status="succeeded",
            last_failure=None,
            completion_event_id=merge_event["id"],
            already_integrated=True,
        )
        dispatcher.log(
            "job-succeeded",
            triggering_event_id=event_id,
            attempt=attempt,
            completion_event_id=merge_event["id"],
            merger_outcome="already-merged",
        )
        return "already-merged"
    if outcome == "merged":
        completion = receipt["completion"]
        dispatcher.store.update_record(
            event_id,
            status="succeeded",
            last_failure=None,
            completion_event_id=completion["id"],
        )
        dispatcher.log(
            "job-succeeded",
            triggering_event_id=event_id,
            attempt=attempt,
            completion_event_id=completion["id"],
            merger_outcome="merged",
        )
        return "succeeded"
    if outcome == "escalated":
        request = receipt["intervention_request"]
        dispatcher.store.update_record(
            event_id,
            status="escalated",
            last_failure=str(receipt.get("reason", "merger-escalation")),
            intervention_request_id=request["id"],
        )
        dispatcher.log(
            "job-escalated-terminal",
            triggering_event_id=event_id,
            attempt=attempt,
            intervention_request_id=request["id"],
            merger_outcome="escalated",
        )
        return "escalated"
    if outcome == "redispatch":
        # Bounded automatic re-dispatch of the original triggering event.
        # Exactly one per chain, enforced by the bus-derived counter: the
        # republished pitch is a NEW additive event whose payload carries the
        # original pitch id under the additive merge-conflict-redispatch
        # marker key. The counter is incremented after every correction
        # attempt fails in the merge-conflict class — this point is exactly
        # that: the correction budget was exhausted by failed attempts. The
        # re-dispatch re-drives the original work through the unchanged
        # ordinary builder dispatch path.
        from ai_factory_events import construct_event as _construct
        from ai_factory_runtime.merger import MERGE_CONFLICT_REDISPATCH_DATA_KEY

        pitch_event = receipt["pitch_event"]
        original_data = pitch_event.get("data", {}) if isinstance(pitch_event.get("data"), dict) else {}
        redispatch_data = dict(original_data)
        # The marker always names the ROOT pitch of the redispatch lineage,
        # never the intermediate generation: the bus-derived counter anchors
        # at the root so exactly one automatic re-dispatch exists per chain
        # ever, across generations.
        redispatch_data[MERGE_CONFLICT_REDISPATCH_DATA_KEY] = str(
            original_data.get(MERGE_CONFLICT_REDISPATCH_DATA_KEY) or pitch_event["id"]
        )
        redispatch_data["redispatch_reason"] = (
            "merge-conflict correction budget exhausted; bounded automatic re-dispatch "
            f"of the original triggering event (at most {MAX_MERGE_CONFLICT_REDISPATCHES} per chain)"
        )
        redispatch = _construct(
            type=str(pitch_event["type"]),
            source=DISPATCHER_SOURCE,
            actor=DISPATCHER_ACTOR,
            caused_by=pitch_event,
            data=redispatch_data,
        )
        try:
            dispatcher._publish_and_observe(redispatch)
        except Exception as error:
            # Publication failure is loud bus infrastructure failure, never a
            # silent drop: the record stays scheduled so the next pass retries
            # the terminal handling rather than losing the redispatch.
            dispatcher.log(
                "merger-conflict-auto-redispatch-publication-failed",
                triggering_event_id=event_id,
                error=f"{type(error).__name__}: {error}",
            )
            next_attempt = dispatcher._now() + MERGER_RECHECK_BACKOFF_SECONDS
            dispatcher.store.update_record(
                event_id,
                status="scheduled",
                next_attempt_at=next_attempt,
                last_failure=f"auto-redispatch publication failed: {type(error).__name__}: {error}",
            )
            return "redispatch-publication-failed"
        dispatcher.store.update_record(
            event_id,
            status="redispatched",
            last_failure=None,
            redispatch_event_id=redispatch["id"],
        )
        dispatcher.log(
            "merger-conflict-auto-redispatch-published",
            triggering_event_id=event_id,
            redispatch_event_id=redispatch["id"],
            original_pitch_event_id=pitch_event["id"],
        )
        return "redispatched"
    if outcome == "correction":
        correction = receipt["correction"]
        pitch_event = receipt["pitch_event"]
        # Transform this record into the builder correction dispatch: same
        # causal key (the audit pass event), so the correction completion
        # is caused by exactly the event the scan expects, and re-entry
        # after a crash folds into the same record instead of duplicating.
        moment = dispatcher._now()
        dispatcher.store.records[record_key := dispatcher.store.key_for_event({"id": event_id})].update(
            {
                "triggering_event": pitch_event,
                "correction": correction,
                "status": "scheduled",
                "attempts": 0,
                "next_attempt_at": moment,
                "last_failure": None,
                "updated_at": moment,
            }
        )
        dispatcher.store.save()
        dispatcher.log(
            "correction-dispatch-created",
            audit_event_id=event_id,
            correction_cycle=correction["cycle"],
            continuation_branch=correction["branch"],
            feedback_kind=str(correction.get("feedback_kind", "audit-reject")),
            record_event_id=record["event_id"],
        )
        return "correction-dispatched"
    if outcome == "recheck":
        rechecks = int(record.get("merger_rechecks", 0))
        if rechecks >= MERGER_MAX_RECHECKS:
            dispatcher.store.update_record(
                event_id,
                status="closed-unmerged",
                last_failure=(
                    f"validation never became mergeable within {MERGER_MAX_RECHECKS} re-verifications "
                    f"({receipt.get('reason')}); chain closed unmerged — never merged, never silent"
                ),
            )
            dispatcher.log(
                "merger-chain-closed-unmerged",
                triggering_event_id=event_id,
                rechecks=rechecks,
                reason=receipt.get("reason"),
            )
            return "closed-unmerged"
        next_attempt = dispatcher._now() + MERGER_RECHECK_BACKOFF_SECONDS
        recheck_update: dict[str, Any] = {
            "status": "scheduled",
            "next_attempt_at": next_attempt,
            "merger_rechecks": rechecks + 1,
            "last_failure": None,
        }
        reconciliation = receipt.get("reconciliation")
        if isinstance(reconciliation, dict) and reconciliation.get("head_sha"):
            # Additive dispatcher state: the reconciliation continuity record
            # the next pass restores so the pinned merge converges on the
            # reconciled head instead of re-classifying it as a foreign head.
            recheck_update["mechanical_reconciliation"] = {
                "audited_commit": str(receipt.get("audited_commit", "")),
                "reconciled_head": str(reconciliation["head_sha"]),
                "branch": str(reconciliation.get("branch", "")),
                "base_branch": str(reconciliation.get("base_branch", "")),
            }
        dispatcher.store.update_record(event_id, **recheck_update)
        dispatcher.log(
            "merger-recheck-scheduled",
            triggering_event_id=event_id,
            recheck=rechecks + 1,
            max_rechecks=MERGER_MAX_RECHECKS,
            reason=receipt.get("reason"),
            next_attempt_in_seconds=MERGER_RECHECK_BACKOFF_SECONDS,
        )
        return "recheck-scheduled"
    # noop: audit reject, correlation defect, or merge-time re-verification
    # failure — the merger never fires, the chain closes without a merge.
    dispatcher.store.update_record(
        event_id,
        status="closed-noop",
        last_failure=None,
        merger_noop_reason=str(receipt.get("reason", "noop")),
    )
    dispatcher.log(
        "merger-chain-closed-noop",
        triggering_event_id=event_id,
        reason=receipt.get("reason"),
    )
    return "closed-noop"


def _sync_dispatcher_globals(module_globals: dict) -> None:
    """Resolve verbatim-referenced globals through the dispatcher module.

    The extracted bodies historically ran as Dispatcher methods, resolving
    module globals (adapter seams, event constructors, constants, helpers)
    in ``ai_factory_runtime.dispatcher`` at call time. Copying the
    dispatcher module namespace into this module's globals at handler entry
    preserves that exact call-time semantics — including every test seam
    patching dispatcher-module attributes — without a load-time circular
    import. This is the single documented deviation from byte-identity in
    the extraction: one prologue line per outermost extracted function.
    """

    import ai_factory_runtime.dispatcher as _dispatcher

    protected = {"_sync_dispatcher_globals", "__getattr__"}
    for key, value in vars(_dispatcher).items():
        if key not in protected:
            module_globals[key] = value
