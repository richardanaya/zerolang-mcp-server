#!/usr/bin/env python3
"""End-to-end HTTP client for the ZeroLang Linux x86_64 Streamable HTTP MCP server.

This script is a test harness only. The server under test is the packed
ZeroLang ELF at mcp-http/app, listening on 127.0.0.1:8787.
"""

from __future__ import annotations

import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp-http" / "app"
HOST = "127.0.0.1"
PORT = 8787


def wait_for_port(timeout: float = 3.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        sock = socket.socket()
        sock.settimeout(0.2)
        try:
            sock.connect((HOST, PORT))
            sock.close()
            return
        except OSError:
            time.sleep(0.05)
        finally:
            sock.close()
    raise RuntimeError(f"server did not listen on {HOST}:{PORT}")


def request(method: str, path: str, body: bytes | None) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=3)
    headers: dict[str, str] = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(body))
    conn.request(method, path, body=body, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    header_map = {key.lower(): value for key, value in resp.getheaders()}
    status = resp.status
    conn.close()
    return status, header_map, data


def rpc(method: str, req_id, params=None) -> bytes:
    msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        msg["params"] = params
    return json.dumps(msg, separators=(",", ":")).encode()


def main() -> int:
    if not SERVER.is_file():
        print(f"missing server binary: {SERVER}", file=sys.stderr)
        return 2

    proc = subprocess.Popen(
        [str(SERVER)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    errors: list[str] = []
    transcript: list[dict] = []

    def expect(cond: bool, message: str) -> None:
        if not cond:
            errors.append(message)

    def record(name: str, status: int, headers: dict[str, str], body: bytes) -> None:
        transcript.append(
            {
                "case": name,
                "status": status,
                "content_length": headers.get("content-length"),
                "content_type": headers.get("content-type"),
                "connection": headers.get("connection"),
                "body": body.decode("utf-8", errors="replace"),
            }
        )
        print(f"{name}: {status} content-length={headers.get('content-length')} body={body.decode('utf-8', errors='replace')}")

    try:
        wait_for_port()

        status, headers, body = request("POST", "/mcp", rpc("initialize", 1, {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "zerolang-mcp-http-test", "version": "0"},
        }))
        record("initialize", status, headers, body)
        expect(status == 200, f"initialize status {status}")
        expect(headers.get("content-type") == "application/json", "initialize content-type")
        expect(headers.get("content-length") == str(len(body)), "initialize content-length")
        expect(headers.get("connection") == "close", "initialize connection close")
        init = json.loads(body)
        expect(init.get("id") == 1, "initialize id")
        expect(init.get("result", {}).get("protocolVersion") == "2024-11-05", "protocolVersion")
        expect(init.get("result", {}).get("serverInfo", {}).get("name") == "zerolang-mcp", "server name")

        note = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}, separators=(",", ":")).encode()
        status, headers, body = request("POST", "/mcp", note)
        record("notifications/initialized", status, headers, body)
        expect(status == 202, f"initialized status {status}")
        expect(headers.get("content-length") == "0", "initialized content-length")
        expect(body == b"", "initialized empty body")

        status, headers, body = request("POST", "/mcp", rpc("tools/list", 2))
        record("tools/list", status, headers, body)
        expect(status == 200, f"tools/list status {status}")
        expect(headers.get("content-type") == "application/json", "tools/list content-type")
        expect(headers.get("content-length") == str(len(body)), "tools/list content-length")
        listed = json.loads(body)
        names = [tool.get("name") for tool in listed.get("result", {}).get("tools", [])]
        expect(names == ["add"], f"tools/list names {names}")

        status, headers, body = request("POST", "/mcp", rpc("tools/call", 3, {"name": "add", "arguments": {"a": 20, "b": 22}}))
        record("tools/call add 20+22", status, headers, body)
        expect(status == 200, f"add status {status}")
        expect(headers.get("content-length") == str(len(body)), "add content-length")
        added = json.loads(body)
        expect(added.get("result", {}).get("content", [{}])[0].get("text") == "42", "add 20+22")

        status, headers, body = request("POST", "/mcp", rpc("tools/call", "neg", {"name": "add", "arguments": {"a": -7, "b": 3}}))
        record("tools/call add -7+3", status, headers, body)
        expect(status == 200, f"negative add status {status}")
        expect(headers.get("content-length") == str(len(body)), "negative add content-length")
        neg = json.loads(body)
        expect(neg.get("id") == "neg", "negative add id")
        expect(neg.get("result", {}).get("content", [{}])[0].get("text") == "-4", "add -7+3")

        status, headers, body = request("POST", "/mcp", rpc("tools/call", 4, {"name": "mul", "arguments": {}}))
        record("tools/call unknown tool", status, headers, body)
        expect(status == 200, f"unknown tool status {status}")
        expect(headers.get("content-length") == str(len(body)), "unknown tool content-length")
        unknown = json.loads(body)
        expect(unknown.get("result", {}).get("content", [{}])[0].get("text") == "unknown tool", "unknown tool text")

        status, headers, body = request("POST", "/mcp", rpc("nope", 7))
        record("unknown method", status, headers, body)
        expect(status == 200, f"unknown method status {status}")
        expect(headers.get("content-length") == str(len(body)), "unknown method content-length")
        missing = json.loads(body)
        expect(missing.get("error", {}).get("code") == -32601, "method not found")

        status, headers, body = request("POST", "/mcp", b"not-json")
        record("malformed JSON", status, headers, body)
        expect(status == 200, f"malformed status {status}")
        expect(headers.get("content-length") == str(len(body)), "malformed content-length")
        parsed = json.loads(body)
        expect(parsed.get("error", {}).get("code") == -32700, "parse error")

        status, headers, body = request("GET", "/mcp", None)
        record("GET /mcp", status, headers, body)
        expect(status == 405, f"GET status {status}")
        expect(headers.get("content-length") == "0", "GET content-length")
        expect(body == b"", "GET empty body")

        status, headers, body = request("POST", "/other", rpc("initialize", 1, {}))
        record("POST /other", status, headers, body)
        expect(status == 404, f"POST /other status {status}")
        expect(headers.get("content-length") == "0", "POST /other content-length")
        expect(body == b"", "POST /other empty body")

        # Split the HTTP request across two writes to exercise partial TCP reads.
        payload = rpc("tools/call", 8, {"name": "add", "arguments": {"a": 19, "b": 23}})
        head = (
            b"POST /mcp HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(payload)).encode() + b"\r\n"
            b"\r\n"
        )
        sock = socket.create_connection((HOST, PORT), timeout=3)
        sock.sendall(head)
        time.sleep(0.05)
        sock.sendall(payload)
        raw = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            raw += chunk
        sock.close()
        header_blob, _, split_body = raw.partition(b"\r\n\r\n")
        status_line = header_blob.split(b"\r\n", 1)[0].decode()
        transcript.append({"case": "split read add 19+23", "status_line": status_line, "body": split_body.decode()})
        print(f"split read add 19+23: {status_line} body={split_body.decode()}")
        expect(status_line.startswith("HTTP/1.1 200"), f"split status {status_line}")
        split = json.loads(split_body)
        expect(split.get("result", {}).get("content", [{}])[0].get("text") == "42", "split add 19+23")
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)

    results = ROOT / "test" / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "http-e2e.json").write_text(json.dumps(transcript, indent=2) + "\n")
    if errors:
        (results / "http-e2e-stderr.txt").write_text("\n".join(errors) + "\n")
        print("FAIL", file=sys.stderr)
        print("\n".join(errors), file=sys.stderr)
        return 1
    (results / "http-e2e-stderr.txt").write_text("PASS\n")
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
