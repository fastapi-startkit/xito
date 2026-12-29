# Waits for socket events on Linux. See kqueue.py for the macOS version, which
# has the same interface.
from math import ceil
from internal.types.error import _errno
from .sockets import EINTR, os_error
from C import epoll_create1(i32) -> i32 as _c_epoll_create1
from C import epoll_ctl(i32, i32, i32, cobj) -> i32 as _c_epoll_ctl
from C import epoll_wait(i32, cobj, i32, i32) -> i32 as _c_epoll_wait
from C import uname(cobj) -> i32 as _c_uname

_EPOLL_CLOEXEC: Literal[int] = 0x80000
_CTL_ADD: Literal[int] = 1
_CTL_MOD: Literal[int] = 3
_EPOLLIN: Literal[int] = 0x001
_EPOLLOUT: Literal[int] = 0x004
_EPOLLERR: Literal[int] = 0x008
_EPOLLHUP: Literal[int] = 0x010
_EPOLLONESHOT: Literal[int] = 1 << 30
_ENOENT: Literal[int] = 2

_MAX_EVENTS: Literal[int] = 1024
_MAX_TIMEOUT_MS: Literal[int] = 1 << 30

def _is_x86_64() -> bool:
    names = Ptr[byte](6 * 65)  # struct utsname; `machine` is the fifth field
    _c_uname(names)
    return str.from_ptr(names + 4 * 65) == "x86_64"

class Poller:
    _ep: int
    # struct epoll_event is a u32 of flags, then 8 bytes of our own data. Only
    # x86_64 packs them together; elsewhere there are 4 bytes of padding between.
    _size: int
    _data: int
    _change: Ptr[byte]
    _events: Ptr[byte]

    def __init__(self):
        self._ep = int(_c_epoll_create1(i32(_EPOLL_CLOEXEC)))
        if self._ep < 0:
            raise os_error(_errno(), "epoll_create1")
        packed = _is_x86_64()
        self._size = 12 if packed else 16
        self._data = 4 if packed else 8
        self._change = Ptr[byte](16)
        self._events = Ptr[byte](16 * _MAX_EVENTS)

    def full(self) -> bool:
        """Whether poll() must be called before the next watch()."""
        return False

    def _control(self, op: int, fd: int, interest: int) -> int:
        """Returns 0, or the error number."""
        # The kernel hands our data back with the event: the descriptor, and
        # what was being waited for.
        Ptr[u32](self._change)[0] = u32(interest | _EPOLLONESHOT)
        data = Ptr[i32](self._change + self._data)
        data[0] = i32(fd)
        data[1] = i32(interest)
        if int(_c_epoll_ctl(i32(self._ep), i32(op), i32(fd), self._change)) == 0:
            return 0
        return _errno()

    def watch(self, fd: int, read: bool, write: bool):
        """Reports each requested kind of readiness once.

        Pass everything that is being waited for on `fd`, not only what is new.
        """
        interest = (_EPOLLIN if read else 0) | (_EPOLLOUT if write else 0)
        # A descriptor stays known, but disabled, after its event is reported.
        # Closing it makes the kernel forget it, so ask instead of keeping track.
        code = self._control(_CTL_MOD, fd, interest)
        if code == _ENOENT:
            code = self._control(_CTL_ADD, fd, interest)
        if code:
            raise os_error(code, "epoll_ctl")

    def poll(self, timeout: float) -> int:
        """Returns the number of events; a negative timeout waits indefinitely."""
        ms = -1
        if timeout >= 0.0:
            # Rounded up: waking early would spin until the timer is due.
            ms = int(min(ceil(timeout * 1000.0), float(_MAX_TIMEOUT_MS)))
        n = int(_c_epoll_wait(i32(self._ep), self._events, i32(_MAX_EVENTS), i32(ms)))
        if n < 0:
            code = _errno()
            if code != EINTR:
                raise os_error(code, "epoll_wait")
            n = 0
        return n

    def event(self, i: int) -> Tuple[int, bool, bool]:
        """Event `i` of the last poll(), as (fd, readable, writable).

        Errors also count as ready: the next socket call reports them.
        """
        event = self._events + i * self._size
        flags = int(Ptr[u32](event)[0])
        data = Ptr[i32](event + self._data)
        fd, interest = int(data[0]), int(data[1])
        if flags & (_EPOLLERR | _EPOLLHUP):
            flags |= _EPOLLIN | _EPOLLOUT
        # One event disables the descriptor for both kinds of readiness.
        remaining = interest & ~flags
        if remaining:
            self._control(_CTL_MOD, fd, remaining)
        return fd, flags & _EPOLLIN != 0, flags & _EPOLLOUT != 0
