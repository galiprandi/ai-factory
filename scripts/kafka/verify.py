#!/usr/bin/env python3

import sys

from common import (
    REQUIRED_TOPICS,
    collect_topic_verification,
    create_admin_client,
    required_bootstrap_servers,
    run_command,
    write_json_report,
)

OPERATION = "kafka verify"


def main() -> int:
    bootstrap_servers = required_bootstrap_servers()
    admin = create_admin_client(bootstrap_servers)
    verification = collect_topic_verification(admin, bootstrap_servers)

    report = {
        "status": "ok" if verification["exact"] else "fail",
        "operation": "verify",
        "bootstrapServers": bootstrap_servers,
        "requiredTopics": list(REQUIRED_TOPICS),
        "presentRequiredTopics": verification["present_required_topics"],
        "missingRequiredTopics": verification["missing_required_topics"],
        "unexpectedFactoryTopics": verification["unexpected_factory_topics"],
        "unrelatedTopics": verification["unrelated_topics"],
        "note": "unrelatedTopics are metadata names only; their contents are not consumed.",
    }
    write_json_report(report)

    if not verification["exact"]:
        print(
            "kafka verify failed: the ai-factory namespace does not contain exactly the approved topics.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_command(OPERATION, main))
