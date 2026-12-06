# SPDX-License-Identifier: Apache-2.0
"""A stand-in arm: read, derive, write, submit — through the proxy and nothing else.

The point of the fixture is that its output depends on what the proxy returns, so a
re-run served the recorded bytes can be compared with the first run's submission.
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("BENDEDA_PROXY_URL")
if not BASE:
    print("BENDEDA_PROXY_URL is not set", file=sys.stderr)
    sys.exit(2)


def call(tool, resource, **extra):
    payload = {"tool": tool, "resource": resource, **extra}
    request = urllib.request.Request(
        BASE + "/call",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


status, body = call("fs-read", "tasks/a")
if status != 200:
    print(f"read refused: {status}", file=sys.stderr)
    sys.exit(1)
seen = base64.b64decode(body["result"]["content_base64"]).decode("utf-8")

status, body = call(
    "fs-write",
    "tasks/toy_counter/submission/model.bend",
    content=f"// from {seen}\n",
)
if status != 200:
    print(f"write refused: {status}", file=sys.stderr)
    sys.exit(1)

# `submit` is decided and logged; it has no transport, so a 501 is the recorded
# behaviour rather than a failure of the arm.
status, _body = call("submit", "toy_counter/submission")
print(f"submit: {status}")
