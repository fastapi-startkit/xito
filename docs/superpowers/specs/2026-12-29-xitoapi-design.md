# XitoAPI design

XitoAPI is FastAPI's API on top of Xito, compiled to a native binary with Codon. During development, the same app runs on CPython with Uvicorn.

The first version has been built. [Its plan](../plans/2026-12-29-xitoapi.md) lists where it differs from this design, including file names: all sources are now `.py` files.

This is a design only. Text marked **Proposal** has not been decided and needs approval. Everything else is a decision already made or a finding from the feasibility check, which ran a throwaway prototype on Codon 0.20.9 and unmodified Xito, on macOS, or of later experiments on the same setup. Questions still open are listed at the end.

## Intent

Xito gives Starlette's API at native speed, but its handlers read and check every value by hand. XitoAPI adds what FastAPI adds to Starlette: you declare types, and the framework reads the request, validates it, and writes the response. Code and knowledge from FastAPI should carry over.

## Goals

The first version has:

- typed requests
- typed responses
- `Depends`, including `Depends()` with no argument
- `Request` and `Query`
- `model_dump`
- a startup hook
- one `app.py` that runs unchanged on CPython with Uvicorn for development, and compiles with Codon for release

The APIs are the same as those of FastAPI 0.170.2. Behaviour differs between FastAPI releases, so the comparison tests pin it.

Where Codon makes that impossible, the difference is documented and, where possible, the build fails with a clear message.

```python
from typing import Annotated

from xitoapi import BaseModel, Depends, XitoAPI

app = XitoAPI()

class Item(BaseModel):
    name: str
    price: float

async def get_db():
    return Database()

@app.post("/shops/{shop_id}/items", status_code=201)
async def create_item(shop_id: int, item: Item, db: Annotated[Database, Depends(get_db)],
                      notify: bool = False) -> Item:
    return item

app.run()
```

## Non-goals

- `yield` dependencies. Codon generators have no `throw` or `close`, so an error cannot be passed back into them. In the prototype, `yield db` followed by `db.commit()` could commit after a failed request.
- Running real Pydantic, FastAPI or other Python packages in the release binary. Codon compiles the app.
- ASGI, Uvicorn and ASGI middleware in the release binary, as in Xito.

Left for later versions: `Header`, `Path`, `APIRouter`, `dependencies=[...]`, `BackgroundTasks` and custom middleware.

**Proposal:** these are also left out of the first version. None has been tested.

- `Field` constraints (only that `Field(gt=0)` compiles and can be read)
- `Cookie`, `Form`, `File`, `Body`
- `datetime`, `Enum` and `UUID` values
- more than one body parameter
- OpenAPI and the docs pages

**Proposal:** using anything left out, including `yield` dependencies, is a build error that names it. Silently ignoring a constraint or skipping cleanup would be worse than not compiling.

## Constraints

- Codon 0.20.9, the version Xito pins.
- Parameter and field reflection uses `internal.static`, which Codon marks as not for public use. A Codon upgrade can break it, so the reflection should sit in one module. The check on `Depends` also relies on how Codon writes a function type's name.
- Parameter names are only known at run time. They are matched to the path when the app starts, not when it compiles.
- A dict's values must share a type: `return {"id": 1, "name": "a"}` does not compile.
- One async handler cannot return different types.
- When a subclass is passed where its base class is expected, Codon reads the wrong field. See [Model inheritance](#model-inheritance).
- Xito has no startup or shutdown hook. XitoAPI needs a startup hook added to it, and has no shutdown hook.
- Codon reads `CODON_PATH` as one directory, not a list.
- Build time grows with routes. 10 routes took about 8 s; 100 routes, each with its own model, took about 33 s and made a 2.0 MB binary.
- As in Xito, blocking work stops every connection. FastAPI runs `def` handlers in a thread pool; XitoAPI has none.
- As in Xito, workers do not share memory.

## Approaches

| | For | Against |
|---|---|---|
| A. Codon reflection only | One language, proven by the prototype, plain `codon build` works | No `Annotated`, no `-> Item` on async handlers, long compiler errors |
| **B. A plus a small source rewrite in `xito build` (chosen)** | Accepts both forms, which are common in FastAPI code; room for clearer errors | Plain `codon build` does not work; the rewrite must keep line numbers |
| C. Python generates all glue code | Full control of names and error messages, no internal reflection | The most code; must resolve types and imports itself; not prototyped |

B was chosen because FastAPI code uses both forms widely, and it costs little: a 15-line rewrite handled both on one example. C is the fallback if a Codon upgrade removes the reflection.

## How it works

### In Codon

This is what the prototype showed to work:

- `@app.get(...)` and the other decorators accept handlers with different signatures, sync or async, into Xito's one route table.
- Reflection gives each parameter's name, type and default.
- `BaseModel` subclasses give their field names, types and defaults. Nested models, `List` and `Optional` fields work.
- `response_model` filters the response to its fields, including `List[Model]`.
- `Depends` works with top-level functions and classes, sync or async and nested, with a per-request cache and `use_cache=False`, apart from the gaps below.

### Parameters

A parameter is read from:

| Parameter | Source |
|---|---|
| name appears in the route's path | path |
| `Request` | the request itself |
| default `Query(...)` | query, also for a list |
| `BaseModel`, `List`, `Dict`, or `Optional` of one of these | body |
| anything else | query |

This is FastAPI's rule, so `ids: list[int]` is a body, and `ids: list[int] = Query()` is a list in the query. **Proposal:** `Query` takes a default and `alias`; other arguments, such as `ge`, are build errors. `Annotated[T, Query()] = 5` is rewritten to `T = Query(5)`. An experiment confirmed that reflection gives the type of a parameter with such a marker as its default, and the marker. The prototype differs: it reads lists of values from the query, and fails to compile `List[Item]` with an internal error.

**Proposal:** more than one body parameter, counting those in dependencies, is a build error. FastAPI instead expects each one under its own name in the body.

### Dependencies

**Proposal:** in the first version, `Depends` accepts only top-level functions and classes. Functions returned by a factory that use its variables (`Depends(require("admin"))`), bound methods and objects with `__call__` are build errors that say so.

These carry values. Calling them works, but reflecting on their parameters also returns the carried values, such as `$role` or `self`, under names that are only known at run time. Supporting them has not been tried.

Rejecting them was tried. A function's type name shows at compile time which parameters are already filled: a top-level function reads `pagination(...)`, a factory result `dep(...,int)` and a bound method `m(O,...)`. Requiring every place to read `...` rejected factory results that carry values and bound methods. It accepted top-level functions, including ones with a default read from a module variable, such as `limit: int = DEFAULT_LIMIT`. Counting the values a function holds does not work, because it rejects those defaults too. Objects with `__call__` are not functions and are rejected separately.

The cache is keyed by the function's or class's own type, which differs between two functions or classes even when their signatures match. Nothing is read from memory to build the key.

As in FastAPI, `use_cache=False` calls the dependency again and does not replace the cached value.

`db: Database = Depends()`, or `Annotated[Database, Depends()]`, uses the parameter's own type, which must be a class. An experiment confirmed that reflection gives that type.

A dependency whose own parameters fail validation is not called, and neither is anything that needs its result. Its errors are reported with all the others. A failed dependency is not cached, so, as in FastAPI, using it twice lists its errors twice.

Errors are listed as FastAPI lists them: those of dependencies first, then the function's own path, query and body errors.

### The build rewrite

Codon rejects two forms, so `xito build` rewrites them before compiling:

- `x: Annotated[T, Depends(f)]` is rejected with "cannot use calls in type signatures". It becomes `x: T = Depends(f)`, and `Query` likewise.
- `async def h() -> Item` is rejected because Codon expects `Coroutine[Item]`. The return annotation is removed.

**Proposals** for return annotations.

| Function | Annotation |
|---|---|
| handler, sync or async | taken from it, see the next table |
| any other `async def`: dependency, helper or method | removed |
| any other `def` | kept |

A handler is a function with a route decorator. FastAPI uses its return annotation as its `response_model`, so the rewrite takes it from sync and async handlers alike. Only removing it would send fields that FastAPI hides. A `response_model` given in the decorator wins.

| Handler annotation | Rewrite |
|---|---|
| a model, `List` of a model, or a plain value such as `int` | moved to `response_model` |
| `Optional[X]` or `X \| None` | moved to `response_model`, and each `return` is wrapped, see below |
| `Response` and its kinds, `None`, `dict` | removed |
| anything else | build error |

Without its annotation, an async function that returns `None` on one path and an `Item` on another does not compile, and neither `-> Coroutine[Optional[Item]]` nor returning `Optional[Item](...)` fixes it. Wrapping every value in a small class that holds an `Optional[Item]` does compile. So in two kinds of function annotated `Optional[X]` or `X | None`, which are treated alike, the rewrite wraps every `return`, including a bare one and the end of the function, and the framework unwraps the value:

- handlers
- async dependencies, such as `async def current_user() -> Optional[User]`

A dependency is a function named in `Depends`. Code that calls one of these directly gets the wrapper. A sync dependency keeps its annotation and needs no wrapper. An async helper or method that returns both `None` and a value still does not compile, and the build error should name it.

**Proposals** for the rest of the rewrite:

- **Parameter order.** Codon rejects a parameter without a default after one with a default, which the `Annotated` change can produce. The rewrite moves defaulted parameters last, in handlers, dependencies and `__init__`. Code that calls these directly by position is affected, and errors must still be listed in the original order.
- **Aliases.** `DbDep = Annotated[Database, Depends(get_db)]`, often kept in a `dependencies.py`, is supported across the app's own modules. An `Annotated` the rewrite cannot resolve is a build error.
- **Line numbers.** Edit the source text in place and keep the number of lines the same, instead of regenerating the file from its syntax tree. In compiler messages, map the temporary file's path back to the original. Columns on edited lines may differ.
- **Files.** Copy the directory of the app file into a temporary directory and compile there, leaving the sources untouched. Skip virtual environments, hidden directories and `build/`. `.py` files are rewritten; `.codon` and data files are copied as they are. A `.py` or `.codon` file that Python cannot parse is a build error, because its models could not be checked. Installed packages are not compiled.
- **Scope.** The rewrite runs if any of those `.py` or `.codon` files imports `xitoapi` or one of its submodules.

### Model inheritance

Codon puts a subclass's own fields before the inherited ones, and code that expects the base class reads by position:

```python
class UserBase(BaseModel):
    name: str

class UserIn(UserBase):
    password: str

def user() -> UserBase:
    return UserIn("Ada", "hunter2")

user().name    # "hunter2"
```

This happens in the app's own code, through a return value, an argument or an item appended to a `List[UserBase]`, so copying fields when the response is written is too late. FastAPI apps use this shape to hide passwords, so it must not reach production.

`xito build` flattens model inheritance. It copies the base class's fields, first, and its methods into the subclass, which then derives from `BaseModel` directly. Codon no longer treats a `UserIn` as a `UserBase`, so returning a `UserIn` as a `UserBase` no longer compiles. The rewrite removes a handler's return annotation, and the response is then filtered by field name, as in FastAPI. Code that relies on passing a subclass stops compiling. `isinstance(user_in, UserBase)` still compiles, and silently becomes `False`.

**Proposals:**

- Copied methods must still find the names they use from the base class's module.
- A base class the rewrite cannot resolve, or a method that uses `super()`, is a build error.
- The rewrite covers every class in the app, including those inside functions. A `.codon` file is not rewritten, so a model there that inherits a model is a build error.

#### Plain `codon build`

Plain `codon build` does not flatten, so it must not build an XitoAPI app at all. **Proposal:** `xitoapi/__init__.codon` imports a module named `xito_build_required`, which only `xito build` writes, beside `xitoapi` in its temporary directory. An experiment with a stand-in package confirmed it:

- `codon build` and `codon run` fail with `no module named 'xito_build_required'`.
- With the module beside the package, as `xito build` would place it, the app compiles.
- A copy beside the app file does not satisfy the import.

This stops the mistake, not someone who writes that module by hand. It also means an app without inheritance needs `xito build` too.

Detecting subclasses at compile time, without this, was tried and rejected. Codon's `static.children` lists only the classes it has checked so far, so it misses a subclass declared later, or inside a function.

### Package

**Proposal:** `xitoapi/` is a second package in this repository, beside `xito/`, shipped by the same `pip install xito`. Both `pyproject.toml` and `xito/cli.py` must add it: the first to install it, the second to show it to Codon, with `xito_build_required`. The rewrite and the Codon code then change together. A separate repository and package would allow separate releases, but would need versions of the two kept compatible.

**Proposal:** the app class is `XitoAPI`, as `Starlette` is `Xito` in Xito. `BaseModel`, `Depends`, `Query` and `HTTPException` are imported from `xitoapi`.

**Proposal:** `APIRouter` is the first addition after the first version, as apps with more than one file need it.

### model_dump

**Proposal:** `model_dump()` returns Codon's `JSON`, as a dict cannot hold mixed values. `float(d["price"]) + 1` works on it. `d["price"] + 1` and `Out(**item.model_dump())`, which is common in FastAPI code, run on CPython and fail to build. Experiments on `JSON` values confirmed all three.

### Startup hook

**Proposal:** it is `@app.on_event("startup")`, on a `def` or `async def`. FastAPI 0.170.2 marks it deprecated but still runs it. FastAPI's preferred `lifespan` needs `yield`, so it is a build error. Every worker runs the hook on its event loop before it serves requests, and an error stops the server. It has not been built.

### Changes to Xito

**Proposal:** FastAPI answers 404, 405 and `HTTPException` with `{"detail": ...}`. Xito turns `HTTPException` into plain text in two places: `Router.handle`, and `Xito.handle` for middleware. `Router` gets a field holding the function that does this, `error_response` by default, and both places call it. XitoAPI puts its own function there. Xito's behaviour stays the same.

**Proposal:** `xitoapi.HTTPException` is a subclass of `xito.exceptions.HTTPException`, so Xito catches it. The base class gets one optional field, `detail_json`. FastAPI allows any JSON as `detail`: a string is stored in `detail` as now, and anything else is encoded into `detail_json`, with `detail` left as the status phrase. So, unlike FastAPI, `e.detail` does not return a dict or list that was raised. An experiment confirmed that fields set by a subclass are readable where the base class is caught.

**Proposal:** for 405, FastAPI's `Allow` lists the methods of the first route that matches the path, and Xito's lists those of every route. XitoAPI follows FastAPI, which needs a setting on `Router`.

Xito also gets the startup hook: functions that each worker runs inside its event loop before accepting requests.

`HEAD` needs no change: FastAPI 0.170.2 answers it on `GET` routes, as Xito does. Older releases such as 0.115.0 answer 405.

## Development and release

Apps are written in Python syntax. During development they run on CPython with Uvicorn, and for release `xito build` compiles them. The same `app.py` does both.

```bash
python app.py                  # development: FastAPI and Uvicorn, reloads on change
xito build app.py && build/app # release: the native binary
```

A throwaway experiment did this with one app and the prototype: a model, an async route with `Depends` and `status_code=201`. `python app.py` served it with FastAPI 0.170.2 and reloaded after an edit, and the compiled binary served the same requests.

### The two packages

**Proposal:** `xitoapi/` holds both, side by side. Python imports `__init__.py` and Codon imports `__init__.codon`: with both present, each picked its own file, also for a submodule. An app can use the same pair for its own modules.

`__init__.py` is small, as FastAPI does the work:

- `XitoAPI` is a subclass of `FastAPI`.
- `BaseModel`, `Depends`, `Query`, `HTTPException`, `Request` and the response classes are FastAPI's and Pydantic's own.
- `app.run(host, port, workers)` starts Uvicorn with reload when the file is run as a script, and does nothing when Uvicorn imports it. `workers` is ignored, as reload uses one process. `uvicorn app:app --reload` also works.

**Proposals:**

- Both files export the same names, and a test checks it.
- An XitoAPI app imports only from `xitoapi`, not from `xito`. Under CPython, `xito` holds only the build command, so `xito.responses` and the like cannot be imported.
- FastAPI and Uvicorn are an extra, `pip install "xito[dev]"`, with `fastapi==0.170.2` pinned with the Pydantic and Uvicorn versions pinned too. Building needs no Python dependencies, as now.
- The Python side turns off `/docs`, `/redoc` and `/openapi.json`, which the binary does not have.

### Where behaviour differs

Running under CPython does not show that the app compiles, or that the binary behaves the same.

These run under CPython and fail to build:

| Code | Build result |
|---|---|
| `return {"id": 1, "name": "a"}` | type error |
| a factory dependency that carries a value | error |
| `import requests`, or any Python package | `no module named` |
| `import logging`, `uuid`, `dataclasses`, `decimal`, `hashlib`, `secrets` or `sqlite3`: parts of the standard library are missing | `no module named` |
| `from pkg import sub`, where `sub` is a submodule (`from pkg.sub import name` works) | `cannot import name` |
| `lifespan`, a shutdown hook | build error (proposed above) |
| `Out(**item.model_dump())` | type error |
| two body parameters | build error (proposed above) |
| `yield` dependency | the prototype builds it and passes the generator on, so the build must reject it |

These build and behave differently:

| Case | CPython | Binary |
|---|---|---|
| integers past 64 bits | grow | wrap silently |
| order of a set | hash table order | not the same |
| `def` handlers that block | run in a thread pool | stop every connection |
| `workers` | one process | several, which share no memory |
| `"2.5"` for a `float` | accepted | the prototype rejects it |
| non-ASCII text in a response | UTF-8 | the prototype writes `\uXXXX` |

The last two rows are prototype gaps to close. Under reload, module-level code also runs more than once, so opening connections or writing data there behaves differently.

Codon only checks code that is reached. A function that adds a number to a string, and is never called, built without error.

### Catching it early

**Proposals:**

- `xito check app.py` runs the rewrite and compiles without optimisation, keeping no binary. On a 207-line app that took 7.4 s against 10.8 s for a release build, so it is a check to run before pushing, not on every save.
- The Python side rejects, when the route is added, what XitoAPI itself leaves out: `yield`, factory and bound-method dependencies, a second body parameter, `lifespan` and shutdown hooks. This catches them on the first reload. It cannot check what only Codon knows, such as types.
- CI builds the binary on every change and runs the app's HTTP tests against it, not only against CPython.

### JSON

**Proposal:** a dict with mixed values is written `{"id": JSON(1), "name": JSON("a")}`. `JSON` is Codon's JSON type, exported by `xitoapi`, and on the Python side it returns its argument unchanged. A model is usually the better choice. Without `JSON`, the dict runs in development and fails to build.

The binary's responses must be written in UTF-8, as FastAPI's are. Codon has a `json` module, but `json.loads` returns Codon's `JSON` values, not Python objects. With `m = json.loads('{"a": 1}')`, `m["a"] + 1` runs on CPython and fails to build; `int(m["a"]) + 1` does both.

### The MySQL driver

The driver has one interface. The development side uses an existing Python MySQL library, and the binary needs a driver written for Codon, which CPython cannot import.

**Proposals:**

- The interface is async. A `.codon` file implements it, waiting with the `running_loop()` that PR #8 adds, and a `.py` file implements it on aiomysql.
- The app connects in the startup hook. Each pool belongs to one worker, so the total number of connections grows with `workers`.
- One set of tests runs against both.

aiomysql 0.3.2 was tried in a FastAPI 0.170.2 app against MySQL 8.4: a query with a parameter and non-ASCII text worked. With MySQL's default authentication it also needs the `cryptography` package, so the `dev` extra would include both. No other library was tried, and the Codon driver has not been built.

## Gaps in the prototype to close

None of these is a known Codon limit.

| Case | Prototype | Required (as FastAPI) |
|---|---|---|
| Invalid JSON | 500 | 422, `json_invalid` |
| Empty body | 500 | 422, `missing`, `loc` `["body"]` |
| `2.5` for an `int` | 500 | 422, `int_from_float` |
| JSON sent as `text/plain` or with no `Content-Type` | parsed | not parsed, 422 |
| `"2.5"` for a `float` | rejected | accepted |
| `HTTPException` | plain text | `{"detail": ...}` |
| Mutable defaults | shared unless copied | each request gets a copy |
| Inherited fields | subclass's own first, and see above | base class's first |
| Order of errors | parameter order | dependencies, path, query, body |

Reading the prototype also showed that:

- its dependency cache gives all classes one key, so with `Depends(A)` and `Depends(B)` the second receives the first's value (confirmed with the prototype)
- `use_cache=False` replaces the cached value
- a dependency is still called when its own parameters failed validation, with placeholder values that are null for classes

More broadly, values should be converted as Pydantic does by default, for example `"2"` to an `int`, and a number with a fraction rejected for an `int`.

## Testing

**Proposal:** as `tests/starlette_compat.py` does for Xito, one app is built with XitoAPI and also run with FastAPI 0.170.2. The same requests go to both, and status codes and bodies must match. This covers the 422 `type`, `loc`, `msg`, `input` and order.

The CPython side is the other half of that comparison, so the same requests can run against `python app.py` and the binary.

**Proposal:** the first version must pass on macOS and Linux. The prototype has not run on Linux.

## Left to the builder

- Module layout inside `xitoapi/`.
- Adding `xitoapi`, and the driver if it is a separate package, to the build: `xito build` shows Codon only `xito`, and the package ships only `xito`.
- The wording of build errors.
- How compile-time parameter information becomes the per-route code.
- How to return an `Optional` value from an async handler. Returning an `Optional` variable from an async function failed to compile.

## Open questions

None of these is included in or excluded from the first version yet:

1. `Response` parameters.
2. `model_validate`.
3. Built-in middleware such as CORS. Custom middleware comes later.
4. Which route methods and decorator arguments exist.
