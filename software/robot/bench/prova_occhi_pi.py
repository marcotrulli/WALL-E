"""Prova della parte Pi degli occhi, tutta sul PC (display simulato): GestoreOcchi, controllo dei comandi del PC (esprimi con occhi_var, occhi_sync),
catalogo con le espressioni disegnate, salvataggio sul Pi.   python bench\\prova_occhi_pi.py [-v]"""
import copy
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import occhi as O  # noqa: E402
from pi import pc_link as L  # noqa: E402
from pi.occhi_driver import DisplayGC9A01, DisplaySimulato, GestoreOcchi, crea_display  # noqa: E402
import common  # noqa: E402

VERBOSE = "-v" in sys.argv
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    if VERBOSE or not cond:
        print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra not in ("", None) and not cond else ""))


def attendi(cond, s=3.0):
    t = time.time()
    while time.time() - t < s:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


log = lambda *a: None   # noqa: E731
cfg = json.load(open(os.path.join(ROOT, "config", "robot.json"), encoding="utf-8"))
tmp = tempfile.mkdtemp()
pf = os.path.join(tmp, "occhi.json")

# ---------------------------------------------------------------------------------------------------- GestoreOcchi
d = DisplaySimulato()
g = GestoreOcchi(cfg, log, display=d, percorso=pf)
verifica("gestore: un nome di base ha un disegno", g.esiste("aperti") and g.esiste("innamorati") and not g.esiste("inesistente"))
verifica("gestore: nome senza disegno = False e nessuna eccezione", g.imposta("sx", "inesistente") is False)
verifica("gestore: imposta un'espressione di base e arriva al display", g.imposta("sx", "aperti") and attendi(lambda: d.conteggio["sx"] >= 1) and d.ultimo["sx"].size == (240, 240))
verifica("gli occhi sono indipendenti: il destro non e' stato toccato", d.conteggio["dx"] == 0)
g.imposta("dx", "innamorati")
verifica("occhio destro con un'altra espressione", attendi(lambda: d.conteggio["dx"] >= 1))
n = d.conteggio["sx"]
g.imposta("sx", "aperti")
time.sleep(0.4)
verifica("la stessa espressione ferma ripetuta NON si rimanda al display (SPI libero)", d.conteggio["sx"] == n, (n, d.conteggio["sx"]))
c0 = d.conteggio["sx"]
g.imposta("sx", "ammicca")
verifica("un'animazione (ammicca = 3 livelli) manda piu' immagini", attendi(lambda: d.conteggio["sx"] >= c0 + 3, 4.0), d.conteggio["sx"] - c0)
sp0 = d.conteggio["dx"]
g.imposta("dx", "spaventati")
time.sleep(0.8)
verifica("un'espressione in loop (spaventati) continua a mandare immagini", d.conteggio["dx"] >= sp0 + 4, d.conteggio["dx"] - sp0)
g.ferma()
time.sleep(0.3)
k = d.conteggio["dx"]
time.sleep(0.5)
verifica("ferma(): niente piu' immagini", d.conteggio["dx"] == k)

# espressione disegnata dall'utente, con una variabile
mia = O.nuova_espressione("occhio mio")
mia["variabili"]["sguardo"] = {"min": -1, "max": 1, "default": 0}
mia["occhi"]["sx"]["livelli"][0]["forme"].append(O.nuova_forma("cerchio", id_="p", riempimento="#ffffff", contorno=None, cx="120 + sguardo * 50", cy=120, r=20))
mia["specchia"] = True
O.salva({"versione": 1, "espressioni": [mia]}, pf)
g.ricarica()
verifica("gestore: ricarica() vede le espressioni nuove", g.esiste("occhio mio"))
g.imposta("sx", "occhio mio", {"sguardo": 1})
attendi(lambda: d.ultimo["sx"] is not None and d.ultimo["sx"].getpixel((170, 120)) == (255, 255, 255), 2.0)
verifica("la variabile 'sguardo'=1 sposta la pupilla a x=170", d.ultimo["sx"].getpixel((170, 120)) == (255, 255, 255) and d.ultimo["sx"].getpixel((120, 120)) == (0, 0, 0))
g.imposta("dx", "occhio mio", {"sguardo": 1})
attendi(lambda: d.ultimo["dx"] is not None and d.ultimo["dx"].getpixel((70, 120)) == (255, 255, 255), 2.0)
verifica("specchia: sul destro la stessa pupilla va a x=70 (riflessa)", d.ultimo["dx"].getpixel((70, 120)) == (255, 255, 255))
g.imposta_variabili("sx", {"sguardo": -1})
attendi(lambda: d.ultimo["sx"].getpixel((70, 120)) == (255, 255, 255), 2.0)
verifica("imposta_variabili cambia il disegno al volo", d.ultimo["sx"].getpixel((70, 120)) == (255, 255, 255))
mia_rotta = copy.deepcopy(mia)
mia_rotta["nome"] = "aperti"
mia_rotta["occhi"]["sx"]["livelli"][0]["forme"][0]["spessore"] = "manca * 2"
O.salva({"versione": 1, "espressioni": [mia_rotta]}, pf)
g.ricarica()
verifica("un'espressione disegnata ROVINATA col nome di una di base: si usa quella di base (il robot non resta cieco)", g.imposta("sx", "aperti"))
verifica("il display GC9A01 senza hardware (PC): crea_display ripiega sul simulatore, senza eccezioni",
         crea_display({"occhi_display": {"driver": "gc9a01"}}, log).nome == "simulato")
try:
    DisplayGC9A01({}, log)
    verifica("DisplayGC9A01 senza spidev solleva (poi crea_display ripiega)", False)
except Exception:
    verifica("DisplayGC9A01 senza spidev solleva (poi crea_display ripiega)", True)
verifica("driver predefinito = simulato", crea_display({}, log).nome == "simulato" and crea_display(None, log).nome == "simulato")

# ---------------------------------------------------------------------------------------------------- controllo dei comandi
cat = {"stati": cfg["stati"], "comportamenti": {k: "" for k in cfg["comportamenti"]}, "occhi": dict(cfg["occhi"]), "suoni": [], "emozioni": {}, "motori": {}, "cingoli": []}
ok_ = lambda c: L.validate(c, cat) is None   # noqa: E731
verifica("esprimi con occhi_var valido", ok_({"cmd": "esprimi", "occhi_sx": "aperti", "occhi_var": {"sguardo": 0.5}}))
verifica("esprimi: occhi_var non dizionario / troppo grande / valori non numerici rifiutati",
         not ok_({"cmd": "esprimi", "occhi_sx": "aperti", "occhi_var": [1]}) and not ok_({"cmd": "esprimi", "occhi_sx": "aperti", "occhi_var": {f"v{i}": 1 for i in range(13)}})
         and not ok_({"cmd": "esprimi", "occhi_sx": "aperti", "occhi_var": {"x": "alto"}}) and not ok_({"cmd": "esprimi", "occhi_sx": "aperti", "occhi_var": {"x": float("nan")}}))
verifica("esprimi con un occhio sconosciuto rifiutato", not ok_({"cmd": "esprimi", "occhi_sx": "occhio mio"}))
buoni = {"versione": 1, "espressioni": [mia]}
verifica("occhi_sync valido", ok_({"cmd": "occhi_sync", "dati": buoni}))
for nome, dati in [("non dizionario", [1]), ("senza lista", {"espressioni": 5}), ("espressione rovinata", {"espressioni": [dict(mia, nome="x")]}),
                   ("formula pericolosa", {"espressioni": [dict(copy.deepcopy(mia), occhi={"sx": {"livelli": [{"durata_ms": 300, "forme": [{"tipo": "cerchio", "cx": "__import__('os')"}]}]}, "dx": {"livelli": []}})]}),
                   ("troppe espressioni", {"espressioni": [dict(copy.deepcopy(mia), nome=f"e{i:03d}x") for i in range(41)]}),
                   ("nomi ripetuti", {"espressioni": [mia, copy.deepcopy(mia)]}),
                   ("troppo grande", {"espressioni": [dict(copy.deepcopy(mia), descrizione="x" * 800_000)]})]:
    verifica(f"occhi_sync rifiutato: {nome}", not ok_({"cmd": "occhi_sync", "dati": dati}), L.validate({"cmd": "occhi_sync", "dati": dati}, cat))
verifica("occhi_sync con campi in piu' rifiutato", not ok_({"cmd": "occhi_sync", "dati": buoni, "altro": 1}))

# ---------------------------------------------------------------------------------------------------- occhi_sync sul Pi (senza rete)
conf = os.path.join(tmp, "config")
os.makedirs(conf)
shutil.copy(os.path.join(ROOT, "config", "robot.json"), os.path.join(conf, "robot.json"))
L.CONFIG_PATH = os.path.join(conf, "robot.json")


class BusFinto:
    def __init__(self):
        self.pub_ = []

    def pub(self, t, d):
        self.pub_.append((t, d))


pl = object.__new__(L.PcLink)
pl.cfg, pl.log, pl.bus = common.load_config(L.CONFIG_PATH), log, BusFinto()
verifica("prima del sync il catalogo non ha l'espressione", "occhio mio" not in pl.cfg["occhi"])
pl._occhi_sync(buoni)
verifica("occhi_sync: scrive config/occhi.json sul Pi", O.carica(os.path.join(conf, "occhi.json"))["espressioni"][0]["nome"] == "occhio mio")
verifica("occhi_sync: aggiorna il catalogo (ora 'esprimi occhi_sx=occhio mio' e' ammesso)", "occhio mio" in pl.cfg["occhi"] and "occhio mio" in pl.catalog["occhi"])
verifica("occhi_sync: avvisa Intera col bus 'occhi.ricarica'", ("occhi.ricarica", {}) in pl.bus.pub_)
cat2 = dict(cat, occhi=pl.catalog["occhi"])
verifica("dopo il sync 'esprimi' con la nuova espressione e' accettato", L.validate({"cmd": "esprimi", "occhi_sx": "occhio mio"}, cat2) is None)
altra = dict(copy.deepcopy(mia), nome="occhio due")
pl._occhi_sync({"versione": 1, "espressioni": [altra]})
verifica("un secondo sync SOSTITUISCE le espressioni (la vecchia sparisce dal catalogo, i nomi di base restano)",
         "occhio due" in pl.cfg["occhi"] and "occhio mio" not in pl.cfg["occhi"] and "aperti" in pl.cfg["occhi"], list(pl.cfg["occhi"])[-3:])
verifica("nessun file temporaneo rimasto", not [f for f in os.listdir(conf) if f.endswith(".tmp")])
c3 = common.load_config(L.CONFIG_PATH)
verifica("common.load_config: le espressioni salvate entrano nel catalogo degli occhi (e quelle di base restano)", "occhio due" in c3["occhi"] and "aperti" in c3["occhi"])
os.remove(os.path.join(conf, "occhi.json"))
verifica("senza config/occhi.json load_config funziona come prima", "occhio due" not in common.load_config(L.CONFIG_PATH)["occhi"])
open(os.path.join(conf, "occhi.json"), "w").write("{rotto")
verifica("config/occhi.json rovinato: load_config non solleva", "aperti" in common.load_config(L.CONFIG_PATH)["occhi"])

# ---------------------------------------------------------------------------------------------------- comandi a voce per le espressioni disegnate
from pc import funzioni as F  # noqa: E402
from pc import funzioni_extra as FX  # noqa: E402

gatto = O.nuova_espressione("occhi da gatto")
gatto["frasi"] = ["fai gli occhi da gatto", "sguardo felino"]
stella = O.nuova_espressione("stellati")
rotta = O.nuova_espressione("rotta")
rotta["occhi"]["sx"]["livelli"][0]["durata_ms"] = 1
O.CONFIG = os.path.join(tmp, "voce_occhi.json")
O.salva({"versione": 1, "espressioni": [gatto, stella, rotta]}, O.CONFIG)
FX._CACHE_OCCHI.update(mtime="x", dati=[])
catv = {"motori": {}, "comportamenti": {}, "cingoli": [], "emozioni": {}, "occhi": {"aperti": "", "occhi da gatto": "gatto", "stellati": "stelle"}}
for frase, nome in [("occhi da gatto", "occhi da gatto"), ("Wall-E, occhi da gatto", "occhi da gatto"), ("fai gli occhi da gatto", "occhi da gatto"),
                    ("sguardo felino", "occhi da gatto"), ("fai l'espressione occhi da gatto", "occhi da gatto"), ("fai gli occhi da gatto per favore", "occhi da gatto"),
                    ("metti gli occhi stellati", "stellati"), ("stellati", "stellati"), ("espressione stellati", "stellati"), ("fai l'espressione stellati", "stellati")]:
    a = F.interpreta(frase, catv, {})
    verifica(f"voce: {frase!r} -> occhi '{nome}'", a is not None and a.get("occhi") == {"sx": nome, "dx": nome}, a)
for frase in ["come stai", "occhi da cane", "vai avanti", "gatto", "fai un quadrato", "ho un gatto", "fai la rotta", "sguardo", "che bello il tuo sguardo felino e dolce"]:
    a = F.interpreta(frase, catv, {})
    verifica(f"voce: {frase!r} NON e' un'espressione disegnata", a is None or a.get("funzione") != "occhi_disegnati", a)
a = F.interpreta("fai la rotta", catv, {})
verifica("un'espressione rovinata non si usa a voce", a is None or a.get("funzione") != "occhi_disegnati")
cat_senza = dict(catv, occhi={"aperti": ""})
a = F.interpreta("occhi da gatto", cat_senza, {})
verifica("disegnata ma non ancora sul robot: lo dice e non manda niente", a is not None and "info" in a and "Invia al robot" in a["info"][0], a)


class RobotR:
    def esprimi(self, **k):
        self.k = k
        return True, ""


r = RobotR()
a = F.interpreta("occhi da gatto", catv, {})
F.esegui(a, r, catv, False, dormi=lambda s: None)
verifica("esegui: manda 'esprimi' con le due espressioni", r.k == {"occhi_sx": "occhi da gatto", "occhi_dx": "occhi da gatto"}, r.k)
ev, dur = F.simula(a, catv)
verifica("simula: mostra gli occhi che metterebbe", ev and "occhi occhi da gatto" in ev[0][1], ev)

print("\nTUTTO OK" if not ko else f"\n{ko} PROBLEMI")
sys.exit(1 if ko else 0)
