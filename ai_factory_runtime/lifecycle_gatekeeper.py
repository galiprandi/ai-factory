"""MP-25 gatekeeper intake lifecycle handler, extracted verbatim from the dispatcher.

Pure mechanical extraction behind the common lifecycle-handler interface
(LIFECYCLE_HANDLERS): the exact method text of the historical
``Dispatcher._run_gatekeeper_lifecycle``, ``_write_gatekeeper_success_result``
and ``_publish_gatekeeper_completion`` moved into module-level functions
taking the dispatcher as their first parameter. No behavior change:
mechanical checks, semantic verdict validation, emission and every failure
mapping are byte identical to the pre-extraction implementation. The single
documented deviation from byte-identity is the global-sync prologue line at
each outermost function entry, preserving the exact pre-extraction
call-time global resolution semantics through the dispatcher module
namespace (see ``_sync_dispatcher_globals``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any, Callable

    from ai_factory_runtime.catalog import ActorEntry
    from ai_factory_runtime.runtime import JobResult

def run_gatekeeper_lifecycle(
    dispatcher,
    actor: ActorEntry,
    triggering_event: dict[str, Any],
    *,
    attempt: int,
) -> tuple[JobResult, dict[str, Any] | None]:
    """MP-25 intake lifecycle: mechanical checks -> repo-grounded semantic judgment.

    Objective mechanical hard failures complete without spending LLM tokens;
    everything mechanical cannot decide goes to the standard ephemeral ACP
    actor runtime. Positive/negative/uncertain verdict artifacts are
    mechanically validated before fact emission. Uncertainty is never
    coin-flipped: it becomes a human intervention in the post-completion
    choreography.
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

    # Bus reality is the causal witness for verdict publication. A
    # producer acknowledgment timeout is explicitly ambiguous: the verdict
    # may already have reached the bus even though the publish call failed.
    # Reconcile that reality before any repeated preparation/agent work.
    # This check runs on every gatekeeper execution, not only dispatcher
    # startup, because completion-emission-failed retries otherwise re-enter
    # here directly from persisted scheduling state. Reconciliation must
    # select the EFFECTIVE verdict, not merely the first one: positive and
    # negative verdicts are terminal judgments, but an uncertain verdict
    # whose intervention a human resolved with re-dispatch approval is
    # superseded — the resolution explicitly ordered a fresh execution and
    # folding the old judgment back in would make that resolution
    # impossible to execute.
    try:
        existing_completion, generation_boundary = dispatcher.scan_gatekeeper_terminality(actor, causation_id=event_key)
    except Exception as error:
        return pre_failure(
            "completion-reconciliation-failed",
            f"cannot verify whether an intake verdict already reached the bus; refusing duplicate-risk execution: {type(error).__name__}: {error}",
        )
    if existing_completion is not None:
        finished = dispatcher._now()
        dispatcher.config.job_log_root.mkdir(parents=True, exist_ok=True)
        log_path = dispatcher.config.job_log_root / f"{job_id}.json"
        write_json_atomic(
            log_path,
            {
                "schema_version": 1,
                "job_id": job_id,
                "outcome": "exited",
                "exit_code": 0,
                "error": None,
                "actor_catalog_identity": actor.catalog_identity,
                "actor_identity": actor.actor_urn,
                "triggering_event_id": event_key,
                "attempt": attempt,
                "lifecycle_stage": "gatekeeper-bus-reconciled-existing-verdict",
                "reconciled_completion_event_id": existing_completion["id"],
                "usage_accounting": {
                    "measurement_rule": "existing bus verdict reconciled before retry; no agent session executed in this attempt",
                    "token_measurement": {"basis": "marginal-attempt", "total_tokens": 0, "input_tokens": 0, "output_tokens": 0},
                },
            },
        )
        dispatcher.log(
            "gatekeeper-existing-verdict-reconciled-before-retry",
            triggering_event_id=event_key,
            attempt=attempt,
            completion_event_id=existing_completion["id"],
            verdict=existing_completion.get("data", {}).get("verdict"),
        )
        return JobResult(
            job_id=job_id,
            outcome="exited",
            exit_code=0,
            error=None,
            log_path=log_path,
            started_at=started,
            finished_at=finished,
            session_completed=False,
        ), {
            "verdict_event": existing_completion,
            "verdict": existing_completion.get("data", {}).get("verdict"),
            "bus_reconciled": True,
        }

    try:
        secret = load_pat_secret()
    except SecretUnavailableError as error:
        return pre_failure("secret-unavailable", str(error))

    recovered = dispatcher._find_recoverable_session_execution(
        event_key=event_key,
        lifecycle_kind="gatekeeper",
        context_loader=gatekeeper_context_from_checkpoint,
        verdict_filename=GATEKEEPER_VERDICT_FILENAME,
        required_generation_boundary=generation_boundary,
    )
    lifecycle_state: dict[str, Any]
    if recovered is not None:
        context, result, lifecycle_state, lifecycle_path = recovered
        job_id = result.job_id
        lifecycle_state["recovered_by_attempt"] = attempt
        lifecycle_state["recovery_prior_stage"] = lifecycle_state.get("lifecycle_stage")
        dispatcher.log(
            "gatekeeper-job-post-session-recovered",
            triggering_event_id=event_key,
            attempt=attempt,
            recovered_job_id=job_id,
            lifecycle_stage=lifecycle_state.get("lifecycle_stage"),
            workdir=str(context.workdir),
        )
    else:
        try:
            context = prepare_gatekeeper_input(
                triggering_event=triggering_event,
                job_id=job_id,
                workdir_root=dispatcher.config.workdir_root,
                secret=secret,
            )
        except (AdapterError, DeliveryError, GatekeeperError) as error:
            return pre_failure("prepare-failed", str(error))
        lifecycle_path = dispatcher._lifecycle_checkpoint_path(job_id)
        lifecycle_state = {
            "schema_version": 1,
            "lifecycle_kind": "gatekeeper",
            "job_id": job_id,
            "triggering_event_id": event_key,
            "attempt": attempt,
            "generation_boundary_event_id": generation_boundary,
            "session_context": gatekeeper_context_checkpoint(context),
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
        mark_lifecycle("gatekeeper-recovery-started")
    else:
        mark_lifecycle("gatekeeper-input-prepared", mechanical_hard_failure_count=len(context.mechanical_report["hard_failures"]))

        # Layered economy: objective failures are complete verdicts by
        # themselves. No agent container is launched and no semantic tokens
        # are spent when repository/routing reality already decides.
        if context.mechanical_report["hard_failures"]:
            result = dispatcher._write_gatekeeper_success_result(
                job_id=job_id,
                actor=actor,
                event_key=event_key,
                attempt=attempt,
                started=started,
                lifecycle_stage="gatekeeper-mechanical-verdict",
            )
            verdict_document = {
                "verdict": "not-buildable",
                "summary": "Deterministic intake verification found objective contradictions with executable factory or repository reality; no semantic agent session was needed.",
                "feedback": feedback_for_hard_failures(context.mechanical_report),
                "reviewed_submission_id": event_key,
                "base_commit": context.base_commit,
            }
            valid, reason = validate_gatekeeper_verdict_artifact(
                verdict_document,
                expected_submission_id=event_key,
                expected_base_commit=context.base_commit,
            )
            if not valid:
                cleanup_gatekeeper_input(context)
                return replace(result, outcome="non-delivery", error=f"internally generated mechanical verdict invalid: {reason}"), None
            mark_lifecycle("gatekeeper-mechanical-verdict-validated")
            try:
                completion = dispatcher._publish_gatekeeper_completion(
                    actor=actor,
                    triggering_event=triggering_event,
                    verdict_document=verdict_document,
                    context=context,
                    result=result,
                    mark_lifecycle=mark_lifecycle,
                )
            except Exception as error:
                mark_lifecycle("intake-verdict-publication-failed", error=f"{type(error).__name__}: {error}")
                cleanup_gatekeeper_input(context)
                return replace(
                    result,
                    outcome="completion-emission-failed",
                    error=f"mechanical verdict validated but intake verdict publication failed: {type(error).__name__}: {error}",
                ), None
            receipt_path = result.log_path.with_suffix(".gatekeeper.json")
            receipt_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "job_id": job_id,
                        "completion_event_id": completion["id"],
                        "gatekeeper": {
                            "repository": context.repository,
                            "base_branch": context.base_branch,
                            "base_commit": context.base_commit,
                            "verdict": verdict_document["verdict"],
                            "mechanical_only": True,
                            "agent_tokens": 0,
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
            dispatcher.log(
                "gatekeeper-mechanical-verdict-completed",
                triggering_event_id=event_key,
                attempt=attempt,
                job_id=job_id,
                completion_event_id=completion["id"],
                hard_failures=context.mechanical_report["hard_failures"],
            )
            cleanup_gatekeeper_input(context)
            mark_lifecycle("gatekeeper-workdir-cleaned")
            return result, {"verdict_event": completion, "verdict": verdict_document["verdict"], "mechanical_only": True}

        mediator = HelpRequestMediator(
            publisher=dispatcher.publisher,
            triggering_event=triggering_event,
            actor_urn=actor.actor_urn,
        )
        mediator_port = mediator.start()
        mediator_url = f"http://host.docker.internal:{mediator_port}/help"
        dispatcher.log(
            "gatekeeper-job-prepared",
            triggering_event_id=event_key,
            attempt=attempt,
            job_id=job_id,
            repository=context.repository,
            base_branch=context.base_branch,
            base_commit=context.base_commit,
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
            "gatekeeper-help-requests-mediated",
            triggering_event_id=event_key,
            job_id=job_id,
            requests=mediator.requests,
        )
        cleanup_gatekeeper_input(context)
        return replace(
            result,
            outcome="agent-escalated",
            error=f"agent escalated through request_human_help: {mediator.requests[0]['summary'][:200]}",
            mediated_escalation_id=mediator.requests[0]["event_id"],
        ), None
    mark_lifecycle("gatekeeper-runtime-returned", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
    if not job_execution_succeeded(result):
        mark_lifecycle("gatekeeper-runtime-failed", runtime_outcome=result.outcome, runtime_exit_code=result.exit_code)
        cleanup_gatekeeper_input(context)
        return result, None

    document, read_error = read_gatekeeper_verdict_artifact(context.workdir)
    if document is None:
        cleanup_gatekeeper_input(context)
        return replace(result, outcome="non-delivery", error=read_error), None
    valid, reason = validate_gatekeeper_verdict_artifact(
        document,
        expected_submission_id=event_key,
        expected_base_commit=context.base_commit,
    )
    if not valid:
        cleanup_gatekeeper_input(context)
        return replace(result, outcome="non-delivery", error=f"invalid verdict artifact: {reason}"), None
    mark_lifecycle("gatekeeper-verdict-validated", verdict=document["verdict"])
    try:
        completion = dispatcher._publish_gatekeeper_completion(
            actor=actor,
            triggering_event=triggering_event,
            verdict_document=document,
            context=context,
            result=result,
            mark_lifecycle=mark_lifecycle,
        )
    except Exception as error:
        mark_lifecycle("intake-verdict-publication-failed", error=f"{type(error).__name__}: {error}")
        cleanup_gatekeeper_input(context)
        return replace(
            result,
            outcome="completion-emission-failed",
            error=f"verdict validated but intake verdict publication failed: {type(error).__name__}: {error}",
        ), None
    receipt_path = result.log_path.with_suffix(".gatekeeper.json")
    receipt_document = {
        "schema_version": 1,
        "job_id": job_id,
        "completion_event_id": completion["id"],
        "gatekeeper": {
            "repository": context.repository,
            "base_branch": context.base_branch,
            "base_commit": context.base_commit,
            "verdict": document["verdict"],
            "mechanical_only": False,
            "prepare_receipt": context.prepare_receipt,
            "credential_rescan": {"token_occurrences": 0, "scanned": True},
        },
    }
    receipt_path.write_text(
        json.dumps(receipt_document, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    dispatcher.log(
        "gatekeeper-completed",
        triggering_event_id=event_key,
        attempt=attempt,
        job_id=job_id,
        completion_event_id=completion["id"],
        verdict=document["verdict"],
        base_commit=context.base_commit,
    )
    cleanup_gatekeeper_input(context)
    mark_lifecycle("gatekeeper-workdir-cleaned")
    return result, {"verdict_event": completion, "verdict": document["verdict"], "mechanical_only": False}

def write_gatekeeper_success_result(
    dispatcher,
    *,
    job_id: str,
    actor: ActorEntry,
    event_key: str,
    attempt: int,
    started: float,
    lifecycle_stage: str,
) -> JobResult:
    """Create the standard successful job record for deterministic no-LLM verdicts."""
    _sync_dispatcher_globals(globals())

    finished = dispatcher._now()
    dispatcher.config.job_log_root.mkdir(parents=True, exist_ok=True)
    log_path = dispatcher.config.job_log_root / f"{job_id}.json"
    write_json_atomic(
        log_path,
        {
            "schema_version": 1,
            "job_id": job_id,
            "outcome": "exited",
            "exit_code": 0,
            "error": None,
            "actor_catalog_identity": actor.catalog_identity,
            "actor_identity": actor.actor_urn,
            "triggering_event_id": event_key,
            "attempt": attempt,
            "lifecycle_stage": lifecycle_stage,
            "usage_accounting": {
                "measurement_rule": "deterministic mechanical verdict; no agent session executed",
                "token_measurement": {"basis": "not-applicable", "total_tokens": 0, "input_tokens": 0, "output_tokens": 0},
            },
        },
    )
    return JobResult(
        job_id=job_id,
        outcome="exited",
        exit_code=0,
        error=None,
        log_path=log_path,
        started_at=started,
        finished_at=finished,
        session_completed=False,
    )

def publish_gatekeeper_completion(
    dispatcher,
    *,
    actor: ActorEntry,
    triggering_event: dict[str, Any],
    verdict_document: dict[str, Any],
    context: Any,
    result: JobResult,
    mark_lifecycle: Callable[..., None],
) -> dict[str, Any]:
    """Validate-shape and publish exactly one machine-actionable intake verdict fact."""
    _sync_dispatcher_globals(globals())

    event_key = str(triggering_event["id"])
    data = triggering_event.get("data", {})
    completion = construct_event(
        type=INTAKE_VERDICT_RECORDED,
        source=RUNTIME_SOURCE,
        actor=actor.actor_urn,
        caused_by=triggering_event,
        subject=f"intake-verdict/{event_key}",
        data={
            "verdict": verdict_document["verdict"],
            "summary": verdict_document["summary"].strip(),
            "feedback": verdict_document["feedback"],
            "mechanical_checks": context.mechanical_report,
            "submission_title": str(data.get("title", "work submission")),
            "target_repository": context.repository,
            "base_branch": context.base_branch,
            "base_commit": context.base_commit,
            **(
                {"acp_session_metadata": result.acp_session_metadata}
                if result.acp_session_metadata is not None
                else {}
            ),
        },
    )
    mark_lifecycle("intake-verdict-publication-started", completion_event_id=completion["id"])
    dispatcher._publish_and_observe(completion)
    mark_lifecycle("intake-verdict-published", completion_event_id=completion["id"])
    return completion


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
