import asyncio
from ..xito import JSON
from ..xito.applications import Xito
from ..xito.exceptions import HTTPException
from ..xito.middleware import Middleware
from ..xito.requests import Request
from ..xito.responses import JSONResponse, PlainTextResponse, Response
from ..xito.routing import Route
from ..xito.parser import parse

log: List[str] = []

def make(text: str) -> Request:
    data = text.encode()
    return Request(parse(data._ptr, len(data)).request.__val__())

def request(method: str, path: str, body: str = "") -> Request:
    return make(f"{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(body)}\r\n\r\n{body}")

async def show_id(request):
    return PlainTextResponse("id=" + request.path_params["id"])

async def special(request):
    return PlainTextResponse("special")

async def two(request):
    return PlainTextResponse(request.path_params["a"] + "," + request.path_params["b"])

async def forbidden(request: Request) -> Coroutine[Response]:
    raise HTTPException(403, "no")

async def broken(request: Request) -> Coroutine[Response]:
    raise ValueError("secret")

async def read_json(request):
    data = await request.json()
    return JSONResponse({"n": data["n"].as_int() + 1})

async def query(request):
    return PlainTextResponse(request.query_params.get("q", "none"))

async def read_body(request):
    return PlainTextResponse((await request.body()).decode())

async def mixed(request):
    data = JSON.object()
    data["name"] = "caf\u00e9"
    data["n"] = 1
    return JSONResponse(data, status_code=201)

app = Xito(routes=[
    Route("/items/special", special),
    Route("/items/{id}", show_id),
    Route("/items/late", special),
    Route("/n/{id:int}", show_id),
    Route("/two/{a}/x/{b}", two),
    Route("/forbidden", forbidden),
    Route("/broken", broken),
    Route("/json", read_json, methods=["POST"]),
    Route("/multi", special),
    Route("/multi", read_body, methods=["post"]),
    Route("/query", query),
    Route("/mixed", mixed),
])

async def check(r: Request, status: int, body: str):
    got = await app.handle(r)
    assert got.status_code == status and got.body == body.encode(), f"{r.method} {r.url.path}: {got.status_code} {got.body}"

async def test_routing():
    await check(request("GET", "/items/42"), 200, "id=42")
    await check(request("GET", "/items/special"), 200, "special")
    await check(request("GET", "/items/late"), 200, "id=late")
    await check(request("GET", "/items/"), 404, "Not Found")
    await check(request("GET", "/n/7"), 200, "id=7")
    await check(request("GET", "/n/x"), 404, "Not Found")
    await check(request("GET", "/items/1/2"), 404, "Not Found")
    await check(request("GET", "/items"), 404, "Not Found")
    # Like Starlette, routes see the decoded path
    await check(request("GET", "/items/a%2Fb"), 404, "Not Found")
    await check(request("GET", "/items/a%20b"), 200, "id=a b")
    await check(request("GET", "/two/1/x/2"), 200, "1,2")
    await check(request("GET", "/two/1/y/2"), 404, "Not Found")
    await check(request("POST", "/multi", "hey"), 200, "hey")
    await check(request("GET", "/multi"), 200, "special")

async def test_methods():
    r = await app.handle(request("POST", "/items/1"))
    assert r.status_code == 405 and r.headers.get("Allow") == "GET, HEAD"
    r = await app.handle(request("DELETE", "/multi"))
    assert r.status_code == 405 and r.headers.get("Allow") == "GET, HEAD, POST"
    await check(request("HEAD", "/items/1"), 200, "id=1")  # the server drops the body

async def test_errors():
    await check(request("GET", "/forbidden"), 403, "no")
    await check(request("GET", "/broken"), 500, "Internal Server Error")

async def test_redirect_slashes():
    r = await app.handle(request("GET", "/n/7/?a=b"))
    assert r.status_code == 307 and r.headers["location"] == "http://x/n/7?a=b", str(r.headers.items())
    # Without a usable Host, the redirect must still stay on this server
    for host in ["", "Host: a/b\r\n"]:
        r = await app.handle(make(f"GET //evil.example/ HTTP/1.0\r\n{host}\r\n"))
        assert r.status_code == 404
        a = Xito(routes=[Route("/{rest:path}/", special)])
        r = await a.handle(make(f"GET //evil.example HTTP/1.0\r\n{host}\r\n"))
        assert r.headers["location"] == "/%2Fevil.example/", r.headers["location"]
    a = Xito(routes=[Route("/a", special)])
    a.router.redirect_slashes = False
    assert (await a.handle(request("GET", "/a/"))).status_code == 404

async def test_debug():
    r = await Xito(debug=True, routes=[Route("/", broken)]).handle(request("GET", "/"))
    assert r.status_code == 500 and r.body == b"ValueError: secret", str(r.body)

async def test_json():
    await check(request("POST", "/json", '{"n": 1}'), 200, '{"n":2}')
    r = await app.handle(request("POST", "/json", '{"n":'))
    assert r.status_code == 400
    r = await app.handle(request("GET", "/mixed"))
    assert r.status_code == 201 and r.body == '{"name":"caf\u00e9","n":1}'.encode(), str(r.body)
    assert r.headers.get("content-type") == "application/json"

async def test_query():
    await check(request("GET", "/query?q=x+y%21"), 200, "x y!")
    await check(request("GET", "/query"), 200, "none")

async def outer(request, call_next):
    log.append("outer-before")
    r = await call_next(request)
    log.append("outer-after")
    r.headers["x-outer"] = "1"
    return r

async def inner(request, call_next):
    log.append("inner-before")
    if request.url.path == "/blocked":
        return PlainTextResponse("blocked", 401)
    r = await call_next(request)
    log.append("inner-after")
    return r

async def test_middleware():
    a = Xito(routes=[Route("/", special), Route("/forbidden", forbidden)],
                  middleware=[Middleware(outer), Middleware(inner)])
    r = await a.handle(request("GET", "/"))
    assert r.body == b"special" and r.headers.get("x-outer") == "1"
    assert log == ["outer-before", "inner-before", "inner-after", "outer-after"], str(log)
    r = await a.handle(request("GET", "/blocked"))
    assert r.status_code == 401 and r.headers.get("x-outer") == "1"
    # Middleware also sees errors as ordinary responses
    r = await a.handle(request("GET", "/forbidden"))
    assert r.status_code == 403 and r.headers.get("x-outer") == "1"
    r = await a.handle(request("GET", "/missing"))
    assert r.status_code == 404 and r.headers.get("x-outer") == "1"

def test_header_values():
    r = Response("x")
    for bad in ["a\r\nb: c", "a\nb", "a\rb", "a\x00b", "\u20ac"]:
        failed = False
        try:
            r.headers["x"] = bad
        except ValueError:
            failed = True
        assert failed, repr(bad)
    r.headers.append("set-cookie", "a=1")
    r.headers.append("set-cookie", "b=2")
    assert r.headers.getlist("Set-Cookie") == ["a=1", "b=2"]

def test_cookie_values():
    r = Response("x")
    for key, value in [("a b", "1"), ("a;b", "1"), ("", "1"), ("a", "x\r\ny"), ("a", "\u20ac")]:
        failed = False
        try:
            r.set_cookie(key, value)
        except ValueError:
            failed = True
        assert failed, repr(key) + repr(value)

def test_bad_routes():
    for path in ["items", "/{id:nope}", "/{id: int}", "/{id}/{id}", "/{}", "/{a", "/a}"]:
        failed = False
        try:
            Route(path, special)
        except ValueError:
            failed = True
        assert failed, path

async def refused(request: Request, call_next) -> Coroutine[Response]:
    raise HTTPException(401)

def custom_error(e: HTTPException) -> Response:
    return PlainTextResponse(f"custom {e.status_code} {e.detail_json is None}", e.status_code)

async def test_router_settings():
    other = Xito(routes=[Route("/multi", special), Route("/multi", read_body, methods=["POST"]),
                         Route("/forbidden", forbidden)])
    other.router.error_response = custom_error
    other.router.allow_first = True
    for path, status in [("/nope", 404), ("/forbidden", 403)]:
        r = await other.handle(request("GET", path))
        assert r.status_code == status and r.body == f"custom {status} True".encode()
    outside = Xito(middleware=[Middleware(refused)])
    outside.router.error_response = custom_error
    assert (await outside.handle(request("GET", "/"))).body == b"custom 401 True"
    r = await other.handle(request("POST", "/multi", "hey"))
    assert r.body == b"hey"

async def test_allow_first():
    other = Xito(routes=[Route("/multi", special), Route("/multi", read_body, methods=["POST"])])
    other.router.allow_first = True
    r = await other.handle(request("DELETE", "/multi"))
    assert r.status_code == 405 and r.headers["allow"] == "GET, HEAD"

async def main():
    await test_routing()
    await test_methods()
    await test_errors()
    await test_redirect_slashes()
    await test_debug()
    await test_json()
    await test_query()
    await test_middleware()
    await test_router_settings()
    await test_allow_first()

test_header_values()
test_cookie_values()
test_bad_routes()
asyncio.run(main())
print("app_test ok")
