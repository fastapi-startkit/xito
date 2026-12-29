import asyncio
from time import time
from C import GC_gcollect()
from ..xito.loop import IOLoop, running_loop
from ..xito.sockets import WOULD_BLOCK, recv_nb, send_nb, close_fd, socket_pair

async def read_some(io: IOLoop, fd: int):
    buf = Ptr[byte](64)
    while True:
        n = recv_nb(fd, buf, 64)
        if n != WOULD_BLOCK:
            return bytes(buf, n).decode()
        if not await io.wait_readable(fd):
            return "forgotten"

async def test_read_wakes(io: IOLoop):
    a, b = socket_pair()
    t = io.create_task(read_some(io, a))
    await asyncio.sleep(0.01)
    assert not t.done()
    assert send_nb(b, b"hi"._ptr, 2) == 2
    assert (await t) == "hi"
    close_fd(a); close_fd(b)

async def test_timer_while_idle(io: IOLoop):
    a, b = socket_pair()
    t = io.create_task(read_some(io, a))
    start = time()
    await asyncio.sleep(0.05)
    took = time() - start
    assert 0.05 <= took < 0.15, str(took)
    io.forget(a)
    await t
    close_fd(a); close_fd(b)

class Flag:
    on: bool
    def __init__(self):
        self.on = True

async def spin(flag: Flag):
    while flag.on:
        await asyncio.sleep(0)

async def test_busy_does_not_starve(io: IOLoop):
    a, b = socket_pair()
    flag = Flag()
    s = io.create_task(spin(flag))
    t = io.create_task(read_some(io, a))
    await asyncio.sleep(0.01)
    start = time()
    send_nb(b, b"x"._ptr, 1)
    assert (await t) == "x"
    assert time() - start < 0.1
    flag.on = False
    await s
    close_fd(a); close_fd(b)

async def test_forget_wakes_waiter(io: IOLoop):
    a, b = socket_pair()
    t = io.create_task(read_some(io, a))
    await asyncio.sleep(0.01)
    io.forget(a)
    assert (await t) == "forgotten"
    close_fd(a); close_fd(b)

async def wait_both(io: IOLoop, fd: int, log: List[str], write: bool):
    if write:
        ready = await io.wait_writable(fd)
        log.append(f"write {ready}")
    else:
        ready = await io.wait_readable(fd)
        log.append(f"read {ready}")

def fill(fd: int):
    buf = Ptr[byte](65536)
    while send_nb(fd, buf, 65536) != WOULD_BLOCK:
        pass

def drain(fd: int):
    buf = Ptr[byte](65536)
    while recv_nb(fd, buf, 65536) > 0:
        pass

async def test_read_and_write_on_one_socket(io: IOLoop):
    """Whichever is ready first must not lose the other."""
    for write_first in (False, True):
        for write_ready_first in (False, True):
            a, b = socket_pair()
            fill(a)
            log = List[str]()
            io.create_task(wait_both(io, a, log, write_first))
            await asyncio.sleep(0.01)
            io.create_task(wait_both(io, a, log, not write_first))
            await asyncio.sleep(0.01)
            assert log == [], str(log)
            for write in (write_ready_first, not write_ready_first):
                if write:
                    drain(b)
                else:
                    send_nb(b, b"x"._ptr, 1)
                await asyncio.sleep(0.01)
                assert log.pop() == ("write True" if write else "read True")
                assert log == [], str(log)
            close_fd(a); close_fd(b)

async def test_closed_peer_wakes_both(io: IOLoop):
    a, b = socket_pair()
    fill(a)
    log = List[str]()
    io.create_task(wait_both(io, a, log, True))
    io.create_task(wait_both(io, a, log, False))
    await asyncio.sleep(0.01)
    close_fd(b)
    await asyncio.sleep(0.01)
    assert sorted(log) == ["read True", "write True"], str(log)
    close_fd(a)

class Count:
    n: int
    def __init__(self):
        self.n = 0

async def count_read(io: IOLoop, fd: int, c: Count):
    marker = "m" + str(fd)
    r = await read_some(io, fd)
    if r == "z" and marker == "m" + str(fd):
        c.n += 1

async def test_gc(io: IOLoop):
    pairs = [socket_pair() for _ in range(1000)]
    c = Count()
    for p in pairs:
        io.create_task(count_read(io, p[0], c))
    await asyncio.sleep(0.01)
    for _ in range(3):
        junk = [str(i) * 5 for i in range(100000)]
        assert len(junk) == 100000
        GC_gcollect()
    for p in pairs:
        send_nb(p[1], b"z"._ptr, 1)
    await asyncio.sleep(0.2)
    assert c.n == 1000, str(c.n)
    for p in pairs:
        close_fd(p[0]); close_fd(p[1])

async def deep_in_a_task(fd: int):
    return await read_some(running_loop(), fd)

async def test_running_loop(io: IOLoop):
    a, b = socket_pair()
    t = io.create_task(deep_in_a_task(a))
    await asyncio.sleep(0.01)
    send_nb(b, b"hi"._ptr, 2)
    assert (await t) == "hi"
    close_fd(a); close_fd(b)

async def fail():
    raise ValueError("stop")

def has_running_loop() -> bool:
    try:
        running_loop()
        return True
    except RuntimeError:
        return False

def test_no_running_loop_outside_run():
    io = IOLoop()
    assert not has_running_loop()
    try:
        io.run(fail())
        assert False
    except ValueError:
        pass
    assert not has_running_loop()

async def main(io: IOLoop):
    await test_read_wakes(io)
    await test_timer_while_idle(io)
    await test_busy_does_not_starve(io)
    await test_forget_wakes_waiter(io)
    await test_read_and_write_on_one_socket(io)
    await test_closed_peer_wakes_both(io)
    await test_gc(io)
    await test_running_loop(io)
    print("loop_test ok")

test_no_running_loop_outside_run()
io = IOLoop()
io.run(main(io))
assert not has_running_loop()
