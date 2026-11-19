"""Base dei dispositivi simulati: server a righe, heartbeat, watchdog, Q gia' visti, console comandi, rumore."""
import os
import random
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import walle_proto as P  # noqa: E402
from common import load_config, make_log  # noqa: E402
from link import LineClient, LineServer  # noqa: E402


class SimDevice:
    NAME = "dispositivo"
    WATCHDOG_S = 1.5          # se il Pi tace per piu' di cosi' -> STOP
    COLOR = ""

    def __init__(self, port):
        self.cfg = load_config()
        self.log = make_log(self.NAME, self.COLOR)
        # --collega IP: si collega LUI al Raspberry (che ascolta con "tcplisten"): passa il firewall di Windows.
        # --rete: accetta il Raspberry dalla rete locale.  Nessuna delle due: solo da questo PC.
        if "--collega" in sys.argv:
            self.host = sys.argv[sys.argv.index("--collega") + 1]
            self.server = LineClient(self.host, port)
        else:
            self.host = "0.0.0.0" if "--rete" in sys.argv else "127.0.0.1"
            self.server = LineServer(port, self.host)
        self.port = port
        self.lock = threading.RLock()
        self.last_rx = time.monotonic()
        self.watch_from = float("inf")
        self.watchdog_fired = False
        self.recent_q = {}            # Q -> risposta gia' data (comandi ripetuti = non rieseguiti)
        self.noise = 0.0              # probabilita' di rovinare una riga in uscita (prova dell'SFS)
        self.hb_n = 0
        self.discarded = 0
        self.verbose = False

    # ---------------------------------------------------------------- uscita
    def send(self, line):
        if self.noise and random.random() < self.noise and len(line) > 6:
            i = random.randrange(0, len(line) - 3)
            line = line[:i] + random.choice("0123456789xyz") + line[i + 1:]
        if self.verbose:
            self.log("->", line)
        self.server.write_line(line)

    def reply(self, q, line):
        self.recent_q[q] = line
        if len(self.recent_q) > 128:
            self.recent_q.pop(next(iter(self.recent_q)))
        self.send(line)

    # ---------------------------------------------------------------- da implementare
    def handle_cmd(self, line, q):
        """Ritorna la risposta (ACK/ERR) da mandare, dopo aver eseguito."""
        raise NotImplementedError

    def tick(self, dt):
        pass

    def stop_all(self, reason):
        raise NotImplementedError

    def console(self, words):
        return False

    def help_text(self):
        return ""

    def status_text(self):
        return ""

    # ---------------------------------------------------------------- ingresso
    def on_line(self, raw):
        self.last_rx = time.monotonic()
        self.watchdog_fired = False
        try:
            line = P.decode(raw)
        except P.ProtoError as ex:
            self.discarded += 1
            self.log(f"SCARTATA ({ex}): {raw}")
            return
        if self.verbose:
            self.log("<-", raw)
        if line.kind == "HB":
            return
        if line.kind != "CMD":
            return
        q = line.get("Q")
        if q is None or not q.isdigit():
            self.discarded += 1
            self.log("SCARTATA (manca Q):", raw)
            return
        if q in self.recent_q:                # ripetizione dello stesso comando: confermo, non rieseguo
            self.send(self.recent_q[q])
            return
        with self.lock:
            try:
                resp = self.handle_cmd(line, q)
            except Exception as ex:          # non deve mai cadere il firmware
                self.log("errore comando:", ex)
                resp = P.err(q, "ERRORE_INTERNO")
        if resp:
            self.reply(q, resp)

    # ---------------------------------------------------------------- thread
    def _physics(self):
        last = time.monotonic()
        while True:
            time.sleep(0.02)
            now = time.monotonic()
            with self.lock:
                if (self.server.connected() and not self.watchdog_fired
                        and now - max(self.last_rx, self.watch_from) > self.WATCHDOG_S):
                    self.watchdog_fired = True
                    self.stop_all("WATCHDOG")
                    self.log("WATCHDOG: il Pi tace da", round(now - self.last_rx, 1), "s -> STOP")
                    self.send(P.evt("WATCHDOG"))
                self.tick(now - last)
            last = now

    def _heartbeat(self):
        while True:
            time.sleep(1.0)
            if self.server.connected():
                self.hb_n += 1
                self.send(P.hb(self.hb_n))

    def _control_port(self):
        """Stessi comandi della console, ma da TCP (porta+100): utile per provare i guasti da script."""
        import socket
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", self.port + 100))
        srv.listen(2)
        while True:
            c, _ = srv.accept()
            for raw in c.makefile("r", encoding="utf-8"):
                self._console_line(raw)
            c.close()

    def _console(self):
        self.log("comandi:", self.help_text(), "| rumore [0-1] | verbose | stato | aiuto")
        for raw in sys.stdin:
            self._console_line(raw)

    def _console_line(self, raw):
        w = raw.strip().split()
        if not w:
            return
        if True:
            with self.lock:
                if w[0] == "rumore":
                    self.noise = float(w[1]) if len(w) > 1 else (0.0 if self.noise else 0.1)
                    self.log(f"rumore sulle righe in uscita: {self.noise:.0%}")
                elif w[0] == "verbose":
                    self.verbose = not self.verbose
                    self.log("verbose", self.verbose)
                elif w[0] == "stato":
                    print(self.status_text(), flush=True)
                elif w[0] == "aiuto":
                    self.log(self.help_text())
                elif not self.console(w):
                    self.log("comando sconosciuto. Scrivi: aiuto")

    def run(self):
        for fn in (self._physics, self._heartbeat, self._control_port):
            threading.Thread(target=fn, daemon=True).start()
        if sys.stdin and sys.stdin.isatty():
            threading.Thread(target=self._console, daemon=True).start()
        self.log(f"in attesa del Raspberry su tcp://{self.host}:{self.port}")
        while True:
            self.watch_from = float("inf")            # niente watchdog finche' non c'e' un collegamento nuovo
            addr = self.server.accept()
            self.watch_from = time.monotonic()
            self.recent_q.clear()                     # sessione nuova: i Q vecchi non contano piu'
            self.log("collegato:", addr)
            self.last_rx = time.monotonic()
            self.watchdog_fired = False
            while True:
                raw = self.server.read_line()
                if raw is None:
                    break
                if raw:
                    self.on_line(raw)
            self.log("collegamento perso -> STOP")
            with self.lock:
                self.stop_all("SCOLLEGATO")
