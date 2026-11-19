"""Loco - locomozione: trasforma i comportamenti (animazioni a fotogrammi chiave) in comandi motore.

E' l'UNICO che scrive a ESP32 e scheda stampante. Le righe che arrivano dai dispositivi NON le legge:
le gira grezze a Rx (bus "dev.rx"), che controlla, scarta (SFS) e smista. Da Rx riceve indietro solo
quello che gli serve per andare avanti: "dev.ack" (ACK/ERR dei suoi Q) e "dev.evt" (ARRIVATO / FINITO).

Bus in ingresso:  "loco.esegui" {"comportamento": nome}   "loco.stop" {"motivo": ...}
Bus in uscita:    "dev.rx" righe grezze   "loco.stato" {comportamento, fase: inizio|fine|interrotto|errore}
                  "pc.out" evento LIMITE quando taglia un valore (limiti livello 1, l'ESP32 e' il livello 2)

Comandi generati (vedi walle_proto.py):
  pose con piu' servo dell'ESP32  -> CMD:MOVEG,Q:n,TIME:ms,smart_servo_3:45,servo_2:30   (arrivano tutti insieme)
  bracci asse X (scheda)          -> CMD:MOVE,Q:n,ID:braccio_stepper_destro,POS:mm,VEL:%
  cingoli                         -> CMD:RUN ... rinnovato ogni 200 ms (scade da solo dopo 500 ms), VEL:0 = ferma
                                     CMD:TURN,Q:n,DIR:DX,DEG:45,VEL:50  -> aspetta EVT:FINITO
  all'avvio                       -> CMD:LIMIT per ogni servo, CMD:HOME per i bracci, poi "riposo"
"""
import itertools
import os
import queue
import threading
import time

from common import load_config, make_log, motors_of
from link import open_link
from pi.bus import BusClient
import walle_proto as P

ACK_TIMEOUT = 0.4
RETRIES = 1
import re as _re
_RIGA_VALIDA = _re.compile(r"\*[0-9A-Fa-f]{2}$")
ATTESA_AVVIO_S = 4.0       # dopo l'apertura, quanto si tace con un dispositivo che non ha ancora parlato (bootloader della scheda)


class Cancelled(Exception):
    pass


class Device:
    """Una porta verso un dispositivo (vera o simulata) con riconnessione automatica."""

    def __init__(self, name, url, loco):
        self.name, self.url, self.loco = name, url, loco
        self.link = None
        self.ready = threading.Event()
        self.rx_visto = threading.Event()        # arrivata almeno una riga dal dispositivo dopo l'ultima apertura
        self.aperto_t = 0.0                      # quando e' stato aperto il collegamento (monotonic)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        warned = False
        while True:
            try:
                self.link = open_link(self.url)
            except Exception as ex:
                if not warned:
                    self.loco.log(f"{self.name}: non raggiungibile ({self.url}): {ex}. Riprovo...")
                    warned = True
                time.sleep(1.0)
                continue
            warned = False
            self.loco.log(f"{self.name}: collegato ({self.url})")
            self.rx_visto.clear()
            self.aperto_t = time.monotonic()
            self.ready.set()
            self.loco.on_device_ready(self)
            ultimo = time.monotonic()
            while True:
                raw = self.link.read_line(timeout=1.0)
                if raw is None:
                    break
                if raw:
                    ultimo = time.monotonic()
                    # il rumore del reset (un byte zero o una riga senza checksum) NON conta: solo una riga che finisce con *CS valido
                    # (l'AVVIO o un HB della scheda). Con il rumore il Pi scriveva nella finestra del bootloader e lo bloccava.
                    if _RIGA_VALIDA.search(raw.strip()):
                        self.rx_visto.set()
                    self.loco.bus.pub("dev.rx", {"dev": self.name, "riga": raw})
                elif time.monotonic() - ultimo > 8.0:
                    # il dispositivo manda un battito ogni mezzo secondo: 8 s di silenzio = collegamento morto ma non chiuso
                    # (PC spento di colpo, cavo staccato). Lo richiudo e riapro, cosi' un nuovo collegamento viene accettato.
                    self.loco.log(f"{self.name}: nessun dato da 8 s, riapro il collegamento")
                    break
            self.ready.clear()
            self.loco.log(f"{self.name}: collegamento perso")
            try:
                self.link.close()
            except Exception:
                pass
            self.link = None
            time.sleep(0.5)

    def write(self, line):
        lk = self.link
        if not lk:
            return False
        # Aprire la seriale USB RESETTA la scheda e per ~1 s ascolta il bootloader: QUALUNQUE byte ricevuto in quel momento (anche un
        # heartbeat) lo blocca e l'applicazione non parte piu' (provato il 19/11 sulla GT2560). Non si scrive finche' il dispositivo non ha
        # parlato (il suo AVVIO o il primo HB); se tace per 4 s si scrive lo stesso (ESP32 e simulatori non hanno questo problema).
        if not self.rx_visto.is_set() and time.monotonic() - self.aperto_t < ATTESA_AVVIO_S:
            return False
        try:
            lk.write_line(line)
            return True
        except Exception:      # OSError, ma anche il TypeError di pyserial quando un altro thread chiude la porta mentre si scrive
            return False


class Loco:
    def __init__(self, cfg, log):
        self.cfg, self.log = cfg, log
        self.motors = cfg["motori"]
        self._fallito_t = {}
        self.esp_ids = set(motors_of(cfg, gruppo="esp32"))
        self.axis_ids = set(motors_of(cfg, tipo="stepper_asse"))
        self.track_ids = sorted(motors_of(cfg, tipo="cingolo"))
        self.cing = cfg.get("cingoli", {})
        # Q non riparte MAI da 1: se Loco si riavvia, l'ESP32 scambierebbe i nuovi comandi per ripetizioni
        # di quelli vecchi (li conferma senza eseguirli). Parto da un numero legato all'ora.
        self.q = itertools.count(int(time.time() * 10) % 9_000_000 + 1)
        self.pending = {}                    # q -> {"ev": Event, "ok": bool, "motivo": str}
        self.arrived = {}                    # q -> set(id) arrivati
        self.finished = set()                # q di TURN finiti
        self.ev_lock = threading.Lock()
        self.ev_cond = threading.Condition(self.ev_lock)
        self.jobs = queue.Queue()                    # (nome, istante) dei comportamenti da eseguire
        self.last_stop = 0.0                         # istante dell'ultimo STOP: i lavori richiesti PRIMA vengono scartati
        self.cancel = threading.Event()
        self.current = ""
        self.homed = False
        # guida continua dal pilota del PC (solo durante una missione)
        self.mission = False
        self.drive = (0.0, 0.0, 0.0)                 # (sx, dx, istante) ultimo comando "guida"
        self.drive_sent = {}                         # cingolo -> (vel con segno, istante invio)
        self.manual_gen = 0                          # numero del movimento manuale di un cingolo in corso (STOP o uno nuovo lo invalidano)
        self.vmax_drive = self.cing.get("vel_max_guida", 60)
        self.drive_timeout = self.cing.get("guida_scadenza_ms", 500) / 1000
        self.bus = BusClient("loco", ["dev.ack", "dev.evt", "loco.esegui", "loco.stop", "pc.cmd"], cfg["bus"]["porta"],
                             self.on_bus, log=log)
        threading.Thread(target=self._drive_loop, daemon=True).start()
        vero = os.environ.get("WALLE_VERO") == "1"
        self.devs = {name: Device(name, d["url_vero"] if vero else d["url"], self) for name, d in cfg["dispositivi"].items()}
        threading.Thread(target=self._heartbeat, daemon=True).start()
        threading.Thread(target=self._worker, daemon=True).start()

    # ---------------------------------------------------------------- bus
    def on_bus(self, topic, d, da):
        if topic == "dev.ack":
            with self.ev_lock:
                p = self.pending.get(str(d.get("q")))
                if p:
                    p["ok"], p["motivo"] = d.get("ok"), d.get("motivo", "")
                    p["ev"].set()
        elif topic == "dev.evt":
            q = str(d.get("q", ""))
            with self.ev_cond:
                if d.get("evt") == "ARRIVATO" and q:
                    self.arrived.setdefault(q, set()).add(d.get("id"))
                elif d.get("evt") == "FINITO" and q:
                    self.finished.add(q)
                self.ev_cond.notify_all()
        elif topic == "loco.esegui":
            name = d.get("comportamento")
            if name not in self.cfg["comportamenti"]:
                self.log("comportamento sconosciuto:", name)
                return
            self.cancel.set()                # il nuovo comportamento sostituisce quello in corso
            self.jobs.put((name, time.monotonic()))
        elif topic == "loco.stop":
            self.log("STOP:", d.get("motivo", ""))
            self.last_stop = time.monotonic()
            self.cancel.set()
            self.manual_gen += 1
            self.mission, self.drive = False, (0.0, 0.0, 0.0)
            threading.Thread(target=self.stop_devices, daemon=True).start()
        elif topic == "pc.cmd" and d.get("cmd") == "cingolo":
            if self.mission or self.driving():
                self.log("cingolo manuale ignorato: c'e' una missione (guida il pilota)")
            else:
                lim = lambda x: max(-self.vmax_drive, min(self.vmax_drive, float(x)))          # stesso limite della guida  # noqa: E731
                if isinstance(d.get("velocita"), dict):                  # piu' cingoli insieme, ognuno la sua velocita'
                    vels = {m: lim(v) for m, v in d["velocita"].items() if m in self.track_ids}
                else:
                    ids = self.track_ids if d.get("id") == "entrambi" else [d.get("id")]
                    vels = {m: lim(d.get("vel", 0)) for m in ids if m in self.track_ids}
                ms = max(100, min(4000, int(d.get("tempo_ms") or 1500)))
                if vels:
                    self.manual_gen += 1                        # sostituisce un movimento manuale in corso
                    threading.Thread(target=self._cingolo_manuale, args=(vels, ms, self.manual_gen), daemon=True).start()
        elif topic == "pc.cmd" and d.get("cmd") == "gira":
            if self.mission or self.driving():
                self.log("curva manuale ignorata: c'e' una missione (guida il pilota)")
            else:
                vel = max(5, min(self.vmax_drive, int(d.get("vel") or 40)))        # stesso limite della guida
                gradi = max(1, min(720, int(d.get("gradi") or 90)))
                self.cfg["comportamenti"]["__gira"] = {
                    "descrizione": "curva sul posto dal PC",
                    "fotogrammi": [{"durata_ms": 100, "pose": {}, "cingoli": {"tipo": "turn", "dir": d.get("dir"),
                                                                              "gradi": gradi, "vel": vel}}]}
                self.cancel.set()
                self.jobs.put(("__gira", time.monotonic()))
        elif topic == "pc.cmd" and d.get("cmd") == "muovi":
            pose = {}
            for k, v in (d.get("pose") or {}).items():
                if k in self.motors and not k.startswith("cingolo_"):
                    try:
                        pose[k] = float(v)
                    except (TypeError, ValueError):
                        self.log(f"muovi: valore non numerico per {k}: {v!r}, ignorato")
            if pose:
                self.cfg["comportamenti"]["__muovi"] = {
                    "descrizione": "movimento diretto dal PC",
                    "fotogrammi": [{"durata_ms": int(d.get("tempo_ms") or 700), "pose": pose}]}
                self.cancel.set()
                self.jobs.put(("__muovi", time.monotonic()))
        elif topic == "pc.cmd" and d.get("cmd") == "missione":
            self.mission = bool(d.get("attiva"))
            self.drive = (0.0, 0.0, 0.0)
            self.log(f"missione {'INIZIATA' if self.mission else 'finita'}: {d.get('nome', '')}")
        elif topic == "pc.cmd" and d.get("cmd") == "guida":
            if self.mission:                     # fuori missione la guida viene ignorata
                self.drive = (float(d.get("sx", 0)), float(d.get("dx", 0)), time.monotonic())
        elif topic == "pc.cmd" and d.get("cmd") == "stop":
            self.mission, self.drive = False, (0.0, 0.0, 0.0)

    # ---------------------------------------------------------------- invio con Q / ACK / ritrasmissione
    def send_cmd(self, dev, name, *extra, **kw):
        """Manda CMD con un Q nuovo e aspetta ACK. Se non arriva, ritrasmette UNA volta con lo stesso Q
        (il dispositivo non riesegue un Q gia' visto). Ritorna (ok, motivo, q)."""
        q = str(next(self.q))
        line = P.cmd(name, q, *extra, **kw)
        p = {"ev": threading.Event(), "ok": False, "motivo": "TIMEOUT"}
        with self.ev_lock:
            self.pending[q] = p
        try:
            for _ in range(1 + RETRIES):
                if not self.devs[dev].write(line):
                    return False, "SCOLLEGATO", q
                if p["ev"].wait(ACK_TIMEOUT):
                    return p["ok"], p["motivo"], q
            self.log(f"{dev}: nessun ACK per Q:{q} ({name})")
            return False, "TIMEOUT", q
        finally:
            with self.ev_lock:
                self.pending.pop(q, None)

    def _heartbeat(self):
        n = 0
        while True:
            time.sleep(0.5)
            n += 1
            try:
                for d in self.devs.values():
                    d.write(P.hb(n))
            except Exception as ex:
                self.log("heartbeat: errore", repr(ex))

    def on_device_ready(self, dev):
        threading.Thread(target=self._init_device, args=(dev.name,), daemon=True).start()

    def _init_device(self, name):
        time.sleep(0.2)
        # Aprire la seriale USB RESETTA la scheda (DTR): il suo avvio dura piu' di 1 s e i comandi mandati prima si perdono.
        # Si parte solo dopo la prima riga ricevuta (il suo AVVIO o il primo HB); dopo 5 s si prova lo stesso.
        d = self.devs.get(name)
        if d is not None and not d.rx_visto.wait(5.0):
            self.log(f"{name}: nessuna riga entro 5 s dall'apertura, provo lo stesso")
        if name == "esp32":                  # tabella limiti: la stessa sul Pi e sull'ESP32
            for mid in sorted(self.esp_ids):
                m = self.motors[mid]
                kw = {"ID": mid, "MIN": m["min"], "MAX": m["max"]}
                if m["tipo"] == "feetech":
                    kw.update(TEMP=m["temp_max"], I=m["corrente_max"])
                ok, why, _ = self.send_cmd("esp32", "LIMIT", **kw)
                if not ok:
                    self.log(f"LIMIT {mid} rifiutato: {why}")
            self.log("esp32: limiti inviati")
        elif name == "scheda":
            self.homed = False
            waits = []
            tutti_accettati = True
            for mid in sorted(self.axis_ids):
                ok, why, q = self.send_cmd("scheda", "HOME", ID=mid)
                if ok:
                    waits.append((q, mid))
                else:                              # un braccio che non conferma HOME NON e' azzerato (prima contava "tutti" gli altri)
                    tutti_accettati = False
                    self.log(f"scheda: HOME {mid} non accettato: {why}")
            self.log("scheda: azzeramento bracci avviato")
            end = time.monotonic() + 6.0
            with self.ev_cond:
                while any(mid not in self.arrived.get(q, set()) for q, mid in waits) and time.monotonic() < end:
                    self.ev_cond.wait(0.1)
                done = tutti_accettati and all(mid in self.arrived.get(q, set()) for q, mid in waits)
                for q, _ in waits:
                    self.arrived.pop(q, None)
            self.homed = done
            self._axis_pos.clear()
            self.log("scheda: bracci azzerati" if done else "scheda: azzeramento NON completato")
        d = self.devs.get(name)
        if d is not None and not d.rx_visto.is_set():
            self.log(f"{name}: non ha mai risposto, salto il riposo (si riprovera' quando risponde)")
            return
        self.jobs.put(("riposo", time.monotonic()))

    def stop_devices(self):
        for name, d in self.devs.items():
            if d.ready.is_set():
                ok, why, _ = self.send_cmd(name, "STOP")
                if not ok:
                    self.log(f"STOP a {name} non confermato: {why}")

    # ---------------------------------------------------------------- esecuzione comportamenti
    def _worker(self):
        """Esegue i comportamenti uno alla volta. Qualunque guaio (anche imprevisto) viene registrato e il ciclo CONTINUA: se questo
        thread morisse il robot resterebbe vivo ma sordo a ogni comando, e il programma principale non se ne accorgerebbe."""
        while True:
            name, t_rich = self.jobs.get()
            while not self.jobs.empty():     # tengo solo l'ultimo richiesto
                name, t_rich = self.jobs.get()
            if t_rich <= self.last_stop:     # richiesto prima dell'ultimo STOP: non si esegue (lo STOP vince sempre)
                self.log(f"{name}: annullato dallo STOP")
                continue
            self.cancel.clear()
            self.current = name
            loco_flag = False
            fase, why = "fine", ""
            try:
                frames = self.cfg["comportamenti"][name]["fotogrammi"]
                loco_flag = any("cingoli" in f for f in frames)
                self.bus.pub("loco.stato", {"comportamento": name, "fase": "inizio", "locomozione": loco_flag})
                self.log("esegue:", name)
                for frame in frames:
                    self.run_frame(frame)
            except Cancelled:
                fase = "interrotto"
                self._tracks_stop()
            except Exception as ex:                       # RuntimeError (non arrivati, rifiutato...) e qualunque altro errore
                fase, why = "errore", str(ex) if isinstance(ex, RuntimeError) else repr(ex)
                self.log(f"{name}: errore -> {why}")
                try:
                    self._tracks_stop()
                except Exception:
                    pass
                # lo stesso fallimento identico si segnala al PC al massimo ogni 60 s: ripeterlo ogni pochi secondi faceva reagire l'LLM
                # in continuo (occhi tristi + suono) e intasava i comandi vocali dietro le sue risposte
                chiave, ora = (name, why), time.monotonic()
                if ora - self._fallito_t.get(chiave, -1e9) > 60.0:
                    self._fallito_t[chiave] = ora
                    self.bus.pub("pc.out", {"t": "evt", "evt": "COMPORTAMENTO_FALLITO", "comportamento": name, "motivo": why})
            self.current = ""
            self.bus.pub("loco.stato", {"comportamento": name, "fase": fase, "motivo": why, "locomozione": loco_flag})

    def clamp(self, mid, v):
        m = self.motors[mid]
        v = float(v)                          # un valore testuale ("45") non deve far fallire il confronto
        c = max(m["min"], min(m["max"], v))
        if c != v:                            # limite livello 1: taglio e avviso (anche al PC)
            self.log(f"LIMITE {mid}: chiesto {v}, applico {c}")
            self.bus.pub("pc.out", {"t": "evt", "evt": "LIMITE", "id_motore": mid, "richiesto": v, "applicato": c, "dev": "pi"})
        return c

    def run_frame(self, f):
        if self.cancel.is_set():
            raise Cancelled()
        dur = max(50, int(f.get("durata_ms", 500)))
        t0 = time.monotonic()
        pose = f.get("pose") or {}
        if pose == "RIPOSO":
            pose = {mid: m["riposo"] for mid, m in self.motors.items() if "riposo" in m}
        pose = {mid: self.clamp(mid, v) for mid, v in pose.items() if mid in self.motors}
        wait = []                             # (q, insieme di ID che devono arrivare)

        esp = [(mid, v) for mid, v in pose.items() if mid in self.esp_ids]
        if esp:
            ok, why, q = self.send_cmd("esp32", "MOVEG", ("TIME", dur), *esp)
            if not ok:
                raise RuntimeError(f"esp32 MOVEG: {why}")
            wait.append((q, {mid for mid, _ in esp}))
        for mid, v in pose.items():
            if mid in self.axis_ids:
                if not self.homed:            # finche' non e' azzerata la scheda rifiuterebbe: salto i bracci
                    continue
                vel = max(5, min(100, round(100 * abs(v - self._axis_guess(mid)) / (dur / 1000 * self.motors[mid]["vel_max"]))))
                ok, why, q = self.send_cmd("scheda", "MOVE", ID=mid, POS=v, VEL=vel)
                if not ok:
                    raise RuntimeError(f"scheda MOVE {mid}: {why}")
                self._axis_pos[mid] = v
                wait.append((q, {mid}))

        c = f.get("cingoli")
        if c:
            self.run_tracks(c)

        # aspetto che tutti arrivino (o la durata minima del fotogramma)
        deadline = t0 + dur / 1000 + 2.0
        with self.ev_cond:
            while True:
                if self.cancel.is_set():
                    raise Cancelled()
                missing = [ids - self.arrived.get(q, set()) for q, ids in wait]
                if not any(missing) and time.monotonic() >= t0 + dur / 1000:
                    break
                if time.monotonic() > deadline:
                    lost = sorted(set().union(*missing))
                    raise RuntimeError(f"non arrivati in tempo: {', '.join(lost)}")
                self.ev_cond.wait(0.05)
            for q, _ in wait:
                self.arrived.pop(q, None)

    _axis_pos = {}

    def _axis_guess(self, mid):
        return self._axis_pos.get(mid, 0)

    # ---------------------------------------------------------------- guida continua (pilota del PC)
    def driving(self):
        return self.mission and time.monotonic() - self.drive[2] < self.drive_timeout

    def _drive_loop(self):
        """10 volte al secondo: trasforma l'ultima 'guida' in RUN per i due cingoli (rinnovati, scadono da soli).
        Se la guida smette di arrivare per piu' di guida_scadenza_ms, o la missione finisce: cingoli fermi."""
        renew = self.cing.get("run_rinnovo_ms", 200) / 1000
        tracks = {"cingolo_sinistro": 0, "cingolo_destro": 1}
        while True:
            time.sleep(0.1)
            try:
                self._drive_step(renew, tracks)
            except Exception as ex:
                self.log("guida: errore", repr(ex))

    def _drive_step(self, renew, tracks):
        if not self.devs.get("scheda") or not self.devs["scheda"].ready.is_set():
            return
        active = self.driving()
        now = time.monotonic()
        for mid, i in tracks.items():
            if mid not in self.track_ids:
                continue
            v = max(-self.vmax_drive, min(self.vmax_drive, self.drive[i])) if active else 0.0
            v = 0.0 if abs(v) < 3 else round(v)
            last_v, last_t = self.drive_sent.get(mid, (0.0, 0.0))
            if v == last_v and (v == 0 or now - last_t < renew):
                continue                     # niente di nuovo e RUN ancora valido
            ok, why, _ = self.send_cmd("scheda", "RUN", ID=mid, DIR="AVANTI" if v >= 0 else "INDIETRO", VEL=abs(v))
            if ok:
                self.drive_sent[mid] = (v, now)
        was = getattr(self, "_was_driving", False)
        if was != active:
            self._was_driving = active
            self.bus.pub("loco.stato", {"comportamento": "guida", "fase": "inizio" if active else "fine", "locomozione": True})

    def run_tracks(self, c):
        if self.driving():                      # il pilota sta guidando: i cingoli del comportamento non si usano
            self.log("cingoli del comportamento saltati: guida del pilota attiva")
            return
        if c["tipo"] == "run":
            end = time.monotonic() + c.get("durata_ms", 1000) / 1000
            renew = self.cing.get("run_rinnovo_ms", 200) / 1000
            while time.monotonic() < end:
                if self.cancel.is_set():
                    raise Cancelled()
                for mid in self.track_ids:
                    ok, why, _ = self.send_cmd("scheda", "RUN", ID=mid, DIR=c["dir"], VEL=c.get("vel", 50))
                    if not ok:
                        raise RuntimeError(f"scheda RUN {mid}: {why}")
                time.sleep(renew)
            self._tracks_stop()
        elif c["tipo"] == "turn":
            ok, why, q = self.send_cmd("scheda", "TURN", DIR=c["dir"], DEG=c["gradi"], VEL=c.get("vel", 50))
            if not ok:
                raise RuntimeError(f"scheda TURN: {why}")
            est = c["gradi"] / (self.cing.get("gradi_al_secondo_a_vel_100", 90) * c.get("vel", 50) / 100)
            deadline = time.monotonic() + est + 2.0
            with self.ev_cond:
                while q not in self.finished:
                    if self.cancel.is_set():
                        raise Cancelled()
                    if time.monotonic() > deadline:
                        raise RuntimeError("curva non finita in tempo")
                    self.ev_cond.wait(0.05)
                self.finished.discard(q)

    def _cingolo_manuale(self, vels, ms, gen):
        """Comando 'cingolo' del PC: uno o due cingoli (ognuno la sua velocita' con segno) per un tempo breve, poi fermi
        (anche con STOP). vels = {cingolo: velocita' -100..100}."""
        renew = self.cing.get("run_rinnovo_ms", 200) / 1000
        end = time.monotonic() + ms / 1000
        self.log("cingoli " + ", ".join(f"{m}: {'AVANTI' if v >= 0 else 'INDIETRO'} {abs(round(v))}" for m, v in vels.items()) + f" per {ms} ms")
        try:
            while time.monotonic() < end and gen == self.manual_gen and not self.mission:
                for mid, v in vels.items():
                    ok, why, _ = self.send_cmd("scheda", "RUN", ID=mid, DIR="AVANTI" if v >= 0 else "INDIETRO", VEL=abs(round(v)))
                    if not ok:                            # prima il rifiuto della scheda spariva in silenzio
                        self.log(f"scheda: RUN {mid} NON accettato: {why}")
                        return
                time.sleep(renew)
        finally:
            if gen == self.manual_gen:                    # se e' stato sostituito o fermato, ci pensa chi l'ha fatto
                for mid in vels:
                    self.send_cmd("scheda", "RUN", ID=mid, DIR="AVANTI", VEL=0)

    def _tracks_stop(self):
        if self.devs["scheda"].ready.is_set():
            for mid in self.track_ids:
                self.send_cmd("scheda", "RUN", ID=mid, DIR="AVANTI", VEL=0)


def main():
    cfg = load_config()
    log = make_log("loco", "\033[34m")
    Loco(cfg, log)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
