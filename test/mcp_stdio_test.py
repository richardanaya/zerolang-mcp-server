#!/usr/bin/env python3
"""End-to-end stdio MCP client for the ZeroLang linux-x86_64 server.

This script is a test harness only. The server under test is the packed
ZeroLang ELF at mcp-server/app.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp-server" / "app"


def request(method: str, req_id, params=None) -> str:
    msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    return json.dumps(msg, separators=(",", ":"))


def main() -> int:
    if not SERVER.is_file():
        print(f"missing server binary: {SERVER}", file=sys.stderr)
        return 2

    lines = [
        request(
            "initialize",
            1,
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "zerolang-mcp-test", "version": "0"},
            },
        ),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}, separators=(",", ":")),
        request("tools/list", 2),
        request("tools/call", 3, {"name": "add", "arguments": {"a": 20, "b": 22}}),
        request("tools/call", "neg", {"name": "add", "arguments": {"a": -7, "b": 3}}),
        request("tools/call", 4, {"name": "echo", "arguments": {"text": "hello"}}),
        request("tools/call", 5, {"name": "echo", "arguments": {"text": 'a"b'}}),
        request("tools/call", 6, {"name": "mul", "arguments": {}}),
        request("nope", 7),
        "not-json",
    ]
    payload = "\n".join(lines) + "\n"
    proc = subprocess.run(
        [str(SERVER)],
        input=payload.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=5,
        check=False,
    )
    stdout = proc.stdout.decode()
    sys.stdout.write(stdout)
    if proc.returncode != 0:
        print(f"server exit {proc.returncode}", file=sys.stderr)
        print(proc.stderr.decode(), file=sys.stderr)
        return 1

    responses = [json.loads(line) for line in stdout.splitlines() if line]
    errors: list[str] = []

    def expect(cond: bool, message: str) -> None:
        if not cond:
            errors.append(message)

    expect(len(responses) == 9, f"expected 9 responses, got {len(responses)}")
    if len(responses) != 9:
        print("\n".join(errors), file=sys.stderr)
        return 1

    init = responses[0]
    expect(init.get("id") == 1, "initialize id")
    result = init.get("result") or {}
    expect(result.get("protocolVersion") == "2024-11-05", "protocolVersion")
    expect(result.get("capabilities") == {"tools": {}}, "capabilities")
    expect((result.get("serverInfo") or {}).get("name") == "zerolang-mcp", "serverInfo")

    listed = responses[1]
    tools = ((listed.get("result") or {}).get("tools")) or []
    names = [tool.get("name") for tool in tools]
    expect(names == ["add", "echo"], f"tools/list names {names}")
    for tool in tools:
        expect(isinstance(tool.get("description"), str) and tool["description"], "tool description")
        expect(isinstance(tool.get("inputSchema"), dict), "tool inputSchema")

    expect(((responses[2].get("result") or {}).get("content") or [{}])[0].get("text") == "42", "add 20+22")
    expect(responses[3].get("id") == "neg", "string id")
    expect(((responses[3].get("result") or {}).get("content") or [{}])[0].get("text") == "-4", "add -7+3")
    expect(((responses[4].get("result") or {}).get("content") or [{}])[0].get("text") == "hello", "echo hello")
    expect(((responses[5].get("result") or {}).get("content") or [{}])[0].get("text") == 'a"b', "echo escaped quote")
    expect(((responses[6].get("result") or {}).get("content") or [{}])[0].get("text") == "unknown tool", "unknown tool")
    expect((responses[7].get("error") or {}).get("code") == -32601, "method not found")
    expect(responses[8].get("id") is None, "parse error id")
    expect((responses[8].get("error") or {}).get("code") == -32700, "parse error")

    if errors:
        print("FAIL", file=sys.stderr)
        for item in errors:
            print(f"  {item}", file=sys.stderr)
        return 1
    print("PASS 9 responses", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
