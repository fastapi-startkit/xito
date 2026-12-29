# Runs Codon's asyncio event loop together with socket events.
#
# This is the only module that touches private asyncio internals.
import asyncio
import internal.static as static
from asyncio import EventLoop, Future, _EnterLoop
if static.platform() == "darwin":
    from .kqueue import Poller
else:
    from .epoll import Poller

_STEPS_PER_POLL: Literal[int] = 64

class IOLoop:
    loop: EventLoop
    _poller: Poller
    # The kernel's references are invisible to the garbage collector, so these
    # dictionaries are what keep waiting tasks alive.
    _readers: Dict[int, Future[bool]]
    _writers: Dict[int, Future[bool]]

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self._poller = Poller()
        self._readers = {}
        self._writers = {}

    def create_task(self, coro):
        return self.loop.create_task(coro)

    def _watch(self, fd: int, read: bool, write: bool):
        if self._poller.full():
            self._poll(0.0)
        self._poller.watch(fd, read, write)

    def wait_readable(self, fd: int) -> Future[bool]:
        """Completes with True when ready, or False if `fd` is forgotten."""
        self._watch(fd, True, fd in self._writers)
        future = Future[bool](loop=self.loop)
        self._readers[fd] = future
        return future

    def wait_writable(self, fd: int) -> Future[bool]:
        self._watch(fd, fd in self._readers, True)
        future = Future[bool](loop=self.loop)
        self._writers[fd] = future
        return future

    def _complete(self, waiting: Dict[int, Future[bool]], fd: int, ready: bool):
        if fd in waiting:
            waiting.pop(fd)._set_result_if_not_done(ready)

    def forget(self, fd: int):
        """Wakes anything waiting on `fd`. Call before closing it."""
        self._complete(self._readers, fd, False)
        self._complete(self._writers, fd, False)

    def _poll(self, timeout: float):
        """Waits for socket events; a negative timeout waits indefinitely."""
        for i in range(self._poller.poll(timeout)):
            fd, readable, writable = self._poller.event(i)
            if readable:
                self._complete(self._readers, fd, True)
            if writable:
                self._complete(self._writers, fd, True)

    def _has_work(self) -> bool:
        loop = self.loop
        with loop._lock:
            if loop._timers_len:
                loop._enqueue_timers(loop.time())
            return not loop._work_empty()

    def _idle_timeout(self) -> float:
        loop = self.loop
        with loop._lock:
            if loop._timers_len:
                return max(0.0, loop._timers[0].when - loop.time())
        return -1.0

    def run(self, coro):
        """Runs `coro` to completion and returns its result."""
        global _running
        loop = self.loop
        main = loop.create_task(coro)
        outer = _running
        _running = self
        try:
            self._run_until_done(main)
        finally:
            _running = outer
        return main.result()

    def _run_until_done(self, main):
        loop = self.loop
        with _EnterLoop(loop):
            while not main.done():
                steps = 0
                # _step() blocks where sockets cannot wake it if no work is
                # queued, so only call it when there is some.
                while steps < _STEPS_PER_POLL and self._has_work():
                    loop._step()
                    steps += 1
                if main.done():
                    break
                self._poll(0.0 if self._has_work() else self._idle_timeout())

_running: Optional[IOLoop] = None

def running_loop() -> IOLoop:
    """The loop running the current task, for code that waits on its own sockets."""
    if _running is None:
        raise RuntimeError("no running event loop")
    return _running.__val__()
