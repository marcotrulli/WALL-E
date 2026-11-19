"""Collegamento "seriale" a righe: vero (UART/USB con pyserial) o simulato (TCP locale).

    open_link("tcp://127.0.0.1:7001")              # ESP32 simulato
    open_link("serial:///dev/serial0?baud=115200") # ESP32 vero sulla UART del Pi
    open_link("serial:///dev/ttyUSB0?baud=115200") # scheda stampante vera via USB (FT232RQ)

Cosi' Loco e Rx non sanno se i motori ci sono davvero: basta cambiare l'indirizzo in config/robot.json.
"""
import socket
import threading
import time
from urllib.parse import parse_qs, urlparse


class Link:
    def __init__(self, url):
        self.url = url
        self._wlock = threading.Lock()

    def write_line(self, line):
        raise NotImplementedError

    def read_line(self, timeout=None):
        """Una riga senza a capo; '' se scade il timeout; None se il collegamento e' caduto."""
        raise NotImplementedError

    def close(self):
        pass


class TcpLink(Link):
    def __init__(self, url):
        super().__init__(url)
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=3)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._buf = b""

    def write_line(self, line):
        with self._wlock:
            self.sock.sendall(line.encode("ascii") + b"\n")

    def read_line(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        while b"\n" not in self._buf:
            left = None if end is None else end - time.monotonic()
            if left is not None and left <= 0:
                return ""
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                return ""
            except OSError:
                return None
            if not chunk:
                return None
            self._buf += chunk
        line, _, self._buf = self._buf.partition(b"\n")
        return line.decode("ascii", "replace").strip("\r")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class SerialLink(Link):
    def __init__(self, url):
        super().__init__(url)
        import serial  # pyserial: c'e' gia' sul Pi
        u = urlparse(url)
        baud = int(parse_qs(u.query).get("baud", ["115200"])[0])
        # write_timeout: una scheda che smette di leggere (USB bloccata) non deve bloccare per sempre chi scrive (heartbeat, STOP)
        self.ser = serial.Serial(u.path, baud, timeout=0.1, write_timeout=0.5)

    def write_line(self, line):
        with self._wlock:
            self.ser.write(line.encode("ascii") + b"\n")

    def read_line(self, timeout=None):
        self.ser.timeout = timeout
        try:
            raw = self.ser.readline()
        except Exception:
            return None
        return raw.decode("ascii", "replace").strip("\r\n")

    def close(self):
        self.ser.close()


class TcpListenLink(TcpLink):
    """Come TcpLink ma al contrario: QUESTA parte ascolta e il dispositivo (simulato) si collega.
    Serve quando il Pi non puo' raggiungere il PC (firewall di Windows): il simulatore sul PC esce verso il Pi."""
    _servers = {}

    def __init__(self, url):
        Link.__init__(self, url)
        u = urlparse(url)
        key = (u.hostname, u.port)
        srv = self._servers.get(key)
        if srv is None:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(key)
            srv.listen(1)
            self._servers[key] = srv
        srv.settimeout(1.0)
        try:
            self.sock, _ = srv.accept()
        except socket.timeout:
            raise OSError(f"nessun dispositivo collegato su {u.hostname}:{u.port}")
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._buf = b""


def open_link(url):
    scheme = urlparse(url).scheme
    if scheme == "tcp":
        return TcpLink(url)
    if scheme == "tcplisten":
        return TcpListenLink(url)
    if scheme == "serial":
        return SerialLink(url)
    raise ValueError(f"indirizzo non supportato: {url}")


class LineClient:
    """Lato dispositivo simulato che si collega LUI al Raspberry (per "tcplisten" sul Pi). Stessa interfaccia di LineServer."""

    def __init__(self, host, port):
        self.addr = (host, port)
        self.conn = None
        self._buf = b""
        self._wlock = threading.Lock()

    def accept(self):
        while True:
            try:
                self.conn = socket.create_connection(self.addr, timeout=3)
                self.conn.settimeout(None)
                self.conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self._buf = b""
                return self.addr
            except OSError:
                time.sleep(1.0)

    connected = lambda self: self.conn is not None   # noqa: E731

    def write_line(self, line):
        return LineServer.write_line(self, line)

    def read_line(self):
        return LineServer.read_line(self)

    def drop(self):
        return LineServer.drop(self)


class LineServer:
    """Lato dispositivo simulato: accetta UN client TCP alla volta e scambia righe."""

    def __init__(self, port, host="127.0.0.1"):
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((host, port))
        self.srv.listen(1)
        self.conn = None
        self._buf = b""
        self._wlock = threading.Lock()

    def accept(self):
        self.conn, addr = self.srv.accept()
        self.conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._buf = b""
        return addr

    def connected(self):
        return self.conn is not None

    def write_line(self, line):
        c = self.conn
        if not c:
            return False
        try:
            with self._wlock:
                c.sendall(line.encode("ascii", "replace") + b"\n")
            return True
        except OSError:
            self.drop()
            return False

    def read_line(self):
        while b"\n" not in self._buf:
            try:
                chunk = self.conn.recv(4096)
            except (OSError, AttributeError):
                chunk = b""
            if not chunk:
                self.drop()
                return None
            self._buf += chunk
        line, _, self._buf = self._buf.partition(b"\n")
        return line.decode("ascii", "replace").strip("\r")

    def drop(self):
        c, self.conn = self.conn, None
        if c:
            try:
                c.close()
            except OSError:
                pass
