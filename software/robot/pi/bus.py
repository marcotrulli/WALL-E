"""Bus locale tra i processi del Raspberry (programma principale + sottoprogrammi).

Il programma principale fa da "centralino" (Broker) su 127.0.0.1:<porta>. Ogni sottoprogramma si collega,
dice il suo nome e a quali argomenti (topic) e' interessato, poi pubblica e riceve messaggi JSON di una riga:

    {"op":"hello","nome":"rx","sub":["dev.rx","pc.out"]}
    {"op":"pub","topic":"dev.evt","da":"rx","ts":1763373000123,"dati":{...}}

Sottoscrizioni:  "dev.evt" (esatto) | "dev.*" (tutto cio' che inizia con "dev.") | "*" (tutto, per Debug).
Leggero (solo libreria standard, pochi KB di RAM per processo) e facile da sostituire: tutto passa da qui.
"""
import collections
import json
import socket
import threading
import time

CODA_MAX = 2000            # messaggi in attesa per ricevente (circa 10 s di telemetria): oltre si perdono i piu' vecchi


def _match(sub, topic):
    return sub == "*" or sub == topic or (sub.endswith(".*") and topic.startswith(sub[:-1]))


class Broker:
    def __init__(self, port, log=print):
        self.port = port
        self.log = log
        self.clients = {}          # sock -> {"nome":..., "sub":[...], "lock":Lock}
        self.lock = threading.Lock()

    def serve_forever(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", self.port))
        srv.listen(16)
        while True:
            sock, _ = srv.accept()
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self._client, args=(sock,), daemon=True).start()

    def _client(self, sock):
        f = sock.makefile("r", encoding="utf-8", newline="\n")
        info = None
        try:
            for raw in f:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if msg.get("op") == "hello":
                    if info is None:
                        info = {"nome": msg.get("nome", "?"), "sub": list(msg.get("sub", [])), "coda": collections.deque(),
                                "evento": threading.Event(), "persi": 0, "chiuso": False}
                        threading.Thread(target=self._writer, args=(sock, info), daemon=True).start()
                    else:
                        info["sub"] = list(msg.get("sub", []))
                    with self.lock:
                        self.clients[sock] = info
                elif msg.get("op") == "pub" and info:
                    self._route(msg, raw if raw.endswith("\n") else raw + "\n")
        except (OSError, ValueError):
            pass
        finally:
            with self.lock:
                self.clients.pop(sock, None)
            if info:
                info["chiuso"] = True
                info["evento"].set()
            try:
                sock.close()
            except OSError:
                pass

    def _route(self, msg, raw):
        # Prima si scriveva direttamente sul socket di ogni ricevente: un processo bloccato (es. la gui ferma) riempiva il suo socket e
        # bloccava CHI PUBBLICAVA, compreso lo STOP verso loco. Ora ogni ricevente ha la sua coda e il suo thread di scrittura: uno lento
        # perde i propri messaggi piu' vecchi, gli altri non se ne accorgono.
        topic = msg.get("topic", "")
        data = raw.encode("utf-8")
        with self.lock:
            targets = [c for c in self.clients.values() if any(_match(sub, topic) for sub in c["sub"])]
        for c in targets:
            q = c["coda"]
            if len(q) >= CODA_MAX:
                try:
                    q.popleft()
                except IndexError:           # svuotata nel frattempo dal thread di scrittura
                    pass
                c["persi"] += 1
                if c["persi"] in (1, 100) or c["persi"] % 1000 == 0:
                    self.log(f"bus: '{c['nome']}' non legge, persi {c['persi']} messaggi")
            q.append(data)
            c["evento"].set()

    def _writer(self, sock, info):
        q, ev = info["coda"], info["evento"]
        while not info["chiuso"]:
            ev.wait(1.0)
            ev.clear()
            while q and not info["chiuso"]:
                parti = []
                while q and len(parti) < 64:
                    try:
                        parti.append(q.popleft())
                    except IndexError:
                        break
                if not parti:
                    break
                try:
                    sock.sendall(b"".join(parti))
                except OSError:
                    info["chiuso"] = True
                    try:
                        sock.close()             # il thread di lettura se ne accorge e toglie il ricevente
                    except OSError:
                        pass
                    return


class BusClient:
    """Client del bus: pub(topic, dati) e una callback handler(topic, dati, da) per i messaggi ricevuti."""

    def __init__(self, nome, sub, port, handler=None, log=print, heartbeat=True):
        self.nome, self.sub, self.port = nome, list(sub), port
        self.handler = handler
        self.log = log
        self.sock = None
        self._wlock = threading.Lock()
        self._connected = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()
        if heartbeat:
            threading.Thread(target=self._heartbeat, daemon=True).start()
        self._connected.wait(10)

    def _loop(self):
        while True:
            try:
                s = socket.create_connection(("127.0.0.1", self.port), timeout=3)
                s.settimeout(None)
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.sock = s
                self._send({"op": "hello", "nome": self.nome, "sub": self.sub})
                self._connected.set()
                for raw in s.makefile("r", encoding="utf-8", newline="\n"):
                    try:
                        msg = json.loads(raw)
                    except ValueError:
                        continue
                    if self.handler:
                        try:
                            self.handler(msg.get("topic", ""), msg.get("dati") or {}, msg.get("da", ""))
                        except Exception as ex:
                            self.log(f"errore gestendo {msg.get('topic')}: {ex!r}")
            except OSError:
                pass
            self._connected.clear()
            self.sock = None
            time.sleep(0.5)

    def _send(self, obj):
        s = self.sock
        if not s:
            return False
        try:
            with self._wlock:
                s.sendall((json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
            return True
        except OSError:
            return False

    def pub(self, topic, dati=None):
        return self._send({"op": "pub", "topic": topic, "da": self.nome, "ts": int(time.time() * 1000), "dati": dati or {}})

    def _heartbeat(self):
        while True:
            time.sleep(1.0)
            self.pub("salute", {"nome": self.nome})
