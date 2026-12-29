"""End-to-end tests: real sockets against servers built by scripts/test.sh."""
import os
import json
import pathlib
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def connect(port, timeout=5):
    return socket.create_connection(("127.0.0.1", port), timeout=timeout)


def start(command, port):
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for _ in range(200):
        try:
            connect(port).close()
            return proc
        except ConnectionRefusedError:
            if proc.poll() is not None:
                raise AssertionError(proc.stderr.read().decode())
            time.sleep(0.02)
    proc.kill()
    raise AssertionError("server did not start")


def stop(proc):
    proc.kill()
    proc.communicate()


def read_response(f, head=False):
    """Reads one response; returns (status, headers, body)."""
    line = f.readline()
    if not line:
        raise EOFError("connection closed")
    status = int(line.split()[1])
    headers = {}
    while (line := f.readline()) not in (b"\r\n", b""):
        name, value = line.decode().split(":", 1)
        headers[name.lower()] = value.strip()
    body = b"" if head else f.read(int(headers.get("content-length", 0)))
    return status, headers, body


GET = b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"


class BareServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = ROOT / "build/hello"
        cls.port = free_port()
        cls.proc = start([cls.binary, str(cls.port)], cls.port)

    @classmethod
    def tearDownClass(cls):
        stop(cls.proc)

    def test_keep_alive(self):
        with connect(self.port) as s, s.makefile("rb") as f:
            for _ in range(100):
                s.sendall(GET)
                status, _, body = read_response(f)
                self.assertEqual((status, body), (200, b'{"hello":"world"}'))

    def test_many_connections(self):
        conns = [connect(self.port) for _ in range(200)]
        for c in conns:
            c.sendall(GET)
        for c in conns:
            with c, c.makefile("rb") as f:
                self.assertEqual(read_response(f)[0], 200)

    def test_port_in_use(self):
        r = subprocess.run([self.binary, str(self.port)], capture_output=True, timeout=2)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("address already in use", r.stderr.decode().lower())


class Connections(unittest.TestCase):
    """HTTP connection behaviour, against tests/server_fixture.py."""

    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.proc = start([ROOT / "build/server_fixture", str(cls.port)], cls.port)

    @classmethod
    def tearDownClass(cls):
        alive = cls.proc.poll() is None
        stop(cls.proc)
        assert alive, "the server died during the tests"

    def exchange(self, data, count=1):
        with connect(self.port) as s, s.makefile("rb") as f:
            s.sendall(data)
            return [read_response(f) for _ in range(count)]

    def assert_alive(self):
        self.assertEqual(self.exchange(GET)[0][2], b"GET / ")

    def test_split_requests(self):
        data = b"POST /a HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\nhello"
        with connect(self.port) as s, s.makefile("rb") as f:
            for _ in range(2):
                for i in range(len(data)):
                    s.sendall(data[i:i + 1])
                    time.sleep(0.0005)
                self.assertEqual(read_response(f)[2], b"POST /a hello")

    def test_pipelined(self):
        data = b"".join(b"POST /%d HTTP/1.1\r\nHost: x\r\nContent-Length: 1\r\n\r\n%d" % (i, i)
                        for i in range(3))
        got = [r[2] for r in self.exchange(data, 3)]
        self.assertEqual(got, [b"POST /0 0", b"POST /1 1", b"POST /2 2"])

    def test_large_body(self):
        body = b"z" * 1048576
        data = b"POST /a HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body
        self.assertEqual(self.exchange(data)[0][2], b"POST /a " + body)

    def test_errors_close(self):
        head = b"POST / HTTP/1.1\r\nHost: x\r\n"
        cases = {
            400: b"nonsense\r\n\r\n",
            413: head + b"Content-Length: 1048577\r\n\r\n" + b"x" * 1048577,
            431: head + b"A: " + b"a" * 70000 + b"\r\n\r\n",
            501: head + b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
            505: b"GET / HTTP/3.0\r\n\r\n",
        }
        for want, data in cases.items():
            with self.subTest(want), connect(self.port) as s, s.makefile("rb") as f:
                s.sendall(data)
                status, headers, _ = read_response(f)
                self.assertEqual((status, headers["connection"]), (want, "close"))
                self.assertEqual(f.read(), b"")
        self.assert_alive()

    def test_connection_header(self):
        with connect(self.port) as s, s.makefile("rb") as f:
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            status, headers, _ = read_response(f)
            self.assertEqual((status, headers["connection"]), (200, "close"))
            self.assertIn("GMT", headers["date"])
            self.assertEqual(f.read(), b"")
        old = b"GET / HTTP/1.0\r\nConnection: keep-alive\r\n\r\n"
        for _, headers, _ in self.exchange(old * 2, 2):
            self.assertEqual(headers["connection"], "keep-alive")

    def test_expect_continue(self):
        with connect(self.port) as s, s.makefile("rb") as f:
            s.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nExpect: 100-continue\r\nContent-Length: 2\r\n\r\n")
            self.assertEqual(f.readline() + f.readline(), b"HTTP/1.1 100 Continue\r\n\r\n")
            s.sendall(b"ok")
            self.assertEqual(read_response(f)[2], b"POST / ok")

    def test_timeouts(self):
        with connect(self.port, 15) as idle, connect(self.port, 15) as partial:
            begin = time.monotonic()
            partial.sendall(b"GET / HTTP/1.1\r\nHo")
            self.assertEqual(idle.recv(100), b"")
            self.assertTrue(4.9 <= time.monotonic() - begin <= 7)
            with partial.makefile("rb") as f:
                self.assertEqual(read_response(f)[0], 408)
            self.assertTrue(9.9 <= time.monotonic() - begin <= 12)

    def test_concurrent_sleepers(self):
        conns = [connect(self.port) for _ in range(50)]
        begin = time.monotonic()
        for c in conns:
            c.sendall(b"GET /sleep HTTP/1.1\r\nHost: x\r\n\r\n")
        for c in conns:
            with c, c.makefile("rb") as f:
                self.assertEqual(read_response(f)[0], 200)
        self.assertLess(time.monotonic() - begin, 1)

    def test_slow_reader(self):
        with connect(self.port) as s:
            s.sendall(b"GET /big HTTP/1.1\r\nHost: x\r\n\r\n")
            time.sleep(0.2)
            begin = time.monotonic()
            self.assert_alive()
            self.assertLess(time.monotonic() - begin, 0.1)
            got = bytearray()
            while len(got) < 5242880:
                chunk = s.recv(65536)
                self.assertTrue(chunk)
                got += chunk
                time.sleep(0.001)
            body = bytes(got).split(b"\r\n\r\n", 1)[1]
            while len(body) < 5242880:
                body += s.recv(65536)
            self.assertEqual(body, b"0123456789" * 524288)

    def test_disconnect_during_handler(self):
        for _ in range(20):
            with connect(self.port) as s:
                s.sendall(b"GET /sleep HTTP/1.1\r\nHost: x\r\n\r\n")
        time.sleep(0.4)
        self.assert_alive()

    def test_file_descriptors_run_out(self):
        port = free_port()
        binary = ROOT / "build/server_fixture"
        proc = start(["/bin/sh", "-c", f"ulimit -n 64; exec '{binary}' {port}"], port)
        try:
            conns = [connect(port) for _ in range(100)]
            time.sleep(0.3)

            def cpu():
                if sys.platform == "linux":  # where ps only shows whole seconds
                    stat = pathlib.Path(f"/proc/{proc.pid}/stat").read_text()
                    ticks = stat.rsplit(")", 1)[1].split()[11:13]
                    return sum(map(int, ticks)) / os.sysconf("SC_CLK_TCK")
                out = subprocess.check_output(["ps", "-o", "time=", "-p", str(proc.pid)], text=True)
                minutes, seconds = out.strip().rsplit(":", 1)
                return float(minutes.split(":")[-1]) * 60 + float(seconds)

            before = cpu()
            time.sleep(1)
            self.assertLess(cpu() - before, 0.5)
            for c in conns:
                c.close()
            time.sleep(0.5)
            with connect(port) as s, s.makefile("rb") as f:
                s.sendall(GET)
                self.assertEqual(read_response(f)[0], 200)
        finally:
            stop(proc)


class HostileClients(unittest.TestCase):
    def launch(self, *command):
        self.port = free_port()
        self.proc = start([ROOT / "build" / command[0], str(self.port), *command[1:]], self.port)
        self.addCleanup(self.proc.communicate)
        self.addCleanup(self.proc.kill)

    def test_reset_before_accept(self):
        self.launch("server_fixture")
        for _ in range(5):
            self.proc.send_signal(signal.SIGSTOP)  # so the reset arrives first
            s = connect(self.port)
            s.sendall(GET)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            s.close()
            self.proc.send_signal(signal.SIGCONT)
            time.sleep(0.05)
            self.assertIsNone(self.proc.poll(), "server died")
        with connect(self.port) as s, s.makefile("rb") as f:
            s.sendall(GET)
            self.assertEqual(read_response(f)[0], 200)

    def test_pipelining_flood_does_not_starve_others(self):
        self.launch("server_fixture")
        done = threading.Event()
        flood = connect(self.port)

        def send():
            try:
                while not done.is_set():
                    flood.sendall(GET * 3000)
            except OSError:
                pass

        def receive():
            try:
                while flood.recv(1 << 20):
                    pass
            except OSError:
                pass

        threads = [threading.Thread(target=t) for t in (send, receive)]
        for t in threads:
            t.start()
        try:
            time.sleep(0.5)
            for _ in range(5):
                with connect(self.port, timeout=2) as s, s.makefile("rb") as f:
                    s.sendall(GET)
                    self.assertEqual(read_response(f)[0], 200)
        finally:
            done.set()
            flood.shutdown(socket.SHUT_RDWR)
            for t in threads:
                t.join()
            flood.close()

    def test_cancelled_handler_answers_500(self):
        for command in (("server_fixture",), ("workers_fixture", "1")):
            with self.subTest(command[0]):
                self.launch(*command)
                with connect(self.port, timeout=2) as s, s.makefile("rb") as f:
                    s.sendall(b"GET /cancel HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                    self.assertEqual(read_response(f)[0], 500)
                    self.assertEqual(f.read(), b"")
                self.proc.kill()
                self.assertIn(b"CancelledError", self.proc.communicate()[1])

    def test_request_cannot_forge_log_lines(self):
        self.launch("app_fixture")
        with connect(self.port) as s, s.makefile("rb") as f:
            s.sendall(b"GET /items/1%0AFAKE HTTP/1.1\r\nHost: x\r\n\r\n")
            self.assertEqual(read_response(f)[0], 500)
        self.proc.kill()
        log = self.proc.communicate()[1]
        self.assertIn(b"FAKE", log)
        self.assertNotIn(b"\nFAKE", log)


class SmallApp(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.proc = start([ROOT / "build/app_fixture", str(self.port)], self.port)

    def tearDown(self):
        stop(self.proc)

    def request(self, line, head=False):
        with connect(self.port) as s, s.makefile("rb") as f:
            s.sendall(line.encode() + b" HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            response = read_response(f, head)
            self.assertEqual(f.read(), b"")
            return response

    def test_routes(self):
        for line, want in {"GET /?name=Ada": (200, b'{"hello":"Ada"}'),
                           "GET /": (200, b'{"hello":"world"}'),
                           "GET /items/7": (200, b'{"id":7}'),
                           "GET /items/x": (500, b"Internal Server Error"),
                           "GET /nope": (404, b"Not Found")}.items():
            with self.subTest(line):
                status, headers, body = self.request(line)
                self.assertEqual((status, body), want)
                if status != 500:
                    self.assertEqual(headers["x-app"], "demo")

    def test_head(self):
        status, headers, _ = self.request("HEAD /", head=True)
        self.assertEqual((status, headers["content-length"], headers["content-type"]),
                         (200, "17", "application/json"))

    def test_error_is_logged_with_its_type(self):
        self.request("GET /items/x")
        self.proc.kill()
        self.assertIn(b"ValueError", self.proc.communicate()[1])

    def test_ctrl_c(self):
        self.proc.send_signal(signal.SIGINT)
        self.proc.wait(timeout=1)


class Startup(unittest.TestCase):
    """tests/startup_fixture.py"""

    def test_hooks_run_in_order_in_every_worker(self):
        for workers in (1, 3):
            with self.subTest(workers):
                port = free_port()
                proc = start([ROOT / "build/startup_fixture", str(port), str(workers)], port)
                self.addCleanup(stop, proc)
                seen = set()
                deadline = time.monotonic() + 10
                while len(seen) < workers and time.monotonic() < deadline:
                    with connect(port) as s, s.makefile("rb") as f:
                        s.sendall(GET)
                        pid, ready = read_response(f)[2].split(b" ", 1)
                    self.assertEqual(ready, b"first second")
                    seen.add(pid)
                self.assertEqual(len(seen), workers)

    def test_a_failure_stops_the_server(self):
        for workers in ("1", "3"):
            with self.subTest(workers):
                port = free_port()
                # Workers hold stderr open, so this also waits for them to end.
                r = subprocess.run([ROOT / "build/startup_fixture", str(port), workers, "fail"],
                                   capture_output=True, timeout=10)
                self.assertEqual(r.returncode, 3)
                self.assertIn(b"startup failed: ValueError: no database", r.stderr)
                self.assertRaises(ConnectionRefusedError, connect, port)


class Shutdown(unittest.TestCase):
    """tests/shutdown_fixture.py"""

    def serve_and_wait_workers(self, port, workers, log_path, extra=()):
        proc = start([ROOT / "build/shutdown_fixture", str(port), str(workers), str(log_path), *extra], port)
        self.addCleanup(stop, proc)
        seen = set()
        deadline = time.monotonic() + 10
        while len(seen) < workers and time.monotonic() < deadline:
            with connect(port) as s, s.makefile("rb") as f:
                s.sendall(GET)
                seen.add(read_response(f)[2].decode())
        self.assertEqual(len(seen), workers)
        return proc, seen

    def test_hooks_run_in_order_on_sigint_and_sigterm(self):
        for workers in (1, 3):
            for sig in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(workers=workers, sig=sig.name):
                    port = free_port()
                    with tempfile.TemporaryDirectory() as tmp:
                        log = pathlib.Path(tmp) / "shutdown.log"
                        proc, pids = self.serve_and_wait_workers(port, workers, log)
                        proc.send_signal(sig)
                        self.assertEqual(proc.wait(timeout=5), 0)
                        entries = {}
                        for line in log.read_text().splitlines():
                            pid, name = line.split(" ", 1)
                            entries.setdefault(pid, []).append(name)
                        self.assertEqual(set(entries), pids)
                        for pid in pids:
                            self.assertEqual(entries[pid], ["first", "second"])

    def test_failing_hook_is_logged_and_remaining_hooks_still_run(self):
        for workers in (1, 2):
            with self.subTest(workers=workers):
                port = free_port()
                with tempfile.TemporaryDirectory() as tmp:
                    log = pathlib.Path(tmp) / "shutdown.log"
                    proc, pids = self.serve_and_wait_workers(port, workers, log, extra=("fail",))
                    proc.send_signal(signal.SIGTERM)
                    _, stderr = proc.communicate(timeout=5)
                    self.assertEqual(proc.returncode, 0)
                    self.assertIn(b"shutdown failed: ValueError: cleanup failed", stderr)
                    entries = {}
                    for line in log.read_text().splitlines():
                        pid, name = line.split(" ", 1)
                        entries.setdefault(pid, []).append(name)
                    self.assertEqual(set(entries), pids)
                    for pid in pids:
                        self.assertEqual(entries[pid], ["second"])


class TodoExample(unittest.TestCase):
    """examples/todo.py"""

    def setUp(self):
        self.port = free_port()
        self.proc = start([ROOT / "build/todo", str(self.port)], self.port)
        self.addCleanup(stop, self.proc)

    def call(self, method, path, body=b""):
        with connect(self.port) as s, s.makefile("rb") as f:
            s.sendall(f"{method} {path} HTTP/1.1\r\nHost: x\r\n"
                      f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            status, headers, body = read_response(f)
            return status, json.loads(body) if "json" in headers.get("content-type", "") else body

    def test_life_of_a_todo(self):
        milk = {"id": 1, "title": "Buy milk", "done": False}
        tea = {"id": 2, "title": "चिया", "done": False}
        self.assertEqual(self.call("GET", "/todos"), (200, []))
        self.assertEqual(self.call("POST", "/todos", b'{"title":"Buy milk"}'), (201, milk))
        self.assertEqual(self.call("POST", "/todos", '{"title":"चिया"}'.encode()), (201, tea))
        milk["done"] = True
        self.assertEqual(self.call("POST", "/todos/1/done"), (200, milk))
        self.assertEqual(self.call("GET", "/todos/1"), (200, milk))
        self.assertEqual(self.call("GET", "/todos"), (200, [milk, tea]))
        self.assertEqual(self.call("DELETE", "/todos/1"), (204, b""))
        self.assertEqual(self.call("GET", "/todos"), (200, [tea]))

    def test_mistakes(self):
        for path in ("/todos/9", "/todos/x", "/todos/" + "9" * 30):
            self.assertEqual(self.call("GET", path)[0], 404, path)
        for body in (b"", b"nope", b"[1]", b"{}", b'{"title":5}'):
            self.assertEqual(self.call("POST", "/todos", body)[0], 400, body)
        self.assertEqual(self.call("PUT", "/todos")[0], 405)


class Workers(unittest.TestCase):
    def launch(self, workers):
        self.port = free_port()
        self.proc = start([ROOT / "build/workers_fixture", str(self.port), str(workers)], self.port)
        self.addCleanup(self.proc.communicate)
        self.addCleanup(self.proc.kill)

    def pids(self, count=100):
        """The processes that answer `count` simultaneous connections."""
        conns = [connect(self.port) for _ in range(count)]
        for c in conns:
            c.sendall(GET)
        found = set()
        for c in conns:
            with c, c.makefile("rb") as f:
                status, _, body = read_response(f)
                self.assertEqual(status, 200)
                found.add(int(body))
        return found

    def wait_for(self, condition, timeout=5):
        end = time.time() + timeout
        while not condition():
            self.assertLess(time.time(), end, "timed out")
            time.sleep(0.05)

    def test_every_worker_serves(self):
        self.launch(3)
        seen = set()
        self.wait_for(lambda: seen.update(self.pids()) or len(seen) == 3)
        self.assertNotIn(self.proc.pid, seen)

    def test_workers_get_long_arguments(self):
        port = free_port()
        self.proc = start([ROOT / "build/workers_fixture", str(port), "2", "x" * 10000, "", "é"], port)
        self.addCleanup(self.proc.communicate)
        self.addCleanup(self.proc.kill)
        self.port = port
        workers = self.pids(20)
        self.assertNotIn(self.proc.pid, workers)
        if sys.platform == "linux":
            def arguments(pid):
                return pathlib.Path(f"/proc/{pid}/cmdline").read_bytes()
            for pid in workers:
                self.assertEqual(arguments(pid), arguments(self.proc.pid))

    def test_zero_means_one_per_core(self):
        self.launch(0)
        cores = os.sysconf("SC_NPROCESSORS_ONLN")
        self.assertIn(f"with {cores} workers", self.proc.stdout.readline().decode())

    def test_one_worker_is_a_single_process(self):
        self.launch(1)
        self.assertEqual(self.pids(20), {self.proc.pid})

    def test_handlers_can_wait_on_their_own_sockets(self):
        for workers in (1, 3):
            with self.subTest(workers=workers):
                self.launch(workers)
                conns = [connect(self.port) for _ in range(50)]
                for c in conns:
                    c.sendall(b"GET /own-socket HTTP/1.1\r\nHost: x\r\n\r\n")
                for c in conns:
                    with c, c.makefile("rb") as f:
                        status, _, body = read_response(f)
                        self.assertEqual((status, body.split()[1:]), (200, [b"hi"]))

    def test_crashed_worker_is_replaced(self):
        self.launch(2)
        before = set()
        self.wait_for(lambda: before.update(self.pids()) or len(before) == 2)
        with connect(self.port) as s:
            s.sendall(b"GET /crash HTTP/1.1\r\nHost: x\r\n\r\n")
            self.assertEqual(s.recv(100), b"")
        after = set()
        self.wait_for(lambda: after.update(self.pids()) or len(after - before) == 1)

    def test_workers_stop_with_the_main_process(self):
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            with self.subTest(sig.name):
                self.launch(3)
                self.pids()
                self.proc.send_signal(sig)
                self.proc.wait(timeout=1)

                def port_is_free():
                    with socket.socket() as s:
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        try:
                            s.bind(("127.0.0.1", self.port))
                            return True
                        except OSError:
                            return False
                self.wait_for(port_is_free, timeout=1)

    def test_negative_count_is_rejected(self):
        r = subprocess.run([ROOT / "build/workers_fixture", str(free_port()), "-1"],
                           capture_output=True, timeout=2)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"invalid number of workers", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
