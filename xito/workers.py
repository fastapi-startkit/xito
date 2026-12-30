# Runs several copies of the program on one listening socket, to use more cores.
#
# Copies are started afresh rather than forked: a forked child would inherit the
# garbage collector's state without its threads.
import sys
import internal.static as static
from time import sleep
from internal.types.error import _errno
from .signals import SHUTDOWN_TIMEOUT, SIGALRM, SIGINT, SIGTERM, exit_signalled, on_signal
from .sockets import EINTR, os_error, close_on_exec, socket_pair
from C import close(i32) -> i32 as _c_close
from C import _exit(i32) as _c_exit_now
from C import alarm(u32) -> u32 as _c_alarm
from C import exit(i32) as _c_exit
from C import kill(i32, i32) -> i32 as _c_kill
from C import write(i32, cobj, int) -> int as _c_write
from C import getenv(cobj) -> cobj as _c_getenv
from C import setenv(cobj, cobj, i32) -> i32 as _c_setenv
from C import unsetenv(cobj) -> i32 as _c_unsetenv
from C import sysconf(i32) -> int as _c_sysconf
from C import waitpid(i32, cobj, i32) -> i32 as _c_waitpid
from C import posix_spawn(cobj, cobj, cobj, cobj, cobj, cobj) -> i32 as _c_posix_spawn
if static.platform() == "darwin":
    from C import _NSGetExecutablePath(cobj, cobj) -> i32 as _c_executable_path
    from C import _NSGetArgv() -> Ptr[cobj] as _c_argv
    from C import _NSGetEnviron() -> Ptr[cobj] as _c_environ
    _SC_NPROCESSORS_ONLN: Literal[int] = 58
else:
    from C import environ: cobj as _c_environ
    _SC_NPROCESSORS_ONLN: Literal[int] = 84

_ENV = "XITO_WORKER"  # "listener,lifeline" file descriptors
_RESTART_DELAY = 1.0
_KILL_DELAY: Literal[int] = 1  # after the time at which workers end themselves
_SIGKILL: Literal[int] = 9
STARTUP_FAILED = 3  # exit status of a worker that would only fail again

_KILLED = "workers did not stop in time; killed them\n"

# For the signal handlers, which must not allocate. See signals.py.
_stopping = False
_listener = i32(-1)
_lifeline = i32(-1)
_pids = Ptr[i32]()  # 0 where no worker is running
_count = 0

def _kill_workers():
    for i in range(_count):
        if int(_pids[i]) > 0:
            _c_kill(_pids[i], i32(_SIGKILL))

def _on_stop_signal(sig: i32):
    global _stopping
    if _stopping:
        _kill_workers()
        exit_signalled(sig)
    _stopping = True
    _c_alarm(u32(SHUTDOWN_TIMEOUT + _KILL_DELAY))
    _c_close(_listener)
    _c_close(_lifeline)

def _on_timeout(sig: i32):
    _kill_workers()
    _c_write(i32(2), _KILLED._ptr, len(_KILLED))
    _c_exit_now(i32(1))

def cpu_count() -> int:
    return max(1, _c_sysconf(i32(_SC_NPROCESSORS_ONLN)))

def inherited_sockets() -> Optional[Tuple[int, int]]:
    """In a worker, its (listener, lifeline); otherwise None."""
    value = _c_getenv(_ENV.c_str())
    if value == cobj():
        return None
    listener, lifeline = str.from_ptr(value).split(",")
    _c_unsetenv(_ENV.c_str())  # programs started by the app are not workers
    close_on_exec(int(listener))
    close_on_exec(int(lifeline))
    return int(listener), int(lifeline)

class _Program:
    """What it takes to start this program again."""
    path: cobj
    argv: cobj

    def __init__(self):
        if static.platform() == "darwin":
            size = u32(4096)
            self.path = Ptr[byte](4096)
            if int(_c_executable_path(self.path, __ptr__(size).as_byte())) != 0:
                raise OSError("the program's path is too long")
            self.argv = _c_argv()[0]
        else:
            # Still this program if its file has been replaced since.
            self.path = "/proc/self/exe".c_str()
            line = b""  # each argument ends with a zero byte
            with open("/proc/self/cmdline", "rb") as f:
                # In pieces: these files claim to be empty, and read() believes it.
                while piece := f.read(4096):
                    line += piece
            args = Ptr[cobj](line.count(b"\0") + 1)
            count = 0
            start = 0
            for i in range(len(line)):
                if line[i] == 0:
                    args[count] = line._ptr + start
                    count += 1
                    start = i + 1
            args[count] = cobj()
            self.argv = args.as_byte()

    def start(self) -> int:
        """Returns the process id."""
        if static.platform() == "darwin":
            env = _c_environ()[0]
        else:
            env = _c_environ
        pid = i32(0)
        code = int(_c_posix_spawn(__ptr__(pid).as_byte(), self.path, cobj(), cobj(),
                                  self.argv, env))
        if code:
            raise os_error(code, "starting a worker")
        return int(pid)

def supervise(listener: int, count: int):
    """Starts `count` workers and replaces any that exit, until stopped. Never returns.

    The exit status is 0 only if every worker stopped cleanly.
    """
    # Nothing is ever sent on the lifeline. It closes when this process stops or
    # ends, however that happens, which tells the workers to stop.
    global _listener, _lifeline, _pids, _count
    ours, lifeline = socket_pair()
    close_on_exec(ours)
    _c_setenv(_ENV.c_str(), f"{listener},{lifeline}".c_str(), i32(1))
    program = _Program()
    _listener = i32(listener)
    _lifeline = i32(ours)
    _pids = Ptr[i32](count)
    for i in range(count):
        _pids[i] = i32(0)
    _count = count
    on_signal(SIGALRM, _on_timeout.__raw__())
    on_signal(SIGINT, _on_stop_signal.__raw__())
    on_signal(SIGTERM, _on_stop_signal.__raw__())
    exit_status = 0
    while True:
        for i in range(count):
            while int(_pids[i]) == 0 and not _stopping:
                try:
                    _pids[i] = i32(program.start())
                except OSError as e:
                    print(e, file=sys.stderr)
                    sleep(_RESTART_DELAY)
        status = i32(0)
        pid = int(_c_waitpid(i32(-1), __ptr__(status).as_byte(), i32(0)))
        if pid < 0:
            if _errno() == EINTR:
                continue
            if _stopping:  # no workers are left
                _c_exit(i32(exit_status))
            raise os_error(_errno(), "waitpid")
        for i in range(count):
            if int(_pids[i]) == pid:
                _pids[i] = i32(0)
        if _stopping:
            if int(status):
                exit_status = 1
            continue
        if int(status) == STARTUP_FAILED << 8:
            _c_exit(i32(STARTUP_FAILED))  # the other workers stop too
        signal = int(status) & 127
        cause = f"signal {signal}" if signal else f"status {int(status) >> 8 & 255}"
        print(f"worker {pid} ended ({cause}); restarting it", file=sys.stderr)
        sleep(_RESTART_DELAY)  # do not spin if workers cannot start
