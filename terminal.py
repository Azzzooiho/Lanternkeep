"""The other end of the hub's terminal. systemd starts one for every open terminal, as root, because signing in needs that.

It takes no orders from the hub: it only starts Debian's own login program, which asks for a name and password
like the console of the machine does. The hub passes on what you type and what appears."""
import fcntl
import os
import pty
import select
import signal
import socket
import struct
import sys
import termios
import time


def finished(child: int) -> bool:
    try:
        return os.waitpid(child, os.WNOHANG)[0] != 0
    except ChildProcessError:
        return True


def main() -> None:
    hub = socket.socket(fileno=os.dup(0))
    child, screen = pty.fork()
    if child == 0:
        hub.close()
        os.execve("/bin/login", ["login"], {"TERM": "xterm-256color", "LANG": os.environ.get("LANG", "C.UTF-8"), "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
    os.set_blocking(screen, False)
    arrived, typed = b"", b""  # from the hub, and waiting to go to the screen
    try:
        while True:
            # Never wait for one side only: with a big paste, both can be full.
            ready, room, _ = select.select([screen] if len(typed) > 65536 else [hub, screen], [screen] if typed else [], [], 5)
            if screen in ready:
                try:
                    shown = os.read(screen, 32768)
                except BlockingIOError:
                    continue
                except OSError:  # nobody holds the screen: login is over, or it is just opening it again
                    shown = b""
                if shown:
                    hub.sendall(shown)
                elif finished(child):
                    return
                else:
                    time.sleep(0.05)
            elif not room and hub not in ready and finished(child):  # something it started may still hold the screen
                return
            if room:
                try:
                    typed = typed[os.write(screen, typed[:1024]):]
                except BlockingIOError:
                    time.sleep(0.01)
            if hub in ready:
                new = hub.recv(32768)
                if not new:
                    return
                arrived += new
                while len(arrived) >= 3 and len(arrived) >= 3 + (size := struct.unpack(">H", arrived[1:3])[0]):
                    kind, part, arrived = arrived[:1], arrived[3:3 + size], arrived[3 + size:]
                    if kind == b"r" and size == 4:
                        rows, columns = struct.unpack(">HH", part)
                        fcntl.ioctl(screen, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
                    elif kind == b"d":
                        typed += part
    except OSError:
        pass  # the page was closed
    finally:
        os.close(screen)  # like hanging up: what still runs in it is told to stop
        for sign in (signal.SIGHUP, signal.SIGTERM):
            if not finished(child):
                try:
                    os.kill(child, sign)
                except ProcessLookupError:
                    break
                time.sleep(0.3)


if __name__ == "__main__":
    sys.exit(main())
