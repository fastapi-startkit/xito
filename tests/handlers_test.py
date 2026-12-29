# Differently written async handlers must fit in one route list.
import asyncio

class Request:
    path: str
    def __init__(self, path: str):
        self.path = path

class Response:
    body: str
    def __init__(self, body: str):
        self.body = body

async def immediate(request):
    return Response("now " + request.path)

async def sleeping(request: Request) -> Coroutine[Response]:
    await asyncio.sleep(0.01)
    return Response("slept " + request.path)

async def with_locals(request):
    parts = [1, 2, 3]
    ratio = 0.5
    await asyncio.sleep(0.001)
    return Response(f"{sum(parts)} {ratio} {request.path}")

Handler = Callable[[Request], Coroutine[Response]]
Middleware = Callable[[Request, Handler], Coroutine[Response]]

class Route:
    path: str
    endpoint: Handler
    def __init__(self, path: str, endpoint: Handler):
        self.path = path
        self.endpoint = endpoint

async def brackets(request: Request, call_next: Handler):
    r = await call_next(request)
    return Response("[" + r.body + "]")

class Step:
    mw: Middleware
    nxt: Handler
    def __init__(self, mw: Middleware, nxt: Handler):
        self.mw = mw
        self.nxt = nxt
    def call(self, request: Request) -> Coroutine[Response]:
        return self.mw(request, self.nxt)

async def main():
    routes = [Route("/a", immediate), Route("/b", sleeping), Route("/c", with_locals)]
    out2 = []
    for route in routes:
        r = await route.endpoint(Request(route.path))
        out2.append(r.body)
    assert out2 == ["now /a", "slept /b", "6 0.5 /c"], str(out2)

    # middleware chains through bound methods (Callable cannot hold closures)
    chained = Step(brackets, Step(brackets, sleeping).call).call
    r = await chained(Request("/m"))
    assert r.body == "[[slept /m]]", r.body

asyncio.run(main())
print("handlers_test ok")
