# Xito

**Xito** (छिटो) means "fast" in Nepali. It is an async web framework with the API of [Starlette](https://www.starlette.io/), compiled to a native binary with [Codon](https://docs.exaloop.io/). It includes its own HTTP/1.1 server.

In our benchmark (small JSON responses on an Apple M3 Pro, December 2026) it served 3.5 to 4 times as many requests per second as Starlette on Uvicorn, using one core each. Axum (Rust, on Tokio) was faster still: this framework reached 78 to 93% of its throughput. It can also [use every CPU core](#using-every-cpu-core).

It runs on Macs with Apple silicon, and on Linux (x86_64 and arm64).

## Quick start

On Linux, first install a C++ compiler and zlib. On Debian or Ubuntu: `sudo apt install curl g++ zlib1g-dev`.

```bash
scripts/setup.sh        # downloads Codon 0.20.9 into .codon/
mkdir -p build
.codon/bin/codon build -release -o build/todo examples/todo.py
build/todo 8000
```

Then, in another terminal:

```bash
curl -d '{"title":"Buy milk"}' http://127.0.0.1:8000/todos    # {"id":1,"title":"Buy milk","done":false}
curl -X POST http://127.0.0.1:8000/todos/1/done               # {"id":1,"title":"Buy milk","done":true}
curl http://127.0.0.1:8000/todos                              # [{"id":1,"title":"Buy milk","done":true}]
```

The full code is in [examples/todo.py](examples/todo.py).

The program loads libraries from `.codon/lib`, by the full path it had when you built it. To run it on another machine or in a container, copy that folder to the same path.

## Writing an app

Save your app next to the `xito/` folder, for example as `app.py`, and import from `xito`. In a subfolder such as `examples/`, import from `..xito` instead.

```python
from xito import JSON
from xito.applications import Xito
from xito.exceptions import HTTPException
from xito.middleware import Middleware
from xito.middleware.base import BaseHTTPMiddleware
from xito.responses import JSONResponse
from xito.routing import Route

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

class AddHeader(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["x-app"] = "demo"
        return response

app = Xito(
    routes=[Route("/items/{id:int}", item), Route("/echo", echo, methods=["POST"])],
    middleware=[Middleware(AddHeader)],
)
app.run(host="127.0.0.1", port=8000)
```

## Using every CPU core

```python
app.run(port=8000, workers=0)   # one worker per core, or give a number
```

The default is one worker. Each worker is a separate process running your whole program, and they share incoming connections. If one crashes, it is restarted after a second. They all stop when the main process does.

- Workers do not share memory. A counter, cache or session kept in a variable will differ between them, so keep shared data in a database or similar.
- In a container, `workers=0` counts all of the machine's cores, even if the container may use fewer. Give a number there.
- Code before `app.run()` runs once in the main process and once in every worker.

## Moving from Starlette

The modules have the same names, so `from starlette.routing import Route` becomes `from xito.routing import Route`. These work as they do in Starlette 1.11.2:

| Module | What it has |
|---|---|
| `applications` | `Xito(debug, routes, middleware)`, `add_route`, `add_middleware` |
| `routing` | `Route(path, endpoint, methods)`, `Router`, the `str`, `int`, `float`, `path` and `uuid` convertors, and redirects between `/items` and `/items/` |
| `requests` | `method`, `url`, `headers`, `query_params`, `path_params`, `cookies`, `body()`, `json()` |
| `responses` | `Response`, `PlainTextResponse`, `HTMLResponse`, `JSONResponse`, `RedirectResponse`, `set_cookie`, `delete_cookie` |
| `middleware`, `middleware.base` | `Middleware`, `BaseHTTPMiddleware` |
| `exceptions`, `status` | `HTTPException`, the `HTTP_404_NOT_FOUND` style constants |

Codon compiles the code instead of Python running it, so Python packages will not work, and some code needs changes:

- The class is `Xito`, not `Starlette`, and `app.run()` starts it. There is no ASGI, so Uvicorn and ASGI middleware do not apply.
- Handlers must be `async`. Blocking work, such as `time.sleep`, stops every connection.
- Leave out a handler's return type, or write `-> Coroutine[Response]`. Codon rejects `-> Response`. A handler that only raises needs the type or a `return`.
- Path parameters are always strings, so write `int(request.path_params["id"])`, even with `{id:int}`.
- `request.json()` returns a `JSON` value. Use `data["n"].as_int()`, `.as_str()` and so on to get plain values.
- A dictionary's values must share a type. For mixed values, build a `JSON.object()` as above.
- Declare a class's fields, for example `value: str`, before setting them in `__init__`.
- `JSONResponse` and the other special responses are functions, so they cannot be subclassed.
- A nested function that uses its parent's variables cannot be a handler. Use a method of an object instead.

Some behaviour differs on purpose:

- Invalid JSON is answered with a 400, and an `HTTPException` raised in middleware with its own status. Starlette answers both with a 500.
- `Allow` lists the methods of every route for that path, not only the first.
- `debug=True` puts the error's message, not a traceback, in the response.
- `Middleware(fn)` is accepted as a short form of `Middleware(BaseHTTPMiddleware, dispatch=fn)`.
- Integers in JSON must fit in 64 bits. Larger ones are answered with a 400.
- The server sets `Date`, `Connection`, `Content-Length` and `Transfer-Encoding` itself, and ignores a handler's own values.
- Slash redirects always point to `http://`. Behind a proxy that adds HTTPS, set `app.router.redirect_slashes = False`.

As in Starlette, avoid a number directly after another parameter, as in `{name:path}{id:int}`: one very long path can then keep a worker busy for many seconds. Put some text between them.

Not available yet: `Mount`, `HTTPEndpoint`, `url_for`, `exception_handlers`, `lifespan`, background tasks, `request.state`, `request.client`, forms and uploads, streaming, static files, templates, WebSockets, the test client, and the built-in CORS, GZip, session and authentication middleware.

## Limits

Times are approximate, since they are checked once a second.

| Limit | Value | Result |
|---|---|---|
| Request headers | 64 KB | 431 |
| Request body | 1 MB | 413 |
| Time to receive a request | 10 s | 408 |
| Idle keep-alive connection | 5 s | closed |
| Client not reading its response | 30 s | closed |

Not supported: chunked request bodies, TLS, HTTP/2, and FastAPI-style validation.

## Tests

```bash
scripts/test.sh    # needs Python 3; about 30 seconds

# Compares Xito's answers with the real Starlette's. Needs uv; run it after test.sh.
uv run --no-project --with starlette==1.11.2 --with uvicorn tests/starlette_compat.py
```

## License

Xito is open-source software under the [MIT license](LICENSE).
