# A Starlette-style framework in native Codon

Status: approved 2026-12-27. Items marked **(call)** were chosen by Claude, not
requested, and are open to change.

## Intent

Build a faster replacement for Starlette by compiling the whole stack (server,
framework and handlers) to one native binary with Codon. A FastAPI-style layer
with typed parameters may follow later.

## Goals for v1

- Fully async (decided by the user): handlers, middleware and all socket I/O. No
  thread pool and no synchronous fallback.
- Async HTTP/1.1 server with keep-alive: macOS arm64, one thread per
  process. Several worker processes can share a port (added later at the user's request).
- Starlette-like API: application, routes with path parameters, requests,
  text/JSON responses, basic middleware.
- A reproducible benchmark against Starlette on Uvicorn.

## Not in v1

Linux/`epoll`, WebSockets, streaming bodies, TLS, HTTP/2, static
files, forms/uploads, FastAPI-style validation.

## Failure conditions

- It is not clearly faster than Starlette on Uvicorn.
- It is fast only because it skips correctness: malformed requests must not
  crash it, hang it, or corrupt the next request on a connection.
- Handlers call Python on the request path.

Running existing FastAPI or Starlette apps unchanged is not a goal. FastAPI is
Python code tied to the original Starlette and Pydantic.

## Approaches considered

- **A. Extend Codon's event loop (chosen).** Drive its loop ourselves and wait in
  `kqueue` when idle. Real async handlers, no extra dependency; relies on Codon
  internals.
- **B. Thread pool with blocking sockets.** Simplest, but idle connections occupy
  threads and it departs from Starlette's async model.
- **C. Bind to `libuv`.** Mature and cross-platform, but adds a dependency and an
  awkward bridge between callbacks and Codon coroutines.

## Developer experience

Exact syntax is subject to what Codon's type checker accepts.

```python
async def homepage(request):
    return JSONResponse({"hello": request.query_params.get("name", "world")})

async def item(request):
    return JSONResponse({"id": int(request.path_params["id"])})

async def add_header(request, call_next):
    response = await call_next(request)
    response.headers["x-app"] = "demo"
    return response

app = Starlette(
    routes=[Route("/", homepage), Route("/items/{id}", item)],
    middleware=[add_header],
)
app.run(host="127.0.0.1", port=8000)
```

## Components

| Part | Responsibility |
|---|---|
| Sockets | C calls, macOS constants and structs, errno handling |
| Event loop | Runs Codon tasks and timers; waits in `kqueue` |
| HTTP parser | Bytes to request, or a specific error; no I/O, so testable alone |
| Connection | Read, parse, dispatch, write; keep-alive, limits, timeouts |
| Framework | Request, responses, router, middleware, application |

### Event loop

Codon's `EventLoop._step()` runs queued work, but sleeps on a condition variable
when idle and cannot see sockets. Our run loop calls `_step()` only when work is
queued or a timer is due. Otherwise it waits in `kevent`, with the next timer as
the timeout. It also polls `kevent` without waiting at regular intervals while
busy, so queued work cannot starve sockets.

- Awaiting a socket creates a future that completes when the socket is ready.
- Pending futures stay in a normal Codon collection. References held only by the
  kernel are invisible to the garbage collector.
- Work scheduled from other threads is unsupported in v1, since it signals the
  condition variable that our loop no longer waits on.
- Use of private Codon internals stays in this one component. The Codon version
  is pinned and checked by the build script.

### HTTP behaviour

- HTTP/1.1 keep-alive by default; HTTP/1.0 closes by default.
- Handles requests split across reads, and pipelined requests in order.
- Bodies require `Content-Length`. Any `Transfer-Encoding` gets 501 and a close
  **(call)**. Conflicting lengths, or both headers together, get 400 and a close.
- Limits **(call)**: 64 KB of headers (431), 1 MB body (413), 10 s to receive a
  request (408), 5 s idle keep-alive (silent close).
- A client disconnect ends only that connection.

### Framework behaviour

- Routes match in declaration order. `{name}` matches one path segment, as a
  string. No match gives 404; a wrong method gives 405 with `Allow`.
- Routes default to GET. GET routes also answer HEAD, without a body.
- Middleware is async; the first listed is outermost.
- `HTTPException` gives its status. Any other exception is logged and gives a
  500 without internal details.
- `app.run()` binds to `127.0.0.1` by default. Ctrl-C exits.

## Build order

1. **Proof.** Install Codon and build a bare async server that answers "hello".
   Also confirm that differently written async handlers can be stored in one
   route list and awaited, since Codon fixes types at compile time.
2. **Benchmark gate.** Run identical small JSON responses against Starlette on
   Uvicorn with `uvloop` and `httptools`, one worker each. Continue if
   throughput is at least 2x and p99 latency is no worse **(call)**. Otherwise
   stop and report.
3. HTTP parser and connection handling.
4. Router, requests, responses, middleware and errors.
5. Repeat the benchmark on the finished v1, since the bare server does less work.

If step 1 fails, stop and return to the choice of approach.

## Testing

- Parser: valid, malformed, split at every byte, oversized and pipelined input.
- Event loop: timers fire while sockets are idle and while they are busy.
- End to end: a real client checks routing, keep-alive, errors, timeouts,
  disconnects and many concurrent connections.
- Benchmarks use release builds and record versions, commands and raw results.

## Left to the builder

File layout, internal names, parser technique, route-matching structure and
benchmark tool. The existing empty `server.py` becomes the example app **(call)**.
