# Xito

**Xito** (छिटो) means "fast" in Nepali. It is an async web framework in the style of [Starlette](https://www.starlette.io/), compiled to a native binary with [Codon](https://docs.exaloop.io/). It includes its own HTTP/1.1 server.

In our benchmark it served 3.5 to 4 times as many requests per second as Starlette on Uvicorn, using one core each. Axum (Rust, on Tokio) was faster still: this framework reached 78 to 93% of its throughput. It can also [use every CPU core](#using-every-cpu-core).

It runs only on Macs with Apple silicon.

## Quick start

```bash
scripts/setup.sh        # downloads Codon 0.20.9 into .codon/
mkdir -p build
.codon/bin/codon build -release -o build/server server.py
build/server 8000
```

Then, in another terminal:

```bash
curl "http://127.0.0.1:8000/?name=Ada"    # {"hello":"Ada"}
curl http://127.0.0.1:8000/items/7        # {"id":7}
```

## Example

```python
from xito import (HTTPException, JSON, JSONResponse, Middleware,
                        Route, Xito)

async def item(request):
    id = int(request.path_params["id"])
    if id > 100:
        raise HTTPException(404, "No such item")
    body = JSON.object()
    body["id"] = id
    body["name"] = request.query_params.get("name", "unknown")
    return JSONResponse(body)

async def echo(request):
    return JSONResponse(await request.json())

async def add_header(request, call_next):
    response = await call_next(request)
    response.headers["x-app"] = "demo"
    return response

app = Xito(
    routes=[Route("/items/{id}", item), Route("/echo", echo, methods=["POST"])],
    middleware=[Middleware(add_header)],
)
app.run(host="127.0.0.1", port=8000)
```

## Using every CPU core

```python
app.run(port=8000, workers=0)   # one worker per core, or give a number
```

The default is one worker. Each worker is a separate process running your whole program, and they share incoming connections. If one crashes, it is restarted after a second. They all stop when the main process does.

- Workers do not share memory. A counter, cache or session kept in a variable will differ between them, so keep shared data in a database or similar.
- Code before `app.run()` runs once in the main process and once in every worker.

## Differences from Starlette

The code is compiled by Codon, not run by Python, so existing Starlette apps and Python packages will not work unchanged.

- The application class is `Xito`, not `Starlette`.
- Handlers and middleware must be `async`. Blocking work, such as `time.sleep`, stops every connection.
- Leave out a handler's return type, or write `-> Coroutine[Response]`. Codon rejects `-> Response`.
- Wrap middleware in `Middleware(...)`.
- A nested function that uses its parent's variables cannot be a handler. Use a method of an object instead.
- A dictionary's values must share a type. For mixed values, build a `JSON.object()` as above.
- `/items/` does not redirect to `/items`; it is a 404 unless you add a route for it.
- Integers in JSON must fit in 64 bits. Larger ones are answered with a 400.
- The server sets `Date`, `Connection`, `Content-Length` and `Transfer-Encoding` itself, and ignores a handler's own values.

## Limits

Times are approximate, since they are checked once a second.

| Limit | Value | Result |
|---|---|---|
| Request headers | 64 KB | 431 |
| Request body | 1 MB | 413 |
| Time to receive a request | 10 s | 408 |
| Idle keep-alive connection | 5 s | closed |
| Client not reading its response | 30 s | closed |

Not supported: Linux, WebSockets, streaming or chunked bodies, TLS, HTTP/2, static files, forms, uploads, typed path parameters such as `{id:int}`, and FastAPI-style validation.

## Tests and benchmarks

```bash
scripts/test.sh    # needs Python 3; about 30 seconds
bench/run.sh       # needs uv, Rust and oha; about two and a half minutes
```

[bench/results.md](bench/results.md) has the full results and the conditions behind them.
