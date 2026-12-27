# An ordinary Starlette app. tests/starlette_compat.py runs it both on Xito and,
# after renaming the imports and the class, on the real Starlette: PORT
import sys
from ..xito.applications import Xito
from ..xito.exceptions import HTTPException
from ..xito.middleware import Middleware
from ..xito.middleware.base import BaseHTTPMiddleware
from ..xito.requests import Request
from ..xito.responses import (HTMLResponse, JSONResponse, PlainTextResponse,
                              RedirectResponse, Response)
from ..xito.routing import Route
from ..xito.status import HTTP_201_CREATED, HTTP_204_NO_CONTENT


async def params(request):
    found = [name + "=" + str(value) for name, value in request.path_params.items()]
    return PlainTextResponse(request.url.path + " " + ";".join(found))


async def half(request):
    return PlainTextResponse(str(float(request.path_params["x"]) / 2 == 0.75))


async def query(request: Request):
    q = request.query_params
    return JSONResponse([q.get("a", "none"), str(q.get("b") is None), ",".join(q.getlist("a")),
                         str(len(q)), ",".join(q.keys()), ",".join(q.values()),
                         ";".join([k + "=" + v for k, v in q.multi_items()]),
                         request.url.query, request.url.scheme])


async def seen(request):
    cookies = [k + "=" + v for k, v in request.cookies.items()]
    agent = request.headers.get("x-agent")
    return JSONResponse(["|".join(cookies), agent if agent else "nobody",
                         ",".join(request.headers.getlist("x-many")), request.method])


async def echo(request):
    body = await request.body()
    return Response(body, media_type="application/octet-stream")


async def plain(request):
    return Response("no type")


async def html(request):
    return HTMLResponse("<p>caf\u00e9</p>", headers={"X-One": "1"})


async def text_type(request):
    return Response("a,b", 200, {"x-two": "2"}, "text/csv")


async def own_type(request):
    return Response("x", headers={"Content-Type": "image/png"}, media_type="text/plain")


async def created(request):
    return JSONResponse({"a": [1, 2]}, status_code=HTTP_201_CREATED, headers={"location": "/a"})


async def empty(request):
    return Response(status_code=HTTP_204_NO_CONTENT)


async def redirect(request):
    return RedirectResponse(request.query_params["to"], status_code=303)


async def redirect_default(request):
    return RedirectResponse(url="/plain", headers={"x-three": "3"})


async def fail(request):
    status = int(request.path_params["status"])
    raise HTTPException(status)
    return Response()  # Codon needs one to infer the type


async def fail_detail(request):
    raise HTTPException(status_code=401, detail="who?", headers={"WWW-Authenticate": "Basic"})
    return Response()


async def crash(request):
    raise ValueError("secret")
    return Response()


async def cookies(request):
    response = PlainTextResponse("ok")
    response.set_cookie("a", "1")
    response.set_cookie("b", 'x y"z;,\\', max_age=60, path="/p", domain="example.com",
                        secure=True, httponly=True, samesite="strict")
    response.set_cookie(key="c", value="", path=None, samesite=None, partitioned=True)
    response.set_cookie("d", "v", expires=0)
    response.delete_cookie("e")
    return response


async def multi_get(request):
    return PlainTextResponse("get")


async def multi_post(request):
    return PlainTextResponse("post")


async def add_header(request, call_next):
    response = await call_next(request)
    response.headers["x-function"] = str(response.status_code)
    return response


class Guard(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.url.path == "/guarded":
            return PlainTextResponse("blocked", status_code=403)
        return await call_next(request)


class Stamp(BaseHTTPMiddleware):
    value: str

    def __init__(self, app, value: str = "default"):
        super().__init__(app)
        self.value = value

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["x-stamp"] = self.value
        response.headers.append("x-order", self.value)
        return response


routes = [
    Route("/plain", plain),
    Route("/query", query),
    Route("/seen", seen),
    Route("/echo", echo, methods=["POST"]),
    Route("/html", html),
    Route("/csv", text_type),
    Route("/png", own_type),
    Route("/created", created),
    Route("/empty", empty),
    Route("/redirect", redirect),
    Route("/redirect-default", redirect_default),
    Route("/fail/{status:int}", fail),
    Route("/fail-detail", fail_detail),
    Route("/crash", crash),
    Route("/cookies", cookies),
    Route("/multi", multi_get),
    Route("/multi", multi_post, methods=["post"]),
    Route("/slash/", multi_get),
    Route("/slash-post", multi_post, methods=["POST"]),
    Route("/str/{name}", params),
    Route("/str/{name:str}/x/{other}", params),
    Route("/int/{n:int}", params),
    Route("/float/{x:float}/end", half),
    Route("/uuid/{u:uuid}", params),
    Route("/file/{name}.{ext}", params),
    Route("/range/{a:int}-{b:int}", params),
    Route("/two/{a}{b}", params),
    Route("/three/{a}-{b}-{c}", params),
    Route("/path/{rest:path}", params),
    Route("/path-edit/{rest:path}/edit", params),
    Route("/deep/{a:path}/to/{b:path}", params),
    Route("/caf\u00e9", plain),
]

app = Xito(
    debug=False,
    routes=routes,
    middleware=[
        Middleware(Stamp, value="outer"),
        Middleware(BaseHTTPMiddleware, dispatch=add_header),
        Middleware(Guard),
        Middleware(Stamp),
    ],
)
app.add_middleware(Stamp, value="added")
app.add_route("/added", multi_get, methods=["GET"])

if __name__ == "__main__":
    app.run(port=int(sys.argv[1]))
