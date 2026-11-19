"""Collegamento PC <-> Raspberry: server WebSocket con messaggi JSON (canale 1 del readme comunicazioni).

Per ora lo "ospita" Rx (config: "pc.ospite": "rx"). E' scritto per stare in piedi da solo: se un giorno
conviene separarlo, basta mettere "pc.ospite": "pc_link" e il programma principale lo avvia come processo
a se' (python -m pi.pc_link). Parla con gli altri SOLO tramite il bus:

    PC  --cmd-->  [controllo: lista fissa + valori ammessi]  --ack-->  PC
                  bus "pc.cmd"  -> Intera, State Manager, Debug
    bus "pc.out" (eventi, ack, salute)  -> PC
    bus "pc.tel" (riassunto 5 Hz da Rx) -> PC

Sicurezza: rete locale, chiave condivisa nel primo messaggio (hello), piu' PC insieme (app + assistente), solo comandi
della lista fissa con campi e valori controllati (SFS anche sui messaggi del PC). Heartbeat ~1 s: se il PC
sparisce -> bus "pc.perso" (Rx ferma i motori, State Manager va in standby).
"""
import hmac
import json
import math
import os
import threading
import time

from common import CONFIG_PATH, camere, load_config, make_log, sound_catalog
try:
    import occhi as occhi_mod                 # espressioni degli occhi (serve PIL); senza, "occhi_sync" viene rifiutato e il resto funziona
except Exception:                             # noqa: BLE001
    occhi_mod = None
from pi.bus import BusClient
import walle_proto as P
import ws


def _valida_occhi_sync(dati):
    """Le espressioni mandate dal PC: dizionario con al massimo 40 espressioni, ognuna valida, e non piu' di 700 KB in tutto."""
    if occhi_mod is None:
        return "questo Raspberry non ha PIL: gli occhi disegnati non sono disponibili"
    if not isinstance(dati, dict) or not isinstance(dati.get("espressioni"), list):
        return "dati deve essere {\"espressioni\": [...]}"
    if len(dati["espressioni"]) > 40:
        return "al massimo 40 espressioni"
    try:
        if len(json.dumps(dati)) > 700_000:
            return "le espressioni pesano troppo (max 700 KB)"
    except (TypeError, ValueError):
        return "dati non serializzabili"
    nomi = set()
    for e in dati["espressioni"]:
        p = occhi_mod.valida(e)
        if p:
            return f"espressione {e.get('nome') if isinstance(e, dict) else '?'} non valida: {p[0]}"
        if e["nome"].lower() in nomi:
            return f"nome ripetuto: {e['nome']}"
        nomi.add(e["nome"].lower())
    return None


def build_catalog(cfg):
    snd = sound_catalog(cfg)
    return {
        "stati": cfg["stati"],
        "comportamenti": {k: v.get("descrizione", "") for k, v in cfg["comportamenti"].items()},
        # comportamenti che NON usano i cingoli: li puo' fare anche mentre il pilota guida (testa, braccia, gesti)
        "comportamenti_fermi": [k for k, v in cfg["comportamenti"].items()
                                if not any("cingoli" in f for f in v.get("fotogrammi", []))],
        "occhi": cfg["occhi"],
        # motori che il PC puo' muovere a mano (non i cingoli): parte, giunto e limiti, per capire "braccio sx" ecc.
        "motori": {k: {"parte": m.get("parte", ""), "giunto": m.get("giunto", ""), "min": m.get("min"), "max": m.get("max"),
                       "riposo": m.get("riposo"), "vel_max": m.get("vel_max")} for k, m in cfg["motori"].items()
                       if not k.startswith("cingolo_")},
        "durate_ms": {k: sum(int(f.get("durata_ms", 0)) for f in v.get("fotogrammi", [])) for k, v in cfg["comportamenti"].items()},
        "cingoli": sorted(k for k in cfg["motori"] if k.startswith("cingolo_")),     # cingolo_destro, cingolo_sinistro: si guidano a velocita', non a posizione
        "suoni": snd["suoni"],
        "emozioni": snd["emozioni"],
        # le camere (in ordine: la prima e' quella di sempre): nome -> porta e tipo; l'app e l'assistente aprono http://<pi>:porta/stream
        "camere": {n: {"porta": c["porta"], "sorgente": c["sorgente"], "attiva": bool(c.get("attiva")), "descrizione": c.get("descrizione", ""),
                       "larghezza": c["larghezza"], "altezza": c["altezza"]} for n, c in camere(cfg).items()},
        "camera_porta": next(iter(camere(cfg).values()))["porta"],
    }


# comando -> campi ammessi (tutti opzionali salvo dove indicato)
COMMANDS = {
    "esprimi": {"stato", "comportamento", "occhi_sx", "occhi_dx", "suono", "emozione", "occhi_var"},     # occhi_var: {variabile: valore} delle espressioni disegnate
    "stop": set(),
    "muovi": {"pose", "tempo_ms"},                        # muove subito alcuni motori: pose {id_motore: gradi/mm}
    # un cingolo (o entrambi) a velocita' -100..100 per un tempo breve (max 4 s), poi si ferma da solo. Mai durante una missione.
    "cingolo": {"id", "vel", "tempo_ms", "velocita"},          # oppure "velocita": {cingolo: vel, ...} per i due insieme
    # curva sul posto di N gradi (la scheda calcola il tempo: un cingolo avanti, l'altro indietro). Mai durante una missione.
    "gira": {"dir", "gradi", "vel"},
    "salute": set(),
    "mostra": {"fase", "testo", "chat", "chat_tipo"},   # solo per il display: cosa fa il PC (ascolto, penso...) e la chat
    "mic": {"livello"},                                   # livello del microfono del PC (0-1), per i LED del display
    "camera": {"attiva", "nome"},                         # accende/spegne lo streaming video di una camera (nome; senza = la prima; "tutte")
    "occhi_sync": {"dati"},                               # manda al Pi le espressioni disegnate nell'editor ({"espressioni": [...]}): salva e ricarica, senza riavvii
    # guida continua dei cingoli (pilota del PC, ~10 al secondo): velocita' -100..100 per lato.
    # Il Pi la accetta SOLO durante una missione, la limita e la ferma da solo se smette di arrivare.
    "guida": {"sx", "dx"},
    "missione": {"attiva", "nome"},                       # inizio/fine di una missione (abilita "guida")
}
NO_ACK = ("mic", "guida")                                 # messaggi frequenti: niente conferma
PC_FASI = ("ascolto", "voce", "trascrivo", "penso", "pausa", "errore", "avvio")
CHAT_TIPI = ("user", "ign", "plan", "play", "say", "sys", "err")


def _num(v, lo=None, hi=None):
    """Numero VERO (non bool) e finito, nei limiti: NaN e Infinity non passano."""
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return False
    return (lo is None or v >= lo) and (hi is None or v <= hi)


def validate(c, cat):
    """None se il comando e' ammesso, altrimenti il motivo del rifiuto."""
    name = c.get("cmd")
    if name not in COMMANDS:
        return f"comando non ammesso: {name!r}"
    fields = {k for k in c if k not in ("v", "t", "ts", "id", "cmd")}
    extra = fields - COMMANDS[name]
    if extra:
        return f"campi non ammessi: {sorted(extra)}"
    if name == "esprimi":
        if not fields:
            return "esprimi senza campi"
        checks = {"stato": cat["stati"], "comportamento": cat["comportamenti"],
                  "occhi_sx": cat["occhi"], "occhi_dx": cat["occhi"]}
        for k, allowed in checks.items():
            if k in c and (not isinstance(c[k], str) or c[k] not in allowed):       # lista/dict dal PC: errore chiaro, non TypeError
                return f"{k} non valido: {c[k]!r}"
        if "suono" in c and c["suono"] not in ("", None) and c["suono"] not in cat["suoni"]:
            return f"suono che il robot non ha: {c['suono']!r}"
        if "occhi_var" in c:
            v = c["occhi_var"]
            if not isinstance(v, dict) or len(v) > 12 or not all(isinstance(k, str) and len(k) <= 31 and _num(x, -1e6, 1e6) for k, x in v.items()):
                return "occhi_var deve essere {variabile: numero} (al massimo 12)"
    if name == "occhi_sync":
        err = _valida_occhi_sync(c.get("dati"))
        if err:
            return err
        if "emozione" in c and c["emozione"] not in list(cat["emozioni"]) + ["nessuna", None]:
            return f"emozione non valida: {c['emozione']!r}"
    if name == "muovi":
        pose = c.get("pose")
        if not isinstance(pose, dict) or not pose or len(pose) > 14:
            return "pose deve essere un oggetto {motore: posizione} con 1-14 motori"
        for mid, v in pose.items():
            if mid not in cat.get("motori", {}):
                return f"motore sconosciuto o non muovibile: {mid!r}"
            if not _num(v):
                return f"posizione di {mid} non numerica"
        if not _num(c.get("tempo_ms", 700), 100, 5000):
            return "tempo_ms deve essere tra 100 e 5000"
    if name == "cingolo":
        if isinstance(c.get("velocita"), dict) and c["velocita"]:
            for k, v in c["velocita"].items():
                if k not in cat.get("cingoli", []):
                    return f"cingolo sconosciuto: {k!r}"
                if not _num(v, -100, 100):
                    return "velocita' deve essere un numero tra -100 e 100"
        else:
            if c.get("id") not in list(cat.get("cingoli", [])) + ["entrambi"]:
                return f"cingolo sconosciuto: {c.get('id')!r}"
            if not _num(c.get("vel"), -100, 100):
                return "vel deve essere un numero tra -100 e 100"
        if not _num(c.get("tempo_ms", 1500), 100, 4000):
            return "tempo_ms deve essere tra 100 e 4000"
    if name == "gira":
        if c.get("dir") not in ("DX", "SX"):
            return "dir deve essere DX o SX"
        if not _num(c.get("gradi"), 1, 720):
            return "gradi deve essere tra 1 e 720"
        if not _num(c.get("vel", 40), 5, 100):
            return "vel deve essere tra 5 e 100"
    if name == "mostra":
        if "fase" in c and c["fase"] not in PC_FASI:
            return f"fase non valida: {c['fase']!r}"
        if "chat_tipo" in c and c["chat_tipo"] not in CHAT_TIPI:
            return f"chat_tipo non valido: {c['chat_tipo']!r}"
        for k in ("testo", "chat"):
            if k in c and (not isinstance(c[k], str) or len(c[k]) > 300):
                return f"{k} deve essere un testo breve"
    if name == "guida":
        for k in ("sx", "dx"):
            if not _num(c.get(k), -100, 100):
                return f"{k} deve essere un numero tra -100 e 100"
    if name == "missione":
        if not isinstance(c.get("attiva"), bool):
            return "attiva deve essere true o false"
        if "nome" in c and (not isinstance(c["nome"], str) or len(c["nome"]) > 40):
            return "nome missione troppo lungo"
    if name == "camera" and "nome" in c and c["nome"] not in list(cat.get("camere", {})) + ["tutte"]:
        return f"camera sconosciuta: {c['nome']!r}"
    if name == "camera" and not isinstance(c.get("attiva"), bool):
        return "attiva deve essere true o false"
    if name == "mic":
        if not _num(c.get("livello"), 0, 1):
            return "livello deve essere un numero tra 0 e 1"
    return None


class PcLink:
    def __init__(self, cfg, log):
        self.cfg, self.log = cfg, log
        self.pcfg = cfg["pc"]
        self.catalog = build_catalog(cfg)
        self.conns = {}                  # conn -> ultimo segno di vita (piu' PC insieme: app, assistente...)
        self.conn_lock = threading.Lock()
        self.lost_sent = True
        self.bus = BusClient("pc_link", ["pc.out", "pc.tel"], cfg["bus"]["porta"], self.on_bus, log=log)
        threading.Thread(target=ws.serve, args=("0.0.0.0", self.pcfg["porta"], self.handle), daemon=True).start()
        threading.Thread(target=self._heartbeat, daemon=True).start()
        log(f"collegamento PC in ascolto su ws://0.0.0.0:{self.pcfg['porta']}/ ({len(self.catalog['suoni'])} suoni)")

    # ---------------------------------------------------------------- verso il PC
    def send(self, d, conn=None):
        """A un PC (conn) oppure a tutti quelli collegati."""
        with self.conn_lock:
            targets = [conn] if conn else list(self.conns)
        msg = P.jdump(d)
        for c in targets:
            try:
                c.send(msg)
            except (ws.WsClosed, OSError):
                pass

    def on_bus(self, topic, dati, da):
        if topic == "pc.out":
            d = dict(dati)
            t = d.pop("t", "evt")
            self.send(P.envelope(t, **d))
        elif topic == "pc.tel":
            self.send(P.envelope("tel", **dati))

    def _heartbeat(self):
        while True:
            time.sleep(1.0)
            if self.conns:
                self.send(P.envelope("hb"))
            with self.conn_lock:
                newest = max(self.conns.values(), default=0.0)
                morte = [c for c, t in self.conns.items() if time.monotonic() - t > max(10.0, 3 * self.pcfg["hb_timeout_s"])]
            for c in morte:                                    # collegamenti rimasti aperti ma muti: li chiudo (sveglia anche il loro thread)
                self.log(f"collegamento {c.peer} muto da troppo: lo chiudo")
                c.close()
                with self.conn_lock:
                    self.conns.pop(c, None)               # altrimenti lo si richiude (e si logga) ogni secondo per sempre
            if not self.lost_sent and time.monotonic() - newest > self.pcfg["hb_timeout_s"]:
                self.lost_sent = True
                self.log("PC sparito (niente heartbeat) -> motori fermi, standby")
                self.bus.pub("pc.perso", {"motivo": "heartbeat"})

    # ---------------------------------------------------------------- dal PC
    def handle(self, conn):
        conn.settimeout(5)
        first = conn.recv(max_bytes=64 * 1024)           # il primo messaggio (hello) e' piccolo: niente megabyte da sconosciuti
        conn.settimeout(None)
        try:
            hello = json.loads(first or "{}")
        except ValueError:
            hello = {}
        # confronto a tempo costante (niente indizi byte per byte a chi prova chiavi a caso sulla rete)
        chiave_ok = hmac.compare_digest(str(hello.get("chiave", "")).encode("utf-8"), str(self.pcfg["chiave"]).encode("utf-8"))
        if hello.get("t") != "hello" or not chiave_ok:
            self.log("collegamento rifiutato da", conn.peer, "(chiave sbagliata o hello mancante)")
            conn.send(P.jdump(P.envelope("hello", ok=False, errore="chiave sbagliata")))
            return
        self.catalog = build_catalog(self.cfg)             # rilegge i suoni (possono essere cambiati)
        conn.send(P.jdump(P.envelope("hello", ok=True, catalogo=self.catalog)))
        with self.conn_lock:
            first_pc = not self.conns
            self.conns[conn] = time.monotonic()
        self.lost_sent = False
        self.log(f"PC collegato: {conn.peer} (PC collegati: {len(self.conns)})")
        if first_pc:
            self.bus.pub("pc.collegato", {"peer": conn.peer})
        try:
            while True:
                raw = conn.recv()
                if raw is None:
                    break
                with self.conn_lock:
                    self.conns[conn] = time.monotonic()        # qualunque messaggio vale come "sono vivo"
                try:
                    self._messaggio(conn, raw)
                except Exception as ex:                       # un comando strano non deve far cadere il collegamento
                    self.log(f"messaggio PC non gestibile ({ex!r}): ignorato")
                    self.bus.pub("debug.sfs", {"dev": "pc", "riga": str(raw)[:200], "motivo": repr(ex)})
        finally:
            with self.conn_lock:                              # anche se qui sopra esce un'eccezione: niente connessioni fantasma
                self.conns.pop(conn, None)
                left = len(self.conns)
            self.log(f"PC scollegato: {conn.peer} (restano {left})")

    def _messaggio(self, conn, raw):
        try:
            d = P.jload(raw)
        except (ValueError, P.ProtoError) as ex:
            self.send(P.envelope("evt", evt="ERRORE_PROTOCOLLO", motivo=str(ex)), conn)
            self.bus.pub("debug.sfs", {"dev": "pc", "riga": raw[:200], "motivo": str(ex)})
            return
        if d["t"] != "cmd":                                    # hb e il resto: solo "sono vivo"
            return
        why = validate(d, self.catalog)
        if why:
            self.log("comando PC RIFIUTATO:", why)
            self.send(P.envelope("ack", rif=d.get("id"), ok=False, errore=why), conn)
            self.bus.pub("debug.sfs", {"dev": "pc", "riga": raw[:200], "motivo": why})
            return
        if d["cmd"] not in NO_ACK:                             # livello mic e guida arrivano ~10 volte al secondo: niente ack
            self.send(P.envelope("ack", rif=d.get("id"), ok=True), conn)
        if d["cmd"] == "occhi_sync":                           # non passa dal bus (e' grande): lo gestisce questo processo
            self._occhi_sync(d["dati"])
            return
        c = {k: v for k, v in d.items() if k not in ("v", "t", "ts")}
        self.bus.pub("pc.cmd", c)

    def _occhi_sync(self, dati):
        """Scrive config/occhi.json (scrittura atomica), aggiorna il catalogo degli occhi (cosi' i comandi 'esprimi' li accettano) e avvisa Intera."""
        try:
            occhi_mod.salva({"versione": 1, "espressioni": dati["espressioni"]}, os.path.join(os.path.dirname(CONFIG_PATH), "occhi.json"))
        except OSError as ex:
            self.log(f"occhi_sync: scrittura non riuscita ({ex!r})")
            return
        vecchi = getattr(self, "_occhi_custom", set())
        base = {k: v for k, v in self.cfg["occhi"].items() if k not in vecchi}
        nuovi = occhi_mod.aggiungi_al_catalogo(dict(base), dati)
        self._occhi_custom = set(nuovi) - set(base)
        self.cfg["occhi"] = nuovi
        self.catalog = build_catalog(self.cfg)
        self.bus.pub("occhi.ricarica", {})
        self.log(f"occhi_sync: {len(dati['espressioni'])} espressioni salvate")


def main():
    cfg = load_config()
    log = make_log("pc_link", "\033[35m")
    PcLink(cfg, log)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
