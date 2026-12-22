# Bottlenecks: building an MCP server with ZeroLang on Linux x86_64

Toolchain: `vercel-labs/zerolang` `main` at `624a3a15cc65abf08c1855d596d2d144b42148e8`, CLI `zero 0.15.0`.

Outcome: a Linux x86_64 stdio MCP server and a Linux x86_64 Streamable HTTP MCP server were authored as hex, packed with `zero pack --executable`, accepted by `zero verify-elf --layout standalone --require-guard-gaps`, and passed the end-to-end sessions in `test/mcp_stdio_test.py` and `test/mcp_http_test.py`. Both images are static PIEs with no dynamic linker, which is the right shape for Omarchy / Arch x86_64. The HTTP server listens on `127.0.0.1:8787` and serves only the `add` tool. The project lifecycle, envelope runner, leaf prover, and guest syscall filter still stop short of a practical MCP workflow. Native Linux can run the HTTP image. `zero run-elf` and `guest-exec` cannot.

## Hard blockers

### 1. The project lifecycle cannot author a syscall program

`zero new`, `zero create`, and `zero write` verify leaves. A raw `syscall` is rejected before a project exists:

```text
zero create /tmp/zl-sys --range main:0:128 --leaf "b8 e7 00 00 00 31 ff 0f 05"
opcode-not-allowed: syscall: raw system calls are not part of the leaf ABI
```

`zero build` does not exist:

```text
zero build
{"ok":false,"error":"unknown-command","command":"build"}
```

The default `elf64-pie` template is a 128-byte leaf whose envelope reads stdin and prints a decimal integer. That ABI cannot emit JSON-RPC. The working path is the one used by `examples/pingpong`: hand-author a standalone ELF in hex, `zero pack --executable`, and keep `allowed_syscalls` in `project.json`. The shipped skill says never to hand-edit `project.json`, and no CLI flag writes `allowed_syscalls`.

### 2. `zero verify --project` can clear the envelope, and `zero run-elf` cannot

`zero verify-elf --layout standalone --require-guard-gaps` accepts `mcp-server/app`. The default project verify still assumes the pinned envelope:

```text
zero verify --project mcp-server
elf-envelope: the envelope byte at offset 0 is not the pinned byte
```

`zero verify --project` does accept `--layout standalone`. That clears `elf-envelope` and the ELF check reports `verified`. The command still fails, because range verification then applies the `zerolang-func-v2` leaf rules:

```text
zero verify --project mcp-server --layout standalone
range server_main: syscall: raw system calls are not part of the zerolang-func-v2 profile
```

The same run also reports `skip_ws` as a verified leaf, and `find_key`, `parse_i64`, and `match_quoted` as `non-monotone-back-edge`.

`zero run-elf` has no `--layout` flag. Passing one is a usage error. With `--project`, it always verifies the image as an envelope program:

```text
zero run-elf --elf mcp-server/app --project mcp-server
elf-envelope: the envelope byte at offset 0 is not the pinned byte

zero run-elf --elf mcp-server/app --project mcp-server --layout standalone
usage: --layout
```

`zero run-elf --unverified` does run the server and returns a valid `initialize` result, with `"verified": false`. A verified stdio session through the ZeroLang runner is therefore unavailable for this image.

### 3. Networked MCP verifies, runs natively, and dies under `guest-exec`

The HTTP image `mcp-http/app` passed:

```text
zero verify-elf --elf mcp-http/app --project mcp-http --layout standalone --require-guard-gaps
ok=true code=verified message=ELF64 image verified
sha256=sha256:86df3a2c085ee885cf32b2f8c51a1f6cbc85bffa5c131c8d95c0848f9d1d3d86
hardening={'wx': True, 'nx_stack': True, 'guard_gaps': True, 'cet_ibt': False, 'cet_shstk': False, 'entry_endbr64': False}
```

The verified syscall sites are `rt_sigaction`, `socket`, `setsockopt`, `bind`, `listen`, `accept`, `read`, `write`, `close`, and `exit_group`. A native run on this Linux x86_64 VM listened on `127.0.0.1:8787` and passed `test/mcp_http_test.py`.

`zero verify-elf` also accepted the same image after the `accept` site was rewritten, one syscall at a time, to `accept4`, `poll`, `select`, `epoll_create1`, `epoll_ctl`, `epoll_wait`, or `shutdown`, with that name declared in `allowed_syscalls`. Those probes are recorded in `test/results/http-syscall-probes.json`. The verifier rejected the same `poll` rewrite when `poll` was left out of `allowed_syscalls`:

```text
raw syscall poll (nr 7) at image offset 4358 in authored http_main is not in allowed_syscalls
```

`io_uring_setup` is outside the catalog:

```text
unknown syscall "io_uring_setup" in allowed_syscalls for target linux-x86_64
```

So the verifier is not the networking blocker for a sequential TCP server, and it would also accept the syscall numbers a concurrent `epoll` server needs. The runner is the blocker.

```text
zero run-elf --elf mcp-http/app --project mcp-http
elf-envelope: the envelope byte at offset 0 is not the pinned byte

zero run-elf --elf mcp-http/app --unverified
outcome: seccomp, signal SIGSYS, exit 159

guest-exec --elf mcp-http/app --allow-syscalls socket
{"ok":false,"error":"unknown-syscall","detail":"socket"}

guest-exec --elf mcp-http/app --allow-syscalls elf-static
outcome: seccomp, signal SIGSYS, exit 159
```

`guest-exec --allow-syscalls` also returned `unknown-syscall` for `accept`, `accept4`, `poll`, `epoll_wait`, `shutdown`, `setsockopt`, `bind`, and `listen`. The default `elf-static` filter is `read`, `write`, `writev`, `openat`, `close`, `lseek`, `fstat`, `dup*`, `fcntl`, `newfstatat`, `getdents64`, `readlinkat`, `mmap`, `munmap`, `mprotect`, `brk`, `arch_prctl`, `set_tid_address`, `set_robust_list`, `rseq`, `prlimit64`, `getrandom`, `futex`, `rt_sigreturn`, `ioctl`, `exit`, `exit_group`.

The earlier pingpong check matches this HTTP image: `verify-elf` can name the socket syscalls, and `guest-exec` cannot run them. Until that gap closes, Streamable HTTP can be verified as bytes and executed only as a native Linux process.

The stdio server only needs `read`, `write`, and `exit_group`. Those three are accepted by both `verify-elf` and `guest-exec`, and the initialize call succeeded under seccomp.

## Major friction

### 4. JSON and HTTP are hand-written; string and arena catalog bundles already exist

There is no JSON parser or HTTP catalog. Request handling in these images is a scan for quoted keys, a quoted-method compare, and an integer parse. Response bodies are fixed rodata fragments with the request `id` and tool result spliced in by separate `write` syscalls.

ZeroLang does ship 95 verified catalog bundles for strings, integer parsing and formatting, memory operations, and arena allocation. The set includes `catalog/core/strlen`, `memchr`, `memcpy`, `parse_i64_dec`, `fmt_i64_dec`, `catalog/arena/alloc`, and `catalog/sys/write_all`. This experiment did not place those bundles.

Two constraints kept them out of the standalone images. `zero catalog place` requires a published project revision; a project with no published revision that names a placement is `placement-untrusted`. And in an `allowed_syscalls` image, a returning authored helper still cannot write memory (Section 6). `memcpy` and `fmt_i64_dec` are `mem_write` routines, so copying those bytes into an authored returning range still hits that rule.

The hand-written MCP subset is enough for compact messages. It is not a general JSON implementation:

- request lines are capped at 3056 bytes
- `id` copy stops at comma, `}`, or space
- object structure is not validated beyond a leading `{` and a `method` key
- `echo` copies a backslash and the next byte; it does not implement the full JSON escape set

### 5. These scanner loops fail `verify-leaf` as written

`skip_ws` verifies as a leaf. `find_key`, `parse_i64`, and `match_quoted` do not, under `zerolang-func-v2` or `zerolang-module-v1`:

```text
find_key:     non-monotone-back-edge  counter r11  offset 134
parse_i64:    non-monotone-back-edge  counter rdx  offset 50
match_quoted: non-monotone-back-edge  counter r10  offset 43
```

Those three helpers take a caller-supplied index or bound in `rdx`, `r9`, or `rcx`. At leaf entry those registers are `top`, so the verifier cannot bound the loop counter. Scanners that start from the leaf buffer and length do pass `verify-leaf`: `skip_ws`, `examples/pingpong`'s `http_eoh_scan`, and `catalog/core/parse_i64_dec`. A multi-parameter helper can also be checked with a contract, via `zero catalog verify --contract`.

`zero verify --project --layout standalone` reports the same three failures, plus `syscall: raw system calls are not part of the zerolang-func-v2 profile` for `server_main`. The standalone ELF verifier does not require those leaf loop proofs. The image can be accepted as a whole program while these authored scanners remain unproved.

`zero --experimental=prove` can prove a pure leaf against a `zerolang-spec-v1` spec and proof hints. `server_main` contains `syscall` and a non-terminating read loop, which pingpong already documents as outside that prover.

### 6. `syscall` does not terminate fallthrough, and helper returns are tightly constrained

The first standalone verify of this server failed with:

```text
elf-syscall: uncontrolled return at offset 5887 in authored skip_ws prevents proving constant syscall numbers
```

`server_main` ended in `exit_group`. The decoder does not mark `syscall` as terminating, and `skip_ws` was packed immediately after it, so the verifier treated the helper as reachable by fallthrough. The fix was an explicit `jmp` after the final syscall, the same shape pingpong uses when `server_main` ends in `jmp`.

A returning helper must also be entered only by `call` to its first byte, and its body may not call, write memory, change `rsp`, or issue a syscall. That rules out ordinary callee-saved spills and any helper that wants to `write` a response itself.

### 7. HTTP/1.1 framing is manual, and the verifier rejects a normal append helper

The HTTP server had to parse a request line, find `\r\n\r\n`, read `Content-Length`, wait for a body that can arrive in a later `read`, copy that body to the front of the frame, build a JSON-RPC response, format a decimal `Content-Length`, and write the status line, headers, and body as separate `write` syscalls. None of that exists as a ZeroLang helper. The working limits are a 4096-byte request buffer, an exact `Content-Length:` match, and one request per connection.

Two verifier rules changed the code shape:

```text
uncontrolled return at offset 6382 in authored append prevents proving constant syscall numbers
```

`append` copied bytes into the response buffer and returned. A returning span in a syscall image may not write memory, so the copy was inlined at every response site. That grew `http_main` from 2241 bytes to 3286 bytes, close to the 4096-byte `func-v2` capacity.

```text
at offset 4175 in authored http_main: rt_sigaction call changes rbp in its basic block, so the handler displacement names another address
```

`mov rbp, rsp` and the `SIGPIPE` `rt_sigaction` setup were in one straight-line block. The fix was a `jmp` to the next instruction so the handler store and the syscall share a block that does not change `rbp`. pingpong already separates those steps with an earlier loop branch.

A wrong port immediate is silent. `0x224b` is port 8779, not 8787. The server listened, and the client that assumed 8787 got connection refused. The corrected network-order bytes are `22 53`.

Still out of reach in this image: concurrent connections and `epoll`, SSE response streams, TLS, chunked transfer encoding, and a command-line port argument. `verify-elf` would allow the `epoll` and `shutdown` syscall numbers. The missing pieces are the connection table, the parser state per client, and a guest runner that can execute those syscalls.

### 8. Leaf caps govern `verify-leaf` and `write`, not standalone `verify-elf`

| Profile | Bytes | Frame |
| --- | --- | --- |
| `zerolang-leaf-v1` | 128 | 64, no `sub rsp` |
| `zerolang-func-v2` | 4096 | 512 |
| `zerolang-module-v1` | 65536 | 4096 |

The 128-byte and 4096-byte caps govern `verify-leaf` and `zero write`. A 130-byte leaf fails `capacity-overflow` at the 128-byte v1 limit. SIMD templates raise the leaf size and still forbid syscalls.

Standalone `verify-elf` accepted larger frames under project ABI `zerolang-func-v2`: `0x4800` in `examples/pingpong`, and `0x0d00` in the stdio server. The HTTP `http_main` range is 3286 bytes, still under the 4096-byte `func-v2` capacity. The stdio `server_main` is 1741 bytes.

## Ergonomic paper cuts

### 9. Every displacement is manual

ZeroLang packs hex. It does not assemble. A one-instruction insertion changes later rulers, `call` displacements, and helper file offsets. RIP-relative `lea` targets are vaddr differences from the following instruction to rodata. `zero lint` on the finished image stopped at `redundant REX prefix` rather than giving a source map of those displacements. `objdump` was the practical check that each `lea` landed on the intended string.

`zero fmt`, `zero lint-offsets`, and `zero offset propose` help with local byte edits. They do not replace a linker for a multi-range ELF with rodata.

### 10. Diagnostics describe verifier invariants, not MCP behavior

The useful failures were precise: `elf-envelope`, `elf-syscall`, `opcode-not-allowed`, `non-monotone-back-edge`, `unknown-syscall`. None of them say that a response is missing a newline or that `tools/call` ignored `arguments`. Protocol bugs showed up only by running the binary and reading stdout. `zero run-elf --source` can map a fault back to a hex line, but only for an unverified standalone run.

### 11. Host assumptions for Omarchy

Both packed files are `ELF 64-bit LSB pie executable, x86-64, statically linked`, and `ldd` reports `not a dynamic executable`. Program headers are one read-only `PT_LOAD`, one executable `PT_LOAD` after a 4 KiB gap, and `GNU_STACK` `RW`. Arch Linux x86_64 and Omarchy can load either image directly. The HTTP image additionally needs permission to bind `127.0.0.1:8787`. No seccomp policy is installed by either binary. The ELFs do not depend on glibc, OpenSSL, or a dynamic loader path.

## Highest-leverage ZeroLang changes

1. **Standalone project commands.** Let `create`/`write` publish a syscall program and set `allowed_syscalls`. `zero verify --project --layout standalone` already clears the envelope check; `zero run-elf` still has no `--layout` flag and always verifies as an envelope program.
2. **A guest syscall set that matches `verify-elf`.** `guest-exec` should be able to declare `socket`, `setsockopt`, `bind`, `listen`, `accept`, `accept4`, `poll`, `epoll_create1`, `epoll_ctl`, `epoll_wait`, and `shutdown`. `verify-elf` already accepts those names. Without that, the HTTP MCP image can be verified and run natively, and still cannot be executed under the ZeroLang runner.
3. **An authoring layer above raw displacements.** Even a checked hex assembler for labels, `call`, and RIP-relative `lea` would remove the relocation work that dominated this server. The current rule that bytes are authored directly makes every protocol edit a manual relink.
4. **Leaf entry for scanners that take a caller-supplied index.** `find_key`, `parse_i64`, and `match_quoted` fail `non-monotone-back-edge` because `rdx`, `r9`, and `rcx` start as `top` at leaf entry. `skip_ws`, pingpong's `http_eoh_scan`, and `catalog/core/parse_i64_dec` already pass `verify-leaf`. Multi-parameter helpers can use `zero catalog verify --contract`.
5. **JSON and HTTP helpers, and catalog use inside standalone syscall images.** `catalog/core` and `catalog/arena` already cover string scans, integer parse and format, memory copy, and arena allocation. What is missing is a JSON or HTTP catalog, and a placement path that a standalone `allowed_syscalls` image can use without a prior published revision. A returning authored helper in that image still cannot write memory, so `memcpy` and `fmt_i64_dec` cannot simply be pasted in as authored leaves.
