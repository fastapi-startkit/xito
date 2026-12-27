from ..xito.parser import parse, percent_decode, parse_query, ParseResult, Headers

def p(data: bytes) -> ParseResult:
    return parse(data._ptr, len(data))

def status(text: str) -> int:
    return p(text.encode()).status

def req(lines: str) -> str:
    return "GET / HTTP/1.1\r\n" + lines + "\r\n"

def test_get():
    data = b"GET /items/a%20b?q=x+y HTTP/1.1\r\nHost: x\r\nX-Two:  b \r\nx-two: c\r\n\r\n"
    r = p(data)
    assert r.status == 0 and r.consumed == len(data)
    q = r.request.__val__()
    assert q.method == "GET"
    assert q.raw_path == "/items/a%20b"
    assert q.path == "/items/a b"
    assert q.query == "q=x+y"
    assert q.headers.get("HOST") == "x"
    assert q.headers.getlist("X-Two") == ["b", "c"]
    assert q.headers.get("nope", "d") == "d"
    assert q.body == b""
    assert q.keep_alive
    for i in range(len(data)):
        assert parse(data._ptr, i).status == 1, str(i)

def test_post():
    data = b"POST /e HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\nhello"
    r = p(data)
    assert r.status == 0 and r.request.__val__().body == b"hello"
    for i in range(len(data)):
        assert parse(data._ptr, i).status == 1, str(i)
    waiting = parse(data._ptr, len(data) - 2)
    assert waiting.consumed == len(data)  # total size, so callers can wait for it

def test_pipelined():
    a = b"POST /a HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n\r\nabc"
    b = b"GET /b HTTP/1.1\r\nHost: x\r\n\r\n"
    data = a + b
    first = p(data)
    assert first.consumed == len(a) and first.request.__val__().path == "/a"
    second = parse(data._ptr + first.consumed, len(data) - first.consumed)
    assert second.status == 0 and second.consumed == len(b)
    assert second.request.__val__().path == "/b"

def keep(text: str) -> bool:
    return p(text.encode()).request.__val__().keep_alive

def test_keep_alive():
    assert keep("GET / HTTP/1.1\r\nHost: x\r\n\r\n")
    assert not keep("GET / HTTP/1.1\r\nHost: x\r\nConnection: Close\r\n\r\n")
    assert not keep("GET / HTTP/1.1\r\nHost: x\r\nConnection: foo, close\r\n\r\n")
    assert not keep("GET / HTTP/1.0\r\n\r\n")
    assert keep("GET / HTTP/1.0\r\nConnection: Keep-Alive\r\n\r\n")

def test_malformed():
    for text in ["GET /\r\n\r\n", "GET  / HTTP/1.1\r\nHost: x\r\n\r\n",
                 "GET / HTTP/1.1 \r\nHost: x\r\n\r\n", "G@T / HTTP/1.1\r\nHost: x\r\n\r\n",
                 "GET / HTTX/1.1\r\nHost: x\r\n\r\n", "GET nope HTTP/1.1\r\nHost: x\r\n\r\n"]:
        assert status(text) == 400, text
    for lines in ["Host : x\r\n", "", "Host: x\r\nHost: x\r\n", "Host: x\r\n folded\r\n",
                  "Host: x\r\nnocolon\r\n", "Host: x\r\n: empty\r\n",
                  "Host: x\r\nContent-Length: -1\r\n", "Host: x\r\nContent-Length: 1a\r\n",
                  "Host: x\r\nContent-Length: \r\n", "Host: x\r\nContent-Length: +1\r\n",
                  "Host: x\r\nContent-Length: 1\r\nContent-Length: 2\r\n",
                  "Host: x\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n",
                  "Host: x\r\nA: b\x00c\r\n", "Host: x\r\nA: b\nc\r\n", "Host: x\r\nA: b\rc\r\n",
                  "Host: x\r\nA: b\x7fc\r\n"]:
        assert status(req(lines)) == 400, repr(lines)
    assert status(req("Host: x\r\nA: b\tc\r\n")) == 0

def test_other_errors():
    assert status(req("Host: x\r\nTransfer-Encoding: chunked\r\n")) == 501
    assert status("GET / HTTP/2.0\r\nHost: x\r\n\r\n") == 505
    big = "Host: x\r\nA: " + "a" * 65536
    assert status("GET / HTTP/1.1\r\n" + big) == 431
    assert status(req(big + "\r\n")) == 431
    ok = "GET / HTTP/1.1\r\nHost: x\r\nA: "
    fits = ok + "a" * (65536 - len(ok) - 4) + "\r\n\r\n"
    assert len(fits) == 65536 and status(fits) == 0
    assert status(req("Host: x\r\nContent-Length: 1048577\r\n")) == 413
    assert status(req("Host: x\r\nContent-Length: 99999999999999999999999\r\n")) == 413
    assert status(req("Host: x\r\nContent-Length: 1048576\r\n")) == 1

def test_extras():
    # Leading blank lines, absolute-form targets, non-ASCII values, 100-continue
    assert status("\r\n\r\nGET / HTTP/1.1\r\nHost: x\r\n\r\n") == 0
    q = p(b"GET http://h:80/a?b=1 HTTP/1.1\r\nHost: h\r\n\r\n").request.__val__()
    assert q.path == "/a" and q.query == "b=1"
    q = p(b"GET http://h HTTP/1.1\r\nHost: h\r\n\r\n").request.__val__()
    assert q.path == "/"
    q = p(b"GET / HTTP/1.1\r\nHost: h\r\nA: caf\xe9\r\n\r\n").request.__val__()
    assert q.headers.get("a") == "caf\u00e9"
    r = p(b"POST / HTTP/1.1\r\nHost: h\r\nExpect: 100-continue\r\nContent-Length: 2\r\n\r\n")
    assert r.status == 1 and r.expect_continue

def test_decoding():
    assert percent_decode("/items/a%20b") == "/items/a b"
    assert percent_decode("x+y") == "x+y" and percent_decode("x+y", plus=True) == "x y"
    assert percent_decode("%zz") == "%zz" and percent_decode("%2") == "%2" and percent_decode("%") == "%"
    assert percent_decode("%2520") == "%20"
    assert percent_decode("caf%C3%A9") == "caf\u00e9"
    assert percent_decode("%ff") == "\ufffd"
    q = parse_query("a=1&b=x+y&a=2&c=&d&=e&f=%26%3D")
    assert q == [("a", "1"), ("b", "x y"), ("a", "2"), ("c", ""), ("d", ""), ("", "e"), ("f", "&=")]
    assert len(parse_query("")) == 0

def test_headers_mutation():
    h = Headers()
    h["X-App"] = "a"
    h["x-app"] = "b"
    assert h.getlist("X-APP") == ["b"]

test_get()
test_post()
test_pipelined()
test_keep_alive()
test_malformed()
test_other_errors()
test_extras()
test_decoding()
test_headers_mutation()
print("parser_test ok")
