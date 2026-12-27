# Codon Starlette Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A fully async, Starlette-style web framework and HTTP server compiled to one native binary by Codon.

**Architecture:** One thread drives Codon's `EventLoop`, waiting in `kqueue` when idle. Each connection is a task that reads, parses, dispatches and writes. The framework (routes, middleware, responses) sits directly on that server.

**Tech Stack:** Codon v0.20.9, macOS C library, Python standard library for end-to-end tests, `uv` and `oha` for benchmarks.

**Spec:** `docs/superpowers/specs/2026-12-27-codon-starlette-design.md`

## Global Constraints

- macOS arm64, one process, one thread, HTTP/1.1.
- Fully async: no thread pool, no synchronous handlers.
- No Python on the request path (`from python import` is banned in `codon_http/`).
- Private `asyncio` internals are used only in `codon_http/loop.codon`.
- Codon is pinned to v0.20.9, unpacked into `.codon/` in the project. Shell configuration is not changed.
- Limits: 64 KB headers (431), 1 MB body (413), 10 s to receive a request (408), 5 s idle keep-alive (silent close).
- Default bind address is `127.0.0.1`.
- The folder is not a git repository, so tasks end with a passing test run, not a commit. If one is created, ignore `.codon/`, `build/` and `bench/.venv/`.

## Review Focus

1. A slow client that accepts only part of a response: the rest arrives intact and other clients are not delayed (Task 4).
2. A client that disconnects while its handler is awaiting: only that connection ends (Task 4).
3. The port is already in use: a clear error and non-zero exit, not a hang (Task 1).
4. Percent-encoded paths and queries (`/items/a%20b?q=x+y`): decoded once; an invalid escape is kept literally (Task 3).
5. File descriptors run out: accepting pauses and recovers, without a crash or busy loop (Task 4).

## Files

| File | Responsibility |
|---|---|
| `scripts/setup.sh` | Install pinned Codon into `.codon/` |
| `scripts/test.sh` | Build and run every test; non-zero exit on failure |
| `codon_http/sockets.codon` | C declarations, structs, constants, errno |
| `codon_http/loop.codon` | `kqueue` integration with `EventLoop` |
| `codon_http/parser.codon` | Bytes to parsed request; no I/O |
| `codon_http/server.codon` | Connection lifecycle, limits, timeouts |
| `codon_http/app.codon` | Request, Response, Route, middleware, Starlette |
| `codon_http/__init__.codon` | Public exports |
| `server.py` | Example app |
| `tests/` | Codon unit tests; `e2e_test.py` for end-to-end tests |
| `bench/` | Baseline app, runner, recorded results |

---

### Task 1: Proof: async sockets and mixed handlers

**Files:** Create `scripts/setup.sh`, `scripts/test.sh`, `codon_http/sockets.codon`, `codon_http/loop.codon`, `tests/handlers_test.codon`, `tests/loop_test.codon`, `tests/e2e_test.py`, `bench/hello.codon`

**Interfaces produced:**
- `sockets`: `listen_tcp(host: str, port: int) -> int`, `accept_nb(fd: int) -> int`, `recv_nb(fd: int, buf: Ptr[byte], n: int) -> int`, `send_nb(fd: int, buf: Ptr[byte], n: int) -> int`, `close_fd(fd: int)`. The `_nb` calls return `WOULD_BLOCK = -1` when not ready and raise `OSError` otherwise.
- `loop`: `class IOLoop` with `wait_readable(fd: int) -> Future[bool]`, `wait_writable(fd: int) -> Future[bool]`, `forget(fd: int)`, `create_task(coro)`, `run()`. A wait returns `False` if the descriptor was forgotten.

- [ ] **Step 1: Install Codon.** `setup.sh` downloads `codon-darwin-arm64.tar.gz` from the v0.20.9 GitHub release and unpacks it into `.codon/`. It exits non-zero if the reported version differs. Run it, then `.codon/bin/codon --version`; expect `0.20.9`.
- [ ] **Step 2: Prove mixed handlers.** `handlers_test.codon` defines three handlers: one returning immediately, one awaiting `asyncio.sleep(0.01)`, one with different local variables across an await. Store them in one `list[Callable[[Request], Coroutine[Response]]]`, using stub classes, and assert each awaited body. If that type is rejected, try a wrapper class with a virtual async method. If both fail, stop and report.
- [ ] **Step 3: Write failing loop tests.** Use a C `socketpair`:
  - `test_read_wakes`: a waiting task receives bytes written by another task.
  - `test_timer_while_idle`: a 50 ms sleep completes in 50-150 ms while a socket stays silent.
  - `test_busy_does_not_starve`: a task looping on `asyncio.sleep(0)` does not stop a socket read completing within 100 ms.
  - `test_forget_wakes_waiter`: `forget(fd)` completes a pending wait with `False`.
  - `test_gc`: 1,000 pending waits survive `gc.collect()` and all complete.
- [ ] **Step 4: Implement `sockets.codon`.** `struct kevent` is 32 bytes: `u64 ident, i16 filter, u16 flags, u32 fflags, i64 data, cobj udata`. Set `SO_REUSEADDR`, `SO_NOSIGPIPE` and `TCP_NODELAY`; read errno through `__error()`. `fcntl` is variadic, and Apple arm64 passes variadic arguments on the stack, so an ordinary declaration silently misbehaves: assert `O_NONBLOCK` with `F_GETFL` after setting it.
- [ ] **Step 5: Implement `loop.codon`.** Call `_step()` only when work is queued or a timer is due, because it otherwise sleeps on a condition variable. When idle, wait in `kevent` until the next timer. While busy, poll `kevent` with zero timeout every 64 steps. Use one-shot events and keep pending futures in a dictionary keyed by descriptor and direction, never only in `udata`.
- [ ] **Step 6: Run loop tests.** `scripts/test.sh`; expect all to pass.
- [ ] **Step 7: Bare server.** `bench/hello.codon` takes a port and answers every complete header block with JSON `{"hello":"world"}`, using keep-alive. In `e2e_test.py` assert: 100 sequential requests on one connection; 200 concurrent connections; and, with the port occupied, exit code non-zero and `address already in use` on stderr within 2 s.
- [ ] **Step 8: Run `scripts/test.sh`;** expect all to pass.

### Task 2: Benchmark gate

**Files:** Create `bench/baseline.py`, `bench/run.sh`, `bench/results.md`

- [ ] **Step 1:** `baseline.py` is a Starlette app with one route, `/`, returning `JSONResponse({"hello": "world"})`. `run.sh` creates `bench/.venv` with `uv`, installs `starlette uvicorn uvloop httptools`, and runs one Uvicorn worker with access logs off.
- [ ] **Step 2:** `run.sh` builds the Codon binary with `-release` and checks that both servers return the same status and JSON. For each it runs a 5 s warm-up, then `oha -z 10s -c 64` three times, alternating servers. It reports median requests/s and p99, and fails on any non-200.
- [ ] **Step 3:** Record versions, machine, commands and raw results in `results.md`.
- [ ] **Step 4: Gate.** Continue only if throughput is at least 2x and p99 is no worse. Report the numbers to the user either way; if the gate fails, stop.

### Task 3: HTTP parser

**Files:** Create `codon_http/parser.codon`, `tests/parser_test.codon`

**Interfaces produced:**
- `class Headers`: case-insensitive, preserves duplicates; `get(name: str, default: str = "") -> str`, `getlist(name: str) -> list[str]`, `__setitem__`, `items()`.
- `class ParsedRequest`: `method: str`, `raw_path: str`, `path: str`, `query: str`, `headers: Headers`, `body: bytes`, `keep_alive: bool`.
- `parse(buf: Ptr[byte], n: int) -> ParseResult`, with `status` (0 = complete, 1 = need more, otherwise an HTTP error code), `consumed: int`, `request: Optional[ParsedRequest]`.
- `percent_decode(s: str, plus: bool = False) -> str`, `parse_query(s: str) -> dict[str, str]` (last duplicate wins, as in Starlette).

- [ ] **Step 1: Write failing tests** asserting:
  - A GET and a POST with body parse correctly; each returns 1 for every shorter prefix.
  - Two concatenated requests parse in order using `consumed`.
  - HTTP/1.1 defaults to keep-alive and HTTP/1.0 does not; `Connection` overrides both.
  - 400: malformed request line, space before a header colon, missing or duplicate `Host` on HTTP/1.1, negative or non-numeric `Content-Length`, conflicting lengths, `Content-Length` with `Transfer-Encoding`, control characters in a header value.
  - 501 for `Transfer-Encoding` alone; 505 for HTTP/2.0; 431 above 65,536 header bytes, even if incomplete; 413 for `Content-Length: 1048577`, before the body arrives.
  - `/items/a%20b` gives path `/items/a b`; `q=x+y` gives `x y`; `%zz` stays `%zz`; `%2520` becomes `%20`.
- [ ] **Step 2:** Run `scripts/test.sh`; expect failure because the module is missing.
- [ ] **Step 3:** Implement as a single pass over the buffer, copying only values that are kept.
- [ ] **Step 4:** Run `scripts/test.sh`; expect all to pass.

### Task 4: Connection handling

**Files:** Create `codon_http/server.codon`, `tests/server_fixture.codon`; modify `tests/e2e_test.py`

**Interfaces:**
- Consumes: `IOLoop`, the `_nb` socket calls, `parse`.
- Produces: `serve(handler: Callable[[ParsedRequest], Coroutine[bytes]], host: str, port: int)`, where the handler returns the complete response bytes, and `error_response(status: int, keep_alive: bool) -> bytes`.

- [ ] **Step 1: Write failing end-to-end tests** against a fixture with an echo path, a 200 ms sleeping path and a 5 MB path:
  - Requests split byte by byte, and three pipelined requests, are answered correctly and in order.
  - Each parser error returns its status and closes the connection.
  - A partial request gets 408 in 10-12 s; an idle keep-alive connection closes in 5-7 s with no bytes.
  - 50 concurrent sleeping requests finish in under 1 s.
  - A client reading 5 MB slowly gets every byte while another client is answered within 100 ms.
  - Disconnecting during the sleeping handler leaves the server answering.
  - With `ulimit -n 64` and 100 connections, CPU stays under 50% and new requests work once connections close.
- [ ] **Step 2:** Run `scripts/test.sh`; expect the new tests to fail.
- [ ] **Step 3:** Implement `serve`. Use one task per connection, and one sweep per second over connection deadlines instead of a timer per request. The receive deadline starts at a request's first byte. On `EMFILE` or `ENFILE`, pause accepting for 100 ms.
- [ ] **Step 4:** Run `scripts/test.sh`; expect all to pass.

### Task 5: Framework

**Files:** Create `codon_http/app.codon`, `codon_http/__init__.codon`, `tests/app_test.codon`; modify `server.py`, `tests/e2e_test.py`

**Interfaces produced:**
- `Request`: `method`, `path`, `headers`, `query_params: dict[str, str]`, `path_params: dict[str, str]`, `async body() -> bytes`, `async json() -> JSON`.
- `Response(content: str = "", status_code: int = 200, media_type: str = "text/plain; charset=utf-8")`, with mutable `headers: Headers`.
- `JSONResponse(content, status_code: int = 200) -> Response` and `PlainTextResponse(content: str, status_code: int = 200) -> Response`. These are functions, not subclasses, so every handler has the type `Coroutine[Response]`.
- `HTTPException(status_code: int, detail: str = "")`.
- `Route(path: str, endpoint, methods: list[str] = ["GET"])`.
- Middleware: `async (request: Request, call_next: Callable[[Request], Coroutine[Response]]) -> Response`.
- `Starlette(routes, middleware=[])` with `async handle(request: Request) -> Response` and `run(host: str = "127.0.0.1", port: int = 8000)`.

- [ ] **Step 1: Write failing tests** asserting:
  - `/items/{id}` matches `/items/42` with `id == "42"`, but not `/items/` or `/items/1/2`. The first declared match wins.
  - An encoded slash, `/items/a%2Fb`, matches one segment and gives `a/b`: match on `raw_path`, then decode.
  - 404 for no match; 405 with `Allow: GET, HEAD` for POST to a GET route.
  - HEAD returns GET's headers, including `Content-Length`, with no body.
  - Two middleware run outer-before, inner-before, inner-after, outer-after; one can answer without calling `call_next`.
  - `HTTPException(403, "no")` gives 403 and `no`; `ValueError("secret")` gives 500 without `secret` in the body, and the error on stderr.
  - `await request.json()` reads a JSON body; an invalid body gives 400 if the handler does not catch it.
  - A response header value containing CR or LF raises `ValueError`.
- [ ] **Step 2:** Run `scripts/test.sh`; expect failure because the module is missing.
- [ ] **Step 3:** Implement `app.codon`. Check static paths by dictionary only where that preserves declaration order.
- [ ] **Step 4:** Make `server.py` the spec's example app: `homepage`, `item` and `add_header`. End-to-end tests assert `/?name=Ada` gives `{"hello":"Ada"}`, `/items/7` gives `{"id":7}`, both carry `x-app: demo`, and Ctrl-C exits within 1 s.
- [ ] **Step 5:** Run `scripts/test.sh`; expect all to pass.

### Task 6: Final benchmark and README

**Files:** Create `README.md`, `bench/app.codon`; modify `bench/baseline.py`, `bench/run.sh`, `bench/results.md`

- [ ] **Step 1:** Give both frameworks the same three routes: `/` JSON, `/items/{id}` JSON, and `POST /echo`, which parses and returns a JSON body. Run Task 2's method on each.
- [ ] **Step 2:** Record the results beside Task 2's. Report any route below 2x or with worse p99 plainly; do not change the target.
- [ ] **Step 3:** The README covers setup, the example, how to build and test, measured results with their conditions, and what v1 does not support.
- [ ] **Step 4:** From a clean `build/`, follow the README's commands exactly and run `scripts/test.sh`; expect all to pass.
