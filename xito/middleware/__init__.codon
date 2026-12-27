from ..requests import Request
from ..responses import Response

CallNext = Callable[[Request], Coroutine[Response]]
Dispatch = Callable[[Request, CallNext], Coroutine[Response]]

class NextApp:
    """Given to middleware classes as `app`. They call `call_next` instead."""
    def __init__(self):
        pass

class Middleware:
    """`Middleware(SomeClass, option=...)`, where the class extends
    BaseHTTPMiddleware, or `Middleware(fn)` with an async function."""
    dispatch: Dispatch

    def __init__(self, cls: type, *args, **kwargs):
        self.dispatch = cls(NextApp(), *args, **kwargs).dispatch

    def __init__(self, dispatch: Dispatch):
        self.dispatch = dispatch
