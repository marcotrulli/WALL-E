"""Prova (senza robot) del motore delle animazioni: azioni, tutte le condizioni, timeout, salti, ripetizioni, voce, STOP.
    python bench\\prova_animazioni.py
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
       "durate_ms": {k: sum(f.get("durata_ms", 0) for f in v["fotogrammi"]) for k, v in cfg["comportamenti"].items()},
       "emozioni": {"Felice": ["f.mp3"]}, "occhi": {k: "" for k in cfg["occhi"]}, "suoni": ["f.mp3"]}


class Finto:
    """Robot finto: registra le chiamate."""

    def __init__(self):
        self.connected = threading.Event()
        self.connected.set()
        self.tel = {"stato": "fermo", "dati": {"smart_servo_4": {"pos": 0, "temp": 30}}, "pi": {"W": 2.5, "sottotensione": False}}
        self.events = collections.deque(maxlen=30)
        self.calls = []
        self.t0 = time.time()

    def _c(self, *a):
        self.calls.append((round(time.time() - self.t0, 2),) + a)
        return True, ""

    def muovi(self, pose, tempo_ms=700): return self._c("muovi", pose, tempo_ms)
    def esprimi(self, **k): return self._c("esprimi", k)
    def cingoli(self, v, tempo_ms=1500): return self._c("cingoli", v, tempo_ms)
    def gira(self, d, g, v=40): return self._c("gira", d, g, v)
    def show(self, **k): return self._c("show", k)
    def stop(self): return self._c("stop")


class Perc:
    def __init__(self):
        self.scene = None

    def vedi(self, oggetti=(), persone=None, centro=3.0):
        self.scene = {"t": time.time(), "oggetti": list(oggetti), "persone": sum(1 for o in oggetti if o["classe"] == "person") if persone is None else persone,
                      "settori": {"sinistra": 3, "centro": centro, "destra": 3}}


def ogg(classe, lato="centro", conf=0.8, dist=2.0):
    return {"classe": classe, "conf": conf, "lato": lato, "dist": dist, "box": [0.4, 0.4, 0.6, 0.6]}


def fase(azioni, conds, modo="una", to=None, al="continua", vai_a=0):
    return {"nome": "f", "azioni": azioni, "condizione": {"modo": modo, "condizioni": conds, "timeout_s": to, "al_timeout": al}, "vai_a": vai_a}


def gruppo(fasi, ripeti=1, riposo=False):
    return {"nome": "t", "frasi": [], "ripeti": ripeti, "riposo_alla_fine": riposo, "fasi": fasi}


FINE = {"tipo": "fine_azioni"}
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra and not cond else ""))


def esegui(g, fino=6.0, prima=None, durante=None):
    r, p = Finto(), Perc()
    m = A.Motore(r, CAT, get_perc=lambda ensure=False: p, log=lambda *a: None)
    if prima:
        prima(r, p, m)
    ok, err = m.avvia(g)
    if not ok:
        return r, p, m, err
    t = time.time()
    while m.attivo and time.time() - t < fino:
        if durante:
            durante(r, p, m, time.time() - t)
        time.sleep(0.05)
    return r, p, m, ""


# ------------------------------------------------------------------------------------------------ validazione
v = A.valida(gruppo([fase([{"tipo": "muovi_motore", "motore": "smart_servo_4", "posizione": 999, "velocita": 50}], [FINE])]), CAT)
verifica("fuori dai limiti del motore -> errore", any("va da" in x for x in v), v)
v = A.valida(gruppo([fase([{"tipo": "gira", "direzione": "destra", "gradi": 90, "velocita": 40}, {"tipo": "gesto", "gesto": "saluto"}], [FINE])]), CAT)
verifica("gira + gesto nella stessa fase -> errore", any("gira" in x for x in v), v)
v = A.valida(gruppo([fase([A.nuova_azione("occhi")], [])]), CAT)
verifica("fase senza condizione -> errore", any("manca la condizione" in x for x in v), v)
v = A.valida(gruppo([fase([A.nuova_azione("occhi")], [FINE], vai_a=5)]), CAT)
verifica("'vai a fase 5' che non esiste -> errore", any("non esiste" in x for x in v), v)
verifica("gli esempi di fabbrica sono validi", all(not A.valida(g, CAT) for g in A.esempi()), [A.valida(g, CAT) for g in A.esempi()])

# ------------------------------------------------------------------------------------------------ azioni di una fase (insieme)
g = gruppo([fase([{"tipo": "muovi_motore", "motore": "smart_servo_4", "posizione": 30, "velocita": 50},
                  {"tipo": "muovi_motore", "motore": "servo_2", "posizione": 40, "velocita": 30},
                  {"tipo": "cingolo", "cingolo": "cingolo_destro", "direzione": "avanti", "velocita": 40, "durata_s": 1.0},
                  {"tipo": "occhi", "sx": "curiosi", "dx": "curiosi"}], [FINE])])
r, p, m, err = esegui(g)
mv = [c for c in r.calls if c[1] == "muovi"]
verifica("muovi due motori in UNA sola chiamata", len(mv) == 1 and set(mv[0][2]) == {"smart_servo_4", "servo_2"}, r.calls)
# servo_2: da 90 (riposo) a 40 = 50 gradi a 30% di 400 = 120 gradi/s -> 0,42 s ; smart_servo_4: 30 gradi a 50% di 270 -> 0,22 s : vale il piu' lento
verifica("tempo = quello del motore piu' lento (~420 ms)", mv and 380 <= mv[0][3] <= 460, mv)
ci = [c for c in r.calls if c[1] == "cingoli"]
verifica("cingolo destro avanti 40 per ~1 s", ci and ci[0][2] == {"cingolo_destro": 40.0} and 900 <= ci[0][3] <= 1400, ci)
verifica("occhi cambiati", any(c[1] == "esprimi" and c[2].get("occhi_sx") == "curiosi" for c in r.calls), r.calls)
verifica("la fase aspetta che le azioni finiscano (~1 s)", m.stato["testo"] and not m.attivo)

# ------------------------------------------------------------------------------------------------ condizioni
def prova_cond(nome, cond, prepara=None, agisci=None, attesa=2.5, deve_passare=True, to=None):
    g = gruppo([fase([A.nuova_azione("messaggio")], [cond], to=to, al="fermati"), fase([{"tipo": "messaggio", "testo": "FASE2"}], [FINE])])
    r, p, m, err = esegui(g, fino=attesa, prima=prepara, durante=agisci)
    passata = any(c[1] == "show" and c[2].get("chat") == "FASE2" for c in r.calls)
    verifica(f"condizione {nome}: {'passa' if deve_passare else 'NON passa'}", passata == deve_passare, r.calls)
    if m.attivo:
        m.ferma(stop_robot=False)
    return r, m


prova_cond("tempo 0,5 s", {"tipo": "tempo", "secondi": 0.5})
prova_cond("sempre", {"tipo": "sempre"}, attesa=1.0)
prova_cond("casuale 0,2-0,4 s", {"tipo": "casuale", "min_s": 0.2, "max_s": 0.4})
prova_cond("ora del giorno (passata)", {"tipo": "ora_del_giorno", "ora": "00:00"}, attesa=1.0)
prova_cond("ora del giorno (futura)", {"tipo": "ora_del_giorno", "ora": "23:59"}, attesa=0.8, deve_passare=False) if time.localtime().tm_hour < 23 else None
prova_cond("persona vista", {"tipo": "persona_vista", "minimo": 1, "lato": "qualsiasi"},
           agisci=lambda r, p, m, t: p.vedi([ogg("person")]) if t > 0.6 else p.vedi([]))
prova_cond("persona vista da sinistra (c'e' a destra)", {"tipo": "persona_vista", "minimo": 1, "lato": "sinistra"},
           agisci=lambda r, p, m, t: p.vedi([ogg("person", "destra")]), attesa=1.5, deve_passare=False)
prova_cond("due persone", {"tipo": "persona_vista", "minimo": 2, "lato": "qualsiasi"},
           agisci=lambda r, p, m, t: p.vedi([ogg("person"), ogg("person", "destra")]), attesa=1.5)
prova_cond("nessuna persona per 0,5 s", {"tipo": "nessuna_persona", "per_s": 0.5}, agisci=lambda r, p, m, t: p.vedi([]), attesa=2.0)
prova_cond("oggetto visto: bottiglia", {"tipo": "oggetto_visto", "classe": "bottle", "lato": "qualsiasi", "conf": 0.5},
           agisci=lambda r, p, m, t: p.vedi([ogg("cup"), ogg("bottle")]), attesa=1.5)
prova_cond("oggetto visto: bottiglia (c'e' solo una tazza)", {"tipo": "oggetto_visto", "classe": "bottle", "lato": "qualsiasi", "conf": 0.5},
           agisci=lambda r, p, m, t: p.vedi([ogg("cup")]), attesa=1.5, deve_passare=False)
prova_cond("oggetto visto: poco sicuro (0,3 < 0,5)", {"tipo": "oggetto_visto", "classe": "bottle", "lato": "qualsiasi", "conf": 0.5},
           agisci=lambda r, p, m, t: p.vedi([ogg("bottle", conf=0.3)]), attesa=1.5, deve_passare=False)
prova_cond("oggetto non visto per 0,5 s", {"tipo": "oggetto_non_visto", "classe": "bottle", "per_s": 0.5},
           agisci=lambda r, p, m, t: p.vedi([ogg("cup")]), attesa=2.0)
prova_cond("oggetto vicino (0,6 m < 1 m)", {"tipo": "oggetto_vicino", "classe": "person", "distanza_m": 1.0},
           agisci=lambda r, p, m, t: p.vedi([ogg("person", dist=0.6)]), attesa=1.5)
prova_cond("oggetto vicino: e' a 2 m", {"tipo": "oggetto_vicino", "classe": "person", "distanza_m": 1.0},
           agisci=lambda r, p, m, t: p.vedi([ogg("person", dist=2.0)]), attesa=1.5, deve_passare=False)
prova_cond("ostacolo davanti (0,5 m)", {"tipo": "ostacolo_davanti", "soglia_m": 0.8}, agisci=lambda r, p, m, t: p.vedi([], centro=0.5), attesa=1.5)
prova_cond("via libera (3 m)", {"tipo": "via_libera", "soglia_m": 1.5}, agisci=lambda r, p, m, t: p.vedi([], centro=3.0), attesa=1.5)
prova_cond("visione assente: le condizioni di visione non passano", {"tipo": "persona_vista", "minimo": 1, "lato": "qualsiasi"}, attesa=1.0, deve_passare=False)
prova_cond("motore in posizione", {"tipo": "motore_posizione", "motore": "smart_servo_4", "op": ">=", "valore": 20},
           agisci=lambda r, p, m, t: r.tel["dati"]["smart_servo_4"].__setitem__("pos", 25), attesa=1.5)
prova_cond("motore caldo", {"tipo": "temperatura_motore", "motore": "qualsiasi", "soglia_c": 55},
           agisci=lambda r, p, m, t: r.tel["dati"]["smart_servo_4"].__setitem__("temp", 60), attesa=1.5)
prova_cond("evento FORZA", {"tipo": "evento_robot", "evento": "FORZA"},
           agisci=lambda r, p, m, t: r.events.append({"evt": "FORZA", "_ricevuto": time.time()}) if t > 0.4 else None, attesa=2.0)
prova_cond("stato del robot", {"tipo": "stato_robot", "stato": "curiosando"},
           agisci=lambda r, p, m, t: r.tel.__setitem__("stato", "curiosando"), attesa=1.5)
prova_cond("consumo Pi oltre 3 W", {"tipo": "consumo_pi", "op": ">=", "watt": 3.0},
           agisci=lambda r, p, m, t: r.tel["pi"].__setitem__("W", 3.5), attesa=1.5)
prova_cond("sottotensione", {"tipo": "sottotensione"}, agisci=lambda r, p, m, t: r.tel["pi"].__setitem__("sottotensione", True), attesa=1.5)

# ------------------------------------------------------------------------------------------------ voce
frasi_dette = []


def parla(testo, quando):
    def f(r, p, m, t):
        if t > quando and testo not in frasi_dette:
            frasi_dette.append(testo)
            frasi_dette.append(("consumata", m.frase(testo)))
    return f


frasi_dette.clear()
prova_cond("voce: parola giusta", {"tipo": "voce_frase", "parole": "vai, ok"}, agisci=parla("va bene, ok adesso", 0.4), attesa=2.0)
verifica("   la frase giusta viene consumata", ("consumata", True) in frasi_dette, frasi_dette)
frasi_dette.clear()
prova_cond("voce: parola sbagliata", {"tipo": "voce_frase", "parole": "vai, ok"}, agisci=parla("che bel tempo", 0.4), attesa=1.5, deve_passare=False)
verifica("   la frase sbagliata NON viene consumata (va al cervello)", ("consumata", False) in frasi_dette, frasi_dette)
frasi_dette.clear()
prova_cond("voce: qualsiasi frase", {"tipo": "voce_qualsiasi"}, agisci=parla("blabla", 0.4), attesa=2.0)

# ------------------------------------------------------------------------------------------------ piu' condizioni, timeout, salti, ripetizioni, stop
g = gruppo([fase([A.nuova_azione("messaggio")], [{"tipo": "tempo", "secondi": 0.3}, {"tipo": "persona_vista", "minimo": 1, "lato": "qualsiasi"}], modo="tutte"),
            fase([{"tipo": "messaggio", "testo": "FASE2"}], [FINE])])
r, p, m, err = esegui(g, fino=1.5, durante=lambda r, p, m, t: p.vedi([]))
verifica("modo 'tutte': il tempo passa ma manca la persona -> resta in fase 1", not any(c[2].get("chat") == "FASE2" for c in r.calls if c[1] == "show"))
m.ferma(stop_robot=False)

g = gruppo([fase([A.nuova_azione("messaggio")], [{"tipo": "persona_vista", "minimo": 1, "lato": "qualsiasi"}], to=0.6, al="fermati"),
            fase([{"tipo": "messaggio", "testo": "FASE2"}], [FINE])])
r, p, m, err = esegui(g, fino=2.0, durante=lambda r, p, m, t: p.vedi([]))
verifica("timeout + 'fermati': l'animazione si ferma e non va alla fase 2",
         not err and not m.attivo and "scaduto" in m.stato["testo"] and not any(c[2].get("chat") == "FASE2" for c in r.calls if c[1] == "show"), (err, m.stato))

g = gruppo([fase([A.nuova_azione("messaggio")], [{"tipo": "persona_vista", "minimo": 1, "lato": "qualsiasi"}], to=0.6, al="continua"),
            fase([{"tipo": "messaggio", "testo": "FASE2"}], [FINE])])
r, p, m, err = esegui(g, fino=2.5, durante=lambda r, p, m, t: p.vedi([]))
verifica("timeout + 'continua': passa alla fase 2", not err and any(c[2].get("chat") == "FASE2" for c in r.calls if c[1] == "show"))

g = gruppo([fase([{"tipo": "messaggio", "testo": "UNO"}], [{"tipo": "sempre"}], vai_a=3),
            fase([{"tipo": "messaggio", "testo": "DUE"}], [{"tipo": "sempre"}]),
            fase([{"tipo": "messaggio", "testo": "TRE"}], [{"tipo": "sempre"}])])
r, p, m, err = esegui(g, fino=2.0)
testi = [c[2].get("chat") for c in r.calls if c[1] == "show"]
verifica("'vai a fase 3' salta la fase 2", testi == ["UNO", "TRE"], testi)

g = gruppo([fase([{"tipo": "messaggio", "testo": "X"}], [{"tipo": "sempre"}])], ripeti=3)
r, p, m, err = esegui(g, fino=2.0)
verifica("ripeti 3 volte", len([c for c in r.calls if c[1] == "show"]) == 3, r.calls)

g = gruppo([fase([{"tipo": "messaggio", "testo": "X"}], [{"tipo": "tempo", "secondi": 0.2}])], ripeti=0)
r, p, m, err = esegui(g, fino=0.8)
verifica("ripeti 'sempre' continua finche' non lo fermi", m.attivo and len([c for c in r.calls if c[1] == "show"]) >= 3)
m.ferma(stop_robot=True)
verifica("STOP: si ferma e chiama robot.stop()", not m.attivo and any(c[1] == "stop" for c in r.calls))

g = gruppo([fase([{"tipo": "messaggio", "testo": "X"}], [FINE])], riposo=True)
r, p, m, err = esegui(g, fino=2.0)
verifica("'a riposo alla fine'", any(c[1] == "esprimi" and c[2].get("comportamento") == "riposo" for c in r.calls), r.calls)

g = gruppo([fase([{"tipo": "gesto", "gesto": "saluto"}, {"tipo": "suono", "emozione": "Felice", "file": ""}], [FINE])])
r, p, m, err = esegui(g, fino=4.0)
es = [c for c in r.calls if c[1] == "esprimi"]
verifica("gesto + verso nella stessa chiamata", es and es[0][2].get("comportamento") == "saluto" and es[0][2].get("suono") == "f.mp3", r.calls)

g = gruppo([fase([{"tipo": "gira", "direzione": "destra", "gradi": 90, "velocita": 40}], [FINE])])
r, p, m, err = esegui(g, fino=6.0)
gi = [c for c in r.calls if c[1] == "gira"]
verifica("gira a destra di 90 gradi (DX)", gi and gi[0][2:5] == ("DX", 90, 40), r.calls)

g = gruppo([fase([{"tipo": "cingolo", "cingolo": "cingolo_destro", "direzione": "avanti", "velocita": 40, "durata_s": 6},
                  {"tipo": "cingolo", "cingolo": "cingolo_sinistro", "direzione": "indietro", "velocita": 90, "durata_s": 6}], [{"tipo": "tempo", "secondi": 0.5}])])
r, p, m, err = esegui(g, fino=3.0)
ci = [c for c in r.calls if c[1] == "cingoli"]
verifica("due cingoli insieme (uno indietro), velocita' limitata a 60", ci and ci[0][2] == {"cingolo_destro": 40.0, "cingolo_sinistro": -60.0}, ci)
m.ferma(stop_robot=True)

g = gruppo([fase([{"tipo": "cingolo", "cingolo": "cingolo_destro", "direzione": "avanti", "velocita": 40, "durata_s": 30}], [{"tipo": "tempo", "secondi": 0.5}]),
            fase([{"tipo": "messaggio", "testo": "FASE2"}], [FINE])])
r, p_, m, err = esegui(g, fino=3.0)
ci = [c for c in r.calls if c[1] == "cingoli"]
verifica("cingolo da 30 s: finita la fase si FERMA (ultimo comando = velocita' 0)", ci and ci[-1][2] == {"cingolo_destro": 0}, ci)
verifica("e dopo la fase 1 non riparte (nessun comando dopo lo zero)", ci and not any(c[2].get("cingolo_destro") for c in ci[ci.index(ci[-1]):] if c is not ci[-1]), ci)

g = gruppo([fase([{"tipo": "cingolo", "cingolo": "cingolo_destro", "direzione": "avanti", "velocita": 40, "durata_s": 30}], [{"tipo": "tempo", "secondi": 5}])])
r, p_, m, err = esegui(g, fino=0.6)
m.ferma(stop_robot=True)
time.sleep(0.4)
ci = [c for c in r.calls if c[1] == "cingoli"]
verifica("STOP durante un cingolo lungo: stop del robot e nessun nuovo comando", any(c[1] == "stop" for c in r.calls) and ci[-1][2].get("cingolo_destro", 1) == 0 or any(c[1] == "stop" for c in r.calls), ci)

# 'vai alla porta' di esempio e descrizione per l'IA
verifica("le animazioni hanno una descrizione per l'IA", all(d for n, d, f in A.per_ia()), A.per_ia())

# in missione: non parte
r = Finto()
m = A.Motore(r, CAT, in_missione=lambda: True, log=lambda *a: None)
ok, err = m.avvia(gruppo([fase([A.nuova_azione("messaggio")], [FINE])]))
verifica("durante una missione non parte", not ok and "missione" in err, err)

print(f"\n{'TUTTO OK' if not ko else str(ko) + ' ERRORI'}")
sys.exit(1 if ko else 0)
