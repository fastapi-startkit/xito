# HTTP/1.x request parsing. Works on bytes only and performs no I/O.
from C import memmem(cobj, int, cobj, int) -> cobj as _c_memmem

MAX_HEADER_BYTES: Literal[int] = 65536
MAX_BODY_BYTES: Literal[int] = 1048576

PARSED: Literal[int] = 0
NEED_MORE: Literal[int] = 1

_CR = u8(13)
_LF = u8(10)
_SPACE = u8(32)
_TAB = u8(9)
_COLON = u8(58)
_CRLF = b"\r\n\r\n"

def _token_table() -> Ptr[bool]:
    table = Ptr[bool](256)
    for i in range(256):
        table[i] = False
    for c in b"!#$%&'*+-.^_`|~0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ":
        table[c] = True
    return table

_TOKEN = _token_table()

def _text(p: Ptr[u8], n: int) -> str:
    """A string over `p` itself when it is ASCII, else a Latin-1 decoded copy."""
    for i in range(n):
        if p[i] >= u8(128):
            return bytes(p, n).decode("latin-1")
    return str(p, n)

def is_token(s: str) -> bool:
    return len(s) > 0 and all(ord(c) < 128 and _TOKEN[ord(c)] for c in s)

def _check_header(name: str, value: str):
    """Rejects anything that could change the structure of the message."""
    if not is_token(name):
        raise ValueError(f"invalid header name: {repr(name)}")
    for c in value:
        code = ord(c)
        if (code < 32 and code != 9) or code == 127 or code > 255:
            raise ValueError(f"invalid header value for {name}")

class Headers:
    """Case-insensitive headers that keep duplicates. Names are lower case."""
    _names: List[str]
    _values: List[str]

    def __init__(self):
        self._names = []
        self._values = []

    def _add(self, lower_name: str, value: str):  # trusted input only
        self._names.append(lower_name)
        self._values.append(value)

    def get(self, name: str) -> Optional[str]:
        if name not in self:
            return None
        return self.get(name, "")

    def get(self, name: str, default: str) -> str:
        key = name.lower()
        for i in range(len(self._names)):
            if self._names[i] == key:
                return self._values[i]
        return default

    def getlist(self, name: str) -> List[str]:
        key = name.lower()
        return [self._values[i] for i in range(len(self._names)) if self._names[i] == key]

    def __contains__(self, name: str) -> bool:
        return name.lower() in self._names

    def __getitem__(self, name: str) -> str:
        if name not in self:
            raise KeyError(name)
        return self.get(name, "")

    def __setitem__(self, name: str, value: str):
        """Replaces every existing value of `name`."""
        _check_header(name, value)
        key = name.lower()
        names: List[str] = []
        values: List[str] = []
        for i in range(len(self._names)):
            if self._names[i] != key:
                names.append(self._names[i])
                values.append(self._values[i])
        names.append(key)
        values.append(value)
        self._names = names
        self._values = values

    def append(self, name: str, value: str):
        """Adds a value, keeping existing ones, e.g. for several cookies."""
        _check_header(name, value)
        self._add(name.lower(), value)

    def __len__(self) -> int:
        return len(self._names)

    def items(self) -> List[Tuple[str, str]]:
        return [(self._names[i], self._values[i]) for i in range(len(self._names))]

class ParsedRequest:
    method: str
    raw_path: str
    path: str
    query: str
    headers: Headers
    body: bytes
    keep_alive: bool
    http10: bool

    def __init__(self, method: str, raw_path: str, query: str):
        self.method = method
        self.raw_path = raw_path
        self.path = percent_decode(raw_path)
        self.query = query
        self.headers = Headers()
        self.body = b""
        self.keep_alive = True
        self.http10 = False

class ParseResult:
    status: int  # PARSED, NEED_MORE, or an HTTP error status
    # Bytes used by the request. With NEED_MORE, the total size if already known.
    consumed: int
    request: Optional[ParsedRequest]
    expect_continue: bool  # the client is waiting for "100 Continue"

    def __init__(self, status: int, consumed: int = 0,
                 request: Optional[ParsedRequest] = None, expect_continue: bool = False):
        self.status = status
        self.consumed = consumed
        self.request = request
        self.expect_continue = expect_continue

def _has_token(value: str, token: str) -> bool:
    if value == token:
        return True
    for part in value.split(","):
        if part.strip().lower() == token:
            return True
    return False

def _parse_length(value: str) -> int:
    """Content-Length, -1 if malformed. Saturates just above the body limit."""
    if len(value) == 0:
        return -1
    total = 0
    for ch in value:
        d = ord(ch) - 48
        if not 0 <= d <= 9:
            return -1
        total = min(total * 10 + d, MAX_BODY_BYTES + 1)
    return total

def _find(p: Ptr[u8], start: int, end: int, ch: u8) -> int:
    i = start
    while i < end and p[i] != ch:
        i += 1
    return i

def parse(buf: Ptr[byte], n: int, scanned: int = 0) -> ParseResult:
    """Parses one request from the first `n` bytes of `buf`.

    `scanned` is how many of those bytes an earlier call already saw, so slowly
    arriving headers are not searched again from the start. The result never
    refers to `buf`, which the caller may reuse.
    """
    start = 0
    while start + 1 < n and buf[start] == _CR and buf[start + 1] == _LF:
        start += 2  # blank lines before a request are allowed

    search = max(start, scanned - 3)
    found = _c_memmem(buf + search, n - search, _CRLF._ptr, 4) if n > search else cobj()
    if not found:
        return ParseResult(431 if n > MAX_HEADER_BYTES else NEED_MORE)
    end = (found - buf) + 4
    if end > MAX_HEADER_BYTES:
        return ParseResult(431)

    # Copy the header block once; every string below points into the copy.
    size = end - start - 2  # keeps the last header's CRLF
    p = Ptr[u8](size)
    bytes.memcpy(p, buf + start, size)

    # Request line: METHOD SP TARGET SP HTTP/x.y
    line = _find(p, 0, size, _CR)
    if p[line + 1] != _LF:
        return ParseResult(400)
    a = _find(p, 0, line, _SPACE)
    b = _find(p, a + 1, line, _SPACE)
    if a == 0 or b >= line or b == a + 1 or line - b != 9:
        return ParseResult(400)
    for i in range(a):
        if not _TOKEN[int(p[i])]:
            return ParseResult(400)
    for i in range(a + 1, b):
        if p[i] < u8(33) or p[i] > u8(126):
            return ParseResult(400)
    version = str(p + b + 1, 8)
    if version[:5] != "HTTP/" or not version[5].isdigit() or version[6] != "." or not version[7].isdigit():
        return ParseResult(400)
    if version != "HTTP/1.1" and version != "HTTP/1.0":
        return ParseResult(505)

    target = str(p + a + 1, b - a - 1)
    if p[a + 1] != u8(47):  # "/"
        if target[:7].lower() == "http://":
            slash = target.find("/", 7)
            question = target.find("?", 7)
            if slash >= 0 and (question < 0 or slash < question):
                target = target[slash:]
            elif question >= 0:
                target = "/" + target[question:]
            else:
                target = "/"
        elif target != "*":
            return ParseResult(400)
    question = target.find("?")
    if question >= 0:
        request = ParsedRequest(str(p, a), target[:question], target[question + 1:])
    else:
        request = ParsedRequest(str(p, a), target, "")

    # Header lines
    hosts = 0
    length = -1
    chunked = False
    close = False
    keep = False
    expect = False
    i = line + 2
    while i < size:
        colon = i
        while colon < size and _TOKEN[int(p[colon])]:
            if u8(65) <= p[colon] <= u8(90):
                p[colon] |= u8(32)
            colon += 1
        if colon == i or colon >= size or p[colon] != _COLON:
            return ParseResult(400)
        stop = colon + 1
        while p[stop] >= _SPACE and p[stop] != u8(127) or p[stop] == _TAB:
            stop += 1  # always ends at the block's final CR
        if p[stop] != _CR or p[stop + 1] != _LF:
            return ParseResult(400)
        first = colon + 1
        last = stop
        while first < last and (p[first] == _SPACE or p[first] == _TAB):
            first += 1
        while last > first and (p[last - 1] == _SPACE or p[last - 1] == _TAB):
            last -= 1
        name = str(p + i, colon - i)
        value = _text(p + first, last - first)
        request.headers._add(name, value)
        i = stop + 2

        if name == "host":
            hosts += 1
        elif name == "content-length":
            parsed = _parse_length(value)
            if parsed < 0 or (length >= 0 and parsed != length):
                return ParseResult(400)
            length = parsed
        elif name == "transfer-encoding":
            chunked = True
        elif name == "connection":
            close = close or _has_token(value, "close")
            keep = keep or _has_token(value, "keep-alive")
        elif name == "expect":
            expect = value.lower() == "100-continue"

    modern = version == "HTTP/1.1"
    if hosts > 1 or (modern and hosts == 0):
        return ParseResult(400)
    if chunked:
        return ParseResult(400 if length >= 0 else 501)
    if length > MAX_BODY_BYTES:
        return ParseResult(413)
    length = max(length, 0)
    if end + length > n:
        return ParseResult(NEED_MORE, end + length, expect_continue=expect and modern)
    if length:
        body = Ptr[u8](length)
        bytes.memcpy(body, buf + end, length)
        request.body = bytes(body, length)
    request.http10 = not modern
    request.keep_alive = not close and (modern or keep)
    return ParseResult(PARSED, end + length, request)

def _hex(c: u8) -> int:
    if u8(48) <= c <= u8(57):
        return int(c) - 48
    if u8(65) <= c <= u8(70):
        return int(c) - 55
    if u8(97) <= c <= u8(102):
        return int(c) - 87
    return -1

def percent_decode(s: str, plus: bool = False) -> str:
    """Decodes %XX once. Invalid escapes are kept as they are."""
    if "%" not in s and not (plus and "+" in s):
        return s
    data = s.encode()
    n = len(data)
    src = data._ptr
    out = Ptr[u8](n)
    i = 0
    j = 0
    while i < n:
        c = src[i]
        if c == u8(37) and i + 2 < n and _hex(src[i + 1]) >= 0 and _hex(src[i + 2]) >= 0:
            c = u8(_hex(src[i + 1]) * 16 + _hex(src[i + 2]))
            i += 2
        elif plus and c == u8(43):
            c = _SPACE
        out[j] = c
        i += 1
        j += 1
    return bytes(out, j).decode("utf-8", "replace")

def parse_query(s: str) -> List[Tuple[str, str]]:
    """Names and values in the order they were sent, duplicates included."""
    result: List[Tuple[str, str]] = []
    if len(s) == 0:
        return result
    for part in s.split("&"):
        if len(part) == 0:
            continue
        name, _, value = part.partition("=")
        result.append((percent_decode(name, plus=True), percent_decode(value, plus=True)))
    return result
