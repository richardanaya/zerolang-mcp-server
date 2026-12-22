# Intent: zerolang-mcp-http

## Purpose

Serve MCP Streamable HTTP on `127.0.0.1:8787` from a standalone Linux x86-64 static PIE authored as hex bytes in `src/x86_64/mcp-http.hex`.

## Behavior

1. Listen on `127.0.0.1:8787` and accept one HTTP/1.1 connection at a time.
2. Accept `POST /mcp` with a `Content-Length` body of at most 4096 request bytes.
3. Answer `initialize`, `tools/list`, and `tools/call` for the single tool `add`.
4. Answer `notifications/initialized` with HTTP 202 and an empty body.
5. Unknown methods return JSON-RPC `-32601`. Malformed JSON returns `-32700`.
6. `GET /mcp` returns 405. `POST` to any other path returns 404.
7. Close each connection after one response.

## Verification

- `zero pack --executable` produces the static PIE.
- `zero verify-elf --layout standalone --require-guard-gaps` checks the image and the socket syscall allowlist.
