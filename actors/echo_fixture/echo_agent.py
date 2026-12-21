#!/usr/bin/env python3
"""Minimal fixture-only ACP echo actor.

This process is deliberately not a production actor. It accepts the dispatcher's
JSON prompt embedding exactly one triggering contract-fixture event, publishes
one caused contract-fixture completion fact to the configured topic, emits a
small ACP session update, and returns. Its failure modes are prompt-selected
strictly for MP-12/13 mechanical evidence.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from typing import Any

import acp
from acp.schema import (
    AgentMessageChunk,
    Implementation,
    InitializeResponse,
    NewSessionResponse,
    PromptResponse,
    TextContentBlock,
)

from ai_factory_events import EventPublisher, construct_event

COMPLETION_TYPE = "ai_factory.contract_fixture.recorded.v1"
SOURCE = "urn:ai-factory:producer:fixture-echo-actor"


def stderr(message: str) -> None:
    print(f"echo-fixture-actor: {message}", file=sys.stderr, flush=True)


class EchoFixtureAgent:
    def __init__(self) -> None:
        self.connection: Any = None

    def on_connect(self, connection: Any) -> None:
        self.connection = connection

    async def initialize(self, protocol_version: int, **_kwargs: Any) -> InitializeResponse:
        return InitializeResponse(
            protocolVersion=protocol_version,
            agentInfo=Implementation(
                name="ai-factory-echo-fixture-actor",
                title="AI factory echo fixture actor",
                version="mp1213-fixture",
            ),
        )

    async def new_session(self, cwd: str, **_kwargs: Any) -> NewSessionResponse:
        return NewSessionResponse(sessionId=f"echo-fixture-{uuid.uuid4()}")

    async def prompt(self, session_id: str, prompt: list[Any], **_kwargs: Any) -> PromptResponse:
        text = "\n".join(getattr(block, "text", "") for block in prompt)
        request = json.loads(text)
        mode = request.get("fixture_mode", "success")
        triggering_event = request["triggering_event"]
        stderr(f"received fixture prompt mode={mode} trigger={triggering_event['id']}")

        if self.connection is not None:
            await self.connection.session_update(
                session_id=session_id,
                update=AgentMessageChunk(
                    content=TextContentBlock(text=f"echo fixture mode {mode}")
                ),
            )

        if mode == "crash":
            stderr("intentional fixture crash")
            os._exit(73)
        if mode == "hang":
            stderr("intentional fixture hang")
            await asyncio.sleep(3600)
        if mode != "no-fact":
            sequence = triggering_event.get("data", {}).get("sequence_number", 1)
            completion = construct_event(
                type=COMPLETION_TYPE,
                source=SOURCE,
                actor=os.environ.get("AI_FACTORY_ECHO_ACTOR_URN", "urn:ai-factory:actor:fixture.echo"),
                caused_by=triggering_event,
                subject=triggering_event.get("subject", "contract-fixture/echo-completion"),
                data={
                    "fixture_label": "fixture-echo-completion",
                    "sequence_number": int(sequence) + 1,
                },
            )
            topic = os.environ["AI_FACTORY_OUTPUT_TOPIC"]
            with EventPublisher(topic=topic) as publisher:
                metadata = publisher.publish(completion)
            stderr(
                f"published completion {completion['id']} to {metadata.topic}:{metadata.partition}@{metadata.offset}"
            )
        return PromptResponse(stopReason="end_turn")


if __name__ == "__main__":
    asyncio.run(acp.run_agent(EchoFixtureAgent()))
