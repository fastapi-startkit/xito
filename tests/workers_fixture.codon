# Multi-process server used by the end-to-end tests: PORT WORKERS
import asyncio
import sys
from ..xito import Xito, Route, PlainTextResponse
from ..xito.loop import running_loop
from ..xito.sockets import close_fd, recv_nb, send_nb, socket_pair
from C import getpid() -> i32
from C import abort()

async def pid(request):
    return PlainTextResponse(str(int(getpid())))

async def cancel(request):
    task = asyncio.create_task(asyncio.sleep(5.0))
    task.cancel()
    await task
    return PlainTextResponse("")

async def crash(request):
    abort()
    return PlainTextResponse("")

async def send_later(fd: int):
    await asyncio.sleep(0.05)
    send_nb(fd, b"hi"._ptr, 2)

async def own_socket(request):
    """Waits on a socket of its own, as a database driver would."""
    a, b = socket_pair()
    asyncio.create_task(send_later(b))
    await running_loop().wait_readable(a)
    buf = Ptr[byte](2)
    n = recv_nb(a, buf, 2)
    close_fd(a); close_fd(b)
    return PlainTextResponse(f"{int(getpid())} {str(buf, n)}")

Xito(routes=[Route("/", pid), Route("/crash", crash), Route("/cancel", cancel),
             Route("/own-socket", own_socket)]).run(
    port=int(sys.argv[1]), workers=int(sys.argv[2]))
