"""Stand-ins for the homelab: Proxmox 8 and 9, a UPS, a DNS server and node_exporter. The replies have the shape of the
official sources: pve-manager (Nodes.pm, Cluster.pm, Disks.pm), Network UPS Tools (net-protocol) and node_exporter."""
import datetime
import json
import socket
import socketserver
import ssl
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

TOKEN = "lanternkeep@pve!monitor=01234567-89ab-cdef-0123-456789abcdef"
AUDITOR = {"Datastore.Audit": 1, "Mapping.Audit": 1, "Pool.Audit": 1, "SDN.Audit": 1, "Sys.Audit": 1, "VM.Audit": 1}
DAY = 86400


def certificate(folder, days: float = 800, name: str = "pve.lan"):
    """A certificate a server made for itself. Returns a server context and the file."""
    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.datetime.now(datetime.timezone.utc)
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    made = (x509.CertificateBuilder().subject_name(who).issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Proxmox Virtual Environment")]))
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=30)).not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), False).sign(key, hashes.SHA256()))
    path = folder / f"{name}-{days}-{time.time_ns()}.pem"
    path.write_bytes(made.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(path)
    return context, path


class Proxmox:
    def __init__(self, folder, version: str = "9.1.2", nodes: tuple[str, ...] = ("pve",)):
        self.rights = {"/": dict(AUDITOR, **({"VM.GuestAgent.Audit": 1} if version.startswith("9") else {}))}
        self.nodes, self.version, self.uptime, self.asked, self.seen_tokens = nodes, version, 40 * DAY, [], []
        self.health, self.wearout, self.offline, self.delay, self.garbage = "PASSED", 97, set(), 0, False
        self.root_used, self.vm = 31e9, {101: "running", 102: "running", 200: "stopped"}
        self.onboot = {101: 1, 102: 1}
        now = int(time.time())
        self.tasks = [self.task("startall", now - 200 * DAY), self.task("stopall", now - 40 * DAY - 200), self.task("startall", now - 40 * DAY + 20),
                      self.task("vzdump", now - 9 * 3600, "OK"), self.task("vzdump", now - 33 * 3600, "job errors")]
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                time.sleep(fake.delay)
                fake.asked.append(self.path)
                fake.seen_tokens.append(self.headers.get("Authorization"))
                code, body = fake.answer(self.path) if self.headers.get("Authorization") == f"PVEAPIToken={TOKEN}" else (401, b"")
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.context, self.path = certificate(folder)
        self.server.socket = self.context.wrap_socket(self.server.socket, server_side=True, do_handshake_on_connect=False)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"https://127.0.0.1:{self.server.server_address[1]}"

    def task(self, kind: str, at: int, status: str = "OK") -> dict:
        return {"upid": f"UPID:pve:0001:{at:08X}:{kind}::root@pam:", "node": "pve", "type": kind, "id": "", "user": "root@pam", "starttime": at, "endtime": at + 60, "status": status}

    def answer(self, path: str) -> tuple[int, bytes]:
        if self.garbage:
            return 200, b"<html>proxy error</html>"
        path, _, query = path.removeprefix("/api2/json").partition("?")
        parts, data = path.strip("/").split("/"), None
        if path == "/access/permissions":
            data = self.rights
        elif path == "/version":
            data = {"version": self.version, "release": self.version.rsplit(".", 1)[0], "repoid": "0123abcd"}
        elif path == "/cluster/resources":
            data = self.resources()
        elif parts[0] == "nodes" and parts[2:] == ["status"]:
            data = {"uptime": self.uptime, "cpu": 0.0731, "wait": 0.001, "loadavg": ["0.42", "0.51", "0.48"], "pveversion": f"pve-manager/{self.version}/0123abcd",
                    "memory": {"used": 21e9, "total": 33.5e9, "free": 12.5e9}, "rootfs": {"used": self.root_used, "avail": 100e9 - self.root_used, "free": 105e9 - self.root_used, "total": 100e9},
                    "cpuinfo": {"cpus": 12, "model": "Example CPU"}}
        elif parts[0] == "nodes" and parts[2:] == ["disks", "list"]:
            data = [{"devpath": "/dev/nvme0n1", "model": "Example SSD 1TB", "health": self.health, "wearout": self.wearout, "type": "nvme", "size": 1000204886016, "serial": "SECRET123"},
                    {"devpath": "/dev/sdb", "model": "USB stick", "health": "UNKNOWN", "wearout": "N/A", "type": "usb", "size": 32e9}]
        elif parts[0] == "nodes" and parts[2:] == ["tasks"]:
            kind = dict(p.split("=") for p in query.split("&")).get("typefilter")
            data = sorted((t for t in self.tasks if t["type"] == kind), key=lambda t: -t["starttime"])
        elif parts[0] == "nodes" and parts[-1] == "config":
            data = {"name": "x", **({"onboot": 1} if self.onboot.get(int(parts[3])) else {})}
        return (200, json.dumps({"data": data}).encode()) if data is not None else (501, b'{"data":null}')

    def resources(self) -> list[dict]:
        found = []
        for n in self.nodes:
            found.append({"id": f"node/{n}", "type": "node", "node": n, "status": "offline" if n in self.offline else "online", "maxcpu": 12, "cpu": 0.07, "uptime": self.uptime})
            found.append({"id": f"storage/{n}/local", "type": "storage", "storage": "local", "node": n, "status": "available", "plugintype": "dir", "disk": self.root_used, "maxdisk": 100e9, "shared": 0})
            found.append({"id": f"storage/{n}/local-lvm", "type": "storage", "storage": "local-lvm", "node": n, "status": "available", "plugintype": "lvmthin", "disk": 350e9, "maxdisk": 850e9, "shared": 0})
        names = {101: "debian-apps", 102: "homeassistant", 200: "windows-test"}
        for vmid, status in self.vm.items():
            up = status == "running"
            found.append({"id": f"qemu/{vmid}", "type": "qemu", "vmid": vmid, "name": names.get(vmid, f"vm{vmid}"), "node": self.nodes[0], "status": status, "template": 0,
                          "cpu": 0.12 if up else 0, "maxcpu": 4, "mem": 5.1e9 if up else 0, "maxmem": 8.6e9, "disk": 0, "maxdisk": 64e9, "uptime": 39 * DAY if up else 0})
        found.append({"id": "qemu/9000", "type": "qemu", "vmid": 9000, "name": "template", "node": self.nodes[0], "status": "stopped", "template": 1})
        return found

    def new_certificate(self, folder) -> None:
        self.context.load_cert_chain(certificate(folder)[1])

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Ups:
    """upsd: one line in, some lines out."""

    def __init__(self):
        self.vars = {"battery.charge": "100", "battery.runtime": "2400", "ups.load": "14", "ups.model": "Example 700", "ups.status": "OL"}
        self.asked, fake = [], self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                for raw in self.rfile:
                    line = raw.decode().strip()
                    fake.asked.append(line)
                    if line != "LIST VAR home":
                        self.wfile.write(b"ERR UNKNOWN-UPS\n" if line.startswith("LIST VAR") else b"ERR UNKNOWN-COMMAND\n")
                        continue
                    words = [f'VAR home {k} "{v}"' for k, v in fake.vars.items()]
                    self.wfile.write("\n".join(["BEGIN LIST VAR home", *words, "END LIST VAR home", ""]).encode())
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Dns:
    """Answers for the names it knows, says "no such name" for others, or stays silent."""

    def __init__(self, names: dict[str, list[str]]):
        self.names, self.silent = names, False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                data, who = self.sock.recvfrom(2048)
            except OSError:
                return
            if self.silent:
                continue
            at, labels = 12, []
            while data[at]:
                labels.append(data[at + 1:at + 1 + data[at]].decode())
                at += data[at] + 1
            question, kind = data[12:at + 5], struct.unpack("!H", data[at + 1:at + 3])[0]
            name = ".".join(labels)
            found = [ip for ip in self.names.get(name, []) if (":" in ip) == (kind == 28)]
            code = 0 if name in self.names else 3
            reply = data[:2] + struct.pack("!HHHHH", 0x8180 | code, 1, len(found), 0, 0) + question
            for ip in found:
                raw = socket.inet_pton(socket.AF_INET6 if ":" in ip else socket.AF_INET, ip)
                reply += b"\xc0\x0c" + struct.pack("!HHIH", kind, 1, 60, len(raw)) + raw
            self.sock.sendto(reply, who)

    def stop(self):
        self.sock.close()


EXPORTER = """# HELP node_boot_time_seconds Node boot time, in unixtime.
# TYPE node_boot_time_seconds gauge
node_boot_time_seconds 1.7e+09
node_cpu_seconds_total{cpu="0",mode="idle"} %(idle)s
node_cpu_seconds_total{cpu="0",mode="iowait"} 10
node_cpu_seconds_total{cpu="0",mode="system"} 40
node_cpu_seconds_total{cpu="0",mode="user"} %(user)s
node_filesystem_avail_bytes{device="/dev/sda1",fstype="ext4",mountpoint="/"} 4e+10
node_filesystem_avail_bytes{device="tmpfs",fstype="tmpfs",mountpoint="/run"} 4e+08
node_filesystem_free_bytes{device="/dev/sda1",fstype="ext4",mountpoint="/"} 4.5e+10
node_filesystem_size_bytes{device="/dev/sda1",fstype="ext4",mountpoint="/"} 1e+11
node_filesystem_size_bytes{device="tmpfs",fstype="tmpfs",mountpoint="/run"} 4e+08
node_hwmon_temp_celsius{chip="platform_coretemp_0",sensor="temp1"} 51
node_memory_MemAvailable_bytes 6e+09
node_memory_MemTotal_bytes 8e+09
node_uname_info{machine="x86_64",nodename="box",release="6.12.0-amd64",sysname="Linux"} 1
"""
