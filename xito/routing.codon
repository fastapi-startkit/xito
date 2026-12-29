from .datastructures import URL
from .exceptions import HTTPException
from .requests import Request
from .responses import PlainTextResponse, RedirectResponse, Response

_DIGITS = "0123456789"
_HEX = "0123456789abcdefABCDEF"

class _Part:
    """Literal text, and then a parameter unless `kind` is empty."""
    literal: str
    name: str
    kind: str
    # Starlette lets a second parameter in a segment hold neither the text that
    # separates it from the first, nor more than one character without any.
    follows: bool

    def __init__(self, literal: str, name: str = "", kind: str = "", follows: bool = False):
        self.literal = literal
        self.name = name
        self.kind = kind
        self.follows = follows

    def longest(self, path: str, start: int) -> int:
        """Where the longest value starting at `start` ends, or -1."""
        n = len(path)
        i = start
        if self.kind == "str" or self.kind == "path":
            if self.follows:
                n = path.find(self.literal, start) if len(self.literal) else start + int(self.kind == "str")
                if n < 0 or n > len(path):
                    n = len(path)
            if self.kind == "path":
                return n
            i = path.find("/", start, n)
            if i < 0:
                i = n
        elif self.kind == "uuid":
            for size in (8, 4, 4, 4, 12):
                if size != 8 and i < n and path[i] == "-":
                    i += 1
                for _ in range(size):
                    if i == n or path[i] not in _HEX:
                        return -1
                    i += 1
        else:
            while i < n and path[i] in _DIGITS:
                i += 1
            if self.kind == "float" and i > start and i + 1 < n and path[i] == "." and path[i + 1] in _DIGITS:
                i += 1
                while i < n and path[i] in _DIGITS:
                    i += 1
        return i if i > start else -1

    def allows(self, path: str, start: int, stop: int) -> bool:
        """Whether a longer value that is cut back to `stop` is still valid."""
        if self.kind == "path":
            return stop >= start
        return stop > start and self.kind != "uuid" and not (self.kind == "float" and path[stop - 1] == ".")

def _parse(path: str) -> List[_Part]:
    parts: List[_Part] = []
    names = Set[str]()
    previous = ""  # kind of the last parameter in this segment
    start = 0
    while True:
        open = path.find("{", start)
        literal = path[start:] if open < 0 else path[start:open]
        if "}" in literal:
            raise ValueError(f"unmatched '}}' in route path: {path}")
        if open < 0:
            parts.append(_Part(literal))
            return parts
        close = path.find("}", open)
        if close < 0:
            raise ValueError(f"unmatched '{{' in route path: {path}")
        name, _, kind = path[open + 1:close].partition(":")
        if ":" not in path[open + 1:close]:
            kind = "str"
        if not name.isidentifier():
            raise ValueError(f"invalid parameter name '{name}' in route path: {path}")
        if kind not in ("str", "int", "float", "path", "uuid"):
            raise ValueError(f"unknown path convertor '{kind}' in route path: {path}")
        if name in names:
            raise ValueError(f"duplicate parameter '{name}' in route path: {path}")
        names.add(name)
        if "/" in literal:
            follows = kind == "path" and previous == "path"
        else:
            follows = (kind == "str" and previous in ("str", "path")) or (kind == "path" and previous == "path")
        parts.append(_Part(literal, name, kind, follows))
        previous = kind
        start = close + 1

class Route:
    path: str
    endpoint: Callable[[Request], Coroutine[Response]]
    methods: List[str]
    _parts: List[_Part]

    def __init__(self, path: str, endpoint: Callable[[Request], Coroutine[Response]],
                 methods: Optional[List[str]] = None):
        if not path.startswith("/"):
            raise ValueError(f"route path must start with '/': {path}")
        self.path = path
        self.endpoint = endpoint
        self.methods = ["GET"] if methods is None else [m.upper() for m in methods.__val__()]
        if "GET" in self.methods and "HEAD" not in self.methods:
            self.methods.append("HEAD")
        self._parts = _parse(path)

    def _find(self, path: str, at: int, index: int, params: Dict[str, str]) -> bool:
        part = self._parts[index]
        if not path.startswith(part.literal, at):
            return False
        start = at + len(part.literal)
        if part.kind == "":
            return start == len(path)
        stop = part.longest(path, start)
        if stop < 0:
            return False
        params[part.name] = ""  # keeps the names in the order of the route
        first = stop
        while stop >= start:
            if (stop == first or part.allows(path, start, stop)) and self._find(path, stop, index + 1, params):
                value = path[start:stop]
                if part.kind == "uuid":
                    value = value.replace("-", "").lower()
                    value = "-".join([value[:8], value[8:12], value[12:16], value[16:20], value[20:]])
                elif part.kind == "int":  # Starlette makes these an int
                    value = value.lstrip("0")
                    if len(value) == 0:
                        value = "0"
                params[part.name] = value
                return True
            stop -= 1
        return False

    def matches(self, path: str) -> Optional[Dict[str, str]]:
        """The path parameters, or None if `path` does not match."""
        if len(self._parts) == 1:
            if path == self.path:
                return Dict[str, str]()
            return None
        params: Dict[str, str] = {}
        if self._find(path, 0, 0, params):
            return params
        return None

class Router:
    routes: List[Route]
    redirect_slashes: bool
    allow_first: bool  # a 405 names only the methods of the first route that matches
    error_response: Callable[[HTTPException], Response]

    def __init__(self, routes: Optional[List[Route]] = None, redirect_slashes: bool = True):
        self.routes = List[Route]()
        if routes is not None:
            self.routes.extend(routes.__val__())
        self.redirect_slashes = redirect_slashes
        self.allow_first = False
        self.error_response = error_response

    def add_route(self, path: str, endpoint: Callable[[Request], Coroutine[Response]],
                  methods: Optional[List[str]] = None):
        self.routes.append(Route(path, endpoint, methods))

    async def handle(self, request: Request) -> Coroutine[Response]:
        try:
            return await self._dispatch(request)
        except HTTPException as e:
            return self.error_response(e)

    async def _dispatch(self, request: Request) -> Coroutine[Response]:
        path = request._raw.path
        allowed: Optional[List[str]] = None
        for route in self.routes:
            params = route.matches(path)
            if params is None:
                continue
            if request.method in route.methods:
                request.path_params = params.__val__()
                return await route.endpoint(request)
            if allowed is None:
                allowed = List[str]()
            elif self.allow_first:
                continue
            for m in route.methods:
                if m not in allowed.__val__():
                    allowed.__val__().append(m)
        if allowed is not None:
            raise HTTPException(405, headers={"allow": ", ".join(sorted(allowed.__val__()))})
        if self.redirect_slashes and path != "/":
            other = path.rstrip("/") if path.endswith("/") else path + "/"
            for route in self.routes:
                if route.matches(other) is not None:
                    return RedirectResponse(URL(request.headers.get("host", ""), other, request._raw.query))
        raise HTTPException(404)

def error_response(e: HTTPException) -> Response:
    if e.status_code == 204 or e.status_code == 304:
        return Response(None, e.status_code, e.headers)
    return PlainTextResponse(e.detail, e.status_code, e.headers)
