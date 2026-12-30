# Shutdown hooks, for the end-to-end tests: PORT WORKERS LOG_FILE [MODE]
import asyncio
import os
import sys
from time import sleep
from ..xito import Xito, Route, PlainTextResponse

log_path = sys.argv[3]
mode = sys.argv[4] if len(sys.argv) > 4 else ""

def record(line: str):
    with open(log_path, "a") as f:
        f.write(f"{os.getpid()} {line}\n")

async def start():
    if mode == "startup-waits":
        record("starting")
        await asyncio.sleep(60.0)
    elif mode == "startup-blocks":
        record("starting")
        sleep(60.0)

async def first():
    await asyncio.sleep(0.05)
    if mode == "hook-fails":
        raise ValueError("cleanup failed")
    if mode == "hook-hangs":
        record("hanging")
        await asyncio.sleep(60.0)
    record("first")

async def second():
    await asyncio.sleep(0.02)
    record("second")

async def show(request):
    return PlainTextResponse(str(os.getpid()))

async def wait(request):
    record("request")
    await asyncio.sleep(float(request.path_params["seconds"]))
    return PlainTextResponse("done")

async def block(request):
    record("request")
    sleep(60.0)
    return PlainTextResponse("done")

async def big(request):
    return PlainTextResponse("0123456789" * 3000000)

app = Xito(routes=[Route("/", show), Route("/wait/{seconds}", wait), Route("/block", block), Route("/big", big)])
app.on_startup.append(start)
app.on_shutdown.append(first)
app.on_shutdown.append(second)
app.run(port=int(sys.argv[1]), workers=int(sys.argv[2]))
