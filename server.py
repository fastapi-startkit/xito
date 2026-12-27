# Example app. Build and run it with Codon (see README.md), not Python.
import sys
from xito import Xito, Route, Middleware, JSONResponse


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
# workers=0 runs one process per CPU core
app.run(host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8000, workers=0)
