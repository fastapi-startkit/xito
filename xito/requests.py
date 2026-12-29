import json as _json
from .datastructures import QueryParams, URL
from .exceptions import HTTPException
from .parser import Headers, ParsedRequest

def _unquote(value: str) -> str:
    """Undoes the quoting that `Response.set_cookie` and Python apply."""
    if len(value) < 2 or value[0] != '"' or value[-1] != '"':
        return value
    value = value[1:-1]
    if "\\" not in value:
        return value
    out: List[str] = []
    i = 0
    while i < len(value):
        if value[i] != "\\" or i + 1 == len(value):
            out.append(value[i])
            i += 1
            continue
        code = value[i + 1:i + 4]
        if len(code) == 3 and code[0] in "0123" and code[1] in "01234567" and code[2] in "01234567":
            out.append(chr(int(code, 8)))
            i += 4
        else:
            out.append(value[i + 1])
            i += 2
    return "".join(out)

class Request:
    _raw: ParsedRequest
    _query: Optional[QueryParams]
    path_params: Dict[str, str]

    def __init__(self, raw: ParsedRequest):
        self._raw = raw
        self._query = None
        self.path_params = {}

    @property
    def method(self) -> str:
        return self._raw.method

    @property
    def url(self) -> URL:
        return URL(self._raw.headers.get("host", ""), self._raw.path, self._raw.query)

    @property
    def headers(self) -> Headers:
        return self._raw.headers

    @property
    def query_params(self) -> QueryParams:
        if self._query is None:
            self._query = QueryParams(self._raw.query)
        return self._query.__val__()

    @property
    def cookies(self) -> Dict[str, str]:
        result: Dict[str, str] = {}
        for chunk in "; ".join(self.headers.getlist("cookie")).split(";"):
            eq = chunk.find("=")  # without one, the name is empty, as in browsers
            name = chunk[:eq].strip() if eq >= 0 else ""
            value = chunk[eq + 1:].strip()
            if len(name) or len(value):
                result[name] = _unquote(value)
        return result

    async def body(self):
        return self._raw.body

    async def json(self):
        """The body as a `JSON` value. Invalid JSON answers 400 unless caught."""
        try:
            return _json.loads(self._raw.body.decode())
        except Exception:
            raise HTTPException(400, "Invalid JSON")
