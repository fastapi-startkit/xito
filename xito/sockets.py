# Non-blocking TCP sockets through the C library of macOS or Linux.
import internal.static as static
from internal.types.error import _errno
from C import socket(i32, i32, i32) -> i32 as _c_socket
from C import bind(i32, cobj, u32) -> i32 as _c_bind
from C import listen(i32, i32) -> i32 as _c_listen
from C import accept(i32, cobj, cobj) -> i32 as _c_accept
from C import recv(i32, cobj, int, i32) -> int as _c_recv
from C import send(i32, cobj, int, i32) -> int as _c_send
from C import close(i32) -> i32 as _c_close
from C import shutdown(i32, i32) -> i32 as _c_shutdown
from C import setsockopt(i32, i32, i32, cobj, u32) -> i32 as _c_setsockopt
from C import socketpair(i32, i32, i32, cobj) -> i32 as _c_socketpair
from C import inet_pton(i32, cobj, cobj) -> i32 as _c_inet_pton
from C import strerror(i32) -> cobj as _c_strerror
from C import write(i32, cobj, int) -> int as _c_write
# The handler is declared as an integer to pass the constant SIG_IGN, which is 1.
from C import signal(i32, int) -> int as _c_signal
from C import signal(i32, cobj) -> cobj as _c_signal_handler
from C import siginterrupt(i32, i32) -> i32 as _c_siginterrupt
# fcntl is variadic. Linux takes the third argument from the third position, but
# Apple arm64 passes variadic arguments on the stack. Filling all eight argument
# registers pushes the ninth argument there, so _fcntl() passes it in both places.
from C import fcntl(i32, i32, int, int, int, int, int, int, int) -> i32 as _c_fcntl

WOULD_BLOCK: Literal[int] = -1

SIGINT: Literal[int] = 2
SIGTERM: Literal[int] = 15

EINTR: Literal[int] = 4
ENFILE: Literal[int] = 23
EMFILE: Literal[int] = 24
if static.platform() == "darwin":
    EAGAIN: Literal[int] = 35
    ECONNABORTED: Literal[int] = 53
    _SOL_SOCKET: Literal[int] = 0xffff
    _SO_REUSEADDR: Literal[int] = 0x0004
    _SO_NOSIGPIPE: Literal[int] = 0x1022
    _O_NONBLOCK: Literal[int] = 0x0004
else:
    EAGAIN: Literal[int] = 11
    ECONNABORTED: Literal[int] = 103
    _SOL_SOCKET: Literal[int] = 1
    _SO_REUSEADDR: Literal[int] = 2
    _O_NONBLOCK: Literal[int] = 0x0800

_AF_UNIX: Literal[int] = 1
_AF_INET: Literal[int] = 2
_SOCK_STREAM: Literal[int] = 1
_IPPROTO_TCP: Literal[int] = 6
_TCP_NODELAY: Literal[int] = 1
_F_SETFD: Literal[int] = 2
_FD_CLOEXEC: Literal[int] = 1
_F_GETFL: Literal[int] = 3
_F_SETFL: Literal[int] = 4

def os_error(code: int, what: str) -> OSError:
    return OSError(code, f"{str.from_ptr(_c_strerror(i32(code)))} ({what})")

def _fcntl(fd: int, command: int, arg: int = 0) -> int:
    return int(_c_fcntl(i32(fd), i32(command), arg, 0, 0, 0, 0, 0, arg))

def set_nonblocking(fd: int):
    _fcntl(fd, _F_SETFL, _fcntl(fd, _F_GETFL) | _O_NONBLOCK)
    if _fcntl(fd, _F_GETFL) & _O_NONBLOCK == 0:
        raise OSError("could not make socket non-blocking")

def close_on_exec(fd: int):
    _fcntl(fd, _F_SETFD, _FD_CLOEXEC)

def _set_flag(fd: int, level: int, option: int):
    one = i32(1)
    _c_setsockopt(i32(fd), i32(level), i32(option), __ptr__(one).as_byte(), u32(4))

def _no_sigpipe(fd: int):
    # Linux has no such option; there, ignore_sigpipe() does all the work.
    if static.platform() == "darwin":
        _set_flag(fd, _SOL_SOCKET, _SO_NOSIGPIPE)

def ignore_sigpipe():
    """Makes sending to a closed connection an error, not the end of the process.

    SO_NOSIGPIPE alone is not enough: it cannot be set on a connection that the
    client reset before it was accepted.
    """
    _c_signal(i32(13), 1)

_signal_write_fd = i32(-1)

def _on_stop_signal(sig: i32):
    if int(_signal_write_fd) >= 0:
        _c_write(_signal_write_fd, __ptr__(sig).as_byte(), 1)

def watch_stop_signals() -> int:
    """Installs SIGINT and SIGTERM handlers and returns an fd that becomes readable on signal."""
    global _signal_write_fd
    read_fd, write_fd = socket_pair()
    close_on_exec(read_fd)
    close_on_exec(write_fd)
    _signal_write_fd = i32(write_fd)
    for sig in (SIGINT, SIGTERM):
        _c_signal_handler(i32(sig), _on_stop_signal.__raw__())
        _c_siginterrupt(i32(sig), i32(1))
    return read_fd

def listen_tcp(host: str, port: int) -> int:
    if not 0 <= port <= 65535:
        raise ValueError(f"invalid port: {port}")
    # struct sockaddr_in: family, port (big endian), address, padding. The family
    # takes two bytes on Linux; on macOS the first of them is the length.
    addr = Ptr[byte](16)
    bytes.memset(addr, u8(0), 16)
    if static.platform() == "darwin":
        addr[0] = byte(16)
        addr[1] = byte(_AF_INET)
    else:
        addr[0] = byte(_AF_INET)
    addr[2] = byte(port >> 8)
    addr[3] = byte(port & 255)
    name = "127.0.0.1" if host == "localhost" else host
    if int(_c_inet_pton(i32(_AF_INET), name.c_str(), addr + 4)) != 1:
        raise ValueError(f"invalid IPv4 address: {host}")

    fd = int(_c_socket(i32(_AF_INET), i32(_SOCK_STREAM), i32(0)))
    if fd < 0:
        raise os_error(_errno(), "socket")
    _set_flag(fd, _SOL_SOCKET, _SO_REUSEADDR)
    if int(_c_bind(i32(fd), addr, u32(16))) != 0 or int(_c_listen(i32(fd), i32(1024))) != 0:
        code = _errno()
        close_fd(fd)
        raise os_error(code, f"{host}:{port}")
    set_nonblocking(fd)
    return fd

def accept_nb(fd: int) -> int:
    while True:
        conn = int(_c_accept(i32(fd), cobj(), cobj()))
        if conn >= 0:
            set_nonblocking(conn)
            _no_sigpipe(conn)
            _set_flag(conn, _IPPROTO_TCP, _TCP_NODELAY)
            return conn
        code = _errno()
        if code == EAGAIN:
            return WOULD_BLOCK
        if code != EINTR and code != ECONNABORTED:
            raise os_error(code, "accept")

def recv_nb(fd: int, buf: Ptr[byte], n: int) -> int:
    while True:
        got = _c_recv(i32(fd), buf, n, i32(0))
        if got >= 0:
            return got
        code = _errno()
        if code == EAGAIN:
            return WOULD_BLOCK
        if code != EINTR:
            raise os_error(code, "recv")

def send_nb(fd: int, buf: Ptr[byte], n: int) -> int:
    while True:
        sent = _c_send(i32(fd), buf, n, i32(0))
        if sent >= 0:
            return sent
        code = _errno()
        if code == EAGAIN:
            return WOULD_BLOCK
        if code != EINTR:
            raise os_error(code, "send")

def close_fd(fd: int):
    _c_close(i32(fd))

def shutdown_write(fd: int):
    _c_shutdown(i32(fd), i32(1))

def socket_pair() -> Tuple[int, int]:
    fds = Ptr[i32](2)
    if int(_c_socketpair(i32(_AF_UNIX), i32(_SOCK_STREAM), i32(0), fds.as_byte())) != 0:
        raise os_error(_errno(), "socketpair")
    a, b = int(fds[0]), int(fds[1])
    for fd in (a, b):
        set_nonblocking(fd)
        _no_sigpipe(fd)
    return a, b
