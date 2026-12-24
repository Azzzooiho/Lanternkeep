"""A tiny stand-in for the browser's side of the terminal. Started by itself, it signs in on a test machine for real."""
import base64
import os
import socket
import struct
import sys
import threading
import time


class Line:
    def __init__(self, port, cookie, origin=None):
        self.link, self.why = socket.create_connection(("127.0.0.1", port), timeout=10), ""
        self.left = ""  # shown, but not looked at yet
        origin = f"http://127.0.0.1:{port}" if origin is None else origin
        self.link.sendall((f"GET /terminal/line HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nOrigin: {origin}\r\n"
                           f"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nCookie: {cookie}\r\n\r\n").encode())
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += self.link.recv(1) or self.gone()
        if b" 101 " not in head.split(b"\r\n")[0]:
            self.link.close()
            raise ConnectionError(head.split(b"\r\n")[0])

    def gone(self):
        raise ConnectionError("hung up")

    def send(self, kind, data):
        mask = os.urandom(4)
        size = bytes([0x80 | len(data)]) if len(data) < 126 else b"\xfe" + struct.pack(">H", len(data))
        self.link.sendall(bytes([0x80 | kind]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def type(self, text):
        self.send(2, text.encode())

    def size(self, rows, columns):
        self.send(1, f"{rows} {columns}".encode())

    def exactly(self, n):
        got = b""
        while len(got) < n:
            got += self.link.recv(n - len(got)) or self.gone()
        return got

    def read(self):
        """What the server shows next, or None when it closes the line."""
        first, size = self.exactly(2)
        data = self.exactly(struct.unpack(">H", self.exactly(2))[0] if size == 126 else size)
        if first & 15 == 8:
            self.why = data[2:].decode()
            return None
        return data if first & 15 == 2 else b""

    def read_all(self):
        got = b""
        while (new := self.read()) is not None:
            got += new
        return got

    def until(self, words, seconds=20):
        got, end = self.left, time.monotonic() + seconds
        while words not in got:
            new = self.read()
            if new is None or time.monotonic() > end:
                raise SystemExit(f"waited for {words!r}, got {got[-600:]!r}")
            got += new.decode("utf-8", "replace")
        got, _, self.left = got.partition(words)
        return got + words


if __name__ == "__main__":
    cookie = f"lanternkeep={sys.argv[1]}"
    line = Line(5268, cookie)
    line.size(33, 101)
    line.until("login:")
    line.type("tester\n")
    line.until("assword:")
    line.type("wrong\n")
    line.until("ncorrect")
    line.until("login:")
    line.type("tester\n")
    line.until("assword:")
    line.type("lamp oil 42\n")
    line.until("$ ")
    line.type("echo I am $(whoami), size $(stty size), $((40+2))\n")
    line.until("I am tester, size 33 101, 42")
    text = "0123456789 abcdefghijklmnop\n" * 3000  # a big paste, which the server shows while it arrives
    line.type("cat > /tmp/big\n")
    threading.Thread(target=lambda: [line.type(text[i:i + 8000]) for i in range(0, len(text), 8000)] + [line.type("\x04")]).start()
    for _ in range(3000):
        line.until("abcdefghijklmnop")
    line.type("cksum < /tmp/big | cut -d' ' -f2; echo ok-$((1+1))\n")
    assert str(len(text)) in line.until("ok-2"), "the paste arrived damaged"
    line.type("ps -o comm= -p $PPID; exit\n")
    line.read_all()
    assert line.why == "The terminal is closed.", line.why
    print("signed in, typed and signed out")
    line = Line(5268, cookie)  # the installer must not run in here
    line.until("login:")
    line.type("tester\n")
    line.until("assword:")
    line.type("lamp oil 42\n")
    line.until("$ ")
    line.type("sleep 4321 & su -c 'cat /hub/install.sh | bash'\n")
    line.until("assword:")
    line.type("root secret 9\n")
    line.until("would close the terminal")
    line.link.close()
    print("the installer refuses to run in it")
