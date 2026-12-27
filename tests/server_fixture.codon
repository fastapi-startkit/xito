# Server used by the end-to-end connection tests.
import asyncio
import sys
from ..xito.parser import ParsedRequest, Headers
from ..xito.server import serve, encode_response

async def handler(request: ParsedRequest):
    body = request.method.encode() + b" " + request.raw_path.encode() + b" " + request.body
    if request.path == "/sleep":
        await asyncio.sleep(0.2)
    elif request.path == "/cancel":
        task = asyncio.create_task(asyncio.sleep(5.0))
        task.cancel()
        await task
    elif request.path == "/big":
        body = b"0123456789" * 524288
    return encode_response(200, Headers(), body, request)

serve(handler, "127.0.0.1", int(sys.argv[1]))
