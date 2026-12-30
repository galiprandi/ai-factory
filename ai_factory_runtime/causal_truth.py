"""MP-35 causal truth projection: transitive bus-derived consequence indexing.

The dispatcher's original dedup witness indexed caused output facts by their
DIRECT causation id only. Production evidence showed the gaps this leaves:

1. A builder chain whose consequences complete is rooted at the pitch, but
   every completion/escalation fact is caused by intermediate facts
   (implementation/audit events), never by the pitch itself. A redispatched
   pitch therefore saw no direct outputs and re-executed zombie work whose
   delivery was already merged.
2. Resolution-triggered redispatches insert the resolution event into the
   causal chain. Consequence lookups that never traverse the resolution
   cannot see outputs of the redispatched generation — and interrupted-job
   reconciliation can misbind a resolution of a HISTORICAL intervention
   generation to the active one.
3. Escalation publication deduped per subject but never consulted whether
   the subject intervention was already RESOLVED — and in the partial
   resolution-bus-ordering case a duplicate escalation could still publish
   before the resolution became visible.

This module is a rebuildable cache projection over the bus replay — the bus
remains the only truth; nothing here is new state. It provides:

- a forward causal index: for every event id, the set of event ids
  transitively caused by it (closure over causationid edges in both
  directions);
- subject-keyed projections for the escalation subjects the dispatcher
  publishes, paired with the resolution state of each intervention request;
- chain-completion witnesses: ``merge.completed`` terminality and correction
  budget exhaustion derived from the transitive cone of a root event.

Everything is computed from one ordered bus snapshot so cross-generation
bindings cannot mix scan boundaries.
"""

from __future__ import annotations

from typing import Any

INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED = "ai_factory.human_intervention.resolved.v1"
MERGE_COMPLETED_TYPES = frozenset({"ai_factory.merge.completed.v1", "ai_factory.merge.completed.v2"})
IMPLEMENTATION_COMPLETED_TYPES = frozenset({"ai_factory.implementation.completed.v1", "ai_factory.implementation.completed.v2"})
AUDIT_COMPLETED_TYPES = frozenset({"ai_factory.audit.completed.v1", "ai_factory.audit.completed.v2"})
INTAKE_VERDICT_TYPES = frozenset({"ai_factory.intake_verdict.recorded.v1"})
PITCH_APPROVED = "ai_factory.pitch.approved.v1"

# Bounded transitive closure depth. Chains are short (pitch → implementation
# → audit → merge plus correction cycles and resolution-inserted redispatch
# edges); 64 is far beyond any legitimate chain while making pathological or
# cyclic input terminate.
MAX_CHAIN_DEPTH = 64


def _norm(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value


class CausalTruth:
    """Bus-derived transitive causality projection over one ordered snapshot.

    Construction is pure: it never mutates the input documents and never
    touches local state. Instances are cheap rebuildable caches; the bus
    replay is the only witness.
    """

    def __init__(self, documents: list[dict[str, Any]]):
        self.documents: list[dict[str, Any]] = []
        self.by_id: dict[str, dict[str, Any]] = {}
        # forward edges: parent event id -> list of child event ids
        self.children: dict[str, list[str]] = {}
        # subject index: subject -> list of (bus position, document)
        self.by_subject: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for document in documents:
            self.add(document)

    def add(self, document: dict[str, Any]) -> None:
        """Incrementally fold one further bus document into the projection.

        The projection is append-only like the bus itself: facts are never
        rewritten, so incremental extension is exact, not approximate.
        Positions are projection-local monotonic indexes; within one snapshot
        they preserve bus order for the escalation supersession questions the
        dispatcher asks.
        """

        if not isinstance(document, dict):
            return
        event_id = document.get("id")
        if isinstance(event_id, str) and event_id in self.by_id:
            # Republish/duplicate-id facts do not rewrite chain positions.
            return
        position = len(self.documents)
        self.documents.append(document)
        if isinstance(event_id, str):
            self.by_id[event_id] = document
        causation = document.get("causationid")
        if isinstance(event_id, str) and isinstance(causation, str):
            self.children.setdefault(causation, []).append(event_id)
        subject = document.get("subject")
        if isinstance(subject, str) and subject:
            self.by_subject.setdefault(subject, []).append((position, document))

    # ---- transitive traversal -------------------------------------------------

    def transitive_descendants(self, event_id: str) -> set[str]:
        """All event ids reachable by following causation edges FORWARD from ``event_id``.

        Includes resolutions caused by interventions in the cone and outputs
        of redispatched generations, because every causation edge — including
        resolution edges — is traversed indifferently.
        """

        seen: set[str] = set()
        frontier = [event_id]
        depth = 0
        while frontier and depth < MAX_CHAIN_DEPTH:
            depth += 1
            next_frontier: list[str] = []
            for current in frontier:
                for child in self.children.get(current, []):
                    if child in seen:
                        continue
                    seen.add(child)
                    next_frontier.append(child)
            frontier = next_frontier
        return seen

    def ancestors(self, event_id: str) -> set[str]:
        """All event ids reachable by following causation edges BACKWARD."""

        seen: set[str] = set()
        current = self.by_id.get(event_id)
        depth = 0
        while current is not None and depth < MAX_CHAIN_DEPTH:
            depth += 1
            causation = current.get("causationid")
            if not isinstance(causation, str) or causation in seen:
                break
            seen.add(causation)
            current = self.by_id.get(causation)
        return seen

    def in_same_chain(self, left_id: str, right_id: str) -> bool:
        """True when either event is in the other's transitive causal cone.

        Chain membership is deliberately direction-indifferent at the
        endpoint level because resolution-triggered redispatches can fork:
        two executions of the same logical work share the common ancestor,
        but the witness questions the dispatcher asks (does this trigger have
        consequence X anywhere downstream) are answered through
        :meth:`transitive_descendants` directly. This helper answers the
        narrower question of whether one fact lies in the causal lineage of
        another at all.
        """

        if left_id == right_id:
            return True
        return right_id in self.transitive_descendants(left_id) or left_id in self.transitive_descendants(right_id)

    # ---- consequence witnesses ------------------------------------------------

    def outputs_in_cone(self, event_id: str, fact_types: frozenset[str] | set[str]) -> list[dict[str, Any]]:
        """Caused facts of any of ``fact_types`` anywhere downstream of ``event_id``."""

        descendants = self.transitive_descendants(event_id)
        found: list[dict[str, Any]] = []
        for position, document in enumerate(self.documents):
            document_id = document.get("id")
            if not isinstance(document_id, str) or document_id not in descendants:
                continue
            if document.get("type") in fact_types:
                found.append(document)
        return found

    def terminal_merge_in_chain(self, event_id: str) -> dict[str, Any] | None:
        """A merge.completed anywhere in the causal cone of ``event_id``.

        Terminal causality: a merged delivery means every retry, redispatch,
        or replay of any event in the same chain must fold — never re-execute.
        """

        merges = self.outputs_in_cone(event_id, MERGE_COMPLETED_TYPES)
        if merges:
            return merges[0]
        # The triggering event can itself be upstream of the merge only
        # through ancestors in the replay-completion case (merge caused by an
        # audit that shares the chain). Walk one level up: if the event is a
        # caused fact inside a chain, its ancestors' cones are the chain too.
        for ancestor in self.ancestors(event_id):
            merges = self.outputs_in_cone(ancestor, MERGE_COMPLETED_TYPES)
            if merges:
                return merges[0]
        return None

    # ---- intervention truth ---------------------------------------------------

    def intervention_requests(self, *, subject: str | None = None) -> list[tuple[int, dict[str, Any]]]:
        """Intervention request facts, optionally filtered to one subject, in bus order."""

        found: list[tuple[int, dict[str, Any]]] = []
        if subject is not None:
            candidates = self.by_subject.get(subject, [])
        else:
            candidates = [
                (position, document)
                for position, document in enumerate(self.documents)
                if document.get("type") == INTERVENTION_REQUESTED
            ]
        for position, document in candidates:
            if document.get("type") == INTERVENTION_REQUESTED:
                found.append((position, document))
        return sorted(found, key=lambda item: item[0])

    def resolutions_for(self, intervention_id: str) -> list[tuple[int, dict[str, Any]]]:
        """Resolution facts caused by the intervention request, in bus order."""

        found: list[tuple[int, dict[str, Any]]] = []
        for position, document in enumerate(self.documents):
            if document.get("type") != INTERVENTION_RESOLVED:
                continue
            if document.get("causationid") == intervention_id:
                found.append((position, document))
        return sorted(found, key=lambda item: item[0])

    def unresolved_intervention(self, *, subject: str) -> dict[str, Any] | None:
        """The unresolved intervention request for ``subject``, if exactly one is live.

        Subject-idempotent escalation folding across restarts: if any request
        with this subject exists and has no resolution, the escalation is
        already bus reality and must never be re-published. A fully resolved
        subject returns None — the resolution path owns what happens next.
        """

        for _position, request in self.intervention_requests(subject=subject):
            request_id = request.get("id")
            if not isinstance(request_id, str):
                continue
            if not self.resolutions_for(request_id):
                return request
        return None

    def any_intervention(self, *, subject: str) -> dict[str, Any] | None:
        """First intervention request for the subject regardless of resolution state."""

        requests = self.intervention_requests(subject=subject)
        if requests:
            return requests[0][1]
        return None
