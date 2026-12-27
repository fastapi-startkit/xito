"""Runs tests/compat_fixture.codon on Xito and on the real Starlette and compares
every response. Not part of scripts/test.sh, because it downloads Starlette:

    scripts/test.sh
    uv run --no-project --with starlette==1.11.2 --with uvicorn tests/starlette_compat.py
"""
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import time

import starlette

ROOT = pathlib.Path(__file__).resolve().parent.parent
BODY = b"\x00binary\xff"

PATHS = """/plain /plain/ /plain// /query /query?a=1&b=x+y&a=2&c&d=%26 /query/?a=1&b=%20x /query?a=
/query?=1&&a /seen /echo /html /csv /png /created /empty /redirect?to=/a%20b?c=d%26e
/redirect?to=https://example.com/%C3%A9%22%3C /redirect?to=/x%0d%0ay /redirect-default
/fail/400 /fail/418 /fail/204 /fail/304 /fail/599 /fail/x /fail-detail /cookies /multi /multi/
/slash /slash/ /slash// /slash?q=1 /slash-post /slash-post/ /guarded /added /added/ / // /nope /nope/
//plain //plain/ //evil.example/ //evil.example
/str/a /str/ /str /str/a/ /str/a%20b /str/a%2Fb /str/%2F /str/caf%C3%A9 /str/a%3Fb%23c%5Cd /str/a%25b
/str/a/x/b /str/a/x/ /str/a/x /str/a/y/b /str//x/b
/int/7 /int/007 /int/000 /int/-7 /int/7.5 /int/x /int/7x /int/ /int/7/ /int/%37 /int/%D9%A3
/float/1/end /float/1.5/end /float/1./end /float/.5/end /float/1.5.2/end
/uuid/12345678-1234-1234-1234-1234567890AB /uuid/123456781234123412341234567890ab /uuid/1234
/uuid/12345678-1234-1234-1234-1234567890ag
/file/a.txt /file/a.tar.gz /file/.txt /file/a. /file/a /file/a/b.txt /file/... /file/a..b
/range/1-2 /range/10-20/ /range/1- /range/1-2-3 /two/ab /two/abc /two/a /two/%C3%A9%C3%A8 /two/%C3%A9
/three/a-b-c /three/a-b-c-d /three/a-b /three/---- /three/a--b /three/-a-b-c
/path/ /path /path/a /path/a/b/c /path/a/ /path// /path-edit/a/edit /path-edit/a/b/edit
/path-edit/a/edit/edit /path-edit//edit /path-edit/edit /deep/a/to/b /deep/a/to/b/to/c /deep/to/b
/deep/a/to/ /caf%C3%A9 /caf%C3%A9/ /caf%c3%a9 /caf%E9""".split()

REQUESTS = [("GET", p, "", b"") for p in PATHS] + [
    (method, path, "", BODY)
    for method in ("HEAD", "POST", "PUT", "DELETE", "OPTIONS")
    for path in ("/plain", "/plain/", "/echo", "/echo/", "/multi", "/slash-post/", "/int/7", "/int/x", "/nope")
    if not (method == "HEAD")
] + [("HEAD", p, "", b"") for p in ("/plain", "/plain/", "/echo", "/html", "/nope", "/empty")] + [
    ("GET", "/seen", "Cookie: " + c + "\r\n", b"")
    for c in ("a=1; b=2", "a=1;a=2", "novalue", "a=b=c", ' a = x y ; b="q\\"r\\054s"', "a=;=b;;", '"', 'a="')
] + [
    ("GET", "/seen", "X-Agent: caf\xe9\r\nX-Many: 1\r\nx-many: 2\r\n", b""),
    ("GET", "/crash", "", b""),
]


def exchange(port, method, path, extra, body, host="example.com:81"):
    head = f"{method} {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n{extra}"
    if body:
        head += f"Content-Length: {len(body)}\r\n"
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(head.encode("latin-1") + b"\r\n" + body)
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    status, *lines = head.decode("latin-1").split("\r\n")
    headers = []
    for line in lines:
        name, _, value = line.partition(": ")
        if name.lower() not in ("date", "server", "connection"):
            headers.append((name.lower(), value))
    # Only the order of repeated headers means anything.
    return int(status.split()[1]), sorted(headers, key=lambda h: h[0]), body


def start(command):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([*command, str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        try:
            socket.create_connection(("127.0.0.1", port)).close()
            return proc, port
        except ConnectionRefusedError:
            time.sleep(0.02)
    proc.kill()
    sys.exit(f"{command[0]} did not start")


def main():
    source = (ROOT / "tests/compat_fixture.codon").read_text()
    source = source.replace("..xito", "starlette").replace("Xito", "Starlette")
    source = re.sub(r"app\.run\((.*)\)", r"__import__('uvicorn').run(app, \1)", source)
    with tempfile.TemporaryDirectory() as tmp:
        reference = pathlib.Path(tmp) / "reference.py"
        reference.write_text(source)
        servers = [start([ROOT / "build/compat_fixture"]), start([sys.executable, reference])]
        try:
            different = 0
            for request in REQUESTS:
                ours, theirs = (exchange(port, *request) for _, port in servers)
                if request[1] == "/multi" and ours[0] == 405:
                    # On purpose, Xito allows the methods of every matching
                    # route, and Starlette only those of the first.
                    allow = dict(ours[1])["allow"]
                    assert allow == "GET, HEAD, POST", allow
                    ours = (ours[0], [("allow", "GET, HEAD") if h[0] == "allow" else h for h in ours[1]], ours[2])
                if ours != theirs:
                    different += 1
                    print(f"{request}\n  xito      {ours}\n  starlette {theirs}")
        finally:
            for proc, _ in servers:
                proc.kill()
                proc.wait()
    print(f"Starlette {starlette.__version__}: {len(REQUESTS)} requests, {different} answered differently")
    sys.exit(different != 0)


main()
