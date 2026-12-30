# Stopping the process on SIGINT, SIGTERM or the death of its supervisor.
#
# All of this must work while a handler or hook blocks the event loop, so it runs
# in signal handlers and on a thread that the garbage collector does not know.
# Such code may only call async-signal-safe C functions, and must not allocate.
from .sockets import close_on_exec, os_error, socket_pair
from C import _exit(i32) as _c_exit_now
from C import alarm(u32) -> u32 as _c_alarm
from C import poll(cobj, u64, i32) -> i32 as _c_poll
from C import pthread_create(cobj, cobj, cobj, cobj) -> i32 as _c_pthread_create
from C import signal(i32, cobj) -> cobj as _c_signal
from C import write(i32, cobj, int) -> int as _c_write

# From the signal to the end of the process: finishing requests and running the
# shutdown hooks together. The same with one worker and with several.
SHUTDOWN_TIMEOUT: Literal[int] = 10

SIGINT: Literal[int] = 2
SIGALRM: Literal[int] = 14
SIGTERM: Literal[int] = 15

_POLLIN: Literal[int] = 1

_TIMED_OUT = "shutdown took too long; exiting\n"

_wake_fd = i32(-1)
_serving = False   # startup has finished
_stopping = False
_signalled = False
_lifeline = Ptr[i32]()  # a struct pollfd, kept here for the thread that uses it

def on_signal(number: int, handler: cobj):
    _c_signal(i32(number), handler)

def exit_signalled(sig: i32):
    """Ends the process with the status shells give one that a signal ended."""
    _c_exit_now(i32(128) + sig)

def _begin_stop():
    global _stopping
    if not _serving:
        _c_exit_now(i32(0))
    if _stopping:
        return
    _stopping = True
    _c_alarm(u32(SHUTDOWN_TIMEOUT))
    _c_write(_wake_fd, _TIMED_OUT._ptr, 1)  # any byte will do

def _on_stop_signal(sig: i32):
    global _signalled
    if _signalled:
        exit_signalled(sig)
    _signalled = True
    _begin_stop()

def _on_timeout(sig: i32):
    _c_write(i32(2), _TIMED_OUT._ptr, len(_TIMED_OUT))
    _c_exit_now(i32(1))

def _watch_lifeline(arg: cobj) -> cobj:
    while int(_c_poll(_lifeline.as_byte(), u64(1), i32(-1))) <= 0:
        pass  # interrupted by a signal
    _begin_stop()
    return cobj()

def watch_for_stop(lifeline: int = -1) -> int:
    """Returns an fd that becomes readable when the process should stop.

    That is on SIGINT or SIGTERM, or when `lifeline` closes. Until serving() is
    called the process exits instead. A second signal, or taking longer than
    SHUTDOWN_TIMEOUT, also ends it at once.
    """
    global _wake_fd, _lifeline
    read_fd, write_fd = socket_pair()
    close_on_exec(read_fd)
    close_on_exec(write_fd)
    _wake_fd = i32(write_fd)
    on_signal(SIGALRM, _on_timeout.__raw__())
    on_signal(SIGINT, _on_stop_signal.__raw__())
    on_signal(SIGTERM, _on_stop_signal.__raw__())
    if lifeline >= 0:
        _lifeline = Ptr[i32](2)
        _lifeline[0] = i32(lifeline)
        _lifeline[1] = i32(_POLLIN)
        thread = 0
        code = int(_c_pthread_create(__ptr__(thread).as_byte(), cobj(), _watch_lifeline.__raw__(), cobj()))
        if code:
            raise os_error(code, "watching the main process")
    return read_fd

def serving():
    """Startup has finished, so from now on stop gracefully."""
    global _serving
    _serving = True
