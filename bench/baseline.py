"""The benchmark routes on real Starlette."""
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route


async def hello(request):
    return JSONResponse({"hello": "world"})


async def item(request):
    return JSONResponse({"id": int(request.path_params["id"])})


async def echo(request):
    return JSONResponse(await request.json())


app = Starlette(routes=[
    Route("/", hello),
    Route("/items/{id}", item),
    Route("/echo", echo, methods=["POST"]),
])
