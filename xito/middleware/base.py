from . import CallNext, Dispatch, NextApp
from ..requests import Request
from ..responses import Response

class BaseHTTPMiddleware:
    """Extend it and override `dispatch`, or pass a function as `dispatch`."""
    app: NextApp
    dispatch_func: Optional[Dispatch]

    def __init__(self, app: NextApp, dispatch: Optional[Dispatch] = None):
        self.app = app
        self.dispatch_func = dispatch

    async def dispatch(self, request: Request, call_next: CallNext) -> Coroutine[Response]:
        if self.dispatch_func is None:
            raise NotImplementedError("override dispatch() or pass dispatch=")
        return await self.dispatch_func.__val__()(request, call_next)
