# A small to-do list API. Build it with Codon (see README.md), not Python.
import sys
from ..xito import JSON
from ..xito.applications import Xito
from ..xito.exceptions import HTTPException
from ..xito.middleware import Middleware
from ..xito.middleware.base import BaseHTTPMiddleware
from ..xito.responses import JSONResponse, Response
from ..xito.routing import Route

todos = Dict[str, JSON]()  # kept in memory, so this app needs a single worker


def find(request):
    id = request.path_params["id"]
    if id not in todos:
        raise HTTPException(404, "No such to-do")
    return todos[id]


async def list_todos(request):
    result = JSON.array()
    for todo in todos.values():
        result.append(todo)
    return JSONResponse(result)


async def create_todo(request):
    data = await request.json()
    if not data.is_object() or "title" not in data or not data["title"].is_str():
        raise HTTPException(400, "Send a JSON object with a 'title'")
    todo = JSON.object()
    todo["id"] = max(int(id) for id in todos) + 1 if todos else 1
    todo["title"] = data["title"]
    todo["done"] = False
    todos[str(todo["id"])] = todo
    return JSONResponse(todo, status_code=201)


async def get_todo(request):
    return JSONResponse(find(request))


async def finish_todo(request):
    todo = find(request)
    todo["done"] = True
    return JSONResponse(todo)


async def delete_todo(request):
    find(request)
    todos.pop(request.path_params["id"])
    return Response(status_code=204)


class LogRequests(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        print(request.method, repr(request.url.path), response.status_code, flush=True)
        return response


app = Xito(
    routes=[
        Route("/todos", list_todos),
        Route("/todos", create_todo, methods=["POST"]),
        Route("/todos/{id:int}", get_todo),
        Route("/todos/{id:int}", delete_todo, methods=["DELETE"]),
        Route("/todos/{id:int}/done", finish_todo, methods=["POST"]),
    ],
    middleware=[Middleware(LogRequests)],
)
app.run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
