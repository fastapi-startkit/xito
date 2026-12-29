# Shutdown hooks, for the end-to-end tests: PORT WORKERS LOG_FILE [fail]
import asyncio
import os
import sys
from ..xito import Xito, Route, PlainTextResponse

log_path = sys.argv[3]
should_fail = len(sys.argv) > 4

def record(line: str):
    with open(log_path, "a") as f:
        f.write(f"{os.getpid()} {line}\n")

async def first():
    await asyncio.sleep(0.05)
    if should_fail:
        raise ValueError("cleanup failed")
    record("first")

async def second():
    await asyncio.sleep(0.02)
    record("second")

async def show(request):
    return PlainTextResponse(str(os.getpid()))

app = Xito(routes=[Route("/", show)])
app.on_shutdown.append(first)
app.on_shutdown.append(second)
app.run(port=int(sys.argv[1]), workers=int(sys.argv[2]))
