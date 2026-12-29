# Startup hooks, for the end-to-end tests: PORT WORKERS [fail]
import asyncio
import os
import sys
from ..xito import Xito, Route, PlainTextResponse

ready = List[str]()

async def first():
    await asyncio.sleep(0.2)
    ready.append("first")

async def second():
    if len(sys.argv) > 3:
        raise ValueError("no database")
    ready.append("second")

async def show(request):
    return PlainTextResponse(f"{os.getpid()} {' '.join(ready)}")

app = Xito(routes=[Route("/", show)])
app.on_startup.append(first)
app.on_startup.append(second)
app.run(port=int(sys.argv[1]), workers=int(sys.argv[2]))
