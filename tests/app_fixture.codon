# Small app used by the end-to-end tests: PORT
import sys
from ..xito import Xito, Route, Middleware, JSONResponse


async def homepage(request):
    return JSONResponse({"hello": request.query_params.get("name", "world")})


async def item(request):
    return JSONResponse({"id": int(request.path_params["id"])})


async def add_header(request, call_next):
    response = await call_next(request)
    response.headers["x-app"] = "demo"
    return response


app = Xito(
    routes=[Route("/", homepage), Route("/items/{id}", item)],
    middleware=[Middleware(add_header)],
)
app.run(host="127.0.0.1", port=int(sys.argv[1]), workers=0)
