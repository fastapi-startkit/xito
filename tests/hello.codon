# Bare server for the end-to-end tests: finds the end of each header block and
# answers with fixed JSON. No parsing, limits or routing.
import sys
from ..xito.loop import IOLoop
from ..xito.sockets import WOULD_BLOCK, listen_tcp, accept_nb, recv_nb, send_nb, close_fd

RESPONSE = (b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n" +
            b"content-length: 17\r\n\r\n" + b'{"hello":"world"}')

async def connection(io: IOLoop, fd: int):
    size = 8192
    buf = Ptr[byte](size)
    matched = 0  # how much of \r\n\r\n the input currently ends with
    try:
        while True:
            n = recv_nb(fd, buf, size)
            if n == WOULD_BLOCK:
                await io.wait_readable(fd)
                continue
            if n == 0:
                break
            for i in range(n):
                c = int(buf[i])
                if c == (13 if matched % 2 == 0 else 10):
                    matched += 1
                else:
                    matched = 1 if c == 13 else 0
                if matched == 4:
                    matched = 0
                    sent = 0
                    while sent < len(RESPONSE):
                        k = send_nb(fd, RESPONSE._ptr + sent, len(RESPONSE) - sent)
                        if k == WOULD_BLOCK:
                            await io.wait_writable(fd)
                        else:
                            sent += k
    except OSError:
        pass  # the client went away
    io.forget(fd)
    close_fd(fd)

async def main(io: IOLoop, port: int):
    server = listen_tcp("127.0.0.1", port)
    while True:
        fd = accept_nb(server)
        if fd == WOULD_BLOCK:
            await io.wait_readable(server)
        else:
            io.create_task(connection(io, fd))

io = IOLoop()
io.run(main(io, int(sys.argv[1])))
