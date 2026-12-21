"""Offline tests for the MP-14 host-side help-request mediator.

The offline suite hard-disables all socket traffic, so these tests exercise
the mediator's validation and publication logic directly rather than the
loopback HTTP transport (which is a dumb pipe exercised in the live evidence).
"""

from __future__ import annotations

import unittest

from ai_factory_runtime.mediator import HelpRequestMediator

TRIGGERING = {
    "id": "11111111-2222-4333-8444-555555555555",
    "type": "ai_factory.pitch.approved.v1",
    "correlationid": "11111111-2222-4333-8444-555555555555",
    "data": {"title": "t", "pitch_text": "p"},
}


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[dict] = []

    def publish(self, event):
        self.published.append(event)

        class Meta:
            topic = "ai-factory.events.v1"
            partition = 0
            offset = len(self.published)

        return Meta()


def make_mediator(publisher) -> HelpRequestMediator:
    return HelpRequestMediator(
        publisher=publisher,
        triggering_event=TRIGGERING,
        actor_urn="urn:ai-factory:actor:builder.devin",
    )


class MediatorValidationTest(unittest.TestCase):
    def test_valid_payload_passes(self):
        mediator = make_mediator(FakePublisher())
        valid, reason = mediator._validate_payload({"summary": "s", "context": "c"})
        self.assertTrue(valid)
        self.assertEqual(reason, "")

    def test_invalid_payloads_fail(self):
        mediator = make_mediator(FakePublisher())
        for bad in (
            {"summary": "", "context": "x"},
            {"summary": "x"},
            {"context": "x"},
            {"summary": "x", "context": "y", "extra": "nope"},
            "not-an-object",
            {"summary": "  ", "context": "c"},
        ):
            valid, reason = mediator._validate_payload(bad)
            self.assertFalse(valid, msg=str(bad))
            self.assertTrue(reason, msg=str(bad))


class MediatorPublicationTest(unittest.TestCase):
    def test_help_request_is_published_through_contract_shaped_event(self):
        publisher = FakePublisher()
        mediator = make_mediator(publisher)
        record = mediator._publish_help_request({"summary": "blocked on X", "context": "details here"})
        self.assertEqual(len(publisher.published), 1)
        event = publisher.published[0]
        self.assertEqual(event["type"], "ai_factory.human_intervention.requested.v1")
        self.assertEqual(event["causationid"], TRIGGERING["id"])
        self.assertEqual(event["correlationid"], TRIGGERING["correlationid"])
        self.assertEqual(event["actor"], "urn:ai-factory:actor:builder.devin")
        self.assertEqual(event["source"], "urn:ai-factory:producer:builder-mediator")
        self.assertEqual(event["data"]["summary"], "blocked on X")
        self.assertEqual(event["data"]["context"], "details here")
        self.assertIsInstance(event["data"]["options"], list)
        self.assertEqual(record["event_id"], event["id"])
        self.assertEqual(len(mediator.requests), 1)

    def test_published_event_passes_contract_validation(self):
        from ai_factory_events import validate_event

        publisher = FakePublisher()
        mediator = make_mediator(publisher)
        mediator._publish_help_request({"summary": "blocked", "context": "ctx"})
        event = publisher.published[0]
        issues = validate_event(event)
        self.assertEqual(list(issues), [])


if __name__ == "__main__":
    unittest.main()
