# zerolang-mcp-server

Experimental MCP servers for Linux x86_64, authored strictly as ZeroLang hex bytes.

Two standalone static PIE images are included:

- `mcp-server/app` speaks newline-delimited JSON-RPC 2.0 on stdin/stdout and implements `initialize`, `notifications/initialized`, `tools/list`, and `tools/call` for `add` and `echo`.
- `mcp-http/app` speaks MCP Streamable HTTP on `127.0.0.1:8787` and implements the same methods for a single tool, `add`.

ZeroLang toolchain used for this build:

- Repository: `https://github.com/vercel-labs/zerolang.git`
- Branch: `main`
- Commit: `624a3a15cc65abf08c1855d596d2d144b42148e8` (`Prove the 0grep AVX-512 kernels (#729)`)
- CLI: `zero 0.15.0`

The bottleneck report is in [BOTTLENECKS.md](BOTTLENECKS.md).

## What runs

Both images are ELF64 LSB pie executables, statically linked, with no dynamic interpreter:

- `PT_LOAD` read-only headers and response fragments at vaddr `0x0`
- 4 KiB unmapped guard gap
- `PT_LOAD` executable code at vaddr `0x2000`
- `PT_GNU_STACK` read/write, non-executable

The stdio server uses `read`, `write`, and `exit_group`.

The HTTP server uses `rt_sigaction`, `socket`, `setsockopt`, `bind`, `listen`, `accept`, `read`, `write`, `close`, and `exit_group`. It listens on `127.0.0.1:8787`, handles one HTTP/1.1 request per connection, and closes the connection after the response.

The user environment for this experiment is Omarchy / Arch Linux x86_64. Neither image links glibc or any Arch package. A Linux x86_64 kernel is enough to run them. This repository was built and tested on an x86_64 Linux VM with that same syscall set.

## Build with vercel-labs/zerolang

Node 24 or newer is required by current `zerolang` `main`.

```sh
git clone https://github.com/vercel-labs/zerolang.git /tmp/zerolang
cd /tmp/zerolang
git checkout 624a3a15cc65abf08c1855d596d2d144b42148e8
pnpm install
pnpm build
export PATH="/tmp/zerolang/dist:$PATH"

cd /path/to/zerolang-mcp-server
zero pack --file mcp-server/src/x86_64/mcp.hex --out mcp-server/app --executable
zero verify-elf --elf mcp-server/app --project mcp-server --layout standalone --require-guard-gaps --json
python3 test/mcp_stdio_test.py

zero pack --file mcp-http/src/x86_64/mcp-http.hex --out mcp-http/app --executable
zero verify-elf --elf mcp-http/app --project mcp-http --layout standalone --require-guard-gaps --json
python3 test/mcp_http_test.py
```

`zero verify --project` and `zero run-elf --project` currently assume the pinned leaf envelope, so they refuse these standalone images with `elf-envelope`. The standalone check that applies is `zero verify-elf --layout standalone`.

`zero run-elf --unverified` can execute the stdio image. The same command cannot run the HTTP image: the guest seccomp filter does not allow `socket`, and the process dies with `SIGSYS` exit 159.

## Source layout

- `mcp-server/src/x86_64/mcp.hex` — stdio ELF header, rodata, `server_main`, and pure helpers
- `mcp-server/project.json` — stdio ranges and `allowed_syscalls`
- `mcp-http/src/x86_64/mcp-http.hex` — HTTP ELF header, rodata, `http_main`, and pure helpers
- `mcp-http/project.json` — HTTP ranges and socket `allowed_syscalls`
- `test/mcp_stdio_test.py` — external stdio client used only to drive the stdio binary
- `test/mcp_http_test.py` — external HTTP client used only to drive the HTTP binary
- `test/results/` — recorded verify, e2e, and ELF inspection output

`server_main` and `http_main` never return. Helpers `find_eoh`, `find_lit`, `skip_ws`, `find_key`, `parse_i64`, and `match_quoted` are call-only pure leaves.

## Run the stdio server on Omarchy

Build or copy `mcp-server/app`, mark it executable, and point the client at that binary. Example client config:

```json
{
  "mcpServers": {
    "zerolang": {
      "command": "/absolute/path/to/zerolang-mcp-server/mcp-server/app"
    }
  }
}
```

The process reads one JSON-RPC object per line from stdin and writes one response line to stdout. Notifications produce no response. Stderr stays unused.

Manual session:

```sh
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"add","arguments":{"a":20,"b":22}}}' \
  | ./mcp-server/app
```

## Run the HTTP server on Omarchy

```sh
./mcp-http/app
```

The server listens on `127.0.0.1:8787`. The port is fixed in the image. There is no command-line argument.

```sh
curl -sS -D- http://127.0.0.1:8787/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'
```

`POST /mcp` is the MCP endpoint. `notifications/initialized` returns `HTTP/1.1 202 Accepted` with `Content-Length: 0`. Other JSON-RPC calls return `HTTP/1.1 200 OK` and `Content-Type: application/json`.

## Protocol coverage

| Request | Stdio | HTTP |
| --- | --- | --- |
| `initialize` | `protocolVersion` `2024-11-05`, `capabilities.tools`, server `zerolang-mcp` `0.1.0` | same JSON body, `HTTP/1.1 200 OK` |
| `notifications/initialized` | no response | `HTTP/1.1 202 Accepted`, empty body |
| `tools/list` | `add` and `echo` | `add` only |
| `tools/call` `add` | parses integer `a` and `b`, returns the sum as text | same result in an HTTP JSON body |
| `tools/call` `echo` | returns `text`, including a copied backslash escape | not implemented; treated as an unknown tool |
| unknown method | `-32601` Method not found | HTTP 200 with `-32601` |
| body that is not a JSON object | `-32700` Parse error | HTTP 200 with `-32700` |
| `GET /mcp` | not applicable | `HTTP/1.1 405 Method Not Allowed` |
| `POST` to another path | not applicable | `HTTP/1.1 404 Not Found` |

Stdio limits: one request line up to 3056 bytes, compact JSON, request `id` copied until comma, `}`, or space.

HTTP framing limits: one request per connection, request buffer capped at 4096 bytes, `Content-Length` required and matched as the exact header name `Content-Length:`, header/body split on `\r\n\r\n`, and partial TCP reads accumulated until the declared body is present. Chunked transfer encoding, keep-alive, SSE, and TLS are not implemented.
