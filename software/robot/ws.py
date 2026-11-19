"""WebSocket minimale (RFC 6455) con la sola libreria standard: server e client, solo messaggi di testo.

Serve al collegamento PC <-> Raspberry senza installare librerie sul Pi 3A+.
Uso:
    conn = connect("ws://127.0.0.1:8765/")        # client (PC)
    conn.send("ciao"); testo = conn.recv()        # recv() -> str, oppure None se chiuso

    serve("0.0.0.0", 8765, handler)               # server (Pi): handler(conn) in un thread per client
"""
import base64
import hashlib
import os
import socket
import struct
import sys
import threading
from urllib.parse import urlparse

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WsClosed(Exception):
    pass


def _tara_socket(sock, secondi=3):
    """Un PC che sparisce senza chiudere (cavo staccato, Wi-Fi caduto, crash) non deve bloccare per sempre chi gli scrive ne' restare
    "collegato": keepalive TCP (se ne accorge in ~10 s) e tempo massimo per l'invio (un invio bloccato diventa un errore, non un blocco)."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if sys.platform.startswith("linux"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 5)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 2)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
            # struct timeval: su Raspbian 13 armhf time_t e' a 64 bit ("ll" = 8 byte -> EINVAL e il tempo massimo non veniva MAI applicato)
            for fmt in ("qq", "ll"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack(fmt, int(secondi), 0))
                    break
                except OSError:
                    continue
        elif sys.platform == "win32":
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 5000, 2000))
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("I", int(secondi * 1000)))
    except (OSError, AttributeError, ValueError):
        pass                                           # opzioni non disponibili su questo sistema: si va avanti senza


class WsConn:
    def __init__(self, sock, client_side, peer=""):
        self.sock = sock
        self.client_side = client_side      # il client maschera i frame, il server no
        self.peer = peer
        self._send_lock = threading.Lock()
        self.closed = False

    # ---- basso livello
    def _read_exact(self, n):
        buf = bytearray()                    # (b"" + chunk ricopiava tutto a ogni pezzo: quadratico su messaggi grandi)
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise WsClosed()
            buf += chunk
        return bytes(buf)

    def _send_frame(self, opcode, payload=b""):
        head = bytes([0x80 | opcode])
        mask_bit = 0x80 if self.client_side else 0
        n = len(payload)
        if n < 126:
            head += bytes([mask_bit | n])
        elif n < 65536:
            head += bytes([mask_bit | 126]) + struct.pack(">H", n)
        else:
            head += bytes([mask_bit | 127]) + struct.pack(">Q", n)
        if self.client_side:
            key = os.urandom(4)
            payload = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
            head += key
        with self._send_lock:
            self.sock.sendall(head + payload)

    def _recv_frame(self):
        b1, b2 = self._read_exact(2)
        fin, opcode = b1 & 0x80, b1 & 0x0F
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read_exact(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read_exact(8))[0]
        if n > 4 * 1024 * 1024:
            raise WsClosed()                 # messaggio assurdo: chiudo
        key = self._read_exact(4) if b2 & 0x80 else None
        data = self._read_exact(n)
        if key:
            data = bytes(b ^ key[i % 4] for i, b in enumerate(data))
        return bool(fin), opcode, data

    # ---- alto livello
    def send(self, text):
        if self.closed:
            raise WsClosed()
        try:
            self._send_frame(0x1, text.encode("utf-8"))
        except OSError:
            self.closed = True
            raise WsClosed()

    def recv(self, max_bytes=4 * 1024 * 1024):
        """Prossimo messaggio di testo, oppure None se la connessione e' chiusa (anche se supera max_bytes IN TOTALE,
        sommando i frammenti: prima ogni frammento era limitato, ma i frammenti no)."""
        parts = []
        totale = 0
        try:
            while True:
                fin, op, data = self._recv_frame()
                if op == 0x8:                    # close
                    try:
                        self._send_frame(0x8, data[:2])
                    except OSError:
                        pass
                    raise WsClosed()
                if op == 0x9:                    # ping -> pong
                    self._send_frame(0xA, data)
                    continue
                if op == 0xA:                    # pong
                    continue
                if op in (0x1, 0x2, 0x0):
                    totale += len(data)
                    if totale > max_bytes:
                        raise WsClosed()
                    parts.append(data)
                    if fin:
                        return b"".join(parts).decode("utf-8", "replace")
        except (WsClosed, OSError, ValueError):
            self.close()
            return None

    def settimeout(self, t):
        self.sock.settimeout(t)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self._send_frame(0x8, struct.pack(">H", 1000))
        except OSError:
            pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)       # sveglia chi e' fermo in recv() su un altro thread
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _accept_key(key):
    return base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()


def _read_http_head(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(1024)
        if not chunk or len(data) > 16384:
            raise WsClosed()
        data += chunk
    head = data.split(b"\r\n\r\n", 1)[0].decode("latin-1")
    lines = head.split("\r\n")
    headers = {}
    for ln in lines[1:]:
        k, _, v = ln.partition(":")
        headers[k.strip().lower()] = v.strip()
    return lines[0], headers


def connect(url, timeout=5.0):
    u = urlparse(url)
    host, port = u.hostname, u.port or 80
    sock = socket.create_connection((host, port), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET {u.path or '/'} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
    sock.sendall(req.encode())
    status, headers = _read_http_head(sock)
    if " 101 " not in status + " " or headers.get("sec-websocket-accept") != _accept_key(key):
        sock.close()
        raise ConnectionError(f"handshake WebSocket fallito: {status}")
    sock.settimeout(None)
    _tara_socket(sock)
    return WsConn(sock, client_side=True, peer=f"{host}:{port}")


def serve(host, port, handler, stop_event=None):
    """Server bloccante: per ogni client fa l'handshake e chiama handler(conn) in un thread."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(4)
    srv.settimeout(0.5)
    try:
        while not (stop_event and stop_event.is_set()):
            try:
                sock, addr = srv.accept()
            except socket.timeout:
                continue
            threading.Thread(target=_handshake_and_run, args=(sock, addr, handler), daemon=True).start()
    finally:
        srv.close()


def _handshake_and_run(sock, addr, handler):
    try:
        sock.settimeout(5)
        _, headers = _read_http_head(sock)
        key = headers.get("sec-websocket-key")
        if headers.get("upgrade", "").lower() != "websocket" or not key:
            sock.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            sock.close()
            return
        sock.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {_accept_key(key)}\r\n\r\n").encode())
        sock.settimeout(None)
        _tara_socket(sock)
    except (OSError, WsClosed):
        sock.close()
        return
    conn = WsConn(sock, client_side=False, peer=f"{addr[0]}:{addr[1]}")
    try:
        handler(conn)
    finally:
        conn.close()
