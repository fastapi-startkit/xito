# Waits for socket events on macOS. See epoll.py for the Linux version, which
# has the same interface.
from internal.types.error import _errno
from .sockets import EINTR, os_error
from C import kqueue() -> i32 as _c_kqueue
from C import kevent(i32, cobj, i32, cobj, i32, cobj) -> i32 as _c_kevent

@tuple
class KEvent:  # struct kevent, 32 bytes
    ident: u64
    filter: i16
    flags: u16
    fflags: u32
    data: i64
    udata: cobj

@tuple
class TimeSpec:
    sec: int
    nsec: int

_EVFILT_READ: Literal[int] = -1
_EVFILT_WRITE: Literal[int] = -2
_EV_ADD_ONESHOT: Literal[int] = 0x0011

_MAX_CHANGES: Literal[int] = 256
# Larger than _MAX_CHANGES, so the kernel can always report per-change errors.
_MAX_EVENTS: Literal[int] = 1024

class Poller:
    _kq: int
    _changes: Ptr[KEvent]
    _num_changes: int
    _events: Ptr[KEvent]

    def __init__(self):
        self._kq = int(_c_kqueue())
        if self._kq < 0:
            raise os_error(_errno(), "kqueue")
        self._changes = Ptr[KEvent](_MAX_CHANGES)
        self._num_changes = 0
        self._events = Ptr[KEvent](_MAX_EVENTS)

    def full(self) -> bool:
        """Whether poll() must be called before the next watch()."""
        return self._num_changes + 2 > _MAX_CHANGES

    def _add(self, fd: int, filt: int):
        self._changes[self._num_changes] = KEvent(
            u64(fd), i16(filt), u16(_EV_ADD_ONESHOT), u32(0), 0, cobj())
        self._num_changes += 1

    def watch(self, fd: int, read: bool, write: bool):
        """Reports each requested kind of readiness once.

        Pass everything that is being waited for on `fd`, not only what is new.
        """
        if read:
            self._add(fd, _EVFILT_READ)
        if write:
            self._add(fd, _EVFILT_WRITE)

    def poll(self, timeout: float) -> int:
        """Returns the number of events; a negative timeout waits indefinitely."""
        spec = TimeSpec(0, 0)
        spec_ptr = cobj()
        if timeout >= 0.0:
            whole = int(timeout)
            spec = TimeSpec(whole, int((timeout - whole) * 1e9))
            spec_ptr = __ptr__(spec).as_byte()
        n = int(_c_kevent(i32(self._kq), self._changes.as_byte(), i32(self._num_changes),
                          self._events.as_byte(), i32(_MAX_EVENTS), spec_ptr))
        if n < 0:
            code = _errno()
            # The kernel applies every change before it can be interrupted.
            if code != EINTR:
                raise os_error(code, "kevent")
            n = 0
        self._num_changes = 0
        return n

    def event(self, i: int) -> Tuple[int, bool, bool]:
        """Event `i` of the last poll(), as (fd, readable, writable).

        Errors also count as ready: the next socket call reports them.
        """
        event = self._events[i]
        read = int(event.filter) == _EVFILT_READ
        return int(event.ident), read, not read
