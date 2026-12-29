# XitoAPI design

XitoAPI is FastAPI's API on top of Xito, compiled to a native binary with Codon.

This is a design only. Text marked **Proposal** has not been decided and needs approval. Everything else is a decision already made or a finding from the feasibility check, which ran a throwaway prototype on Codon 0.20.9 and unmodified Xito, on macOS.

## Intent

Xito gives Starlette's API at native speed, but its handlers read and check every value by hand. XitoAPI adds what FastAPI adds to Starlette: you declare types, and the framework reads the request, validates it, and writes the response. Code and knowledge from FastAPI should carry over.

## Goals

The first version has:

- typed requests
- typed responses
- `Depends`

The APIs are the same as FastAPI's. Where Codon makes that impossible, the difference is documented and, where possible, the build fails with a clear message.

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
- Running real Pydantic, FastAPI or other Python packages. Codon compiles the app.
- ASGI, Uvicorn and ASGI middleware, as in Xito.

**Proposal:** these are also left out of the first version. None has been tested.

- `Field` constraints (only that `Field(gt=0)` compiles and can be read)
- `Header`, `Cookie`, `Form`, `File`, `Query`, `Path`, `Body`
- `datetime`, `Enum` and `UUID` values
- more than one body parameter
- `APIRouter`
- OpenAPI and the docs pages

**Proposal:** using anything left out, including `yield` dependencies, is a build error that names it. Silently ignoring a constraint or skipping cleanup would be worse than not compiling.

## Constraints

- Codon 0.20.9, the version Xito pins.
- Parameter and field reflection uses `internal.static`, which Codon marks as not for public use. A Codon upgrade can break it, so the reflection should sit in one module.
- Parameter names are only known at run time. They are matched to the path when the app starts, not when it compiles.
- A dict's values must share a type: `return {"id": 1, "name": "a"}` does not compile.
- One async handler cannot return different types.
- Build time grows with routes. 10 routes took about 8 s; 100 routes, each with its own model, took about 33 s and made a 2.0 MB binary.
- As in Xito, blocking work stops every connection. FastAPI runs `def` handlers in a thread pool; XitoAPI has none.
- As in Xito, workers do not share memory.

## Approaches

| | For | Against |
|---|---|---|
| A. Codon reflection only | One language, proven by the prototype, plain `codon build` works | No `Annotated`, no `-> Item` on async handlers, long compiler errors |
| **B. A plus a small source rewrite in `xito build` (chosen)** | Accepts both forms, which are common in FastAPI code; room for clearer errors | Plain `codon build` does not accept them; the rewrite must keep line numbers |
| C. Python generates all glue code | Full control of names and error messages, no internal reflection | The most code; must resolve types and imports itself; not prototyped |

B was chosen because FastAPI code uses both forms widely, and it costs little: a 15-line rewrite handled both on one example. C is the fallback if a Codon upgrade removes the reflection.

## How it works

### In Codon

This is what the prototype showed to work:

- `@app.get(...)` and the other decorators accept handlers with different signatures, sync or async, into Xito's one route table.
- Reflection gives each parameter's name, type and default. A name found in the path is a path parameter, a `BaseModel` type is the body, and anything else is a query parameter.
- `BaseModel` subclasses give their field names, types and defaults. Nested models, `List`, `Optional` and inherited fields work.
- `response_model` filters the response to its fields, including `List[Model]`.
- `Depends` works with sync, async, nested and class dependencies, with a per-request cache and `use_cache=False`.

### The build rewrite

Codon rejects two forms, so `xito build` rewrites them before compiling:

- `x: Annotated[T, Depends(f)]` is rejected with "cannot use calls in type signatures". It becomes `x: T = Depends(f)`.
- `async def h() -> Item` is rejected because Codon expects `Coroutine[Item]`. The return annotation is removed.

**Proposals** for the rewrite:

- **Keep the response model.** FastAPI uses the return annotation as `response_model`. So the rewrite moves it into the decorator when `response_model` is not given, rather than only removing it. Otherwise fields that FastAPI hides would be sent.
- **Parameter order.** Codon rejects a parameter without a default after one with a default, which the `Annotated` change can produce. The rewrite moves defaulted parameters last. Code that calls a handler directly by position is affected, and errors must still be listed in the original order.
- **Aliases.** `DbDep = Annotated[Database, Depends(get_db)]`, often kept in a `dependencies.py`, is supported across the app's own modules. An `Annotated` the rewrite cannot resolve is a build error.
- **Line numbers.** Edit the source text in place and keep the number of lines the same, instead of regenerating the file from its syntax tree. In compiler messages, map the temporary file's path back to the original. Columns on edited lines may differ.
- **Files.** Rewrite copies of every module in the app's directory into a temporary directory and compile there, leaving the sources untouched.
- **Scope.** Only apps that import `xitoapi` are rewritten. A file that Python cannot parse is copied unchanged, so Codon reports the error.

### Package

**Proposal:** `xitoapi/` is a second package in this repository, beside `xito/`, shipped by the same `pip install xito`. `xito build` makes both visible to Codon. The rewrite and the Codon code then change together. A separate repository and package would allow separate releases, but would need versions of the two kept compatible.

**Proposal:** the app class is `XitoAPI`, as `Starlette` is `Xito` in Xito. `BaseModel`, `Depends` and `HTTPException` are imported from `xitoapi`.

**Proposal:** `APIRouter` is the first addition after the first version, as apps with more than one file need it.

### Changes to Xito

**Proposal:** FastAPI answers 404, 405 and `HTTPException` with `{"detail": ...}`. Xito's router turns these into plain text itself, so Xito needs a way for XitoAPI to replace that response. Xito's own behaviour stays the same.

**Proposal:** `GET` routes do not answer `HEAD` in XitoAPI, matching FastAPI. Xito adds `HEAD`, matching Starlette.

## Gaps in the prototype to close

None of these is a known Codon limit.

| Case | Prototype | Required (as FastAPI) |
|---|---|---|
| Invalid JSON | 500 | 422, `json_invalid` |
| `"2.5"` for a `float` | rejected | accepted |
| `HTTPException` | plain text | `{"detail": ...}` |
| Mutable defaults | shared unless copied | each request gets a copy |
| Inherited fields | subclass's own first | base class's first |
| Query and body errors | parameter order | query errors first |

Two more were found by reading the prototype, after the feasibility check:

- The dependency cache is keyed by the function's type. Codon gives two functions with the same signature the same type, as it does the same method of two objects, so one dependency could receive the other's cached value. The key must identify the function and its object.
- A dependency is still called when its own parameters failed validation, with placeholder values that are null for classes. It must be skipped.

More broadly, values should be converted as Pydantic does by default, for example `"2"` to an `int`, and a number with a fraction rejected for an `int`.

## Testing

**Proposal:** as `tests/starlette_compat.py` does for Xito, one app is built with XitoAPI and also run with a pinned real FastAPI. The same requests go to both, and status codes and bodies must match. This covers the 422 `type`, `loc`, `msg`, `input` and order.

The first version must pass on macOS and Linux. The prototype has not run on Linux.

## Left to the builder

- Module layout inside `xitoapi/`.
- The wording of build errors.
- How compile-time parameter information becomes the per-route code.
- How `HTTPException` carries a `detail` that is not a string, which FastAPI allows and Xito's class does not.
- How to return an `Optional` value from an async handler. Returning an `Optional` variable from an async function failed to compile.
