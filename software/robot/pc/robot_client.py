"""Lato PC: client del robot (WebSocket + JSON verso il Pi). Manda comandi di alto livello e RICEVE
telemetria ed eventi, che poi diventano il "contesto" dato all'LLM (cosi' sa cosa e' successo davvero).

    r = RobotClient("ws://127.0.0.1:8765/", "walle-locale-cambiami", on_event=print)
    r.connect()                         # hello con chiave -> riceve il catalogo (stati, comportamenti, occhi, suoni)
    ok, err = r.esprimi(stato="curiosando", comportamento="curioso", occhi_sx="curiosi", occhi_dx="curiosi")
    r.context_text()                    # riassunto per l'LLM
"""
import collections
import json
import threading
import time

import walle_proto as P
import ws

QUIET_EVENTS = {"STATO"}            # eventi che non serve far vedere all'LLM uno per uno


class RobotClient:
    def __init__(self, url, chiave, on_event=None, log=print):
        self.url, self.chiave = url, chiave
        self.on_event = on_event
        self.log = log
        self.conn = None
        self.catalogo = None
        self.tel = {}
        self.events = collections.deque(maxlen=30)
        self.pending = {}
        self.lock = threading.Lock()
        self.last_rx = 0.0
        self.connected = threading.Event()

    # ---------------------------------------------------------------- collegamento
    def connect(self, timeout=5.0):
        c = ws.connect(self.url, timeout=timeout)
        try:
            c.send(P.jdump(P.envelope("hello", chiave=self.chiave)))
            c.settimeout(timeout)
            raw = c.recv()
            c.settimeout(None)
            d = json.loads(raw or "{}")
        except Exception:                      # WsClosed, risposta non JSON...: il socket va chiuso (ogni tentativo ne lasciava uno aperto)
            try:
                c.close()
            except Exception:
                pass
            raise
        if d.get("t") != "hello" or not d.get("ok"):
            c.close()
            raise ConnectionError(f"il robot ha rifiutato il collegamento: {d.get('errore', raw)}")
        self.conn, self.catalogo = c, d["catalogo"]
        self.last_rx = time.monotonic()
        self.connected.set()
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._heartbeat, args=(c,), daemon=True).start()
        return self.catalogo

    def keep_connected(self, on_reconnect=None, every=2.0):
        """Se il collegamento cade, riprova da solo ogni `every` secondi (il Pi nel frattempo ferma i motori)."""
        def loop():
            while True:
                time.sleep(every)
                if self.connected.is_set():
                    continue
                try:
                    self.connect(timeout=3)
                except Exception:
                    continue
                self.log("robot ricollegato")
                if on_reconnect:
                    try:
                        on_reconnect()
                    except Exception as ex:
                        self.log("errore on_reconnect:", ex)
        threading.Thread(target=loop, daemon=True).start()

    def _heartbeat(self, c):
        while self.conn is c and not c.closed:
            try:
                c.send(P.jdump(P.envelope("hb")))
            except (ws.WsClosed, OSError):
                break
            if time.monotonic() - self.last_rx > 6.0:
                # il Pi manda un battito al secondo e la telemetria 5 volte al secondo: niente da 6 s = collegamento morto ma non chiuso
                # (Wi-Fi caduto, Pi spento di colpo). Lo chiudo: cosi' `connected` si spegne e il riavvio automatico lavora.
                self.log("robot muto da 6 s: chiudo il collegamento e riprovo")
                c.close()
                break
            time.sleep(1.0)

    def _reader(self):
        c = self.conn
        while True:
            raw = c.recv()
            if raw is None:
                break
            self.last_rx = time.monotonic()
            try:
                d = P.jload(raw)
            except (ValueError, P.ProtoError):
                continue
            t = d["t"]
            if t == "ack":
                with self.lock:
                    p = self.pending.get(d.get("rif"))
                if p:
                    p["res"] = (d.get("ok", False), d.get("errore", ""))
                    p["ev"].set()
            elif t == "tel":
                self.tel = d
            elif t == "evt":
                d["_ricevuto"] = time.time()
                self.events.append(d)
                if self.on_event:
                    try:
                        self.on_event(d)
                    except Exception as ex:
                        self.log("errore on_event:", ex)
        self.connected.clear()
        self.log("collegamento col robot perso")

    def close(self):
        if self.conn:
            self.conn.close()

    # ---------------------------------------------------------------- comandi
    def send_cmd(self, cmd, timeout=2.0, **fields):
        if not self.connected.is_set():
            return False, "non collegato"
        msg = P.envelope("cmd", cmd=cmd, **{k: v for k, v in fields.items() if v is not None})
        p = {"ev": threading.Event(), "res": (False, "nessuna risposta")}
        with self.lock:
            self.pending[msg["id"]] = p
        try:
            self.conn.send(P.jdump(msg))
            p["ev"].wait(timeout)
            return p["res"]
        except (ws.WsClosed, OSError, AttributeError):
            return False, "collegamento chiuso"
        finally:
            with self.lock:
                self.pending.pop(msg["id"], None)

    def notify(self, cmd, **fields):
        """Manda senza aspettare la conferma (messaggi per il display: fase, chat, livello mic)."""
        if not self.connected.is_set():
            return False
        try:
            self.conn.send(P.jdump(P.envelope("cmd", cmd=cmd, **{k: v for k, v in fields.items() if v is not None})))
            return True
        except (ws.WsClosed, OSError, AttributeError):
            return False

    def show(self, fase=None, testo=None, chat=None, tipo="sys"):
        """Display del busto: fase del PC (ascolto, voce, trascrivo, penso, pausa, errore) e/o una riga di chat."""
        f = {}
        if fase:
            f["fase"], f["testo"] = fase, (testo or "")[:300]
        if chat:
            f["chat"], f["chat_tipo"] = chat[:300], tipo
        return self.notify("mostra", **f) if f else False

    def esprimi(self, **fields):
        return self.send_cmd("esprimi", **fields)

    def muovi(self, pose, tempo_ms=700):
        """Muove subito alcuni motori: pose = {id_motore: gradi (mm per gli assi)}."""
        return self.send_cmd("muovi", pose=pose, tempo_ms=tempo_ms)

    def cingolo(self, id, vel, tempo_ms=1500):
        """Un cingolo ('cingolo_destro', 'cingolo_sinistro') o 'entrambi' a velocita' -100..100 per un tempo breve (max 4 s)."""
        return self.send_cmd("cingolo", id=id, vel=vel, tempo_ms=tempo_ms)

    def cingoli(self, velocita, tempo_ms=1500):
        """Piu' cingoli insieme: velocita = {'cingolo_destro': 40, 'cingolo_sinistro': -40} (segno = senso). Max 4 s per volta."""
        return self.send_cmd("cingolo", velocita=velocita, tempo_ms=tempo_ms)

    def gira(self, dir, gradi, vel=40):
        """Curva sul posto: dir 'DX' o 'SX', gradi 1..720 (un cingolo avanti, l'altro indietro; angolo approssimato)."""
        return self.send_cmd("gira", dir=dir, gradi=gradi, vel=vel)

    def stop(self):
        try:                                   # ferma anche le funzioni a piu' passi (percorsi, gesti in sequenza) che stanno ancora dormendo
            from pc import funzioni
            funzioni.annulla_sequenze()
        except Exception:
            pass
        return self.send_cmd("stop")

    def salute(self):
        return self.send_cmd("salute")

    # ---------------------------------------------------------------- contesto per l'LLM
    def context_text(self, max_events=6):
        tel = self.tel or {}
        parts = [f"stato attuale: {tel.get('stato', '?')}"]
        if tel.get("comportamento"):
            parts.append(f"sta eseguendo: {tel['comportamento']}")
        guai = []
        for mid, s in (tel.get("dati") or {}).items():
            if s.get("stato") not in (None, "OK", "ARRIVATO", "MOVIMENTO", "FERMO", "AZZERATO", "AVANTI", "INDIETRO"):
                guai.append(f"{mid}={s['stato']}")
            elif s.get("temp") and s["temp"] >= 55:
                guai.append(f"{mid} caldo {s['temp']}C")
        if guai:
            parts.append("problemi motori: " + ", ".join(guai))
        muti = [d for d, v in (tel.get("dispositivi") or {}).items() if v != "ok"]
        if muti:
            parts.append("dispositivi non pronti: " + ", ".join(muti))
        recent = [e for e in self.events if e.get("evt") not in QUIET_EVENTS and time.time() - e["_ricevuto"] < 60]
        if recent:
            descr = []
            for e in list(recent)[-max_events:]:
                age = int(time.time() - e["_ricevuto"])
                extra = {k: v for k, v in e.items() if k not in ("v", "t", "ts", "id", "evt", "_ricevuto", "dev")}
                descr.append(f"{e['evt']} {json.dumps(extra, ensure_ascii=False)} ({age}s fa)")
            parts.append("eventi recenti: " + "; ".join(descr))
        return " | ".join(parts)
