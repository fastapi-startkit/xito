import sys
from asyncio import CancelledError
from .exceptions import HTTPException
from .middleware import CallNext, Dispatch, Middleware
from .parser import ParsedRequest
from .requests import Request
from .responses import PlainTextResponse, Response
from .routing import Route, Router
from .server import encode_response, log_failure, reason, serve

class _Step:
    # A bound method, because Codon's Callable cannot hold a capturing closure.
    dispatch: Dispatch
    next: CallNext

    def __init__(self, dispatch: Dispatch, next: CallNext):
        self.dispatch = dispatch
        self.next = next

    def call(self, request: Request) -> Coroutine[Response]:
        return self.dispatch(request, self.next)

class Xito:
    debug: bool  # answer unexpected errors with their message
    router: Router
    user_middleware: List[Middleware]
    on_startup: List[Callable[[], Coroutine[NoneType]]]
    on_shutdown: List[Callable[[], Coroutine[NoneType]]]
    _app: CallNext

    def __init__(self, debug: bool = False, routes: Optional[List[Route]] = None,
                 middleware: Optional[List[Middleware]] = None):
        self.debug = debug
        self.router = Router(routes)
        self.user_middleware = List[Middleware]()
        if middleware is not None:
            self.user_middleware.extend(middleware.__val__())
        self.on_startup = []
        self.on_shutdown = []
        self._build()

    def _build(self):
        self._app = self.router.handle
        for m in reversed(self.user_middleware):  # the first listed is outermost
            self._app = _Step(m.dispatch, self._app).call

    @property
    def routes(self) -> List[Route]:
        return self.router.routes

    def add_route(self, path: str, route: CallNext, methods: Optional[List[str]] = None):
        self.router.add_route(path, route, methods)

    def add_middleware(self, middleware_class, *args, **kwargs):
        """Adds middleware outside all that is already there."""
        self.user_middleware.insert(0, Middleware(middleware_class, *args, **kwargs))
        self._build()

    async def handle(self, request: Request) -> Coroutine[Response]:
        """Answers one request. Unexpected errors are logged and become a 500."""
        try:
            return await self._app(request)
        except HTTPException as e:  # raised by middleware
            return self.router.error_response(e)
        except CancelledError as e:  # not an Exception
            return self._failure(request, e.typename, str(e))
        except Exception as e:
            return self._failure(request, e.typename, str(e))

    def _failure(self, request: Request, error: str, message: str) -> Response:
        log_failure(request.method, request._raw.path, error, message)
        return PlainTextResponse(f"{error}: {message}" if self.debug else reason(500), 500)

    async def _serve(self, raw: ParsedRequest) -> Coroutine[bytes]:
        response = await self.handle(Request(raw))
        return encode_response(response.status_code, response.headers, response.body, raw)

    async def _startup(self) -> Coroutine[NoneType]:
        for hook in self.on_startup:
            await hook()

    async def _shutdown(self) -> Coroutine[NoneType]:
        for hook in self.on_shutdown:
            try:
                await hook()
            except CancelledError as e:
                print(f"shutdown failed: {e.typename}: {e}", file=sys.stderr, flush=True)
            except Exception as e:
                print(f"shutdown failed: {e.typename}: {e}", file=sys.stderr, flush=True)

    def run(self, host: str = "127.0.0.1", port: int = 8000, workers: int = 1):
        """Serves until stopped. `workers=0` runs one process per CPU core.

        On SIGINT or SIGTERM, requests get 5 seconds to finish and then each worker
        runs `on_shutdown`, unless its `on_startup` had not finished. A worker exits
        after 10 seconds in all, or at once on a second signal.
        """
        serve(self._serve, host, port, workers, self._startup, self._shutdown)
