# Connection handling: reads requests, calls the handler, writes responses.
import sys
from time import time
import asyncio
from .loop import IOLoop
from .parser import (parse, ParsedRequest, Headers, PARSED, NEED_MORE)
from .sockets import (WOULD_BLOCK, EMFILE, ENFILE, listen_tcp, accept_nb, recv_nb,
                      send_nb, shutdown_write, close_fd, ignore_sigpipe)
from .signals import serving, watch_for_stop
from .workers import STARTUP_FAILED, cpu_count, inherited_sockets, supervise
from C import exit(i32) as _c_exit
from C import time(cobj) -> int as _c_time
from C import gmtime_r(cobj, cobj) -> cobj as _c_gmtime_r
from C import strftime(cobj, int, cobj, cobj) -> int as _c_strftime

REQUEST_TIMEOUT = 10.0  # from a request's first byte to its last
IDLE_TIMEOUT = 5.0      # between requests
WRITE_TIMEOUT = 30.0    # without the client accepting any data
LINGER_TIMEOUT = 2.0    # for a client still sending after an error
DRAIN_TIMEOUT = 5.0     # for requests to finish during shutdown; see also SHUTDOWN_TIMEOUT

_INITIAL_BUFFER: Literal[int] = 8192

Handler = Callable[[ParsedRequest], Coroutine[bytes]]
Startup = Callable[[], Coroutine[NoneType]]

_REASONS = {
    100: "Continue", 101: "Switching Protocols", 102: "Processing", 103: "Early Hints",
    200: "OK", 201: "Created", 202: "Accepted", 203: "Non-Authoritative Information",
    204: "No Content", 205: "Reset Content", 206: "Partial Content", 207: "Multi-Status",
    208: "Already Reported", 226: "IM Used", 300: "Multiple Choices",
    301: "Moved Permanently", 302: "Found", 303: "See Other", 304: "Not Modified",
    305: "Use Proxy", 307: "Temporary Redirect", 308: "Permanent Redirect",
    400: "Bad Request", 401: "Unauthorized", 402: "Payment Required", 403: "Forbidden",
    404: "Not Found", 405: "Method Not Allowed", 406: "Not Acceptable",
    407: "Proxy Authentication Required", 408: "Request Timeout", 409: "Conflict",
    410: "Gone", 411: "Length Required", 412: "Precondition Failed",
    413: "Content Too Large", 414: "URI Too Long", 415: "Unsupported Media Type",
    416: "Range Not Satisfiable", 417: "Expectation Failed", 418: "I'm a Teapot",
    421: "Misdirected Request", 422: "Unprocessable Content", 423: "Locked",
    424: "Failed Dependency", 425: "Too Early", 426: "Upgrade Required",
    428: "Precondition Required", 429: "Too Many Requests",
    431: "Request Header Fields Too Large", 451: "Unavailable For Legal Reasons",
    500: "Internal Server Error", 501: "Not Implemented", 502: "Bad Gateway",
    503: "Service Unavailable", 504: "Gateway Timeout", 505: "HTTP Version Not Supported",
    506: "Variant Also Negotiates", 507: "Insufficient Storage", 508: "Loop Detected",
    510: "Not Extended", 511: "Network Authentication Required",
}

def reason(status: int) -> str:
    return _REASONS.get(status, "")

def http_date(offset: int = 0) -> str:
    """The time `offset` seconds from now, as HTTP headers write it."""
    now = _c_time(cobj()) + offset
    parts = Ptr[byte](128)  # larger than struct tm
    out = Ptr[byte](64)
    _c_gmtime_r(__ptr__(now).as_byte(), parts)
    n = _c_strftime(out, 64, "%a, %d %b %Y %H:%M:%S GMT".c_str(), parts)
    return str(out, n)

_date = http_date()  # refreshed once a second

class _Writer:
    p: Ptr[u8]
    n: int
    cap: int

    def __init__(self, cap: int):
        self.p = Ptr[u8](cap)
        self.n = 0
        self.cap = cap

    def raw(self, data: Ptr[u8], n: int):
        if self.n + n > self.cap:
            cap = max(self.cap * 2, self.n + n)
            bigger = Ptr[u8](cap)
            bytes.memcpy(bigger, self.p, self.n)
            self.p = bigger
            self.cap = cap
        bytes.memcpy(self.p + self.n, data, n)
        self.n += n

    def text(self, s: str):
        if s.isascii():
            self.raw(s._ptr, len(s))
        else:
            data = s.encode("latin-1")
            self.raw(data._ptr, len(data))

def _encode(status: int, headers: Headers, body: bytes, keep_alive: bool,
            http10: bool, head_only: bool) -> bytes:
    w = _Writer(256 + (0 if head_only else len(body)))
    if status == 200:
        w.text("HTTP/1.1 200 OK\r\ndate: ")
    else:
        w.text("HTTP/1.1 ")
        w.text(str(status))
        w.text(" ")
        w.text(reason(status))
        w.text("\r\ndate: ")
    w.text(_date)
    for i in range(len(headers._names)):
        name = headers._names[i]
        # The server owns message framing; a second copy could contradict it.
        if name in ("date", "connection", "content-length", "transfer-encoding"):
            continue
        w.text("\r\n")
        w.text(name)
        w.text(": ")
        w.text(headers._values[i])
    has_body = status >= 200 and status != 204 and status != 304
    if has_body:
        w.text("\r\ncontent-length: ")
        w.text(str(len(body)))
    if not keep_alive:
        w.text("\r\nconnection: close")
    elif http10:
        w.text("\r\nconnection: keep-alive")
    w.text("\r\n\r\n")
    if has_body and not head_only:
        w.raw(body._ptr, len(body))
    return bytes(w.p, w.n)

def encode_response(status: int, headers: Headers, body: bytes, request: ParsedRequest) -> bytes:
    """The complete response to `request`. Adds the framing headers itself."""
    return _encode(status, headers, body, request.keep_alive, request.http10,
                   request.method == "HEAD")

def error_response(status: int, keep_alive: bool = False) -> bytes:
    headers = Headers()
    headers._add("content-type", "text/plain; charset=utf-8")
    return _encode(status, headers, reason(status).encode(), keep_alive, False, False)

def log_failure(method: str, path: str, error: str, message: str):
    # repr() keeps line breaks sent by a client from forging log entries.
    print(f"{method} {repr(path)} failed: {error}: {repr(message)}", file=sys.stderr)

class _Connection:
    fd: int
    deadline: float  # 0 while a handler runs
    expired: bool
    request: Optional[ParsedRequest]  # from its arrival until its response is sent
    rejecting: bool

    def __init__(self, fd: int):
        self.fd = fd
        self.deadline = time() + IDLE_TIMEOUT
        self.expired = False
        self.request = None
        self.rejecting = False

class _Server:
    io: IOLoop
    handler: Handler
    connections: Dict[int, _Connection]
    stopping: bool
    listener: int

    def __init__(self, io: IOLoop, handler: Handler):
        self.io = io
        self.handler = handler
        self.connections = {}
        self.stopping = False
        self.listener = -1

    def stop(self):
        """Stops accepting, and closes connections that have nothing to finish."""
        if self.stopping:
            return
        self.stopping = True
        if self.listener >= 0:
            fd = self.listener
            self.listener = -1
            self.io.forget(fd)
            close_fd(fd)
        for conn in self.connections.values():
            if conn.request is not None:
                conn.request.__val__().keep_alive = False
            elif not conn.rejecting:
                conn.expired = True
                self.io.forget(conn.fd)

    async def send(self, conn: _Connection, data: bytes):
        """Sends everything. Returns False if the client stopped reading."""
        sent = 0
        while True:
            n = send_nb(conn.fd, data._ptr + sent, len(data) - sent)
            if n != WOULD_BLOCK:
                sent += n
            if sent == len(data):
                return True
            if n == WOULD_BLOCK:
                conn.deadline = time() + WRITE_TIMEOUT
                await self.io.wait_writable(conn.fd)
                if conn.expired:
                    return False

    async def reject(self, conn: _Connection, status: int):
        """Sends an error and closes without cutting off the response.

        Closing with unread input makes the kernel reset the connection, which
        can discard the error before the client sees it. So stop sending, then
        discard input until the client closes or time runs out.
        """
        conn.expired = False
        conn.rejecting = True
        if not await self.send(conn, error_response(status)):
            return
        shutdown_write(conn.fd)
        conn.deadline = time() + LINGER_TIMEOUT
        scratch = Ptr[byte](65536)
        while not conn.expired and time() < conn.deadline:
            n = recv_nb(conn.fd, scratch, 65536)
            if n == 0:
                return
            if n == WOULD_BLOCK:
                await self.io.wait_readable(conn.fd)

    def failed(self, request: ParsedRequest, error: str, message: str) -> bytes:
        log_failure(request.method, request.path, error, message)
        request.keep_alive = False
        return error_response(500)

    async def converse(self, conn: _Connection):
        """Serves requests until the connection should close."""
        fd = conn.fd
        cap = _INITIAL_BUFFER
        buf = Ptr[byte](cap)
        start = 0    # unconsumed input is buf[start:end]
        end = 0
        scanned = 0  # bytes of it already searched for the end of the headers
        needed = 0   # total request size, once known
        continued = False
        wait_first = False
        while True:
            have = end - start
            if have > scanned and have >= needed:
                result = parse(buf + start, have, scanned)
                if result.status == PARSED:
                    conn.deadline = 0.0
                    request = result.request.__val__()
                    if self.stopping:
                        request.keep_alive = False
                    conn.request = request
                    response = b""
                    try:
                        response = await self.handler(request)
                    except asyncio.CancelledError as e:  # not an Exception
                        response = self.failed(request, e.typename, str(e))
                    except Exception as e:
                        response = self.failed(request, e.typename, str(e))
                    if not await self.send(conn, response) or not request.keep_alive or self.stopping:
                        return
                    conn.request = None
                    start += result.consumed
                    if start == end:
                        start = 0
                        end = 0
                        wait_first = True
                    else:
                        # More input is buffered, so nothing here may ever
                        # wait. Let other connections run.
                        await asyncio.sleep(0.0)
                    scanned = 0
                    needed = 0
                    continued = False
                    conn.deadline = time() + (IDLE_TIMEOUT if start == end else REQUEST_TIMEOUT)
                    continue
                if result.status != NEED_MORE:
                    await self.reject(conn, result.status)
                    return
                needed = result.consumed
                # Once the size is known the headers are complete: parse from the
                # start when the body has arrived.
                scanned = 0 if needed else have
                if result.expect_continue and not continued:
                    continued = True
                    receive_deadline = conn.deadline
                    if not await self.send(conn, b"HTTP/1.1 100 Continue\r\n\r\n"):
                        return
                    conn.deadline = receive_deadline

            # Make room, moving the unconsumed input to the front.
            want = max(needed, have + 1)
            if start and start + want > cap:
                bytes.memmove(buf, buf + start, have)
                start = 0
                end = have
            if want > cap:
                cap = max(cap * 2, want)
                bigger = Ptr[byte](cap)
                bytes.memcpy(bigger, buf + start, have)
                buf = bigger
                start = 0
                end = have

            n = WOULD_BLOCK
            if not wait_first:
                n = recv_nb(fd, buf + end, cap - end)
            wait_first = False
            if n == WOULD_BLOCK:
                if conn.expired:
                    return
                await self.io.wait_readable(fd)
                if conn.expired:
                    if end > start and not self.stopping:
                        await self.reject(conn, 408)
                    return
                continue
            if n == 0:
                return
            if end == start:
                conn.deadline = time() + REQUEST_TIMEOUT
            end += n

    async def connection(self, conn: _Connection):
        try:
            await self.converse(conn)
        except OSError:
            pass  # the client went away
        finally:
            self.connections.pop(conn.fd)
            self.io.forget(conn.fd)
            close_fd(conn.fd)

    async def sweep(self):
        """Ends connections past their deadline and refreshes the date."""
        global _date
        while True:
            await asyncio.sleep(1.0)
            _date = http_date()
            now = time()
            for conn in self.connections.values():
                if conn.deadline > 0.0 and now >= conn.deadline:
                    conn.expired = True
                    self.io.forget(conn.fd)

    async def accept_forever(self, listener: int):
        self.listener = listener
        while not self.stopping:
            fd = WOULD_BLOCK
            try:
                fd = accept_nb(listener)
            except OSError as e:
                if self.stopping:
                    break
                if e.errno != EMFILE and e.errno != ENFILE:
                    print(f"accept failed: {e}", file=sys.stderr)
                await asyncio.sleep(0.1)  # give connections a chance to close
                continue
            if fd == WOULD_BLOCK:
                await self.io.wait_readable(listener)
            else:
                conn = _Connection(fd)
                self.connections[fd] = conn
                self.io.create_task(self.connection(conn))

    async def drain(self):
        deadline = time() + DRAIN_TIMEOUT
        while len(self.connections) > 0 and time() < deadline:
            await asyncio.sleep(0.01)

    async def start(self, listener: int, startup: Startup, shutdown: Startup):
        try:
            await startup()
        except asyncio.CancelledError as e:  # not an Exception
            _startup_failed(e.typename, str(e))
        except Exception as e:
            _startup_failed(e.typename, str(e))
        serving()
        sweep = self.io.create_task(self.sweep())
        await self.accept_forever(listener)
        await self.drain()
        sweep.cancel()
        try:
            await shutdown()
        except asyncio.CancelledError as e:  # not an Exception
            _shutdown_failed(e.typename, str(e))
        except Exception as e:
            _shutdown_failed(e.typename, str(e))

def _startup_failed(error: str, message: str):
    print(f"startup failed: {error}: {message}", file=sys.stderr, flush=True)
    _c_exit(i32(STARTUP_FAILED))

def _shutdown_failed(error: str, message: str):
    print(f"shutdown failed: {error}: {message}", file=sys.stderr, flush=True)

async def _no_startup() -> Coroutine[NoneType]:
    pass

async def _stop_on_fd(io: IOLoop, fd: int, server: _Server):
    await io.wait_readable(fd)
    server.stop()

def serve(handler: Handler, host: str, port: int, workers: int = 1,
          startup: Startup = _no_startup, shutdown: Startup = _no_startup):
    """Serves requests until the process is stopped.

    With several workers, each is a separate process; 0 means one per CPU core.
    Each process runs `startup` before it accepts connections. If that fails,
    the whole server stops.

    SIGINT and SIGTERM stop the server: it gives requests DRAIN_TIMEOUT to finish,
    then runs `shutdown`, even if some did not. After SHUTDOWN_TIMEOUT in all, or
    on a second signal, it exits without waiting any longer. A process that is
    stopped before `startup` finishes exits at once and does not run `shutdown`.
    """
    if workers < 0:
        raise ValueError(f"invalid number of workers: {workers}")
    ignore_sigpipe()
    lifeline = -1
    inherited = inherited_sockets()
    if inherited is not None:
        listener, lifeline = inherited.__val__()
    else:
        count = workers or cpu_count()
        listener = listen_tcp(host, port)
        print(f"Listening on http://{host}:{port}" + (f" with {count} workers" if count > 1 else ""),
              flush=True)
        if count > 1:
            supervise(listener, count)
    stop_fd = watch_for_stop(lifeline)
    io = IOLoop()
    server = _Server(io, handler)
    io.create_task(_stop_on_fd(io, stop_fd, server))
    io.run(server.start(listener, startup, shutdown))
