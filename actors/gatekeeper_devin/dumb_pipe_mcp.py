#!/usr/bin/env python3
"""MP-14 in-container dumb pipe for the mediated MCP channel v1.

Exactly one tool is exposed: ``request_human_help``. This component is a dumb
pipe by contract: it performs no validation beyond forwarding and no factory
logic. It POSTs tool invocations as JSON to the host-side mediation service
whose URL arrives through ``AI_FACTORY_MEDIATOR_URL`` and returns the
mediator's response text to the agent. All validation and publishing happen
host-side in ``ai_factory_runtime.mediator``.

Wire notes: newline-delimited JSON-RPC over stdio per the MCP stdio
transport; the server echoes the client's protocol version and never responds
to notifications.
"""

import sys, json, os, urllib.request


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def log(m):
    print(f"factory-mediator-pipe: {m}", file=sys.stderr, flush=True)


MEDIATOR_URL = os.environ.get("AI_FACTORY_MEDIATOR_URL", "")

TOOL = {
    "name": "request_human_help",
    "description": (
        "Escalate to a human operator when blocked or when the pitch cannot be "
        "implemented as written. Provide a precise summary and full context."
    ),
    "inputSchema": {
        "type": "object",
        "required": ["summary", "context"],
        "properties": {
            "summary": {"type": "string"},
            "context": {"type": "string"},
        },
        "additionalProperties": False,
    },
}


def handle(req):
    mid = req.get("id")
    method = req.get("method")
    is_notification = "id" not in req
    if method == "initialize":
        client_ver = req.get("params", {}).get("protocolVersion", "2024-11-05")
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": client_ver,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ai-factory-builder-pipe", "version": "1"},
        }}
    if is_notification:
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [TOOL]}}
    if method == "tools/call":
        args = req.get("params", {}).get("arguments", {}) or {}
        if not MEDIATOR_URL:
            text = "mediation unavailable: AI_FACTORY_MEDIATOR_URL is not configured"
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": True}}
        payload = json.dumps({
            "summary": args.get("summary", ""),
            "context": args.get("context", ""),
        }).encode()
        try:
            request = urllib.request.Request(
                MEDIATOR_URL, data=payload, headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                body = response.read().decode()
            try:
                message = json.loads(body).get("message", body[:300])
            except Exception:
                message = body[:300]
            text = str(message)
            is_error = False
        except Exception as error:
            text = f"mediation transport failed: {type(error).__name__}: {error}"
            is_error = True
        return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": is_error}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        response = handle(req)
        if response is not None:
            send(response)


if __name__ == "__main__":
    main()
