"""Deterministic event-driven Reactor: dependency-aware work release.

The Reactor is persistent mechanical control-plane infrastructure. It is
implemented as a deliberately general deterministic automation core —
declarative trigger types and typed actions are first-class internal
abstractions — while the MP-28 public surface exposes only dependency-release
rules. No LLM, stochastic judgment, semantic interpretation, or arbitrary
external side effect exists here.

Kafka remains historical truth. Local state is a rebuildable cache of bus
facts. Every release decision is scan-then-publish against the currently
visible bus; because scan-then-publish is not atomic across independent
processes, exactly one Reactor instance may run against a given topic.

MP-28 dependency semantics are exactly:

- dependencies are registration event IDs;
- a dependency is satisfied only by terminal merge completion of the work
  rooted in that registration;
- multiple dependencies use ``all_of`` semantics;
- registrations published before the dependency merge are born satisfied when
  the merge already exists in bus order;
- eternal holds are legal, visible states.
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from confluent_kafka import Consumer, KafkaError, TopicPartition

from ai_factory_events import Contract, EventPublisher, construct_event, validate_event
from ai_factory_events.cancellation import (
    CANCELLATION_APPLIED_TYPE,
    CANCELLATION_REQUESTED_TYPE,
    collect_cancellations,
)
from ai_factory_events.consumption import replay_events
from ai_factory_events.errors import EventPublishError, EventValidationError
from ai_factory_events.publishing import FACTORY_EVENTS_TOPIC, SMOKE_TOPIC
from ai_factory_runtime.concurrency_policy import repository_limit

INTAKE_SUBMITTED = "ai_factory.intake.submitted.v1"
INTERVENTION_REQUESTED_TYPE = "ai_factory.human_intervention.requested.v1"
HEARTBEAT_EVENT_TYPE = "ai_factory.liveness.heartbeat.v1"
REACTOR_HEARTBEAT_SUBJECT = "liveness/reactor"
#: Heartbeat cadence. Best-effort by design: heartbeat emission failure must
#: never kill the reactor, exactly like the dispatcher heartbeat contract —
#: its purpose is making reactor silence observable, not gating work.
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30.0
REACTOR_WORK_REGISTERED = "ai_factory.reactor.work_registered.v1"
REACTOR_REGISTRATION_ACCEPTED = "ai_factory.reactor.registration_accepted.v1"
REACTOR_REGISTRATION_REJECTED = "ai_factory.reactor.registration_rejected.v1"
REACTOR_WORK_RELEASED = "ai_factory.reactor.work_released.v1"
MERGE_COMPLETED_V1 = "ai_factory.merge.completed.v1"
MERGE_COMPLETED_V2 = "ai_factory.merge.completed.v2"
MERGE_COMPLETED_TYPES = frozenset({MERGE_COMPLETED_V1, MERGE_COMPLETED_V2})
PITCH_APPROVED = "ai_factory.pitch.approved.v1"
IMPLEMENTATION_COMPLETED_TYPES = frozenset(
    {"ai_factory.implementation.completed.v1", "ai_factory.implementation.completed.v2"}
)
AUDIT_COMPLETED_TYPES = frozenset(
    {"ai_factory.audit.completed.v1", "ai_factory.audit.completed.v2"}
)
REACTOR_FACT_TYPES = frozenset(
    {
        REACTOR_REGISTRATION_ACCEPTED,
        REACTOR_REGISTRATION_REJECTED,
        REACTOR_WORK_RELEASED,
    }
)
ALLOWED_REACTOR_TOPICS = frozenset({FACTORY_EVENTS_TOPIC, SMOKE_TOPIC})

REACTOR_SOURCE = "urn:ai-factory:producer:reactor"
REACTOR_ACTOR = "urn:ai-factory:actor:reactor"
DEPENDENCY_SEMANTICS = "all_of_terminal_merge"
TRIGGER_TERMINAL_MERGE = "terminal_merge_completed"
ACTION_PUBLISH_INTAKE_SUBMISSION = "publish_intake_submission"

UUID_TEXT_PATTERN = (
    "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    "[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class ReactorError(RuntimeError):
    """Visible Reactor failure. Operation fails closed rather than pretending health."""


@dataclass(frozen=True)
class TriggerSpec:
    """Declarative trigger specification for the deterministic automation core.

    MP-28 supports exactly one trigger type: terminal merge completion of the
    work rooted in a referenced registration. The type field is deliberately
    explicit so future trigger types extend rather than rewrite the core.
    """

    trigger_type: str
    dependency_work_id: str


@dataclass(frozen=True)
class ActionSpec:
    """Typed action specification for the deterministic automation core.

    MP-28 exposes exactly one action: publication of the registered work as a
    contract-valid ``intake.submitted`` fact. Payload fields are copied
    mechanically from the registration; no arbitrary event emission exists.
    """

    action_type: str


@dataclass(frozen=True)
class AutomationRule:
    """One deterministic conjunctive automation rule.

    A rule fires only when every declarative trigger is satisfied. Rules are
    data, not dependency-release-shaped control flow: validation, projection,
    and release evaluation are written against this abstraction.
    """

    registration_id: str
    triggers: tuple[TriggerSpec, ...]
    action: ActionSpec


@dataclass(frozen=True)
class RegistrationEvaluation:
    """Validation outcome for one registration before it joins local state."""

    accepted: bool
    rejection_reason: str | None
    detail: str | None
    invalid_dependency_ids: tuple[str, ...]
    rule: AutomationRule | None


@dataclass(frozen=True)
class RegistrationState:
    """Rebuildable projection row for one bus-visible registration."""

    registration: dict[str, Any]
    evaluation: RegistrationEvaluation
    accepted_event: dict[str, Any] | None = None
    rejected_event: dict[str, Any] | None = None
    release_event: dict[str, Any] | None = None
    satisfied_triggers: frozenset[str] = frozenset()
    satisfying_trigger_events: tuple[str, ...] = ()
    cancellation_event: dict[str, Any] | None = None
    chain_terminal: bool = False
    chain_terminal_evidence: str | None = None

    @property
    def registration_id(self) -> str:
        return str(self.registration["id"])

    @property
    def cancelled(self) -> bool:
        return self.cancellation_event is not None

    @property
    def status(self) -> str:
        if self.rejected_event is not None or not self.evaluation.accepted:
            return "rejected"
        if self.release_event is not None:
            if self.chain_terminal:
                return "terminal"
            return "released"
        if self.cancellation_event is not None:
            return "cancelled"
        if self.accepted_event is not None or self.evaluation.accepted:
            return "held"
        return "seen"


@dataclass(frozen=True)
class ReleasePlan:
    """Deterministic release work selected from one bus projection."""

    state: RegistrationState
    satisfying_trigger_event_ids: tuple[str, ...]


def normalize_event_id(value: Any) -> str:
    """Normalize UUID text for comparison, failing closed on malformed input."""

    if not isinstance(value, str):
        raise ValueError("event id must be a UUID string")
    return str(uuid.UUID(value))


def _is_uuid(value: Any) -> bool:
    try:
        normalize_event_id(value)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def same_event_id(left: Any, right: Any) -> bool:
    try:
        return normalize_event_id(left) == normalize_event_id(right)
    except (ValueError, TypeError, AttributeError):
        return False


def dependency_ids(payload: dict[str, Any]) -> tuple[str, ...]:
    """Strictly typed dependency IDs from an already contract-valid payload."""

    values = payload.get("dependencies", [])
    if not isinstance(values, list):
        return ()
    return tuple(value for value in values if isinstance(value, str))


def validate_registration_rule(registration: dict[str, Any]) -> RegistrationEvaluation:
    """Evaluate one registration as a declarative conjunctive rule.

    This pure boundary validates only what can be decided without visibility
    ordering context: strict dependency ID shape is already enforced by the
    contract; here self-dependencies are rejected, duplicate references are
    removed deterministically, and every dependency becomes a typed
    terminal-merge trigger. Unknown-reference and cycle validation need the
    ordered registration set and are performed by ``validate_rule_visibility``.
    """

    registration_id = registration.get("id")
    payload = registration.get("data") if isinstance(registration.get("data"), dict) else {}
    raw_dependencies = dependency_ids(payload)
    normalized: list[str] = []
    malformed: list[str] = []
    self_references: list[str] = []
    for dependency in raw_dependencies:
        try:
            canonical = normalize_event_id(dependency)
        except (ValueError, TypeError, AttributeError):
            malformed.append(dependency)
            continue
        if registration_id is not None and same_event_id(canonical, str(registration_id)):
            self_references.append(canonical)
            continue
        if canonical not in normalized:
            normalized.append(canonical)
    invalid = tuple(malformed + self_references)
    if invalid:
        reason = "self-dependency" if self_references else "unknown-dependency"
        detail = (
            "registration declares itself as a dependency"
            if self_references
            else "registration declares malformed dependency IDs"
        )
        return RegistrationEvaluation(
            accepted=False,
            rejection_reason=reason,
            detail=detail,
            invalid_dependency_ids=invalid,
            rule=None,
        )
    triggers = tuple(
        TriggerSpec(TRIGGER_TERMINAL_MERGE, dependency) for dependency in normalized
    )
    rule = AutomationRule(
        registration_id=str(registration_id),
        triggers=triggers,
        action=ActionSpec(ACTION_PUBLISH_INTAKE_SUBMISSION),
    )
    return RegistrationEvaluation(
        accepted=True,
        rejection_reason=None,
        detail=None,
        invalid_dependency_ids=(),
        rule=rule,
    )


def validate_rule_visibility(
    registration: dict[str, Any],
    visible_registration_ids: set[str],
) -> RegistrationEvaluation:
    """Evaluate dependency references against registrations visible in bus order.

    Forward references are invalid rather than deferred because MP-28 has no
    batch aliases or atomic batch registration. Cycle detection over visible
    registrations uses dependency edges exactly as declared. A cycle including
    the new registration is a loud rejection, not an eternal hold.

    Note: with strict prior-visibility validation, a pure registration cycle is
    structurally unreachable in v1 — A depending on B requires B registered
    first, so B cannot later come to depend on A. Cycle detection is therefore
    defensive depth for future batch/alias semantics and for hand-constructed
    bus orderings, and is honestly documented as such rather than claimed as a
    live v1 hazard.
    """

    initial = validate_registration_rule(registration)
    if not initial.accepted or initial.rule is None:
        return initial
    unknown: list[str] = []
    for trigger in initial.rule.triggers:
        if trigger.dependency_work_id not in visible_registration_ids:
            unknown.append(trigger.dependency_work_id)
    if unknown:
        return RegistrationEvaluation(
            accepted=False,
            rejection_reason="unknown-dependency",
            detail="registration references dependency work IDs not visible as prior registrations in bus order",
            invalid_dependency_ids=tuple(unknown),
            rule=None,
        )
    return initial


def detect_dependency_cycle(
    registration_id: str,
    dependencies: Iterable[str],
    dependency_edges: dict[str, tuple[str, ...]],
) -> tuple[str, ...]:
    """Return one dependency cycle path containing ``registration_id``, if any.

    Edges are accepted-registration dependency edges visible in bus order. A
    cycle can exist only when the newly considered registration closes a loop;
    previously accepted registrations were already acyclic at their own
    validation time.
    """

    graph = dict(dependency_edges)
    graph[registration_id] = tuple(dependencies)

    def visit(node: str, path: tuple[str, ...], visiting: set[str]) -> tuple[str, ...] | None:
        if node in visiting:
            if registration_id in path or node == registration_id:
                start = path.index(node) if node in path else 0
                return path[start:] + (node,)
            return None
        if node not in graph:
            return None
        visiting.add(node)
        for child in graph[node]:
            found = visit(child, path + (node,), visiting)
            if found is not None:
                return found
        visiting.remove(node)
        return None

    for dependency in dependencies:
        found = visit(dependency, (registration_id,), {registration_id})
        if found is not None:
            return found
    return ()


def terminal_merge_satisfactions(
    documents: list[dict[str, Any]],
) -> dict[str, tuple[str, str]]:
    """Map root work IDs to ``(merge_event_id, outcome)`` terminal merge facts.

    The v1 dependency meaning is terminal merge completion of the referenced
    work. Successes use the bus correlation chain rooted in the dependency
    registration or in the chain descendant under that registration. A merge
    fact whose own correlation root is the dependency registration directly
    satisfies it. A merge fact in the descendant pitch/implementation/audit
    chain caused by that registration also satisfies it because the released
    chain remains causally downstream of the registration.
    """

    by_id = {
        str(document.get("id")): document
        for document in documents
        if isinstance(document, dict) and isinstance(document.get("id"), str)
    }
    satisfied: dict[str, tuple[str, str]] = {}
    for document in documents:
        if not isinstance(document, dict) or document.get("type") not in MERGE_COMPLETED_TYPES:
            continue
        outcome = document.get("data", {}).get("outcome") if isinstance(document.get("data"), dict) else None
        # merge.completed is already the terminal integration fact; the payload
        # contract has no outcome enum, so every valid merge fact is terminal success.
        root = document.get("correlationid")
        if not isinstance(root, str):
            continue
        try:
            normalized_root = normalize_event_id(root)
        except (ValueError, TypeError, AttributeError):
            continue
        merge_id = document.get("id")
        if not isinstance(merge_id, str):
            continue
        # The merge fact's correlation root is the pitch-approved root in the
        # existing chain. Walk causation backward to find whether this chain is
        # causally downstream of a registration. This uses only bus facts, never
        # repository guesses.
        chain_ids: list[str] = []
        current = document
        seen: set[str] = set()
        while isinstance(current, dict):
            current_id = current.get("id")
            if isinstance(current_id, str):
                try:
                    normalized_current = normalize_event_id(current_id)
                except (ValueError, TypeError, AttributeError):
                    break
                if normalized_current in seen:
                    break
                seen.add(normalized_current)
                chain_ids.append(normalized_current)
            causation = current.get("causationid")
            if not isinstance(causation, str):
                break
            try:
                normalized_causation = normalize_event_id(causation)
            except (ValueError, TypeError, AttributeError):
                break
            parent = by_id.get(normalized_causation)
            if parent is None:
                # The causation id itself can still be the registration even if
                # the registration document was not part of this filtered scan;
                # record it as a terminal ancestor candidate before stopping.
                chain_ids.append(normalized_causation)
                break
            current = parent
        for candidate in chain_ids:
            satisfied.setdefault(candidate, (str(merge_id), str(outcome or "merged")))
    return satisfied


INTAKE_VERDICT_RECORDED_TYPE = "ai_factory.intake.verdict_recorded.v1"
CANCELLATION_APPLIED_V2_TYPE = "ai_factory.work_cancellation.applied.v2"
CANCELLATION_APPLIED_TYPES = frozenset({CANCELLATION_APPLIED_TYPE, CANCELLATION_APPLIED_V2_TYPE})


def released_chain_terminalities(
    documents: list[dict[str, Any]],
    states: dict[str, RegistrationState],
) -> dict[str, tuple[bool, str | None]]:
    """Derive per-registration active-chain terminality purely from bus facts.

    The active-chain concurrency definition of terminal is exactly: merged,
    rejected-terminal, or cancelled. Derived per released registration:

    - merged: a terminal ``merge.completed`` fact in the registration's own
      causal chain (the same correlation walk that satisfies dependencies);
    - rejected-terminal: the gatekeeper recorded a ``not-buildable`` verdict
      for the intake submission that released this registration — the chain
      died at intake and can never produce a merge;
    - cancelled: the operator cancelled the registration itself, or a
      ``work_cancellation.applied`` fact records the machinery honoring the
      withdrawal at any boundary for this registration's work identifiers
      (unreleased registrations keep cancellation terminality through the
      registration-keyed projection entry; this function covers released
      chains whose cancellation targets the intake/chain work id).

    ``uncertain`` verdicts are deliberately not terminal: the chain is still
    live at the gatekeeper boundary awaiting judgment or human resolution.
    Escalated chains are not terminal either: they may still complete.
    """

    terminal: dict[str, tuple[bool, str | None]] = {}
    merge_satisfaction = terminal_merge_satisfactions(documents)
    cancellations = collect_cancellations(documents)

    # Map cancellation work ids to their applied facts (any boundary).
    applied_by_work_id: dict[str, dict[str, Any]] = {}
    for document in documents:
        if not isinstance(document, dict) or document.get("type") not in CANCELLATION_APPLIED_TYPES:
            continue
        data = document.get("data") if isinstance(document.get("data"), dict) else {}
        work_id = data.get("work_id")
        if isinstance(work_id, str) and _is_uuid(work_id):
            canonical = normalize_event_id(work_id)
            applied_by_work_id.setdefault(canonical, document)

    for registration_id, state in states.items():
        if state.release_event is None:
            continue
        evidence: str | None = None
        satisfaction = merge_satisfaction.get(registration_id)
        if satisfaction is not None:
            evidence = f"merge.completed:{satisfaction[0]}"
        if evidence is None:
            release_id = state.release_event.get("id")
            if isinstance(release_id, str) and _is_uuid(release_id):
                canonical_release = normalize_event_id(release_id)
                for document in documents:
                    if not isinstance(document, dict):
                        continue
                    causation = document.get("causationid")
                    if not isinstance(causation, str) or not same_event_id(causation, canonical_release):
                        continue
                    if document.get("type") != INTAKE_SUBMITTED:
                        continue
                    intake_id = document.get("id")
                    if not isinstance(intake_id, str) or not _is_uuid(intake_id):
                        continue
                    canonical_intake = normalize_event_id(intake_id)
                    # Rejected-terminal: gatekeeper not-buildable verdict.
                    for verdict in documents:
                        if not isinstance(verdict, dict):
                            continue
                        if verdict.get("type") != INTAKE_VERDICT_RECORDED_TYPE:
                            continue
                        verdict_causation = verdict.get("causationid")
                        if not isinstance(verdict_causation, str) or not same_event_id(
                            verdict_causation, canonical_intake
                        ):
                            continue
                        data = verdict.get("data") if isinstance(verdict.get("data"), dict) else {}
                        if data.get("verdict") == "not-buildable":
                            evidence = f"intake.verdict_recorded:not-buildable:{verdict.get('id')}"
                            break
                    # Cancelled: cancellation of the intake/chain work id with
                    # machinery-applied evidence, or a machinery applied fact
                    # keyed to the intake or correlation root.
                    if evidence is None:
                        if canonical_intake in applied_by_work_id:
                            evidence = (
                                "work_cancellation.applied:"
                                f"{applied_by_work_id[canonical_intake].get('id')}"
                            )
                        elif registration_id in applied_by_work_id:
                            evidence = (
                                "work_cancellation.applied:"
                                f"{applied_by_work_id[registration_id].get('id')}"
                            )
                        elif canonical_intake in cancellations:
                            # Operator cancellation fact exists; the machinery
                            # honors it at chain boundaries. Because the chain
                            # can never legitimately advance past cancellation,
                            # the withdrawal itself is terminal evidence for
                            # slot accounting even before the applied fact is
                            # visible; the applied fact remains the stronger
                            # witness and is preferred when present.
                            evidence = (
                                "work_cancellation.requested:"
                                f"{cancellations[canonical_intake].get('id')}"
                            )
                    break
        if evidence is None and registration_id in cancellations:
            evidence = f"work_cancellation.requested:{cancellations[registration_id].get('id')}"
        terminal[registration_id] = (evidence is not None, evidence)
    return terminal


def build_projection(documents: list[dict[str, Any]]) -> dict[str, RegistrationState]:
    """Rebuild the deterministic Reactor projection from ordered bus facts.

    Every visible registration is evaluated against prior registrations in bus
    order. Reactor acceptance/rejection/release facts are indexed causally; a
    bus-visible rejection or release is authoritative evidence even when local
    process memory is absent. The result is disposable: Kafka remains truth.
    """

    ordered = [document for document in documents if isinstance(document, dict)]
    facts_by_causation: dict[str, list[dict[str, Any]]] = {}
    for document in ordered:
        if document.get("type") not in REACTOR_FACT_TYPES:
            continue
        causation = document.get("causationid")
        if not isinstance(causation, str):
            continue
        try:
            normalized = normalize_event_id(causation)
        except (ValueError, TypeError, AttributeError):
            continue
        facts_by_causation.setdefault(normalized, []).append(document)

    merge_satisfaction = terminal_merge_satisfactions(ordered)
    cancellations = collect_cancellations(ordered)
    states: dict[str, RegistrationState] = {}
    dependency_edges: dict[str, tuple[str, ...]] = {}
    for document in ordered:
        if document.get("type") != REACTOR_WORK_REGISTERED:
            continue
        registration_id_raw = document.get("id")
        if not isinstance(registration_id_raw, str):
            continue
        try:
            registration_id = normalize_event_id(registration_id_raw)
        except (ValueError, TypeError, AttributeError):
            continue

        initial = validate_rule_visibility(document, set(states))
        evaluation = initial
        if initial.accepted and initial.rule is not None:
            dependencies = tuple(trigger.dependency_work_id for trigger in initial.rule.triggers)
            cycle = detect_dependency_cycle(registration_id, dependencies, dependency_edges)
            if cycle:
                evaluation = RegistrationEvaluation(
                    accepted=False,
                    rejection_reason="dependency-cycle",
                    detail="registration dependencies form a cycle in bus-visible registration order: " + " -> ".join(cycle),
                    invalid_dependency_ids=tuple(dict.fromkeys(cycle)),
                    rule=None,
                )
        causation_facts = facts_by_causation.get(registration_id, [])
        accepted_event = next(
            (fact for fact in causation_facts if fact.get("type") == REACTOR_REGISTRATION_ACCEPTED),
            None,
        )
        rejected_event = next(
            (fact for fact in causation_facts if fact.get("type") == REACTOR_REGISTRATION_REJECTED),
            None,
        )
        release_event = next(
            (fact for fact in causation_facts if fact.get("type") == REACTOR_WORK_RELEASED),
            None,
        )
        if rejected_event is not None:
            payload = rejected_event.get("data") if isinstance(rejected_event.get("data"), dict) else {}
            evaluation = RegistrationEvaluation(
                accepted=False,
                rejection_reason=str(payload.get("rejection_reason") or "unknown-dependency"),
                detail=str(payload.get("detail") or "registration rejected by reactor bus fact"),
                invalid_dependency_ids=tuple(
                    value for value in payload.get("invalid_dependency_ids", []) if isinstance(value, str)
                ),
                rule=None,
            )
        satisfied: set[str] = set()
        trigger_events: list[str] = []
        if evaluation.accepted and evaluation.rule is not None:
            for trigger in evaluation.rule.triggers:
                satisfaction = merge_satisfaction.get(trigger.dependency_work_id)
                if satisfaction is not None:
                    satisfied.add(trigger.dependency_work_id)
                    merge_event_id, _outcome = satisfaction
                    if merge_event_id not in trigger_events:
                        trigger_events.append(merge_event_id)
            if evaluation.accepted:
                dependency_edges[registration_id] = tuple(
                    trigger.dependency_work_id for trigger in evaluation.rule.triggers
                )
        state = RegistrationState(
            registration=document,
            evaluation=evaluation,
            accepted_event=accepted_event if evaluation.accepted else None,
            rejected_event=rejected_event,
            release_event=release_event,
            satisfied_triggers=frozenset(satisfied),
            satisfying_trigger_events=tuple(trigger_events),
            cancellation_event=cancellations.get(registration_id),
        )
        states[registration_id] = state

    # Active-chain concurrency terminality: fold merge completion, gatekeeper
    # rejected-terminal verdicts, and cancellation evidence into the released
    # registrations' rows. Purely bus-derived, same rebuildable-cache rules.
    for registration_id, (is_terminal, evidence) in released_chain_terminalities(
        ordered, states
    ).items():
        if not is_terminal:
            continue
        state = states[registration_id]
        states[registration_id] = type(state)(
            registration=state.registration,
            evaluation=state.evaluation,
            accepted_event=state.accepted_event,
            rejected_event=state.rejected_event,
            release_event=state.release_event,
            satisfied_triggers=state.satisfied_triggers,
            satisfying_trigger_events=state.satisfying_trigger_events,
            cancellation_event=state.cancellation_event,
            chain_terminal=is_terminal,
            chain_terminal_evidence=evidence,
        )
    return states


def registration_target_repository(state: RegistrationState) -> str | None:
    payload = state.registration.get("data") if isinstance(state.registration.get("data"), dict) else {}
    repository = payload.get("target_repository")
    return repository if isinstance(repository, str) else None


def count_active_chains(
    states: dict[str, RegistrationState], target_repository: str
) -> int:
    """Count released-not-terminal chains against one target repository.

    An active chain is one whose work is released but not yet terminal — not
    merged, not rejected-terminal, not cancelled. Rejected registrations are
    never active (they never released); unreleased registrations are never
    active either.
    """

    count = 0
    for state in states.values():
        if state.release_event is None or state.chain_terminal:
            continue
        if registration_target_repository(state) == target_repository:
            count += 1
    return count


def apply_concurrency_gating(
    states: dict[str, RegistrationState],
    plans: list[ReleasePlan],
    policy: dict[str, int],
) -> list[ReleasePlan]:
    """Filter release plans through the per-target-repository active-chain limit.

    A plan is deferred — not rejected — when releasing it would exceed the
    configured limit for its target repository. Deferral is naturally
    reversible: the registration simply stays absent from the plan list, so
    the next evaluation (triggered by any new bus fact) reconsiders it as soon
    as an active chain for the same repository becomes terminal. Within one
    evaluation pass the slot accounting is conservative: multiple simulta-
    neously due plans for the same repository are counted against the same
    limit in first-come-first-served intake-fact order, so the limit is never
    exceeded even when several slots would open at once.
    """

    if not plans:
        return plans

    def intake_order_key(plan: ReleasePlan) -> tuple[str, str]:
        # First-come-first-served by original intake fact time. The
        # registration event is the original intake fact of the deferred
        # chain; ordering falls back to registration id for exact ties so the
        # comparison is total and deterministic.
        time_value = plan.state.registration.get("time")
        return (str(time_value or ""), plan.state.registration_id)

    ordered_plans = sorted(plans, key=intake_order_key)
    active_counts: dict[str, int] = {}
    for state in states.values():
        if state.release_event is None or state.chain_terminal:
            continue
        repository = registration_target_repository(state)
        if repository is not None:
            active_counts[repository] = active_counts.get(repository, 0) + 1
    selected: list[ReleasePlan] = []
    pending_counts: dict[str, int] = {}
    for plan in ordered_plans:
        repository = registration_target_repository(plan.state)
        if repository is None:
            selected.append(plan)
            continue
        limit = repository_limit(policy, repository)
        active = active_counts.get(repository, 0)
        pending = pending_counts.get(repository, 0)
        if active + pending < limit:
            selected.append(plan)
            pending_counts[repository] = pending + 1
        # Otherwise deferred: the plan is dropped from this evaluation pass
        # only. No state mutates, no fact is published; the registration
        # remains accepted, satisfied, and visible as deferred.
    return selected


def select_release_plans(
    states: dict[str, RegistrationState],
    policy: dict[str, int] | None = None,
) -> list[ReleasePlan]:
    """Select accepted unreleased registrations whose conjunctive triggers are all satisfied.

    Plans surviving dependency selection are additionally filtered through
    the per-target-repository active-chain concurrency policy (default limit
    1 for unconfigured repositories) before release.
    """

    plans: list[ReleasePlan] = []
    for key in sorted(states):
        state = states[key]
        if not state.evaluation.accepted or state.evaluation.rule is None:
            continue
        if state.release_event is not None:
            continue
        if state.cancelled:
            # Operator-cancelled registrations are never released, whether the
            # cancellation predates dependency satisfaction or arrives after
            # it. Cancellation is irreversible; the hold is terminal.
            continue
        if state.accepted_event is None:
            # Bus-order invariant: acceptance precedes release. A registration
            # can become visible to release evaluation before its acceptance
            # fact exists when a merge/reactor-fact event triggers evaluation
            # while the registration itself is still behind the consumer
            # position. Holding here keeps the deterministic order
            # acceptance -> release -> intake without any special casing.
            continue
        triggers = state.evaluation.rule.triggers
        if all(trigger.dependency_work_id in state.satisfied_triggers for trigger in triggers):
            plans.append(
                ReleasePlan(
                    state=state,
                    satisfying_trigger_event_ids=state.satisfying_trigger_events,
                )
            )
    return apply_concurrency_gating(states, plans, policy or {})


def deferred_release_candidates(
    states: dict[str, RegistrationState],
    policy: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Bus-derived rows for registrations whose release is concurrency-deferred.

    A registration is observable as deferred exactly when every dependency
    trigger is satisfied, it is not cancelled, its acceptance fact exists, it
    has not been released yet, and the per-target-repository active-chain
    limit currently has no free slot for it. Deferral never loses, duplicates,
    or reorders the causal chain: the registration state is untouched and the
    first-come-first-served position is derived from original intake fact
    time. Terminal-state verbs are never used for deferred rows — deferral is
    a transient scheduler condition, not a lifecycle terminal state.
    """

    effective_policy = policy or {}
    dependency_ready: list[ReleasePlan] = []
    for key in sorted(states):
        state = states[key]
        if not state.evaluation.accepted or state.evaluation.rule is None:
            continue
        if state.release_event is not None or state.cancelled or state.accepted_event is None:
            continue
        triggers = state.evaluation.rule.triggers
        if all(trigger.dependency_work_id in state.satisfied_triggers for trigger in triggers):
            dependency_ready.append(
                ReleasePlan(
                    state=state,
                    satisfying_trigger_event_ids=state.satisfying_trigger_events,
                )
            )
    dependency_ready.sort(
        key=lambda plan: (
            str(plan.state.registration.get("time") or ""),
            plan.state.registration_id,
        )
    )
    released_ids = {plan.state.registration_id for plan in select_release_plans(states, effective_policy)}
    active_counts: dict[str, int] = {}
    for state in states.values():
        if state.release_event is None or state.chain_terminal:
            continue
        repository = registration_target_repository(state)
        if repository is not None:
            active_counts[repository] = active_counts.get(repository, 0) + 1
    rows: list[dict[str, Any]] = []
    for position, plan in enumerate(dependency_ready):
        if plan.state.registration_id in released_ids:
            continue
        state = plan.state
        repository = registration_target_repository(state)
        rows.append(
            {
                "registration_id": state.registration_id,
                "target_repository": repository,
                "concurrency_limit": (
                    repository_limit(effective_policy, repository) if repository is not None else None
                ),
                "active_chains": active_counts.get(repository, 0) if repository is not None else 0,
                "registered_at": state.registration.get("time"),
                "deferred_position": position + 1,
            }
        )
    return rows


def registration_intake_payload(registration: dict[str, Any]) -> dict[str, Any]:
    """Copy exactly the intake fields from a registration payload."""

    payload = registration.get("data") if isinstance(registration.get("data"), dict) else {}
    return {
        "title": payload.get("title"),
        "work_text": payload.get("work_text"),
        "target_repository": payload.get("target_repository"),
        "base_branch": payload.get("base_branch"),
    }


def construct_acceptance(registration: dict[str, Any], evaluation: RegistrationEvaluation) -> dict[str, Any]:
    if evaluation.rule is None:
        raise ValueError("cannot construct acceptance without a valid rule")
    return construct_event(
        type=REACTOR_REGISTRATION_ACCEPTED,
        source=REACTOR_SOURCE,
        actor=REACTOR_ACTOR,
        caused_by=registration,
        subject=f"reactor-registration/{registration['id']}",
        data={
            "registration_id": str(registration["id"]),
            "dependency_work_ids": [
                trigger.dependency_work_id for trigger in evaluation.rule.triggers
            ],
            "dependency_semantics": DEPENDENCY_SEMANTICS,
        },
    )


def construct_rejection(registration: dict[str, Any], evaluation: RegistrationEvaluation) -> dict[str, Any]:
    if evaluation.accepted or evaluation.rejection_reason is None or evaluation.detail is None:
        raise ValueError("cannot construct rejection for an accepted registration")
    return construct_event(
        type=REACTOR_REGISTRATION_REJECTED,
        source=REACTOR_SOURCE,
        actor=REACTOR_ACTOR,
        caused_by=registration,
        subject=f"reactor-registration/{registration['id']}",
        data={
            "registration_id": str(registration["id"]),
            "rejection_reason": evaluation.rejection_reason,
            "detail": evaluation.detail,
            "invalid_dependency_ids": list(evaluation.invalid_dependency_ids),
        },
    )


def construct_release(
    registration: dict[str, Any],
    evaluation: RegistrationEvaluation,
    satisfying_trigger_event_ids: tuple[str, ...],
) -> dict[str, Any]:
    if evaluation.rule is None:
        raise ValueError("cannot construct release without a valid rule")
    return construct_event(
        type=REACTOR_WORK_RELEASED,
        source=REACTOR_SOURCE,
        actor=REACTOR_ACTOR,
        caused_by=registration,
        subject=f"reactor-release/{registration['id']}",
        data={
            "registration_id": str(registration["id"]),
            "dependency_work_ids": [
                trigger.dependency_work_id for trigger in evaluation.rule.triggers
            ],
            "dependency_semantics": DEPENDENCY_SEMANTICS,
            "satisfying_trigger_event_ids": list(satisfying_trigger_event_ids),
        },
    )


def construct_released_intake_submission(
    release_event: dict[str, Any],
    registration: dict[str, Any],
) -> dict[str, Any]:
    """Construct the released work's intake submission.

    The submission is caused by the release, whose own causation is the
    dependent work registration. Therefore correlation remains rooted in that
    registration and cannot adopt any dependency merge chain, even when several
    dependency triggers joined to cause the release.
    """

    return construct_event(
        type=INTAKE_SUBMITTED,
        source=REACTOR_SOURCE,
        actor=REACTOR_ACTOR,
        caused_by=release_event,
        subject=f"reactor-intake/{registration['id']}",
        data=registration_intake_payload(registration),
    )


@dataclass(frozen=True)
class ReactorConfig:
    topic: str = FACTORY_EVENTS_TOPIC
    bootstrap_servers: tuple[str, ...] = ()
    group_id: str = "ai-factory-reactor"
    poll_seconds: float = 0.5
    start_at_end: bool = False
    concurrency_policy: dict[str, int] | None = None
    heartbeat_interval_seconds: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS


class Reactor:
    """Persistent deterministic event-driven automation service.

    The bus is the only durable truth. The in-memory projection is a
    rebuildable cache continuously updated from consumed facts and from the
    service's own acknowledged publications. Before any publication decision,
    the service reconciles by replaying bus reality so ambiguous publication
    windows cannot create duplicate releases after restart or replay.
    """

    def __init__(
        self,
        config: ReactorConfig,
        *,
        consumer: Any | None = None,
        publisher: Any | None = None,
        replay_scanner: Callable[[], Iterable[Any]] | None = None,
        output: Any = None,
        now: Callable[[], float] = time.time,
    ):
        if config.topic not in ALLOWED_REACTOR_TOPICS:
            raise ReactorError(
                f"reactor topic {config.topic!r} is not approved; use {sorted(ALLOWED_REACTOR_TOPICS)}"
            )
        if not config.bootstrap_servers:
            raise ReactorError("reactor requires explicit bootstrap servers")
        self.config = config
        self.contract = Contract.load()
        self._consumer = consumer
        self._publisher = publisher
        self._replay_scanner = replay_scanner
        self._output = output if output is not None else sys.stdout
        self._now = now
        self._concurrency_policy: dict[str, int] = dict(config.concurrency_policy or {})
        self._documents: list[dict[str, Any]] = []
        self._closed = False
        self._assigned_at_end = False
        self._last_heartbeat_at: float | None = None
        self._last_consumed_offset: int | None = None
        self._last_consumed_at: float | None = None
        # Bypass escalations already published by this process, keyed by the
        # bypassing intake submission event id. Restart re-escalation for the
        # same unresolved bypass is intentional noise: every bypass is an
        # operator-visible incident, deduplicated per subject on the bus only
        # within one process lifetime.
        self._bypass_escalations: set[str] = set()

    def log(self, event: str, **fields: Any) -> None:
        payload = {
            "time_unix": self._now(),
            "component": "reactor",
            "event": event,
            **fields,
        }
        self._output.write(json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")
        self._output.flush()

    def _create_consumer(self) -> Consumer:
        try:
            return Consumer(
                {
                    "bootstrap.servers": ",".join(self.config.bootstrap_servers),
                    "client.id": "ai-factory-reactor",
                    "group.id": self.config.group_id,
                    "enable.auto.commit": False,
                    "enable.auto.offset.store": False,
                    "allow.auto.create.topics": False,
                    "auto.offset.reset": "earliest",
                    "enable.partition.eof": True,
                    "socket.timeout.ms": 5000,
                }
            )
        except Exception as error:
            raise ReactorError(
                f"cannot create reactor Kafka consumer: {type(error).__name__}: {error}"
            ) from error

    @property
    def consumer(self) -> Any:
        if self._consumer is None:
            self._consumer = self._create_consumer()
            try:
                self._consumer.subscribe([self.config.topic], on_assign=self._on_assign)
            except TypeError:
                self._consumer.subscribe([self.config.topic])
            except Exception as error:
                raise ReactorError(
                    f"cannot subscribe reactor consumer: {type(error).__name__}: {error}"
                ) from error
        return self._consumer

    def _on_assign(self, consumer: Any, partitions: list[TopicPartition]) -> None:
        if self.config.start_at_end and not self._assigned_at_end:
            rewritten: list[TopicPartition] = []
            for partition in partitions:
                _low, high = consumer.get_watermark_offsets(partition, timeout=5)
                partition.offset = high
                rewritten.append(partition)
            consumer.assign(rewritten)
            self._assigned_at_end = True
            self.log(
                "start-at-end-initialized",
                partitions=[{"partition": p.partition, "offset": p.offset} for p in rewritten],
            )
        else:
            consumer.assign(partitions)

    @property
    def publisher(self) -> Any:
        if self._publisher is None:
            self._publisher = EventPublisher(topic=self.config.topic)
        return self._publisher

    def _scan_bus_documents(self) -> list[dict[str, Any]]:
        if self._replay_scanner is not None:
            scanned = list(self._replay_scanner())
        else:
            scanned = list(
                replay_events(
                    self.config.topic,
                    bootstrap_servers=self.config.bootstrap_servers,
                    timeout_seconds=10,
                    contract=self.contract,
                )
            )
        documents: list[dict[str, Any]] = []
        for item in scanned:
            document = getattr(item, "document", item)
            if isinstance(document, dict):
                documents.append(document)
        return documents

    def reconcile_bus(self) -> list[dict[str, Any]]:
        """Replace the disposable cache with a fresh bus-derived projection input."""

        self._documents = self._scan_bus_documents()
        return list(self._documents)

    def observe(self, event: dict[str, Any]) -> None:
        if isinstance(event, dict):
            self._documents.append(event)

    def projection(self) -> dict[str, RegistrationState]:
        return build_projection(self._documents)

    def startup_validate(self) -> None:
        consumer = self.consumer
        try:
            metadata = consumer.list_topics(topic=self.config.topic, timeout=5)
            topic_metadata = metadata.topics.get(self.config.topic)
        except Exception as error:
            raise ReactorError(
                f"broker metadata startup check failed closed for {self.config.topic}: {type(error).__name__}: {error}"
            ) from error
        if topic_metadata is None or topic_metadata.error is not None:
            detail = "absent" if topic_metadata is None else str(topic_metadata.error)
            raise ReactorError(
                f"broker metadata startup check failed closed for {self.config.topic}: {detail}"
            )
        partition_ids = sorted(getattr(topic_metadata, "partitions", {}) or {})
        if partition_ids != [0]:
            raise ReactorError(
                f"broker metadata startup check failed closed for {self.config.topic}: "
                f"dependency ordering requires exactly one partition [0], found {partition_ids}"
            )
        self.reconcile_bus()
        self.log("startup-validated", topic=self.config.topic, group_id=self.config.group_id)

    def commit_message(self, message: Any) -> None:
        try:
            self.consumer.commit(message=message, asynchronous=False)
        except TypeError:
            self.consumer.commit(message)
        except Exception as error:
            raise ReactorError(
                f"cannot commit reactor consumer position: {type(error).__name__}: {error}"
            ) from error

    def _decode_valid_event(self, message: Any) -> dict[str, Any] | None:
        value = message.value()
        if value is None:
            self.log("message-ignored", reason="missing-value", offset=message.offset())
            return None
        try:
            document = json.loads(value.decode("utf-8"))
        except Exception as error:
            self.log(
                "message-ignored",
                reason="json-decode-error",
                error=str(error),
                offset=message.offset(),
            )
            return None
        issues = validate_event(document, contract=self.contract)
        if issues:
            self.log(
                "message-ignored",
                reason="contract-invalid",
                failure_codes=[issue.code for issue in issues],
                offset=message.offset(),
            )
            return None
        return document

    def _publish_and_observe(self, event: dict[str, Any]) -> Any:
        metadata = self.publisher.publish(event)
        self.observe(event)
        return metadata

    def _existing_fact_for_registration(
        self,
        state: RegistrationState,
        fact_type: str,
    ) -> dict[str, Any] | None:
        if fact_type == REACTOR_REGISTRATION_ACCEPTED:
            return state.accepted_event
        if fact_type == REACTOR_REGISTRATION_REJECTED:
            return state.rejected_event
        if fact_type == REACTOR_WORK_RELEASED:
            return state.release_event
        return None

    def process_registration(self, registration: dict[str, Any]) -> str:
        """Process one valid registration fact with scan-before-publish reconciliation."""

        try:
            registration_id = normalize_event_id(registration["id"])
        except (ValueError, TypeError, AttributeError, KeyError):
            self.log("registration-ignored", reason="malformed-registration-id")
            return "ignored"

        # Reconcile against bus reality before deciding anything. This closes
        # the ambiguous publication window after broker acknowledgment failure
        # and makes restart/replay idempotent instead of locally optimistic.
        self.reconcile_bus()
        states = self.projection()
        state = states.get(registration_id)
        if state is None:
            evaluation = validate_rule_visibility(registration, set(states))
            if evaluation.accepted and evaluation.rule is not None:
                edges = {
                    key: tuple(trigger.dependency_work_id for trigger in item.evaluation.rule.triggers)
                    for key, item in states.items()
                    if item.evaluation.accepted and item.evaluation.rule is not None
                }
                dependencies = tuple(trigger.dependency_work_id for trigger in evaluation.rule.triggers)
                cycle = detect_dependency_cycle(registration_id, dependencies, edges)
                if cycle:
                    evaluation = type(evaluation)(
                        accepted=False,
                        rejection_reason="dependency-cycle",
                        detail="registration dependencies form a cycle in bus-visible registration order: " + " -> ".join(cycle),
                        invalid_dependency_ids=tuple(dict.fromkeys(cycle)),
                        rule=None,
                    )
            state = RegistrationState(registration=registration, evaluation=evaluation)
            states[registration_id] = state
            self.observe(registration)

        evaluation = state.evaluation
        if not evaluation.accepted:
            if state.rejected_event is not None:
                return "rejection-deduplicated"
            event = construct_rejection(registration, evaluation)
            metadata = self._publish_and_observe(event)
            self.log(
                "registration-rejected",
                registration_id=registration_id,
                rejection_reason=evaluation.rejection_reason,
                rejection_event_id=event["id"],
                topic=metadata.topic,
                partition=metadata.partition,
                offset=metadata.offset,
            )
            return "rejected"

        if state.accepted_event is None:
            event = construct_acceptance(registration, evaluation)
            metadata = self._publish_and_observe(event)
            self.log(
                "registration-accepted",
                registration_id=registration_id,
                acceptance_event_id=event["id"],
                dependency_count=len(evaluation.rule.triggers) if evaluation.rule else 0,
                topic=metadata.topic,
                partition=metadata.partition,
                offset=metadata.offset,
            )
        self.evaluate_releases()
        return "accepted"

    def evaluate_releases(self) -> list[str]:
        """Evaluate all deterministic rules and publish due releases exactly once."""

        # Every decision begins from fresh bus reality. The projection then
        # includes this process's acknowledged publications because observe()
        # appends them, while a fresh replay remains the authoritative restart
        # and ambiguity reconciliation boundary.
        self.reconcile_bus()
        released: list[str] = []
        while True:
            states = self.projection()
            # Reconcile ambiguous publication windows first: a bus-visible
            # release without its caused intake submission proves the process
            # died (or the broker acknowledgment was lost) between the two
            # writes. Republishing exactly that missing intake submission is
            # mandatory and idempotent — the intake is causally keyed by the
            # release id, so a bus scan is authoritative evidence.
            intake_causation_ids = {
                normalize_event_id(document["causationid"])
                for document in self._documents
                if isinstance(document, dict)
                and document.get("type") == INTAKE_SUBMITTED
                and isinstance(document.get("causationid"), str)
                and _is_uuid(document.get("causationid"))
            }
            republished_missing = False
            for key in sorted(states):
                state = states[key]
                if state.release_event is None:
                    continue
                release_id = normalize_event_id(state.release_event["id"])
                if release_id in intake_causation_ids:
                    continue
                intake = construct_released_intake_submission(
                    state.release_event, state.registration
                )
                metadata = self._publish_and_observe(intake)
                self.log(
                    "intake-submission-reconciled",
                    registration_id=state.registration_id,
                    release_event_id=state.release_event["id"],
                    intake_submission_event_id=intake["id"],
                    intake_offset=metadata.offset,
                )
                republished_missing = True
            if republished_missing:
                continue
            # Record terminal operator-cancelled state for unreleased
            # cancelled registrations exactly once per cancellation, before
            # any release selection. Released work is not re-labelled here:
            # cancellation of already-released work is chain business and the
            # dispatcher applies it at chain boundaries.
            cancellation_applied_ids = {
                normalize_event_id(document["causationid"])
                for document in self._documents
                if isinstance(document, dict)
                and document.get("type") in {CANCELLATION_APPLIED_TYPE, "ai_factory.work_cancellation.applied.v2"}
                and isinstance(document.get("causationid"), str)
                and _is_uuid(document.get("causationid"))
            }
            published_cancellation_record = False
            for key in sorted(states):
                state = states[key]
                if not state.cancelled or state.release_event is not None:
                    continue
                cancellation = state.cancellation_event
                if normalize_event_id(cancellation["id"]) in cancellation_applied_ids:
                    continue
                applied = construct_event(
                    type="ai_factory.work_cancellation.applied.v2",
                    source=REACTOR_SOURCE,
                    actor=REACTOR_ACTOR,
                    caused_by=cancellation,
                    subject=f"work-cancellation/{cancellation['data']['work_id']}",
                    data={
                        "work_id": str(cancellation["data"]["work_id"]),
                        "boundary": "reactor-release",
                        # Unreleased registrations have no delivery by
                        # construction — the work never launched, so no
                        # branch or pull request can exist for its chain.
                        "pull_request": {
                            "action": "none-existed",
                            "detail": (
                                "The cancelled registration was never released, so no delivery "
                                "pull request exists or can exist for its chain; nothing to clean up."
                            ),
                        },
                    },
                )
                self._publish_and_observe(applied)
                self.log(
                    "registration-cancelled-terminal",
                    registration_id=state.registration_id,
                    cancellation_event_id=cancellation["id"],
                    cancellation_applied_event_id=applied["id"],
                )
                published_cancellation_record = True
            if published_cancellation_record:
                continue
            plans = select_release_plans(states, self._concurrency_policy)
            if not plans:
                for row in deferred_release_candidates(states, self._concurrency_policy):
                    self.log(
                        "release-deferred-concurrency",
                        registration_id=row["registration_id"],
                        target_repository=row["target_repository"],
                        concurrency_limit=row["concurrency_limit"],
                        active_chains=row["active_chains"],
                        registered_at=row["registered_at"],
                        deferred_position=row["deferred_position"],
                    )
                return released
            plan = plans[0]
            state = plan.state
            registration = state.registration
            registration_id = state.registration_id
            release = construct_release(
                registration,
                state.evaluation,
                plan.satisfying_trigger_event_ids,
            )
            # Fold the release into the disposable cache before publishing the
            # intake submission. If the intake publication then raises in the
            # ambiguous broker-acknowledgment window, the caller observes the
            # failure while the next reconciliation scans the bus: a bus-visible
            # release suppresses duplicate release publication, and any already
            # bus-visible intake submission is witness evidence in the causal
            # chain. Deterministic single-active-instance operation plus this
            # scan-before-publish ordering is the MP-28 idempotence boundary.
            release_metadata = self._publish_and_observe(release)
            intake = construct_released_intake_submission(release, registration)
            intake_metadata = self._publish_and_observe(intake)
            self.log(
                "work-released",
                registration_id=registration_id,
                release_event_id=release["id"],
                intake_submission_event_id=intake["id"],
                satisfying_trigger_event_ids=list(plan.satisfying_trigger_event_ids),
                release_offset=release_metadata.offset,
                intake_offset=intake_metadata.offset,
            )
            released.append(registration_id)

    def _is_reactor_caused_intake(self, event: dict[str, Any]) -> bool:
        """True when the intake submission is causally downstream of a release.

        The only legitimate intake producer path is registration -> release ->
        intake. An intake fact whose causation chain does not include a
        reactor release proves a bypassing entry point: work entering the
        factory without dependency or concurrency enforcement.
        """

        causation = event.get("causationid")
        if not isinstance(causation, str) or not _is_uuid(causation):
            return False
        states = self.projection()
        release_ids = {
            normalize_event_id(state.release_event["id"])
            for state in states.values()
            if state.release_event is not None
        }
        try:
            normalized = normalize_event_id(causation)
        except (ValueError, TypeError, AttributeError):
            return False
        return normalized in release_ids

    def escalate_intake_bypass(self, event: dict[str, Any]) -> dict[str, Any] | None:
        """Publish one loud intervention fact for one bypassing intake submission.

        The bypassed chain is not rewritten and not re-registered — rewriting
        causality would fabricate history. The escalation makes the enforcement
        hole operator-visible inside the existing fact machinery, caused by the
        bypassing intake fact itself so the evidence chain is inspectable.
        """

        intake_id = str(event.get("id"))
        if intake_id in self._bypass_escalations:
            return None
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        title = str(data.get("title") or "untitled")
        repository = str(data.get("target_repository") or "unknown")
        intervention = construct_event(
            type=INTERVENTION_REQUESTED_TYPE,
            source=REACTOR_SOURCE,
            actor=REACTOR_ACTOR,
            caused_by=event,
            subject=f"reactor-intake-bypass/{intake_id}",
            data={
                "summary": (
                    "Intake bypass detected: work entered the factory without reactor "
                    "registration — dependency and concurrency enforcement absent"
                ),
                "context": (
                    f"intake.submitted fact {intake_id} ({title!r}, target {repository}) is not "
                    "caused by any reactor release visible on the bus. The single enforced intake "
                    "path is registration -> acceptance -> release -> intake submission. This chain "
                    "is running with zero dependency management and zero per-repository concurrency "
                    "enforcement; it can overlap sibling chains against the same target repository "
                    "and age their branches into merge conflicts. The reactor does not rewrite "
                    "causality or retro-register live work. To restore enforcement for this work, "
                    "cancel the bypassing chain and re-register it through the registration entry "
                    "point; to accept the risk, resolve this intervention explicitly."
                ),
                "options": [
                    "cancel the bypassing chain and re-register the work through the reactor registration entry point",
                    "accept this one chain running unenforced and resolve the intervention",
                ],
            },
        )
        metadata = self._publish_and_observe(intervention)
        self._bypass_escalations.add(intake_id)
        self.log(
            "intake-bypass-escalated",
            intake_submission_event_id=intake_id,
            intervention_event_id=intervention["id"],
            target_repository=repository,
            topic=metadata.topic,
            partition=metadata.partition,
            offset=metadata.offset,
        )
        return intervention

    def maybe_emit_heartbeat(self, *, force: bool = False) -> bool:
        """Emit one best-effort liveness heartbeat fact when the cadence is due.

        The heartbeat is a normal bus fact: reactor silence within a bounded
        window is itself observable evidence that the enforcement path is
        dead, closing the silent-death class where the reactor stopped
        consuming without any signal. Emission failure is logged, never
        raised — exactly the dispatcher heartbeat contract.
        """

        now = self._now()
        if not force and self._last_heartbeat_at is not None:
            if (now - self._last_heartbeat_at) < self.config.heartbeat_interval_seconds:
                return False
        self._last_heartbeat_at = now
        event = construct_event(
            type=HEARTBEAT_EVENT_TYPE,
            source=REACTOR_SOURCE,
            actor=REACTOR_ACTOR,
            subject=REACTOR_HEARTBEAT_SUBJECT,
            data={
                "component": "reactor",
                "emitted_at_unix": float(now),
                "status": "idle",
                "active_job_id": None,
                "active_job_started_at_unix": None,
                "last_consumed_offset": self._last_consumed_offset,
                "last_consumed_at_unix": self._last_consumed_at,
                "jobs_completed_in_window": 0,
                "probe_hold": None,
            },
        )
        try:
            self.publisher.publish(event)
            return True
        except Exception as error:  # noqa: BLE001 - best-effort by design
            self.log(
                "heartbeat-publish-failed",
                error=f"{type(error).__name__}: {error}",
            )
            return False

    def handle_event(self, event: dict[str, Any]) -> str:
        self.observe(event)
        if event.get("type") == INTAKE_SUBMITTED and not self._is_reactor_caused_intake(event):
            # The enforcement path exists exactly once: registration -> release
            # -> intake. Any intake submission outside that causal chain is a
            # bypass and must be loud, never silently absorbed.
            try:
                self.escalate_intake_bypass(event)
            except Exception as error:  # noqa: BLE001 - escalation must not kill enforcement
                self.log(
                    "intake-bypass-escalation-failed",
                    intake_submission_event_id=str(event.get("id")),
                    error=f"{type(error).__name__}: {error}",
                )
        if event.get("type") == REACTOR_WORK_REGISTERED:
            return self.process_registration(event)
        if event.get("type") == CANCELLATION_REQUESTED_TYPE:
            self.evaluate_releases()
            return "cancellation-applied"
        if event.get("type") in MERGE_COMPLETED_TYPES or event.get("type") in REACTOR_FACT_TYPES:
            self.evaluate_releases()
            return "release-evaluated"
        if event.get("type") == INTAKE_VERDICT_RECORDED_TYPE or event.get("type") in CANCELLATION_APPLIED_TYPES:
            # Gatekeeper verdicts and machinery-applied cancellation facts
            # decide active-chain terminality exactly like merge completion:
            # a rejected-terminal or cancelled chain frees its concurrency
            # slot, so deferred releases must be reconsidered immediately.
            self.evaluate_releases()
            return "release-evaluated"
        return "observed"

    def handle_kafka_message(self, message: Any) -> str:
        event = self._decode_valid_event(message)
        if event is None:
            self.commit_message(message)
            return "invalid-ignored"
        outcome = self.handle_event(event)
        self.commit_message(message)
        try:
            self._last_consumed_offset = int(message.offset())
        except Exception:  # noqa: BLE001 - liveness metadata must never break consumption
            pass
        self._last_consumed_at = self._now()
        return outcome

    def run_forever(self) -> None:
        self.startup_validate()
        self.log("reactor-started", topic=self.config.topic)
        self.maybe_emit_heartbeat(force=True)
        while not self._closed:
            self.maybe_emit_heartbeat()
            message = self.consumer.poll(self.config.poll_seconds)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                if error.code() == KafkaError._PARTITION_EOF:
                    continue
                raise ReactorError(f"reactor consume failed closed: {error}")
            self.handle_kafka_message(message)

    def close(self) -> None:
        self._closed = True
        if self._consumer is not None:
            try:
                self._consumer.close()
            except Exception:
                pass
        if self._publisher is not None and hasattr(self._publisher, "close"):
            try:
                self._publisher.close()
            except Exception:
                pass


def operator_projection_rows(
    documents: list[dict[str, Any]],
    policy: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Bus-derived operator visibility rows for registered work.

    Deferral observability: rows for dependency-satisfied registrations whose
    release is currently deferred by the per-target-repository active-chain
    concurrency limit carry ``deferred`` fields. The ``status`` string is
    deliberately unchanged for those rows (``held``) because deferral is a
    transient scheduler condition, not a lifecycle state; the dedicated
    ``deferred``/``deferred_reason``/``deferred_position`` keys make it
    queryable without overloading terminal vocabulary.
    """

    states = build_projection(documents)
    deferred_rows = {
        row["registration_id"]: row
        for row in deferred_release_candidates(states, policy)
    }
    rows: list[dict[str, Any]] = []
    for key in sorted(states):
        state = states[key]
        registration = state.registration
        payload = registration.get("data") if isinstance(registration.get("data"), dict) else {}
        dependencies = []
        if state.evaluation.rule is not None:
            dependencies = [trigger.dependency_work_id for trigger in state.evaluation.rule.triggers]
        waiting_on = [dependency for dependency in dependencies if dependency not in state.satisfied_triggers]
        release = state.release_event
        intake_event_id = None
        if release is not None:
            release_id = str(release.get("id"))
            for document in documents:
                if (
                    isinstance(document, dict)
                    and document.get("type") == INTAKE_SUBMITTED
                    and isinstance(document.get("causationid"), str)
                    and same_event_id(document["causationid"], release_id)
                ):
                    intake_event_id = str(document.get("id"))
                    break
        rows.append(
            {
                "registration_id": state.registration_id,
                "registered_at": registration.get("time"),
                "status": state.status,
                "title": payload.get("title"),
                "target_repository": payload.get("target_repository"),
                "base_branch": payload.get("base_branch"),
                "dependencies": dependencies,
                "satisfied_dependencies": sorted(state.satisfied_triggers),
                "waiting_on": waiting_on,
                "accepted_event_id": state.accepted_event.get("id") if state.accepted_event else None,
                "rejected_event_id": state.rejected_event.get("id") if state.rejected_event else None,
                "rejection_reason": state.evaluation.rejection_reason,
                "rejection_detail": state.evaluation.detail,
                "release_event_id": release.get("id") if release else None,
                "released_at": release.get("time") if release else None,
                "satisfying_trigger_event_ids": (
                    release.get("data", {}).get("satisfying_trigger_event_ids")
                    if release and isinstance(release.get("data"), dict)
                    else None
                ),
                "intake_submission_event_id": intake_event_id,
                "chain_terminal": state.chain_terminal if release is not None else None,
                "chain_terminal_evidence": (
                    state.chain_terminal_evidence if release is not None else None
                ),
                "deferred": state.registration_id in deferred_rows,
                "deferred_reason": (
                    "active-chain-concurrency-limit"
                    if state.registration_id in deferred_rows
                    else None
                ),
                "deferred_position": (
                    deferred_rows[state.registration_id]["deferred_position"]
                    if state.registration_id in deferred_rows
                    else None
                ),
                "concurrency_limit": (
                    deferred_rows[state.registration_id]["concurrency_limit"]
                    if state.registration_id in deferred_rows
                    else None
                ),
                "active_chains": (
                    deferred_rows[state.registration_id]["active_chains"]
                    if state.registration_id in deferred_rows
                    else None
                ),
            }
        )
    return rows
