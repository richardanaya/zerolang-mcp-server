# Intent: zerolang-mcp

## Purpose

Serve a newline-delimited JSON-RPC 2.0 MCP session on stdin/stdout from a standalone Linux x86-64 static PIE executable authored as hex bytes in `src/x86_64/mcp.hex`.

## Behavior

1. Read one request line at a time from stdin, up to 3056 bytes.
2. Answer `initialize` with protocol version `2024-11-05`, `capabilities.tools`, and server info `zerolang-mcp` `0.1.0`.
3. Ignore `notifications/initialized` and other requests that omit `id`.
4. Answer `tools/list` with `add` and `echo`.
5. `tools/call` `add` parses integer arguments `a` and `b` and returns their sum as text.
6. `tools/call` `echo` returns the `text` argument, copying a backslash escape through to the response.
7. Unknown methods return JSON-RPC `-32601`. Lines that are not a JSON object, or that lack a `method`, return `-32700`.
8. Exit 0 on stdin EOF.

## Verification

- `zero pack --executable` produces the static PIE.
- `zero verify-elf --layout standalone --require-guard-gaps` checks the image, W^X, the guard gap, instruction decode, and that every `syscall` number is in `allowed_syscalls` (`read`, `write`, `exit_group`).
- Pure helpers are separate ranges so they can be inspected independently of the syscall loop.
