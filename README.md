# zerolang-mcp-server

Experimental MCP server for Linux x86_64, authored strictly as ZeroLang hex bytes.

The server is a standalone static PIE. It speaks newline-delimited JSON-RPC 2.0 on stdin/stdout and implements `initialize`, `notifications/initialized`, `tools/list`, and `tools/call` for `add` and `echo`.

ZeroLang toolchain used for this build:

- Repository: `https://github.com/vercel-labs/zerolang.git`
- Branch: `main`
- Commit: `624a3a15cc65abf08c1855d596d2d144b42148e8` (`Prove the 0grep AVX-512 kernels (#729)`)
- CLI: `zero 0.15.0`

The bottleneck report is in [BOTTLENECKS.md](BOTTLENECKS.md).

## What runs

`mcp-server/app` is the packed image. It is an ELF64 LSB pie executable, statically linked, with no dynamic interpreter:

- `PT_LOAD` read-only headers and JSON fragments at vaddr `0x0`
- 4 KiB unmapped guard gap
- `PT_LOAD` executable code at vaddr `0x2000`
- `PT_GNU_STACK` read/write, non-executable

Syscalls used: `read`, `write`, `exit_group`.

The user environment for this experiment is Omarchy / Arch Linux x86_64. The image does not link glibc or any Arch package. A Linux x86_64 kernel is enough to run it. This repository was built and tested on an x86_64 Linux VM with that same syscall set.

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
```

`zero verify --project` and `zero run-elf --project` currently assume the pinned leaf envelope, so they refuse this standalone image with `elf-envelope`. The standalone check that applies is `zero verify-elf --layout standalone`.

`zero run-elf --unverified` can execute the image. A verified `run-elf --project` cannot, because project verification still uses the envelope layout.

## Source layout

- `mcp-server/src/x86_64/mcp.hex` — ELF header, rodata, `server_main`, and pure helpers
- `mcp-server/project.json` — ranges and `allowed_syscalls`
- `mcp-server/intent.md` — intended behavior
- `test/mcp_stdio_test.py` — external stdio client used only to drive the binary
- `test/results/` — recorded verify, e2e, and ELF inspection output

`server_main` never returns. Helpers `skip_ws`, `find_key`, `parse_i64`, and `match_quoted` are call-only pure leaves.

## Wire into an MCP client on Omarchy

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

## Protocol coverage

| Request | Behavior |
| --- | --- |
| `initialize` | `protocolVersion` `2024-11-05`, `capabilities.tools`, server `zerolang-mcp` `0.1.0` |
| `notifications/initialized` | no response |
| `tools/list` | `add` and `echo` with descriptions and `inputSchema` |
| `tools/call` `add` | parses integer `a` and `b`, returns the sum as text |
| `tools/call` `echo` | returns `text`, including a copied backslash escape |
| unknown method | `-32601` Method not found |
| line that is not a JSON object | `-32700` Parse error |

Limits: one request line up to 3056 bytes, compact JSON, request `id` copied until comma, `}`, or space. Streamable HTTP / SSE is not implemented; see BOTTLENECKS.md.
