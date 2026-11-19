"""Prova di TUTTE le funzioni vocali (vecchie e nuove) senza robot:  python bench\\prova_funzioni.py [-v]

1. ogni frase d'esempio di ogni funzione deve arrivare PROPRIO a quella funzione (nessuna ne ruba un'altra);
2. ogni azione viene SIMULATA (cosa farebbe il robot, quando): niente errori, durata ragionevole, ogni comando ai cingoli <= 4 s,
   nessun passo senza effetto, nessuna velocita' oltre 60;
3. frasi che NON devono essere prese da nessuna funzione (vanno al regista/LLM) e frasi con piu' funzioni in competizione;
4. ripeti / contrario / velocita': si controllano con lo stato condiviso, in simulazione.
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pc import funzioni as F  # noqa: E402
from pc.funzioni import REGISTRO, esegui, interpreta, simula  # noqa: E402

VERBOSE = "-v" in sys.argv
cfg = json.load(open(os.path.join(os.path.dirname(HERE), "config", "robot.json"), encoding="utf-8"))
cat = {"motori": {k: {"parte": m["parte"], "giunto": m["giunto"], "min": m["min"], "max": m["max"], "riposo": m.get("riposo")}
                  for k, m in cfg["motori"].items() if not k.startswith("cingolo_")},
       "comportamenti": {k: v.get("descrizione", "") for k, v in cfg["comportamenti"].items()},
       "durate_ms": {k: sum(int(f.get("durata_ms", 0)) for f in v.get("fotogrammi", [])) for k, v in cfg["comportamenti"].items()},
       "occhi": cfg["occhi"],
       "cingoli": sorted(k for k in cfg["motori"] if k.startswith("cingolo_")),
       "emozioni": {"Felice": ["f1.mp3", "f2.mp3"], "Triste": ["t1.mp3"], "Curioso": ["c1.mp3"], "Spaventato": ["s1.mp3"],
                    "Arrabbiato": ["a1.mp3"], "Innamorato": ["i1.mp3"], "Pensieroso": ["p1.mp3"], "Stupito": ["st1.mp3"]}}
tel = {"stato": "fermo", "dati": {"smart_servo_1": {"pos": 30, "temp": 41}}, "dispositivi": {"esp32": "ok", "scheda": "ok"},
       "pi": {"V": 5.02, "A": 0.61, "W": 3.1, "fonte": "stima"}}
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    if VERBOSE or not cond:
        print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra not in ("", None) and not cond else ""))


# ------------------------------------------------------------------------------------------------------ 1) esempi -> funzione giusta
def pulisci(e):
    return e.replace("'", " ")


n_es = 0
ESEMPI_DOPPI = {("testa", "gira la testa di 20 gradi ancora"), ("conferma_dimentica", "si dimentica"), ("conferma_dimentica", "si, confermo"),
                ("occhi_disegnati", "occhi da gatto"), ("occhi_disegnati", "fai l'espressione occhi da gatto"), ("occhi_disegnati", "metti gli occhi stellati"),
                ("dimentica", "dimentica Marco"), ("dimentica", "dimentica tutto su Giulia"), ("cosa_so_di", "che cosa sai di Marco")}   # il 2o scatta solo dopo un "dimentica"      # lo stesso risultato (smart_servo_1) lo da' motore_per_nome, che viene prima
for pr, g, nome, esempi, f in REGISTRO:
    if nome == "animazione_vocale":
        continue
    for e in esempi:
        if (nome, e) in ESEMPI_DOPPI:
            continue
        n_es += 1
        a = interpreta(pulisci(e), cat, tel)
        verifica(f"esempio -> {nome}: {e!r}", a is not None and a.get("funzione") == nome, a and a.get("funzione"))
print(f"{n_es} frasi d'esempio controllate su {len(REGISTRO)} funzioni")

# ------------------------------------------------------------------------------------------------------ 2) simulazione di tutto
durate = {}
for pr, g, nome, esempi, f in REGISTRO:
    if nome == "animazione_vocale":
        continue
    for e in esempi:
        a = interpreta(pulisci(e), cat, tel)
        if not a:
            continue
        ev, dur = simula(a, cat)
        durate[(nome, e)] = dur
        verifica(f"simulazione {nome}: {e!r} produce qualcosa", len(ev) > 0, ev)
        verifica(f"simulazione {nome}: {e!r} dura {dur} s (max 45)", dur <= 45, dur)

        def passi(x):
            if "sequenza" in x:
                for y in x["sequenza"]:
                    yield from passi(y)
            else:
                yield x
        for p in passi(a):
            if "cingolo" in p:
                k = p["cingolo"]
                verifica(f"{nome}: cingolo <= 4 s e velocita' <= 60 ({k})", 0 < k["tempo_ms"] <= 4000 and abs(k["vel"]) <= 60, k)
            if "cingoli" in p:
                k = p["cingoli"]
                verifica(f"{nome}: cingoli <= 4 s e velocita' <= 60 ({k})",
                         0 < k["tempo_ms"] <= 4000 and all(abs(v) <= 60 for v in k["velocita"].values()), k)
            if "gira" in p:
                k = p["gira"]
                verifica(f"{nome}: giro 1..720 gradi, vel <= 60 ({k})", 1 <= k["gradi"] <= 720 and 5 <= k["vel"] <= 60, k)
            if "comportamento" in p:
                verifica(f"{nome}: il gesto '{p['comportamento']}' esiste nel catalogo", p["comportamento"] in cat["comportamenti"], p)
            if "occhi" in p and isinstance(p["occhi"], dict):
                verifica(f"{nome}: occhi esistenti ({p['occhi']})", all(v in cat["occhi"] for v in p["occhi"].values() if v), p)
            if "occhi" in p and isinstance(p["occhi"], str):
                verifica(f"{nome}: occhi esistenti ({p['occhi']})", p["occhi"] in cat["occhi"], p)
            if "pose" in p:
                for mid in p["pose"]:
                    verifica(f"{nome}: il motore {mid} esiste", mid in cfg["motori"], p)

# ------------------------------------------------------------------------------------------------------ 3) frasi che NON vanno alle funzioni
NESSUNA = [
    "vai avanti", "vai avanti piano", "vai avanti veloce", "vai davanti alla porta", "seguimi", "esplora la casa", "cerca la palla",
    "ciao come stai", "sei bravo", "ti piace ballare", "non dormi mai", "perche piangi", "sei un robot cattivo", "che bella giornata",
    "vai a destra del tavolo", "vai a sinistra del divano", "vai a destra verso la porta", "gira intorno al tavolo",
    "dove sono le chiavi", "raccontami una barzelletta", "quanto e alta la torre eiffel", "che tempo fa domani",
    "fai finta di niente", "hai fame", "mi senti", "wall e", "grazie mille", "come ti chiami", "chi sei", "che ore sono in giappone",
    "ancora", "veloce", "piano", "cinque", "passi", "occhi", "il cerchio e una figura geometrica", "ho visto un quadrato rosso",
    "dormi bene stanotte", "mi fai ridere", "la mano e fredda", "quel triangolo e grande",
]
for f in NESSUNA:
    a = interpreta(f, cat, tel)
    verifica(f"non deve essere una funzione: {f!r}", a is None, a and (a.get("funzione"), a.get("descr")))

# frasi di conversazione normale (bench/frasi_conversazione.txt): nessuna deve far scattare una funzione NUOVA (quelle vecchie hanno
# qualche falso positivo noto, indicato qui sotto: non sono nuove e non le tocco in questo giro)
VECCHI_FALSI = {"prendi la mano di mamma", "guarda a destra prima di attraversare", "quali suoni fa un gatto",
                "fai un passo indietro nella discussione", "gira a destra al semaforo", "svolta a destra al prossimo incrocio",
                "curva a sinistra", "fai il cattivo con me"}
VECCHIE = {"animazione_vocale", "cingolo", "motore_per_nome", "gira", "vai_di_lato", "passi_e_tempo", "riposo", "gesti_fissi", "emozione",
           "verso", "braccia", "testa", "stato_motori", "aiuto"}
n_conv = 0
for riga in open(os.path.join(HERE, "frasi_conversazione.txt"), encoding="utf-8").read().strip().splitlines():
    n_conv += 1
    a = interpreta(riga, cat, tel)
    verifica(f"conversazione normale, nessuna funzione NUOVA: {riga!r}", a is None or a.get("funzione") in VECCHIE or riga in VECCHI_FALSI,
             a and a.get("funzione"))
print(f"{n_conv} frasi di conversazione controllate")

# ------------------------------------------------------------------------------------------------------ 3b) frasi con funzione ATTESA
ATTESE = [
    ("vai avanti per 3 secondi", "passi_e_tempo"), ("indietreggia", "passi_e_tempo"), ("fai un passo avanti", "passi_e_tempo"),
    ("gira a destra", "gira"), ("fai una curva a destra", "gira"), ("gira la testa a destra", "testa"), ("alza il braccio destro", "braccia"),
    ("saluta", "braccia"), ("saluta con la sinistra", "braccia"), ("alza le braccia", "braccia"), ("balla", "gesti_fissi"),
    ("sii felice", "emozione"), ("fai un suono triste", "verso"), ("servo 2 a 45", "motore_per_nome"), ("cingolo destro avanti", "cingolo"),
    ("stato dei motori", "stato_motori"), ("cosa sai fare", "aiuto"), ("mettiti a riposo", "riposo"),
    ("vai a sinistra", "vai_di_lato"), ("vai a destra per 3 secondi", "vai_di_lato"),
    ("gira un po a destra", "gira_un_po"), ("gira un pochino a sinistra", "gira_un_po"), ("gira tanto a destra", "gira_un_po"),
    ("gira a destra di 30 gradi", "gira"), ("ruota a sinistra di 90 gradi", "gira"), ("gira un po la testa a destra", "testa"),
    ("fai una curva larga a destra", "curva_ampia"), ("fai una curva stretta a sinistra", "curva_stretta"),
    ("vai avanti piano per 3 secondi", "avanza_con_velocita"), ("indietreggia piano", "indietreggia_con_velocita"),
    ("fai 3 passi avanti", "passi_multipli"), ("fai un passo lungo avanti", "passo_lungo"), ("fai un mezzo passo avanti", "passo_piccolo"),
    ("fai la trottola", "trottola"), ("fai una piroetta a sinistra", "trottola"),
    ("fai lo zig zag", "zigzag"), ("fai uno slalom", "zigzag"), ("dondola", "dondola"), ("trema", "trema"),
    ("fai un quadrato", "quadrato"), ("fai un triangolo a sinistra", "triangolo"), ("fai un cerchio", "cerchio"),
    ("vai avanti e indietro 3 volte", "avanti_e_indietro"),
    ("fai gli occhi tristi", "occhi_per_nome"), ("chiudi gli occhi", "occhi_per_nome"), ("apri gli occhi", "occhi_per_nome"),
    ("spalanca gli occhi", "occhi_per_nome"), ("muovi gli occhi a sinistra", "occhi_per_nome"), ("fai l occhiolino", "occhiolino"),
    ("fai gli occhi incrociati", "occhi_incrociati"), ("sbatti le palpebre", "sbatti_palpebre"), ("guardati intorno", "guardati_intorno"),
    ("guarda su e giu", "guarda_su_giu"), ("fai il confuso", "confuso"), ("sbircia a destra", "sbircia"),
    ("vai a dormire", "vai_a_dormire"), ("svegliati", "svegliati"), ("saluta con entrambe le braccia", "saluta_entrambe"),
    ("inchinati", "inchinati"), ("esulta", "esulta"), ("mani in alto", "mani_in_alto"), ("dammi il cinque", "dammi_il_cinque"),
    ("dammi la mano", "stringi_la_mano"), ("passami l oggetto", "passa_oggetto"), ("indica a destra", "indica"),
    ("fai un po di ginnastica", "ginnastica"), ("apri e chiudi le pinze", "apri_chiudi_pinze"), ("agita le braccia", "agita_braccia"),
    ("ridi", "ridi"), ("piangi", "piangi"), ("sospira", "sospira"), ("ruggisci", "ruggisci"), ("fai il dolce", "fai_il_dolce"),
    ("sbadiglia", "sbadiglia"), ("stupisciti", "stupisciti"), ("canta", "canta"), ("vergognati", "vergognati"),
    ("che ore sono", "ora_e_data"), ("quanto consumi", "consumo"), ("che dispositivi sono collegati", "dispositivi"),
    ("che gesti sai fare", "elenca_gesti"), ("che occhi sai fare", "elenca_occhi"), ("che suoni hai", "elenca_suoni"),
    ("che animazioni hai", "elenca_animazioni"), ("che motori hai", "elenca_motori"),
    ("velocita bassa", "regola_velocita"), ("imposta la velocita alta", "regola_velocita"), ("velocita normale", "regola_velocita"),
    ("ripeti", "ripeti"), ("ripeti 3 volte", "ripeti"), ("fai il contrario", "contrario"),
    ("Wall-E, vai a dormire per favore", "vai_a_dormire"), ("WALL-E fai il quadrato", "quadrato"), ("Ridi!", "ridi"),
    ("Fai i  occhi   TRISTI", "occhi_per_nome"), ("per favore ripeti", "ripeti"),
]
for frase, atteso in ATTESE:
    a = interpreta(frase, cat, tel)
    verifica(f"{frase!r} -> {atteso}", a is not None and a.get("funzione") == atteso, a and a.get("funzione"))

# ------------------------------------------------------------------------------------------------------ 4) contenuto delle azioni
def azione(frase):
    return interpreta(frase, cat, tel)


a = azione("fai un quadrato")
verifica("quadrato: 4 lati + 4 giri", a and len(a["sequenza"]) == 8 and sum("gira" in p for p in a["sequenza"]) == 4, a)
a = azione("fai un triangolo")
verifica("triangolo: 3 lati e giri da 120", a and len(a["sequenza"]) == 6 and a["sequenza"][1]["gira"]["gradi"] == 120, a)
a = azione("fai un quadrato a sinistra con lati di 2 secondi")
verifica("quadrato a sinistra, lati 2 s", a and a["sequenza"][1]["gira"]["dir"] == "SX" and a["sequenza"][0]["cingolo"]["tempo_ms"] == 2000, a)
a = azione("fai una curva larga a destra")
k = a["cingoli"]["velocita"]
verifica("curva larga a destra: cingolo sinistro piu' veloce del destro", k["cingolo_sinistro"] > k["cingolo_destro"] > 0, k)
a = azione("fai una curva larga a sinistra")
k = a["cingoli"]["velocita"]
verifica("curva larga a sinistra: cingolo destro piu' veloce", k["cingolo_destro"] > k["cingolo_sinistro"] > 0, k)
a = azione("fai una curva stretta a destra")
k = a["cingoli"]["velocita"]
verifica("curva stretta: quasi ferma da un lato", k["cingolo_destro"] <= 6 and k["cingolo_sinistro"] >= 40, k)
a = azione("gira un po a destra")
verifica("gira un po': 20 gradi a destra", a and a["gira"] == {"dir": "DX", "gradi": 20, "vel": 40}, a)
a = azione("gira tanto a sinistra")
verifica("gira tanto: 180 gradi a sinistra", a and a["gira"]["gradi"] == 180 and a["gira"]["dir"] == "SX", a)
a = azione("vai avanti piano per 3 secondi")
verifica("piano: velocita' 20, 3 s", a and a["cingolo"] == {"id": "entrambi", "vel": 20, "tempo_ms": 3000}, a)
a = azione("avanza veloce per 2 secondi")
verifica("veloce: velocita' 60, 2 s", a and a["cingolo"] == {"id": "entrambi", "vel": 60, "tempo_ms": 2000}, a)
a = azione("fai 5 passi indietro")
verifica("5 passi indietro: velocita' negativa", a and len(a["sequenza"]) == 5 and all(p["cingolo"]["vel"] < 0 for p in a["sequenza"]), a)
a = azione("fai 20 passi avanti")
verifica("passi limitati a 8", a and len(a["sequenza"]) == 8, a)
a = azione("vai avanti e indietro")
verifica("avanti e indietro: 2 volte = 4 passi alternati", a and len(a["sequenza"]) == 4 and a["sequenza"][0]["cingolo"]["vel"] > 0 > a["sequenza"][1]["cingolo"]["vel"], a)
a = azione("fai il cerchio a sinistra")
k = a["sequenza"][0]["cingoli"]["velocita"]
verifica("cerchio a sinistra: cingolo destro piu' veloce", k["cingolo_destro"] > k["cingolo_sinistro"], k)
a = azione("fai lo zigzag")
v = [p["cingoli"]["velocita"] for p in a["sequenza"]]
verifica("zigzag: le curve si alternano", len(v) == 4 and v[0]["cingolo_sinistro"] > v[0]["cingolo_destro"] and v[1]["cingolo_destro"] > v[1]["cingolo_sinistro"], v)
a = azione("trema")
verifica("trema: scatti alternati sul posto", a and sum("cingoli" in p for p in a["sequenza"]) == 8, a)
a = azione("fai la trottola")
verifica("trottola: 720 gradi veloce", a and a["gira"]["gradi"] == 720 and a["gira"]["vel"] == 60, a)
a = azione("fai l occhiolino")
verifica("occhiolino: un occhio ammicca, poi tornano aperti",
         a and a["sequenza"][0]["occhi"] == {"sx": "aperti", "dx": "ammicca"} and a["sequenza"][-1]["occhi"] == {"sx": "aperti", "dx": "aperti"}, a)
a = azione("strizza l occhio sinistro")
verifica("occhiolino sinistro", a and a["sequenza"][0]["occhi"]["sx"] == "ammicca", a)
a = azione("vai a dormire")
verifica("dormire: occhi assonnati, riposo, occhi chiusi", a and a["sequenza"][0]["occhi"]["sx"] == "assonnati" and a["sequenza"][-1]["occhi"]["sx"] == "chiusi", a)
a = azione("indica a sinistra")
verifica("indica a sinistra: braccio sinistro", a and a["sequenza"][0]["comportamento"] == "stendi_braccio_sinistro", a)
a = azione("dammi la mano")
verifica("stretta di mano: pinza destra", a and [p.get("comportamento") for p in a["sequenza"] if "comportamento" in p][:3] == ["stendi_braccio_destro", "apri_pinza_destro", "chiudi_pinza_destro"], a)
a = azione("esulta")
verifica("esulta: braccia su con occhi felici", a and a["sequenza"][0]["comportamento"] == "alza_braccia" and a["sequenza"][0]["occhi"] == "felici", a)
a = azione("ridi")
verifica("ridi: gesto felice + emozione Felice + occhi felici", a and a["comportamento"] == "felice" and a["emozione"] == "Felice" and a["occhi"] == "felici", a)
a = azione("stupisciti")
verifica("stupisciti: emozione Stupito (esiste nel catalogo di prova)", a and a["emozione"] == "Stupito", a)
cat2 = copy.deepcopy(cat)
cat2["emozioni"].pop("Stupito")
a = interpreta("stupisciti", cat2, tel)
verifica("stupisciti senza 'Stupito': ripiega su Curioso", a and a["emozione"] == "Curioso", a)
a = azione("che ore sono")
verifica("ore: due righe sul display", a and len(a["info"]) == 2 and a["info"][0].startswith("sono le "), a)
a = azione("quanto consumi")
verifica("consumo: legge V/A/W dalla telemetria", a and "5.02 V" in a["info"][0] and "stima" in a["info"][0], a)
a = interpreta("quanto consumi", cat, {"dati": {}})
verifica("consumo senza dati: lo dice", a and "non ho" in a["info"][0], a)
a = azione("che gesti sai fare")
verifica("elenco gesti: contiene saluto e non 'nessuno'", a and any("saluto" in r for r in a["info"]) and not any("nessuno" in r for r in a["info"]), a)
a = azione("che occhi sai fare")
verifica("elenco occhi: contiene innamorati", a and any("innamorati" in r for r in a["info"]), a)
a = azione("che suoni hai")
verifica("elenco suoni: conta i file", a and "9 suoni" in a["info"][0], a)
a = azione("che motori hai")
verifica("elenco motori: include i cingoli", a and any("cingoli (2)" in r for r in a["info"]), a)
a = azione("che dispositivi sono collegati")
verifica("dispositivi: esp32 e scheda", a and "esp32 ok" in a["info"][0] and "scheda ok" in a["info"][0], a)

# gesti mancanti nel robot: la funzione ritorna None invece di un'azione rotta
cat3 = copy.deepcopy(cat)
cat3["comportamenti"] = {"riposo": "", "nessuno": ""}
for frase in ("guardati intorno", "esulta", "dammi la mano", "ridi", "fai il confuso"):
    a = interpreta(frase, cat3, tel)
    verifica(f"senza i gesti nel catalogo {frase!r} non produce un'azione rotta",
             a is None or (a.get("funzione") != "nessuno" and (("sequenza" in a and all(p for p in a["sequenza"])) or "sequenza" not in a)), a)

# ------------------------------------------------------------------------------------------------------ 5) stato condiviso: ripeti, contrario, velocita'
F.ULTIMA["a"] = None
a = azione("ripeti")
verifica("ripeti senza storia: lo dice", a and "info" in a and "non ho ancora" in a["info"][0], a)
a = azione("fai il contrario")
verifica("contrario senza storia: lo dice", a and "info" in a, a)


class Finto:
    def __init__(self):
        self.c = []

    def cingolo(self, *x):
        self.c.append(("cingolo",) + x)
        return True, ""

    def cingoli(self, *x):
        self.c.append(("cingoli",) + x)
        return True, ""

    def gira(self, *x):
        self.c.append(("gira",) + x)
        return True, ""

    def esprimi(self, **k):
        self.c.append(("esprimi", k))
        return True, ""

    def muovi(self, *x):
        self.c.append(("muovi",) + x)
        return True, ""

    def show(self, **k):
        self.c.append(("show", k))
        return True


r = Finto()
a = azione("fai 2 passi avanti")
ok, err = esegui(a, r, cat, False, dormi=lambda s: None)
verifica("esegui sequenza (senza dormire davvero)", ok and len(r.c) == 2, (ok, err, r.c))
verifica("dopo l'esecuzione ULTIMA e' ricordata", F.ULTIMA["a"] and F.ULTIMA["a"]["descr"].startswith("2 passi"), F.ULTIMA["a"])
r = Finto()
a = azione("ripeti")
ok, _ = esegui(a, r, cat, False, dormi=lambda s: None)
verifica("ripeti: rifa' i 2 passi", ok and len(r.c) == 2 and F.ULTIMA["a"]["descr"].startswith("2 passi"), r.c)
r = Finto()
a = azione("ripeti 3 volte")
ok, _ = esegui(a, r, cat, False, dormi=lambda s: None)
verifica("ripeti 3 volte: 6 comandi, l'ultima azione resta quella originale", ok and len(r.c) == 6 and F.ULTIMA["a"]["descr"].startswith("2 passi"), (len(r.c), F.ULTIMA["a"]["descr"]))
r = Finto()
a = azione("fai il contrario")
ok, _ = esegui(a, r, cat, False, dormi=lambda s: None)
verifica("contrario: tutti i passi con velocita' negativa", ok and len(r.c) == 2 and all(x[2] < 0 for x in r.c), r.c)
r = Finto()
esegui(azione("gira a destra di 90 gradi"), r, cat, False, dormi=lambda s: None)
r = Finto()
esegui(azione("fai il contrario"), r, cat, False, dormi=lambda s: None)
verifica("contrario di un giro a destra: giro a sinistra", r.c and r.c[0][0] == "gira" and r.c[0][1] == "SX", r.c)
esegui(azione("balla"), Finto(), cat, False, dormi=lambda s: None)
a = azione("fai il contrario")
verifica("contrario di un gesto: non si puo', lo dice", a and "info" in a, a)

v0 = F.STATO["vel"]
r = Finto()
esegui(azione("velocita bassa"), r, cat, False, dormi=lambda s: None)
verifica("velocita bassa: STATO = 25", F.STATO["vel"] == 25, F.STATO)
a = azione("fai 2 passi avanti")
verifica("con velocita' 25 i passi vanno a 25", a and a["sequenza"][0]["cingolo"]["vel"] == 25, a)
esegui(azione("velocita alta"), Finto(), cat, False, dormi=lambda s: None)
verifica("velocita alta: 55", F.STATO["vel"] == 55, F.STATO)
a = azione("fai un cerchio")
verifica("con velocita' 55 le curve restano <= 60", a and all(max(p["cingoli"]["velocita"].values()) <= 60 for p in a["sequenza"]), a)
esegui(azione("velocita normale"), Finto(), cat, False, dormi=lambda s: None)
verifica("velocita normale: 40", F.STATO["vel"] == 40, F.STATO)
F.STATO["vel"] = v0
# la simulazione NON cambia lo stato
F.STATO["vel"] = 40
simula(azione("velocita bassa"), cat)
verifica("simula non cambia lo stato", F.STATO["vel"] == 40, F.STATO)

# ------------------------------------------------------------------------------------------------------ 6) durante una missione, i movimenti si rifiutano
for frase in ("fai un quadrato", "fai una curva larga a destra", "gira un po a destra", "vai a sinistra", "trema", "dondola"):
    a = azione(frase)
    ok, err = esegui(a, Finto(), cat, True, dormi=lambda s: None)
    verifica(f"in missione {frase!r} e' rifiutato", not ok and "missione" in err, (ok, err))
for frase in ("che ore sono", "fai gli occhi tristi", "ridi"):
    a = azione(frase)
    ok, err = esegui(a, Finto(), cat, True, dormi=lambda s: None)
    verifica(f"in missione {frase!r} (non muove i cingoli) e' permesso", ok, (ok, err))

# ------------------------------------------------------------------------------------------------------ 7) STOP ferma una sequenza
import threading  # noqa: E402
import time  # noqa: E402

r = Finto()
a = azione("fai un quadrato")


def lunga():
    esegui(a, r, cat, False)               # con il tempo vero


th = threading.Thread(target=lunga, daemon=True)
th.start()
time.sleep(0.5)
F.annulla_sequenze()
th.join(3)
verifica("STOP ferma la sequenza: il thread finisce subito", not th.is_alive(), th.is_alive())
verifica("dopo lo STOP la sequenza ha mandato solo il primo passo", len(r.c) <= 1, len(r.c))
r2 = Finto()
a2 = azione("fai un quadrato")
th = threading.Thread(target=lambda: esegui(a2, r2, cat, False), daemon=True)
th.start()
time.sleep(0.4)
esegui(azione("fai l occhiolino"), Finto(), cat, False, dormi=lambda s: None)   # un comando nuovo annulla la sequenza vecchia
th.join(3)
verifica("un comando nuovo ferma la sequenza in corso", not th.is_alive() and len(r2.c) <= 1, (th.is_alive(), len(r2.c)))

# ------------------------------------------------------------------------------------------------------ riepilogo
nomi = [r_[2] for r_ in REGISTRO]
verifica("nomi delle funzioni tutti diversi", len(nomi) == len(set(nomi)), [n for n in nomi if nomi.count(n) > 1])
nuove = len(REGISTRO) - 15 - 12            # 12 sono quelle della memoria (provate in prova_memoria)
print(f"\n{len(REGISTRO)} funzioni nel registro (almeno 57 nuove: {nuove} oltre alle 15 di prima)")
verifica("almeno 50 funzioni nuove", nuove >= 50, nuove)
print("\nTUTTO OK" if not ko else f"\n{ko} PROBLEMI")
sys.exit(1 if ko else 0)
