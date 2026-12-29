# Setup Guide

- [Requirements](#requirements)
- [Installation](#installation)
- [Writing an app](#writing-an-app)
- [Writing an app with FastAPI's API](#writing-an-app-with-fastapis-api)
- [Using every CPU core](#using-every-cpu-core)
- [Running on another machine](#running-on-another-machine)
- [Moving from Starlette](#moving-from-starlette)
- [Limits](#limits)
- [Working on Xito](#working-on-xito)

## Requirements

Xito runs on Macs with Apple silicon, and on Linux (x86_64 and arm64). Linux also needs curl, a C++ compiler and zlib. On Debian or Ubuntu:

```bash
sudo apt install curl g++ zlib1g-dev
```

You also need Python 3.10 or later for the `xito` command. Your compiled app does not use Python. You do not need to install Codon: the command downloads the version Xito uses.

## Installation

```bash
pip install xito
```

## Writing an app

Save this as `app.py`:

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

Build and start it:

```bash
xito build app.py    # the first time, this also downloads Codon
build/app
```

Then, in another terminal:

```bash
curl 'http://127.0.0.1:8000/items/7?name=Ada'    # {"id":7,"name":"Ada"}
```

## Writing an app with FastAPI's API

XitoAPI reads and checks requests from the types you declare, as FastAPI does. Save this as `app.py`:

```python
from typing import Annotated

from xitoapi import BaseModel, Depends, HTTPException, XitoAPI

app = XitoAPI()

class UserBase(BaseModel):
    name: str

class UserIn(UserBase):
    password: str

def page_size(size: int = 20) -> int:
    if size > 100:
        raise HTTPException(400, "Too many")
    return size

@app.post("/users", status_code=201)
async def create_user(user: UserIn) -> UserBase:
    return user    # the answer has no password

@app.get("/shops/{shop_id}")
async def read_shop(shop_id: int, size: Annotated[int, Depends(page_size)]) -> list[int]:
    return [shop_id, size]

app.run(port=8000)
```

During development, run it on Python. It is then served by FastAPI and Uvicorn, and reloads after each edit:

```bash
pip install "xito[dev]"
python app.py
```

For release, compile it. The binary needs no Python:

```bash
xito check app.py    # reports what would stop a build
xito build app.py
build/app
```

An app that runs on Python may still fail to build, so run `xito check` before you push, and test the binary too. [examples/shop.py](examples/shop.py) is a longer example.

What it has, with the behaviour of FastAPI 0.170.2:

- `@app.get` and `@app.post`, with `response_model` and `status_code`, on `def` and `async def`
- path and query parameters of type `str`, `int`, `float` and `bool`, `Optional`, and `Query` with a default and `alias`
- one JSON body: a model, or a `List` or `Dict` with types
- `BaseModel` with inheritance, nesting, defaults, methods and `model_dump()`
- `Depends` with functions and classes, `use_cache=False`, and `Annotated`
- `HTTPException`, `Request`, the response classes, and `@app.on_event("startup")`

Import these from `xitoapi`, never from `fastapi`, `pydantic` or `xito`. Anything else, such as `yield` in a dependency, `Field`, `Header`, `APIRouter`, `lifespan`, middleware or the docs pages, is not available yet, and the build stops with an error rather than ignoring it.

Codon compiles the app, so [its rules](#moving-from-starlette) apply to your own code, and Python packages will not work. In XitoAPI apps, also note:

- A dict with mixed values needs `JSON`: `{"id": JSON(1), "name": JSON("Ada")}`. A model is usually better.
- `model_dump()` returns `JSON` values, so convert them before use: `int(d["n"]) + 1`.
- Write `Optional[int] = None`, not `int = None`, and `Dict[str, int]`, not `dict`.
- Compiled models do not inherit from each other. Passing a `UserIn` to a function that takes a `UserBase` does not compile, but returning one from a handler, as above, does.
- An async function or handler that returns both a value and `None` needs the return type `Optional[...]`, and must be a handler or dependency. Nothing else can call it then.
- An object's fields that `__init__` sets to more than a parameter or plain value need a declaration, for example `rows: List[int]`.
- A `def` handler that waits stops every connection. FastAPI runs it in a thread.
- Whole numbers must fit in 64 bits. Larger ones in a request are answered with a 422, or a 400 inside JSON. Your own arithmetic wraps around silently.
- Models belong in `.py` files. Names outside ASCII work in strings, such as `alias="é"`, but not as identifiers.

Use `xito build`, not `codon build`, which fails for these apps: without the changes that `xito build` makes, `create_user` could answer with the password.

## Using every CPU core

```python
app.run(port=8000, workers=0)   # one worker per core, or give a number
```

The default is one worker. Each worker is a separate process running your whole program, and they share incoming connections. If one crashes, it is restarted after a second. They all stop when the main process does.

- Workers do not share memory. A counter, cache or session kept in a variable will differ between them, so keep shared data in a database or similar.
- In a container, `workers=0` counts all of the machine's cores, even if the container may use fewer. Give a number there.
- Code before `app.run()` runs once in the main process and once in every worker.

## Running on another machine

The program loads libraries from `~/.cache/xito/codon-0.20.9/lib`, by the full path it had when you built it. To run it on another machine or in a container, copy that folder to the same path.

By default the app only accepts connections from its own machine. To accept them from others, use `app.run(host="0.0.0.0", port=8000)`. Xito has no TLS, so put a proxy such as nginx in front of it for HTTPS.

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

Not supported: chunked request bodies, TLS, and HTTP/2.

## Working on Xito

To change Xito itself, clone the repository:

```bash
git clone https://github.com/fastapi-startkit/xito.git
cd xito
scripts/setup.sh        # downloads Codon 0.20.9 into .codon/
```

### Running the example

[examples/todo.py](examples/todo.py) is a small to-do list API. Build it, then start it on port 8000:

```bash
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

### Running the tests

```bash
scripts/test.sh    # needs Python 3; about 90 seconds

# Compares Xito's answers with the real Starlette's. Needs uv; run it after test.sh.
uv run --no-project --with starlette==1.11.2 --with uvicorn tests/starlette_compat.py

# The same for XitoAPI and the real FastAPI.
uv run --no-project --with fastapi==0.170.2 --with pydantic==2.14.4 --with uvicorn==0.58.0 \
    tests/fastapi_compat.py
```

### Releasing

`./release.sh patch` (or `minor` or `major`) runs the tests, raises the version, and publishes to GitHub and PyPI. It needs [uv](https://docs.astral.sh/uv/), the GitHub CLI, and a PyPI API token.
