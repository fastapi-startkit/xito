import json as _json
from .parser import Headers, is_token
from .server import http_date

_URL_SAFE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~:/%#?=@[]!$&'()*+,;"
_COOKIE_SAFE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!#$%&'*+-.^_`|~:"

def _quote_url(url: str) -> str:
    out: List[str] = []
    for b in url.encode():
        c = chr(int(b))
        out.append(c if b < byte(128) and c in _URL_SAFE else "%" + hex(int(b))[2:].upper().zfill(2))
    return "".join(out)

def _quote_cookie(value: str) -> str:
    """Quotes a cookie value the way Python's http.cookies does."""
    if len(value) and all(c in _COOKIE_SAFE for c in value):
        return value
    out: List[str] = []
    for c in value:
        if ord(c) < 32 or ord(c) > 126:
            raise ValueError("cookie values must be printable ASCII")
        if c == '"' or c == "\\":
            out.append("\\" + c)
        elif c == ",":
            out.append("\\054")
        elif c == ";":
            out.append("\\073")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'

class Response:
    status_code: int
    headers: Headers
    body: bytes

    def __init__(self, content=None, status_code: int = 200,
                 headers: Optional[Dict[str, str]] = None, media_type: Optional[str] = None):
        if isinstance(content, bytes):
            self.body = content
        elif isinstance(content, str):
            self.body = content.encode()
        elif isinstance(content, NoneType):
            self.body = b""
        else:
            compile_error("Response content must be a str or bytes")
        self.status_code = status_code
        self.headers = Headers()
        if headers is not None:
            for name, value in headers.__val__().items():
                self.headers[name] = value
        if media_type is not None and "content-type" not in self.headers:
            kind = media_type.__val__()
            if kind.startswith("text/") and "charset=" not in kind.lower():
                kind += "; charset=utf-8"
            self.headers["content-type"] = kind

    def set_cookie(self, key: str, value: str = "", max_age: Optional[int] = None,
                   expires: Optional[int] = None, path: Optional[str] = "/",
                   domain: Optional[str] = None, secure: bool = False, httponly: bool = False,
                   samesite: Optional[str] = "lax", partitioned: bool = False):
        """`expires` is a number of seconds from now."""
        if not is_token(key):
            raise ValueError(f"invalid cookie name: {repr(key)}")
        cookie = f"{key}={_quote_cookie(value)}"
        if domain is not None:
            cookie += f"; Domain={domain.__val__()}"
        if expires is not None:
            cookie += f"; expires={http_date(expires.__val__())}"
        if httponly:
            cookie += "; HttpOnly"
        if max_age is not None:
            cookie += f"; Max-Age={max_age.__val__()}"
        if partitioned:
            cookie += "; Partitioned"
        if path is not None:
            cookie += f"; Path={path.__val__()}"
        if samesite is not None:
            if samesite.__val__().lower() not in ("strict", "lax", "none"):
                raise ValueError("samesite must be 'strict', 'lax' or 'none'")
            cookie += f"; SameSite={samesite.__val__()}"
        if secure:
            cookie += "; Secure"
        self.headers.append("set-cookie", cookie)

    def delete_cookie(self, key: str, path: str = "/", domain: Optional[str] = None,
                      secure: bool = False, httponly: bool = False,
                      samesite: Optional[str] = "lax", partitioned: bool = False):
        self.set_cookie(key, "", 0, 0, path, domain, secure, httponly, samesite, partitioned)

# Functions rather than subclasses, so that every handler returns one type.
def PlainTextResponse(content=None, status_code: int = 200, headers: Optional[Dict[str, str]] = None,
                      media_type: str = "text/plain") -> Response:
    return Response(content, status_code, headers, media_type)

def HTMLResponse(content=None, status_code: int = 200, headers: Optional[Dict[str, str]] = None,
                 media_type: str = "text/html") -> Response:
    return Response(content, status_code, headers, media_type)

def JSONResponse(content, status_code: int = 200, headers: Optional[Dict[str, str]] = None,
                 media_type: str = "application/json") -> Response:
    text = _json.dumps(content, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return Response(text, status_code, headers, media_type)

def RedirectResponse(url, status_code: int = 307,
                     headers: Optional[Dict[str, str]] = None) -> Response:
    response = Response(None, status_code, headers)
    response.headers["location"] = _quote_url(str(url))
    return response
