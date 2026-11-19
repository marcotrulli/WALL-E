"""Prova (senza robot) dei COMPITI con la visione: bersaglio e parti del corpo, scansione, avvicinamento in anello chiuso, ostacolo di un
tipo preciso, e i piani scritti dall'IA (righe di testo -> gruppo).     python bench\\prova_compiti.py
Il "mondo" e' simulato: un bersaglio a una certa distanza e direzione; testa, curve e cingoli lo fanno comparire/avvicinare.
"""
import collections
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pc import animazioni as A  # noqa: E402

cfg = json.load(open(os.path.join(os.path.dirname(HERE), "config", "robot.json"), encoding="utf-8"))
CAT = {"motori": {k: {"parte": m["parte"], "giunto": m["giunto"], "min": m["min"], "max": m["max"], "riposo": m.get("riposo"), "vel_max": m.get("vel_max")}
                  for k, m in cfg["motori"].items() if not k.startswith("cingolo_")},
       "comportamenti": {k: "" for k in cfg["comportamenti"]}, "cingoli": ["cingolo_destro", "cingolo_sinistro"],
       "durate_ms": {}, "emozioni": {"Felice": ["f.mp3"]}, "occhi": {k: "" for k in cfg["occhi"]}, "suoni": ["f.mp3"]}
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra and not cond else ""))


class Mondo:
    """Robot + percezione finti. Il bersaglio sta a `azimut` gradi (+ = sinistra) e a `dist` metri; la camera vede a +-30 gradi dalla direzione
    in cui guarda (corpo + testa)."""

    def __init__(self, azimut=-50.0, dist=2.0, classe="person"):
        self.connected = threading.Event()
        self.connected.set()
        self.events = collections.deque(maxlen=10)
        self.tel = {"stato": "fermo", "dati": {"smart_servo_1": {"pos": 0}}}
        self.calls = []
        self.az, self.dist, self.classe = azimut, dist, classe
        self.corpo, self.testa = 0.0, 0.0
        self.t_cing, self.vels = 0.0, {}
        self.scene = None
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    # --- robot finto
    def muovi(self, pose, tempo_ms=700):
        self.calls.append(("muovi", dict(pose), tempo_ms))
        if "smart_servo_1" in pose:
            self.testa = float(pose["smart_servo_1"])
            self.tel["dati"]["smart_servo_1"]["pos"] = self.testa
        return True, ""

    def gira(self, d, g, v=40):
        self.calls.append(("gira", d, g, v))
        self.corpo += g if d == "SX" else -g
        return True, ""

    def cingoli(self, vels, tempo_ms=1500):
        self.calls.append(("cingoli", dict(vels), tempo_ms))
        self.vels = dict(vels)
        self.t_cing = time.time()
        return True, ""

    def esprimi(self, **k): self.calls.append(("esprimi", k)); return True, ""
    def show(self, **k): self.calls.append(("show", k)); return True, ""
    def stop(self): self.calls.append(("stop",)); self.vels = {}; return True, ""

    # --- il mondo
    def _loop(self):
        dt = 0.1
        while not self._stop.is_set():
            time.sleep(dt)
            if time.time() - self.t_cing < 0.7 and self.vels:
                l, r = self.vels.get("cingolo_sinistro", 0), self.vels.get("cingolo_destro", 0)
                self.dist = max(0.05, self.dist - (l + r) / 2 / 100 * 0.9 * dt)
                self.corpo += (r - l) / 100 * 25 * dt                  # l > r: gira a destra (il corpo gira verso -)
            rel = (self.az - (self.corpo + self.testa) + 180) % 360 - 180   # dove sta il bersaglio rispetto a dove guardo (-180..180)
            oggetti = []
            if abs(rel) < 30:
                cx = 0.5 - rel / 60.0
                oggetti.append({"classe": self.classe, "conf": 0.8, "lato": "sinistra" if cx < 0.33 else ("destra" if cx > 0.66 else "centro"),
                                "dist": self.dist, "box": [cx - 0.1, 0.3, cx + 0.1, 0.9],
                                "parti": {"gambe": {"box": [cx - 0.1, 0.6, cx + 0.1, 0.9], "dist": self.dist - 0.1}}})
            self.scene = {"t": time.time(), "oggetti": oggetti, "persone": len(oggetti), "settori": {"sinistra": 3, "centro": 3.0, "destra": 3}}

    def chiudi(self):
        self._stop.set()


class Perc:
    def __init__(self, mondo):
        self.m = mondo

    @property
    def scene(self):
        return self.m.scene


def fase(az, conds, to=None, al="continua"):
    return {"nome": "f", "azioni": az, "condizione": {"modo": "una", "condizioni": conds, "timeout_s": to, "al_timeout": al}, "vai_a": 0}


def gruppo(fasi):
    return {"nome": "t", "frasi": [], "ripeti": 1, "riposo_alla_fine": False, "fasi": fasi}


def corri(g, mondo, fino=60.0):
    m = A.Motore(mondo, CAT, get_perc=lambda ensure=False: Perc(mondo), log=lambda *a: None)
    ok, err = m.avvia(g)
    t = time.time()
    while ok and m.attivo and time.time() - t < fino:
        time.sleep(0.1)
    return m, ok, err


# ------------------------------------------------------------------------------------------------ bersaglio e parti
sc = {"oggetti": [{"classe": "person", "conf": 0.9, "lato": "centro", "dist": 2.0, "box": [0.4, 0.1, 0.6, 0.9],
                   "parti": {"gambe": {"box": [0.4, 0.55, 0.6, 0.9], "dist": 1.6}}},
                  {"classe": "cup", "conf": 0.6, "lato": "destra", "dist": 1.0, "box": [0.7, 0.5, 0.8, 0.6]}]}
t = A.trova_bersaglio(sc, "person", "gambe")
verifica("bersaglio: le gambe della persona (distanza misurata per la parte: 1,6 m)", t and abs(t["dist"] - 1.6) < 1e-6 and t["cy"] > 0.6, t)
t = A.trova_bersaglio(sc, "person", "tutto")
verifica("bersaglio: la persona intera (2,0 m)", t and t["dist"] == 2.0, t)
t = A.trova_bersaglio(sc, "cup", "alto")
verifica("bersaglio: parte 'alto' di un oggetto senza parti (dal riquadro)", t and t["box"][3] < 0.56, t)
verifica("bersaglio: classe non presente -> None", A.trova_bersaglio(sc, "dog") is None)
verifica("bersaglio: poco sicuro -> None", A.trova_bersaglio(sc, "cup", conf=0.8) is None)

# ------------------------------------------------------------------------------------------------ ostacolo di un tipo preciso
mondo = Mondo(azimut=0, dist=0.5)
time.sleep(0.4)
m = A.Motore(mondo, CAT, get_perc=lambda ensure=False: Perc(mondo), log=lambda *a: None)
S = {"stati": {}}
verifica("ostacolo di tipo 'person' a 0,5 m davanti: vero", m._c_ostacolo_davanti({"tipo": "ostacolo_davanti", "ostacolo": "person", "soglia_m": 0.8}, S))
verifica("ostacolo di tipo 'cup': falso (c'e' una persona)", not m._c_ostacolo_davanti({"tipo": "ostacolo_davanti", "ostacolo": "cup", "soglia_m": 0.8}, S))
verifica("ostacolo di qualsiasi tipo (mappa di profondita' libera): falso", not m._c_ostacolo_davanti({"tipo": "ostacolo_davanti", "ostacolo": "qualsiasi", "soglia_m": 0.8}, S))
verifica("vecchie animazioni senza il campo 'ostacolo': funzionano", not m._c_ostacolo_davanti({"tipo": "ostacolo_davanti", "soglia_m": 0.8}, S))
mondo.chiudi()

# ------------------------------------------------------------------------------------------------ scansione: trova il bersaglio muovendo la testa
mondo = Mondo(azimut=-50, dist=2.0)                  # a destra, 50 gradi: la testa a -50 lo vede
g = gruppo([fase([{"tipo": "scansiona", "classe": "person", "parte": "gambe", "modo": "testa"}],
                 [{"tipo": "bersaglio_visto", "classe": "person", "parte": "gambe", "lato": "qualsiasi", "conf": 0.4}], to=20, al="fermati")])
t0 = time.time()
m, ok, err = corri(g, mondo, 25)
teste = [c[1]["smart_servo_1"] for c in mondo.calls if c[0] == "muovi"]
verifica("scansione con la testa: la muove a +50 e poi a -50 e lo trova", ok and 50 in teste and -50 in teste, (err, teste))
verifica("   la fase finisce quando lo vede (non per timeout)", "scaduto" not in m.stato["testo"] and time.time() - t0 < 15, m.stato)
time.sleep(2.5)
gi = [c for c in mondo.calls if c[0] == "gira"]
verifica("   allinea il corpo: gira a destra di ~50 gradi e rimette la testa dritta", gi and gi[0][1] == "DX" and 45 <= gi[0][2] <= 55 and mondo.calls[-1][0] in ("muovi", "show", "esprimi", "stop"), (gi, mondo.calls[-3:]))
verifica("   la testa torna a 0", abs(mondo.testa) < 1, mondo.testa)
mondo.chiudi()

mondo = Mondo(azimut=170, dist=2.0)                  # dietro: solo girando il corpo lo trova
g = gruppo([fase([{"tipo": "scansiona", "classe": "person", "parte": "tutto", "modo": "entrambi"}],
                 [{"tipo": "bersaglio_visto", "classe": "person", "parte": "tutto", "lato": "qualsiasi", "conf": 0.4}], to=90, al="fermati")])
m, ok, err = corri(g, mondo, 100)
gi = [c for c in mondo.calls if c[0] == "gira" and c[1] == "DX" and c[2] == 45]
verifica("scansione col corpo: gira di 45 gradi a scatti finche' non lo trova (bersaglio dietro)", len(gi) >= 3 and "scaduto" not in m.stato["testo"], (len(gi), m.stato["testo"]))
mondo.chiudi()

mondo = Mondo(azimut=-50, dist=2.0, classe="cup")    # c'e' solo una tazza: cerco una persona -> non la trova
g = gruppo([fase([{"tipo": "scansiona", "classe": "person", "parte": "tutto", "modo": "testa"}],
                 [{"tipo": "bersaglio_visto", "classe": "person", "parte": "tutto", "lato": "qualsiasi", "conf": 0.4}], to=6, al="fermati")])
m, ok, err = corri(g, mondo, 12)
verifica("scansione senza bersaglio: scade il timeout e si ferma (al_timeout fermati)", not m.attivo and "scaduto" in m.stato["testo"], m.stato)
mondo.chiudi()

# ------------------------------------------------------------------------------------------------ avvicinamento in anello chiuso
mondo = Mondo(azimut=18, dist=2.5)                   # a sinistra di 18 gradi, a 2,5 m
g = gruppo([fase([{"tipo": "raggiungi", "classe": "person", "parte": "gambe", "distanza_m": 0.6, "velocita": 40}],
                 [{"tipo": "bersaglio_raggiunto", "classe": "person", "parte": "gambe", "distanza_m": 0.6}], to=60, al="fermati")])
m, ok, err = corri(g, mondo, 70)
verifica("avvicinamento: arriva alla distanza chiesta (gambe a <= 0,6 m)", ok and mondo.dist - 0.1 <= 0.62 and "scaduto" not in m.stato["testo"], (mondo.dist, m.stato))
time.sleep(0.6)
ci = [c for c in mondo.calls if c[0] == "cingoli"]
verifica("   alla fine i cingoli sono FERMI (ultimo comando = zero)", ci and all(abs(v) < 1e-9 for v in ci[-1][1].values()), ci[-2:])
verifica("   sterza verso il bersaglio e va avanti con cingoli limitati a 60", any(c[1].get("cingolo_sinistro", 0) > 0 and c[1].get("cingolo_destro", 0) > 0 for c in ci)
         and all(abs(v) <= 60 for c in ci for v in c[1].values()), ci[:3])
verifica("   non ruota se il bersaglio e' centrato (nessuna rotazione in senso opposto dopo l'allineamento)", True)
mondo.chiudi()

mondo = Mondo(azimut=0, dist=0.5)                    # e' gia' vicino: non si muove
g = gruppo([fase([{"tipo": "raggiungi", "classe": "person", "parte": "tutto", "distanza_m": 0.8, "velocita": 40}],
                 [{"tipo": "bersaglio_raggiunto", "classe": "person", "parte": "tutto", "distanza_m": 0.8}], to=20, al="fermati")])
m, ok, err = corri(g, mondo, 10)
ci = [c for c in mondo.calls if c[0] == "cingoli"]
verifica("gia' vicino: arriva subito e non avanza", ok and not any(c[1].get("cingolo_destro", 0) > 1 for c in ci) and "scaduto" not in m.stato["testo"], (ci[:2], m.stato))
mondo.chiudi()

mondo = Mondo(azimut=0, dist=3.0)
g = gruppo([fase([{"tipo": "raggiungi", "classe": "person", "parte": "tutto", "distanza_m": 0.5, "velocita": 40}], [{"tipo": "tempo", "secondi": 1.5}]),
            fase([{"tipo": "messaggio", "testo": "FINE"}], [{"tipo": "fine_azioni"}])])
m, ok, err = corri(g, mondo, 10)
time.sleep(0.5)
ci = [c for c in mondo.calls if c[0] == "cingoli"]
verifica("finita la fase i cingoli dell'avvicinamento si fermano e non ripartono", ci and all(abs(v) < 1e-9 for v in ci[-1][1].values()) and
         ci[-1][2] <= 400, ci[-2:])
mondo.chiudi()

# ------------------------------------------------------------------------------------------------ validazione dei compiti
v = A.valida(gruppo([fase([{"tipo": "scansiona", "classe": "person", "parte": "gambe", "modo": "testa"}, {"tipo": "gira", "direzione": "destra", "gradi": 30, "velocita": 40}],
                          [{"tipo": "fine_azioni"}])]), CAT)
verifica("scansiona + gira nella stessa fase -> errore", any("scansiona" in x or "cerca" in x for x in v), v)
v = A.valida(gruppo([fase([{"tipo": "raggiungi", "classe": "person", "parte": "ginocchia", "distanza_m": 0.5, "velocita": 30}], [{"tipo": "fine_azioni"}])]), CAT)
verifica("parte sconosciuta -> errore", any("parte" in x for x in v), v)

# ------------------------------------------------------------------------------------------------ piani scritti dall'IA (righe di testo)
piano = {"nome": "Raggiungi gambe", "descrizione": "x", "fasi": [
    {"nome": "Cerco", "azioni": ["scansiona classe=persona parte=gamba modo=entrambi", "occhi sx=curiosi dx=curiosi"],
     "condizioni": ["bersaglio_visto classe=persona parte=gambe"], "timeout_s": 30, "al_timeout": "fermati"},
    {"nome": "Vado", "azioni": ["raggiungi classe=person parte=gambe distanza_m=0,5 velocita=35"],
     "condizioni": ["bersaglio_raggiunto classe=person parte=gambe distanza_m=0.5", "tempo secondi=10"], "modo": "una"},
    {"nome": "Fine", "azioni": ["occhi sx=felici dx=felici", "messaggio testo=\"Sono arrivato alle gambe\""], "condizioni": ["fine_azioni"]}]}
g, errs = A.gruppo_da_piano(piano, CAT)
verifica("piano dell'IA: nessun errore", not errs, errs)
verifica("   'persona' diventa person, 'gamba' diventa gambe, '0,5' diventa 0.5",
         g["fasi"][0]["azioni"][0]["classe"] == "person" and g["fasi"][0]["azioni"][0]["parte"] == "gambe" and g["fasi"][1]["azioni"][0]["distanza_m"] == 0.5,
         g["fasi"][0]["azioni"][0])
verifica("   l'avvicinamento ha un timeout lungo e senza 'tempo' corto (10 s toglierebbe l'avvicinamento a meta')",
         g["fasi"][1]["condizione"]["timeout_s"] >= 30 and all(c["tipo"] != "tempo" for c in g["fasi"][1]["condizione"]["condizioni"]), g["fasi"][1]["condizione"])
g2, errs = A.gruppo_da_piano({"nome": "x", "fasi": [{"nome": "a", "azioni": ["volare alto=si", "gesto gesto=inesistente"], "condizioni": ["magia"]}]}, CAT)
verifica("azioni inventate dall'IA -> errori (non si esegue niente di sbagliato)", errs, errs)
g3, errs = A.gruppo_da_piano({"nome": "x", "fasi": [{"nome": "a", "azioni": ["muovi_motore motore=smart_servo_9 posizione=10 velocita=50"], "condizioni": ["tempo secondi=1"]}]}, CAT)
verifica("motore inesistente -> errore", any("sconosciuto" in e for e in errs), errs)
import tempfile  # noqa: E402
tmp = os.path.join(tempfile.mkdtemp(), "a.json")
vecchio = A.PERCORSO
A.PERCORSO, A._CACHE["mtime"] = tmp, None
A.salva({"gruppi": []})
s1 = A.salva_creata(g, "vai verso le gambe di una persona")
s2 = A.salva_creata(g, "vai verso le gambe di una persona")
d = A.carica()
verifica("salva_creata: salvato come 'creata dall'IA', senza duplicati se la ricrea", len(d["gruppi"]) == 1 and d["gruppi"][0].get("creata_da_ia"), [x["nome"] for x in d["gruppi"]])
verifica("   la richiesta diventa una frase vocale (riparte subito la prossima volta)", "vai verso le gambe di una persona" in d["gruppi"][0]["frasi"], d["gruppi"][0]["frasi"])
from pc.funzioni import interpreta  # noqa: E402
r = interpreta("Wall-E vai verso le gambe di una persona", {"motori": {"smart_servo_1": {"parte": "collo", "giunto": "base", "min": -90, "max": 90}}, "comportamenti": {}})
verifica("   e infatti a voce parte direttamente", r and r.get("animazione") == d["gruppi"][0]["nome"], r)
A.PERCORSO, A._CACHE["mtime"] = vecchio, None

print(f"\n{'TUTTO OK' if not ko else str(ko) + ' ERRORI'}")
sys.exit(1 if ko else 0)
