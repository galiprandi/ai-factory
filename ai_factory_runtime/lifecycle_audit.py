"""MP-15 audit lifecycle handler, extracted verbatim from the dispatcher.

Pure mechanical extraction behind the common lifecycle-handler interface
(LIFECYCLE_HANDLERS): the exact method text of the historical
``Dispatcher._run_audit_lifecycle`` moved into a module-level function
taking the dispatcher as its first parameter. No behavior change: causal
pitch lookup, audit input acquisition, mechanical verdict validation,
emission, correction-dispatch, and every failure mapping are byte identical
to the pre-extraction implementation. The single documented deviation from
byte-identity is the global-sync prologue line at the function entry,
preserving the exact pre-extraction call-time global resolution semantics
through the dispatcher module namespace (see ``_sync_dispatcher_globals``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any

    from ai_factory_runtime.catalog import ActorEntry
    from ai_factory_runtime.runtime import JobResult

def run_audit_lifecycle(
    dispatcher,
    actor: ActorEntry,
    triggering_event: dict[str, Any],
    *,
    attempt: int,
) -> tuple[JobResult, dict[str, Any] | None]:
    """MP-15 audit lifecycle: causal lookup -> input acquisition -> agent
    judgment -> mechanical verdict validation -> audit.completed emission.

    The audit input is exactly what the pitch demands: the pitch text
    causally upstream of the implementation.completed being audited, the
    delivered diff, and the repository state at the audited commit — all
    acquired through the adapter's credentialed boundary into a
    credential-free workdir. Invalid or absent verdict artifacts are
    non-delivery failures flowing into the unchanged retry machinery.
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

    try:
        secret = load_pat_secret()
    except SecretUnavailableError as error:
        return pre_failure("secret-unavailable", str(error))

    # Causal chain lookup: the pitch text must be exactly the one causally
    # upstream of the implementation being audited — never a stale or
    # wrong pitch. Broken chains fail closed before any container runs.
    try:
        scanned = dispatcher._scan_bus_events()
        documents = [
            getattr(item, "document", item)
            for item in scanned
            if isinstance(getattr(item, "document", item), dict)
        ]
        chain = resolve_implementation_chain(triggering_event, documents)
    except AuditError as error:
        return pre_failure("audit-input-unavailable", str(error))
    except Exception as error:
        return pre_failure("audit-input-unavailable", f"chain resolution failed: {type(error).__name__}: {error}")

    # MP-21 audit correction — checkpoint-first post-capture recovery. If
    # a prior dispatcher incarnation died after the auditor's ACP session
    # result was captured but before registration/publication completed,
    # the durable checkpoints plus the retained workdir verdict artifact
    # authorize resuming only the mechanical steps. The stochastic agent
    # is never re-executed for already-captured work.
    recovered = dispatcher._find_recoverable_session_execution(
        event_key=event_key,
        lifecycle_kind="audit",
        context_loader=audit_context_from_checkpoint,
        verdict_filename=VERDICT_FILENAME,
    )
    lifecycle_state: dict[str, Any]
    if recovered is not None:
        context, result, lifecycle_state, lifecycle_path = recovered
        job_id = result.job_id
        lifecycle_state["recovered_by_attempt"] = attempt
        lifecycle_state["recovery_prior_stage"] = lifecycle_state.get("lifecycle_stage")
        dispatcher.log(
            "audit-job-post-session-recovered",
            triggering_event_id=event_key,
            attempt=attempt,
            recovered_job_id=job_id,
            lifecycle_stage=lifecycle_state.get("lifecycle_stage"),
            workdir=str(context.workdir),
        )
    else:
        try:
            context = prepare_audit_input(
                triggering_event=triggering_event,
                pitch_event=chain["pitch_event"],
                implementation_count=int(chain["implementation_count"]),
                job_id=job_id,
                workdir_root=dispatcher.config.workdir_root,
                secret=secret,
            )
        except RoutingBlockError as error:
            return pre_failure("routing-invalid", str(error))
        except (AdapterError, AuditError, DeliveryError) as error:
            return pre_failure("prepare-failed", str(error))
        lifecycle_path = dispatcher._lifecycle_checkpoint_path(job_id)
        lifecycle_state = {
            "schema_version": 1,
            "lifecycle_kind": "audit",
            "job_id": job_id,
            "triggering_event_id": event_key,
            "attempt": attempt,
            "session_context": audit_context_checkpoint(context),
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
        mark_lifecycle("audit-recovery-started")
    else:
        # The lifecycle checkpoint — with the full serialized recovery
        # context — is durable BEFORE the container runs. A violent death
        # at any later point can therefore resume mechanically.
        mark_lifecycle("audit-input-prepared")
        mediator = HelpRequestMediator(
            publisher=dispatcher.publisher,
            triggering_event=triggering_event,
            actor_urn=actor.actor_urn,
        )
        mediator_port = mediator.start()
        mediator_url = f"http://host.docker.internal:{mediator_port}/help"
        dispatcher.log(
            "audit-job-prepared",
            triggering_event_id=event_key,
            attempt=attempt,
            job_id=job_id,
            repository=context.repository,
            audited_commit=context.commit,
            implementation_count=context.implementation_count,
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
            "auditor-help-requests-mediated",
            triggering_event_id=event_key,
            job_id=job_id,
            requests=mediator.requests,
        )
        # Escalation-terminal semantics — identical to the builder path:
        # a mediated request_human_help escalation terminates the chain
        # awaiting human resolution; never retried as non-delivery.
        cleanup_audit_input(context)
        return replace(
            result,
            outcome="agent-escalated",
            error=f"agent escalated through request_human_help: {mediator.requests[0]['summary'][:200]}",
            mediated_escalation_id=mediator.requests[0]["event_id"],
        ), None
    mark_lifecycle("audit-runtime-returned", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
    if not job_execution_succeeded(result):
        mark_lifecycle("audit-runtime-failed", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
        cleanup_audit_input(context)
        return result, None

    # Mechanical verdict validation: schema-conformant, non-empty,
    # causally bound. Invalid or absent verdicts are non-delivery
    # failures; nothing is emitted for them.
    document, read_error = read_verdict_artifact(context.workdir)
    if document is None:
        cleanup_audit_input(context)
        return replace(result, outcome="non-delivery", error=read_error), None
    valid, reason = validate_verdict_artifact(document, expected_commit=context.commit)
    if not valid:
        cleanup_audit_input(context)
        return replace(result, outcome="non-delivery", error=f"invalid verdict artifact: {reason}"), None
    mark_lifecycle("audit-verdict-validated", verdict=document["verdict"])

    completion = construct_event(
        type=AUDIT_COMPLETED,
        source=RUNTIME_SOURCE,
        actor=actor.actor_urn,
        caused_by=triggering_event,
        subject=f"audit/{event_key}",
        data={
            "verdict": document["verdict"],
            "findings": document["findings"].strip(),
            "commit": context.commit,
            **(
                {"acp_session_metadata": result.acp_session_metadata}
                if result.acp_session_metadata is not None
                else {}
            ),
        },
    )
    mark_lifecycle("audit-completion-publication-started", completion_event_id=completion["id"])
    try:
        dispatcher._publish_and_observe(completion)
    except Exception as error:
        mark_lifecycle("audit-completion-publication-failed", error=f"{type(error).__name__}: {error}")
        cleanup_audit_input(context)
        return replace(
            result,
            outcome="completion-emission-failed",
            error=f"verdict validated but audit.completed publication failed: {type(error).__name__}: {error}",
        ), None
    mark_lifecycle("audit-completion-published", completion_event_id=completion["id"])
    receipt_path = result.log_path.with_suffix(".audit.json")
    receipt_document = {
        "schema_version": 1,
        "job_id": job_id,
        "completion_event_id": completion["id"],
        "audit": {
            "repository": context.repository,
            "branch": context.branch,
            "commit": context.commit,
            "base_branch": context.base_branch,
            "verdict": document["verdict"],
            "implementation_count": context.implementation_count,
            "pitch_event_id": chain["pitch_event"]["id"],
            "prepare_receipt": context.prepare_receipt,
            "credential_rescan": {"token_occurrences": 0, "scanned": True},
        },
    }
    receipt_path.write_text(
        json.dumps(receipt_document, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    dispatcher.log(
        "audit-completed",
        triggering_event_id=event_key,
        attempt=attempt,
        job_id=job_id,
        completion_event_id=completion["id"],
        verdict=document["verdict"],
        audited_commit=context.commit,
    )
    receipt = {
        "audit_event": completion,
        "verdict": document["verdict"],
        "pitch_event": chain["pitch_event"],
        "implementation_count": context.implementation_count,
    }
    cleanup_audit_input(context)
    return result, receipt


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
