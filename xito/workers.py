# Runs several copies of the program on one listening socket, to use more cores.
#
# Copies are started afresh rather than forked: a forked child would inherit the
# garbage collector's state without its threads.
import sys
import internal.static as static
from time import sleep, time
from internal.types.error import _errno
from .sockets import EINTR, SIGINT, SIGTERM, os_error, close_fd, close_on_exec, socket_pair
from C import close(i32) -> i32 as _c_close
from C import exit(i32) as _c_exit
from C import kill(i32, i32) -> i32 as _c_kill
from C import signal(i32, cobj) -> cobj as _c_signal_handler
from C import siginterrupt(i32, i32) -> i32 as _c_siginterrupt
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
_SHUTDOWN_TIMEOUT = 10.0
_WNOHANG: Literal[int] = 1
STARTUP_FAILED = 3  # exit status of a worker that would only fail again

_stopping = False
_lifeline_ours = i32(-1)

def _close_lifeline():
    global _lifeline_ours
    fd = _lifeline_ours
    if int(fd) >= 0:
        _lifeline_ours = i32(-1)
        _c_close(fd)

def _on_supervisor_signal(sig: i32):
    global _stopping
    _stopping = True
    _close_lifeline()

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
    """Starts `count` workers and replaces any that exit. Exits when stopped."""
    # Nothing is ever sent on the lifeline. It closes when this process ends
    # or begins shutting down, which tells the workers to stop.
    global _stopping, _lifeline_ours
    _stopping = False
    ours, lifeline = socket_pair()
    close_on_exec(ours)
    _lifeline_ours = i32(ours)
    for sig in (SIGINT, SIGTERM):
        _c_signal_handler(i32(sig), _on_supervisor_signal.__raw__())
        _c_siginterrupt(i32(sig), i32(1))
    _c_setenv(_ENV.c_str(), f"{listener},{lifeline}".c_str(), i32(1))
    program = _Program()
    workers: Set[int] = set()
    while not _stopping:
        while not _stopping and len(workers) < count:
            try:
                workers.add(program.start())
            except OSError as e:
                print(e, file=sys.stderr)
                sleep(_RESTART_DELAY)
        if _stopping:
            break
        status = i32(0)
        pid = int(_c_waitpid(i32(-1), __ptr__(status).as_byte(), i32(0)))
        if pid < 0:
            if _errno() == EINTR:
                continue
            raise os_error(_errno(), "waitpid")
        workers.discard(pid)
        if int(status) == STARTUP_FAILED << 8:
            _close_lifeline()
            _c_exit(i32(STARTUP_FAILED))  # the other workers stop too
        if _stopping:
            break
        signal = int(status) & 127
        cause = f"signal {signal}" if signal else f"status {int(status) >> 8 & 255}"
        print(f"worker {pid} ended ({cause}); restarting it", file=sys.stderr)
        sleep(_RESTART_DELAY)  # do not spin if workers cannot start

    _close_lifeline()
    close_fd(lifeline)
    close_fd(listener)
    deadline = time() + _SHUTDOWN_TIMEOUT
    while len(workers) > 0:
        status = i32(0)
        pid = int(_c_waitpid(i32(-1), __ptr__(status).as_byte(), i32(_WNOHANG)))
        if pid > 0:
            workers.discard(pid)
            continue
        if pid < 0:
            if _errno() == EINTR:
                continue
            break
        if time() >= deadline:
            for pid in workers:
                _c_kill(i32(pid), i32(9))
            break
        sleep(0.01)
    _c_exit(i32(0))
