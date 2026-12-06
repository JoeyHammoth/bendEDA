# SPDX-License-Identifier: Apache-2.0
"""A minimal stdio MCP server: initialize, then echo the tools/call arguments.

It is the smallest thing that speaks the handshake the transport performs, so the
test fails when the transport stops doing it rather than when a real server does.
"""

import json
import sys


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    message = json.loads(line)
    method = message.get("method")
    if method == "initialize":
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "echo", "version": "0"},
                },
            }
        )
    elif method == "tools/call":
        arguments = message.get("params", {}).get("arguments", {})
        send(
            {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(arguments, sort_keys=True)}
                    ]
                },
            }
        )
