"""MP-14 git-delivery builder lifecycle handler, extracted verbatim from the dispatcher.

Pure mechanical extraction behind the common lifecycle-handler interface
(LIFECYCLE_HANDLERS): the exact method text of the historical
``Dispatcher._run_builder_lifecycle`` (itself the verbatim git-delivery body
of the pre-registry ``_run_job_lifecycle``) moved into a module-level
function taking the dispatcher as its first parameter. No behavior change:
routing parse, prepare/mount/run, credential re-scan, diff inspection, push,
PR opening, mechanical completion emission, recovery, and every failure
mapping are byte identical to the pre-extraction implementation. The single
documented deviation from byte-identity is the global-sync prologue line at
the function entry, preserving the exact pre-extraction call-time global
resolution semantics through the dispatcher module namespace (see
``_sync_dispatcher_globals``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any

    from ai_factory_runtime.catalog import ActorEntry
    from ai_factory_runtime.runtime import JobResult

def run_builder_lifecycle(
    dispatcher,
    actor: ActorEntry,
    triggering_event: dict[str, Any],
    *,
    attempt: int,
    record: dict[str, Any] | None = None,
) -> tuple[JobResult, dict[str, Any] | None]:
    """Git-delivery lifecycle wrapper: routing parse (fail closed, never
    guesses) -> prepare_workdir through the MP-11 adapter -> mount and run
    the containerized agent -> credential re-scan -> inspect_diff ->
    push_branch -> open_pr -> mechanical completion emission. Every
    failure becomes a job failure outcome flowing into the unchanged
    retry/escalation machinery.
    """
    _sync_dispatcher_globals(globals())

    correction = (record or {}).get("correction")
    event_key = str(triggering_event["id"])
    if correction is not None:
        event_key = str((record or {}).get("event_id", event_key))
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
    recovered = dispatcher._find_recoverable_git_execution(event_key=event_key, correction=correction)
    lifecycle_state: dict[str, Any]
    if recovered is not None:
        context, result, lifecycle_state, lifecycle_path = recovered
        # Recovery continues the original job identity and workdir. The
        # new dispatcher attempt is bookkeeping for the retry budget only;
        # it is not a new agent execution and consumes no agent tokens.
        job_id = result.job_id
        lifecycle_state["recovered_by_attempt"] = attempt
        lifecycle_state["recovery_prior_stage"] = lifecycle_state.get("lifecycle_stage")
        dispatcher.log(
            "git-job-post-session-recovered",
            triggering_event_id=event_key,
            attempt=attempt,
            recovered_job_id=job_id,
            lifecycle_stage=lifecycle_state.get("lifecycle_stage"),
            workdir=str(context.workdir),
        )
    else:
        try:
            context = prepare_delivery(
                actor=actor,
                triggering_event=triggering_event,
                job_id=job_id,
                workdir_root=dispatcher.config.workdir_root,
                secret=secret,
                correction=correction,
                **(
                    {"operator_guidance": (record or {}).get("operator_guidance")}
                    if correction is None and (record or {}).get("operator_guidance")
                    else {}
                ),
            )
        except RoutingBlockError as error:
            return pre_failure("routing-invalid", str(error))
        except (AdapterError, DeliveryError) as error:
            return pre_failure("prepare-failed", str(error))
        lifecycle_path = dispatcher._lifecycle_checkpoint_path(job_id)
        lifecycle_state = {
            "schema_version": 1,
            "job_id": job_id,
            "triggering_event_id": event_key,
            "attempt": attempt,
            "delivery_context": delivery_context_checkpoint(context),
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
        mark_lifecycle("delivery-recovery-started")
    else:
        mark_lifecycle("delivery-prepared")
        mediator = HelpRequestMediator(
            publisher=dispatcher.publisher,
            triggering_event=triggering_event,
            actor_urn=actor.actor_urn,
        )
        mediator_port = mediator.start()
        mediator_url = f"http://host.docker.internal:{mediator_port}/help"
        dispatcher.log(
            "git-job-prepared",
            triggering_event_id=event_key,
            attempt=attempt,
            job_id=job_id,
            repository=context.routing.target_repository,
            base_branch=context.routing.base_branch,
            delivery_branch=context.branch,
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
        if mediator.requests:
            dispatcher.log(
                "builder-help-requests-mediated",
                triggering_event_id=event_key,
                job_id=job_id,
                requests=mediator.requests,
            )
            # Escalation-terminal semantics (adjudicated MP-15 correction): a
            # job that escalates through the mediated request_human_help
            # channel is TERMINALLY escalated. The intervention fact was
            # already published host-side by the mediator; the chain halts
            # here awaiting human resolution. It is never retried as
            # non-delivery and any committed work is not delivered — the
            # escalation supersedes, because the agent itself declared the
            # work blocked or the pitch impossible.
            mark_lifecycle("agent-escalated-terminal")
            cleanup_delivery(context)
            return replace(
                result,
                outcome="agent-escalated",
                error=f"agent escalated through request_human_help: {mediator.requests[0]['summary'][:200]}",
                mediated_escalation_id=mediator.requests[0]["event_id"],
            ), None
        mark_lifecycle("agent-runtime-returned", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
    if not job_execution_succeeded(result):
        mark_lifecycle("agent-runtime-failed", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
        cleanup_delivery(context)
        return result, None
    try:
        receipt = finalize_delivery(context, secret=secret, checkpoint=mark_lifecycle)
    except NonDeliveryError as error:
        mark_lifecycle("delivery-non-delivery", error=str(error))
        cleanup_delivery(context)
        return replace(result, outcome="non-delivery", error=str(error)), None
    except PolicyViolationError as error:
        mark_lifecycle("delivery-policy-violation", error=str(error))
        cleanup_delivery(context)
        return replace(result, outcome="policy-violation", error=str(error)), None
    except (AdapterError, DeliveryError) as error:
        mark_lifecycle("delivery-failed", error=str(error))
        cleanup_delivery(context)
        return replace(result, outcome="delivery-failed", error=str(error)), None

    # Correction-cycle completions are caused by the rejecting audit fact
    # (the re-dispatch lineage), keeping correction cycles causally
    # chained and auditable in the projection; initial builds remain
    # caused by the pitch.
    completion_cause = context.causation_event if context.causation_event is not None else triggering_event
    completion = construct_event(
        type=IMPLEMENTATION_COMPLETED,
        source=RUNTIME_SOURCE,
        actor=actor.actor_urn,
        caused_by=completion_cause,
        subject=f"implementation/{event_key}",
        data={
            "outcome": "completed",
            "summary": (
                "Mechanical delivery verified: agent-authored commits pushed to "
                f"{receipt['repository']} branch {receipt['branch']} at commit "
                f"{receipt['head_sha']}; pull request #{receipt['pull_request']['pr_number']} "
                f"open at {receipt['pull_request']['pr_url']} "
                f"(already_existed={receipt['pull_request']['already_existed']})."
            ),
            "repository": receipt["repository"],
            "branch": receipt["branch"],
            "commit": receipt["head_sha"],
            **(
                {"acp_session_metadata": result.acp_session_metadata}
                if result.acp_session_metadata is not None
                else {}
            ),
        },
    )
    mark_lifecycle("implementation-completion-publication-started", completion_event_id=completion["id"])
    try:
        dispatcher._publish_and_observe(completion)
    except Exception as error:
        mark_lifecycle("implementation-completion-publication-failed", error=f"{type(error).__name__}: {error}")
        cleanup_delivery(context)
        return replace(
            result,
            outcome="completion-emission-failed",
            error=f"delivery succeeded but completion fact publication failed: {type(error).__name__}: {error}",
        ), None
    mark_lifecycle("implementation-completion-published", completion_event_id=completion["id"])
    receipt_path = result.log_path.with_suffix(".delivery.json")
    receipt_document = {
        "schema_version": 1,
        "job_id": job_id,
        "completion_event_id": completion["id"],
        "delivery": receipt,
    }
    receipt_path.write_text(
        json.dumps(receipt_document, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    dispatcher.log(
        "git-delivery-completed",
        triggering_event_id=event_key,
        attempt=attempt,
        job_id=job_id,
        completion_event_id=completion["id"],
        branch=receipt["branch"],
        head_sha=receipt["head_sha"],
        pr_number=receipt["pull_request"]["pr_number"],
        pr_url=receipt["pull_request"]["pr_url"],
    )
    cleanup_delivery(context)
    mark_lifecycle("delivery-workdir-cleaned")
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
