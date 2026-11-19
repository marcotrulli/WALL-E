"""FUNZIONI VOCALI DI WALL-E - tutto quello che il robot capisce a parole, in UN posto, ordinato per gruppi.

Una frase detta (o scritta) passa per queste funzioni in ordine di priorita': la prima che la riconosce decide l'azione,
SENZA l'LLM (risposta immediata e sempre uguale). Se nessuna la riconosce, ci pensa l'LLM (missioni, conversazione, emozioni).

COME SI AGGIUNGE UNA FUNZIONE  (basta un blocco, piu' o meno cosi'):

    @funzione("movimento", "saltella", ["saltella", "fai un saltello"], priorita=45)
    def saltella(c):                       # c = la frase gia' normalizzata (vedi Ctx in corpo.py)
        if "saltella" in c.w:              # c.t = testo, c.w = parole, c.n = primo numero, c.lato_sx/lato_dx, c.cat, c.tel
            return c.comp("balla", "saltello")      # un gesto del catalogo del robot (config/robot.json)
        return None                        # None = "non e' per me", passa alla funzione dopo

L'azione che si ritorna e' un dizionario con "descr" (cosa dice il display) e UNA di queste chiavi:
    {"comportamento": nome, "emozione": ..., "suono": ...}     un gesto del catalogo (+ verso/emozione)   -> robot.esprimi
    {"pose": {motore: gradi}, "tempo_ms": n}                   muove subito dei motori                    -> robot.muovi
    {"cingolo": {"id", "vel", "tempo_ms"}}                     un cingolo (o "entrambi") per un tempo breve -> robot.cingolo
    {"gira": {"dir": "DX"|"SX", "gradi": n, "vel": n}}         curva sul posto                            -> robot.gira
    {"info": ["riga", ...]}                                    scrive sul display (stato, aiuto...)      -> robot.show
    {"sequenza": [azione, azione, ...], "pausa_s": n}          piu' azioni una dopo l'altra
    {"animazione": nome}                                       un gruppo di animazioni a fasi (pc/animazioni.py)
Per vedere tutto:   python -m pc.funzioni --lista     (dalla cartella robot)
Prova senza robot:  python bench\\prova_corpo.py
"""
import copy
import random
import re
import sys
import threading
import time

from pc import corpo as C
from pc.corpo import Ctx, NA, NB

REGISTRO = []          # (priorita, gruppo, nome, esempi, funzione)


def funzione(gruppo, nome, esempi=(), priorita=50):
    """Registra una funzione vocale. priorita piu' BASSA = provata prima."""
    def deco(f):
        REGISTRO.append((priorita, gruppo, nome, list(esempi), f))
        REGISTRO.sort(key=lambda r: r[0])
        return f
    return deco


# =====================================================================================================================
#  ANIMAZIONI A FASI (create dalla scheda "Animazioni" dell'app, in config/animazioni.json): si chiamano con le loro frasi
# =====================================================================================================================
@funzione("animazioni", "animazione_vocale", ["(le frasi che scegli per ogni animazione, es. 'fai la ronda')"], 5)
def animazione_vocale(c):
    from pc import animazioni as A
    try:
        elenco = A.frasi_vocali()
    except Exception:
        return None
    for frase, nome in elenco:
        if re.search(NB + re.escape(frase) + NA, c.t):
            return {"animazione": nome, "descr": f"animazione '{nome}'"}
    return None


# =====================================================================================================================
#  MOTORI E CINGOLI PER NOME
# =====================================================================================================================
@funzione("cingoli", "cingolo", ["muovi cingolo destro avanti a 30", "cingolo sinistro indietro per due secondi", "cingoli avanti"], 10)
def cingolo(c):
    """Un cingolo (o tutti e due) a velocita' costante per un tempo breve (default 1,5 s, max 4 s)."""
    return C._cingolo(c.w, c.t, c.cat)


@funzione("motori", "motore_per_nome",
          ["servo 2 a 45", "smart servo tre a venti gradi", "braccio stepper destro a trenta", "servo_1 al massimo",
           "motore 4 a riposo", "gomito destro a 40 gradi", "polso flessione sinistro a 100", "collo base a 20"], 20)
def motore_per_nome(c):
    """Un motore indicato per nome/numero o per parte+giunto, con un valore assoluto o relativo ('di 10 gradi in piu')."""
    return C._motore_diretto(c.w, c.t, c.cat, c.tel) or C._giunto_valore(c.w, c.t, c.cat, c.tel)


# =====================================================================================================================
#  MOVIMENTO SUL POSTO (cingoli)
# =====================================================================================================================
NON_CINGOLI = {"testa", "collo", "sguardo", "occhi", "braccio", "braccia", "polso", "gomito", "spalla", "pinza", "pinze",
               "mano", "mani", "cingolo", "cingoli", "servo", "motore", "smart", "stepper", "guarda"}


def _secondi(c, default):
    m = re.search(r"per\s+(\d+(?:\s*[.,]\s*\d+)?)\s*(?:secondi|secondo|sec|s)" + NA, c.t)
    if not m:
        m = re.search(r"(\d+(?:\s*[.,]\s*\d+)?)\s*(?:secondi|secondo|sec)" + NA, c.t)
    if not m:
        return default, False
    return max(0.3, min(4.0, float(m.group(1).replace(" ", "").replace(",", ".")))), True


@funzione("movimento", "gira",
          ["gira a destra", "gira di 180 gradi a destra", "girati a sinistra di 90 gradi", "mezzo giro a destra", "fai dietrofront",
           "fai un giro su te stesso", "un quarto di giro a sinistra"], 30)
def gira(c):
    """Curva sul posto: un cingolo avanti e l'altro indietro (a destra: sinistro avanti e destro indietro; a sinistra il contrario).
    Senza angolo: 90 gradi. 'mezzo giro' / 'dietrofront' = 180, 'quarto di giro' = 90, 'giro completo' = 360. Angolo approssimato."""
    if c.w & NON_CINGOLI:
        return None
    verbi = c.w & {"gira", "girati", "giri", "ruota", "ruotare", "ruotati", "voltati", "volta", "svolta", "pivota", "curva"}
    giro = bool(c.w & {"giro", "dietrofront", "inversione", "semigiro"})
    if not (verbi or giro):
        return None
    if c.w & {"sx", "sinistra", "sinistro"} and not c.w & {"dx", "destra", "destro"}:
        d = "SX"
    elif c.w & {"dx", "destra", "destro"}:
        d = "DX"
    else:
        d = None
    gradi = None
    m = re.search(r"(\d+)\s*(?:gradi|gr)" + NA, c.t) or re.search(r"(?:di|per)\s+(\d+)" + NA, c.t)
    if m and "secondi" not in c.w:
        gradi = int(m.group(1))
    elif c.w & {"mezzo", "mezza", "semigiro", "dietrofront", "inversione"} or "180" in c.t:
        gradi = 180
    elif "quarto" in c.w:
        gradi = 90
    elif giro and c.w & {"completo", "intero", "intera", "pieno", "360"} or re.search(r"(?:un|1)\s+giro" + NA, c.t) and not c.w & {"mezzo", "mezza", "quarto"}:
        gradi = 360
    if gradi is None:
        if d is None:
            return None                       # "gira" da solo: troppo vago
        gradi = 90
    if d is None:
        if not (giro or gradi):               # niente direzione: si gira a destra
            return None
        d = "DX"
    gradi = max(5, min(720, gradi))
    lato = "destra" if d == "DX" else "sinistra"
    return {"gira": {"dir": d, "gradi": gradi, "vel": 40}, "descr": f"giro a {lato} di {gradi} gradi"}


@funzione("movimento", "passi_e_tempo",
          ["vai avanti per 3 secondi", "indietreggia", "vai indietro per due secondi", "fai un passo avanti", "fai un passo indietro"], 35)
def passi_e_tempo(c):
    """Avanti/indietro con i cingoli per un tempo BREVE (max 4 s). 'Vai avanti' da solo NON e' qui: e' una missione (continua
    finche' non dici stop). Qui: 'per N secondi', 'un passo', 'indietreggia'."""
    if c.w & NON_CINGOLI:
        return None
    indietro = bool(c.w & {"indietreggia", "arretra", "retromarcia", "indietreggiare"}) or (
        "indietro" in c.w and bool(c.w & {"vai", "torna", "fai", "muoviti", "vieni", "cammina", "va"}))
    avanti = bool(c.w & {"avanza", "avanti", "cammina", "muoviti", "procedi", "vai", "va"}) and not indietro
    if not (indietro or avanti):
        return None
    passo = bool(c.w & {"passo", "passetto"})
    sec, esplicito = _secondi(c, 0.8 if passo else 1.5)
    if avanti and not (esplicito or passo):
        return None                           # "vai avanti" = missione (ci pensa il cervello)
    vel = -40 if indietro else 40
    return {"cingolo": {"id": "entrambi", "vel": vel, "tempo_ms": int(sec * 1000)},
            "descr": f"{'indietro' if indietro else 'avanti'} per {sec:.1f} s" + (" (un passo)" if passo else "")}


VERBI_VAI = {"vai", "va", "vieni", "spostati", "muoviti", "andare", "procedi", "cammina"}
LATI = {"sinistra": "SX", "sx": "SX", "sinistro": "SX", "destra": "DX", "dx": "DX", "destro": "DX"}
PAROLE_OK = {"a", "verso", "la", "il", "un", "po", "poco", "piano", "ancora", "per", "secondi", "secondo", "sec", "di", "gradi",
             "wall", "e", "walle", "ti", "da", "adesso", "ora", "subito", "per", "favore", "prego"}


@funzione("movimento", "vai_di_lato",
          ["vai a sinistra", "vai a destra", "vai a destra per 3 secondi", "spostati a sinistra", "vai verso sinistra di 45 gradi"], 32)
def vai_di_lato(c):
    """'Vai a sinistra/destra': gira sul posto (90 gradi, o quelli detti) e poi avanza a velocita' costante e uguale sui due cingoli
    (1,5 s, o i secondi detti). Solo la frase NUDA: 'vai a destra del tavolo' ha una destinazione e va al cervello."""
    if c.w & NON_CINGOLI or not (c.w & VERBI_VAI):
        return None
    lati = {LATI[w] for w in c.w if w in LATI}
    if len(lati) != 1:
        return None
    for t in re.findall(r"[a-z0-9_]+", c.t):                  # ogni altra parola (del tavolo, davanti alla porta...) = destinazione
        if not (t in PAROLE_OK or t in VERBI_VAI or t in LATI or t.isdigit()):
            return None
    d = lati.pop()
    m = re.search(r"(\d+)\s*(?:gradi|gr)" + NA, c.t)
    gradi = max(5, min(180, int(m.group(1)))) if m else 90
    sec, esplicito = _secondi(c, 1.5)
    vel = 40
    t_giro = gradi / max(1.0, 90 * vel / 100) + 0.7           # durata del giro (GRADI_AL_SECONDO_A_VEL_100 = 90) + margine
    lato = "destra" if d == "DX" else "sinistra"
    return {"sequenza": [{"gira": {"dir": d, "gradi": gradi, "vel": vel}, "attesa_s": t_giro},
                         {"cingolo": {"id": "entrambi", "vel": vel, "tempo_ms": int(sec * 1000)}, "attesa_s": 0}],
            "descr": f"vado a {lato}: giro di {gradi} gradi e avanzo per {sec:.1f} s"}


# =====================================================================================================================
#  POSIZIONI, GESTI ED ESPRESSIONI
# =====================================================================================================================
@funzione("posizioni", "riposo", ["mettiti a riposo", "posizione di riposo", "rilassati", "torna a riposo"], 40)
def riposo(c):
    if c.w & {"servo", "motore", "smart", "stepper", "braccio", "braccia", "testa", "cingolo", "cingoli", "gomito"}:
        return None
    if c.w & {"rilassati", "rilassato"} or ("riposo" in c.w and c.w & {"mettiti", "metti", "torna", "posizione", "vai", "tornare"}):
        return c.comp("riposo", "torno a riposo")
    return None


@funzione("gesti", "gesti_fissi", ["balla", "abbracciami", "prendi l'oggetto", "lascia l'oggetto", "fai il saluto"], 41)
def gesti_fissi(c):
    if c.w & {"servo", "motore", "smart", "stepper"}:
        return None
    if c.w & {"piace", "piacciono", "preferisci", "amo", "odi"}:
        return None                                       # "ti piace ballare?" e' una domanda, non un ordine: all'LLM
    if c.w & {"balla", "ballare", "danza", "danzare", "ballaci"}:
        return c.comp("balla", "ballo")
    if "saluto" in c.w and c.w & {"fai", "fammi", "facciamo"} and not c.w & {"braccio", "braccia", "con", "curioso"}:
        return c.comp("saluto", "faccio il saluto")
    if c.w & {"abbracciami", "abbraccio", "abbracciare", "abbracciala", "abbraccia"}:
        return c.comp("abbraccio", "abbraccio")
    if c.w & {"prendi", "afferra", "raccogli", "prendilo", "afferralo"} and not c.w & {"braccio", "braccia"}:
        return c.comp("prendi_oggetto", "prendo l'oggetto")
    if c.w & {"lascia", "molla", "posa", "mollalo", "lascialo", "rilascia"} and not c.w & {"stare", "perdere", "andare"}:
        return c.comp("lascia_oggetto", "lascio l'oggetto")
    return None


EMOZIONI = {  # parola -> (gesto del catalogo, emozione dei versi)
    ("felice", "contento", "allegro", "gioioso"): ("felice", "Felice"),
    ("triste", "tristezza"): ("triste", "Triste"),
    ("spaventato", "impaurito", "paura"): ("spaventato", "Spaventato"),
    ("arrabbiato", "arrabbiata", "furioso", "nervoso"): ("arrabbiato", "Arrabbiato"),
    ("curioso", "curiosita"): ("curioso", "Curioso"),
    ("innamorato", "innamorata"): ("innamorato", "Innamorato"),
    ("pensieroso", "pensa", "rifletti"): ("pensieroso", "Pensieroso"),
}
COMANDO_EMOZIONE = {"sii", "fai", "mostrati", "mostra", "diventa", "fingi", "sembra", "comportati", "fai-finta", "finto"}


def _emozione_in(c):
    for parole, val in EMOZIONI.items():
        if c.w & set(parole):
            return val
    return None


@funzione("espressioni", "emozione", ["sii felice", "fai il triste", "mostrati spaventato", "fai finta di essere arrabbiato"], 42)
def emozione(c):
    """Un'emozione ORDINATA ('sii felice'): gesto + occhi + verso. Le frasi emotive normali ('sei bravo') le capisce l'LLM."""
    if not (c.w & COMANDO_EMOZIONE) or c.w & {"servo", "motore", "smart", "stepper", "verso", "versi", "suono", "suoni", "rumore", "versetto"}:
        return None
    val = _emozione_in(c)
    if not val:
        return None
    gesto, emo = val
    if gesto not in c.cat.get("comportamenti", {}):
        return None
    a = {"comportamento": gesto, "emozione": emo, "descr": f"faccio il {emo.lower()}"}
    return a


@funzione("suoni", "verso", ["fai un verso", "fai un suono triste", "emetti un verso felice", "fai un rumore"], 43)
def verso(c):
    if not (c.w & {"verso", "versi", "suono", "suoni", "rumore", "versetto"}) or not c.w & {"fai", "emetti", "fammi", "fa", "riproduci"}:
        return None
    emo = None
    val = _emozione_in(c)
    if val:
        emo = val[1]
    return {"verso": emo, "descr": f"faccio un verso{' ' + emo.lower() if emo else ''}"}


# =====================================================================================================================
#  TESTA E BRACCIA (a parole)
# =====================================================================================================================
@funzione("braccia", "braccia",
          ["alza il braccio sinistro", "abbassa il braccio destro", "alza le braccia", "piega il gomito destro",
           "apri la pinza sinistra", "chiudi la pinza destra", "ruota il polso destro", "stendi il braccio sinistro",
           "saluta", "saluta con la sinistra"], 60)
def braccia(c):
    return C.braccia(c)


@funzione("testa", "testa",
          ["muovi la testa", "gira la testa a destra", "guarda a sinistra", "guarda su", "guarda giu", "inclina la testa a sinistra",
           "fai no con la testa", "fai si con la testa", "testa dritta", "gira la testa di 20 gradi ancora"], 70)
def testa(c):
    return C.testa(c)


# =====================================================================================================================
#  INFORMAZIONI (scrivono sul display, non muovono niente)
# =====================================================================================================================
@funzione("informazioni", "stato_motori", ["stato dei motori", "temperatura dei motori", "diagnostica", "controlla i motori"], 80)
def stato_motori(c):
    if not (c.w & {"stato", "temperatura", "temperature", "diagnostica", "salute", "controlla", "controllo", "diagnosi"}
            and (c.w & {"motori", "motore", "servo", "robot", "sistema", "te"} or c.w & {"diagnostica", "diagnosi"})):
        return None
    d = (c.tel or {}).get("dati") or {}
    righe = [f"stato: {(c.tel or {}).get('stato', '?')}"]
    caldi = [f"{k} {v['temp']}C" for k, v in d.items() if v.get("temp") and v["temp"] >= 50]
    guai = [f"{k}={v['stato']}" for k, v in d.items() if v.get("stato") not in (None, "OK", "ARRIVATO", "MOVIMENTO", "FERMO", "AVANTI", "INDIETRO")]
    temps = [v["temp"] for v in d.values() if v.get("temp")]
    if temps:
        righe.append(f"temperatura motori: max {max(temps):.0f}C, media {sum(temps) / len(temps):.0f}C")
    righe.append("motori caldi: " + (", ".join(caldi) if caldi else "nessuno"))
    righe.append("problemi: " + (", ".join(guai) if guai else "nessuno"))
    disp = (c.tel or {}).get("dispositivi") or {}
    righe.append("dispositivi: " + ", ".join(f"{k} {v}" for k, v in disp.items()))
    return {"info": righe, "descr": "stato dei motori"}


@funzione("informazioni", "aiuto", ["cosa sai fare", "quali comandi conosci", "aiuto", "elenca i comandi"], 81)
def aiuto(c):
    if not (c.w & {"aiuto", "comandi", "funzioni", "help"} and c.w & {"quali", "elenca", "dimmi", "mostra", "aiuto", "conosci", "ci"}) \
            and not re.search(r"cosa sai fare|che cosa sai fare|cosa puoi fare", c.t):
        return None
    righe = ["Comandi: " + "; ".join(f"{g}: {e[0]}" for g, e in _per_gruppo().items() if e)[:290]]
    righe.append("Missioni: 'vai avanti', 'vai davanti alla porta', 'esplora', 'cerca la palla', 'seguimi'; stop: 'stop'/'basta'")
    return {"info": righe, "descr": "elenco dei comandi"}


# =====================================================================================================================
#  MOTORE DELLE FUNZIONI (di norma non serve toccare da qui in giu')
# =====================================================================================================================
def _per_gruppo():
    g = {}
    for _, gruppo, _, esempi, _ in REGISTRO:
        g.setdefault(gruppo, []).extend(esempi[:1])
    return g


def interpreta(text, cat, tel=None):
    """La frase e' un comando che so eseguire io? Ritorna l'azione (con 'funzione' e 'gruppo') oppure None (allora l'LLM)."""
    if not text or not cat or "motori" not in cat:
        return None
    c = Ctx(text, cat, tel)
    if not c.w:
        return None
    for _, gruppo, nome, _, f in REGISTRO:
        a = f(c)
        if a:
            a.setdefault("funzione", nome)
            a.setdefault("gruppo", gruppo)
            return a
    return None


def _clip(cat, emo):
    chiave = {k.lower(): k for k in cat.get("emozioni", {})}.get((emo or "").lower())
    clips = cat.get("emozioni", {}).get(chiave, []) if chiave else [x for v in cat.get("emozioni", {}).values() for x in v]
    return (random.choice(clips) if clips else None), chiave


# ---------------------------------------------------------------------------------------------------------------------
#  STATO CONDIVISO DELLE FUNZIONI (velocita' dei comandi manuali, ultima azione per "ripeti", annullamento delle sequenze)
# ---------------------------------------------------------------------------------------------------------------------
STATO = {"vel": 40}              # velocita' dei comandi manuali delle funzioni extra (cambia con "vai piu' piano / piu' veloce")
ULTIMA = {"a": None}             # ultima azione eseguita (per "ripeti" e "fai il contrario")
_GEN = [0]
_GEN_LOCK = threading.Lock()
CHIAVI_AZIONE = ("cingolo", "cingoli", "gira", "sequenza", "comportamento", "pose", "verso", "occhi", "animazione")


def annulla_sequenze():
    """Ferma le sequenze in corso (sono azioni a piu' passi che dormono tra un passo e l'altro): da chiamare con ogni STOP."""
    with _GEN_LOCK:
        _GEN[0] += 1


def durata_azione(a, cat=None):
    """Quanto dura (stima, secondi) un'azione: serve alle sequenze per aspettare la fine di un passo prima del prossimo."""
    if "sequenza" in a:
        return sum(_attesa(a, x, cat) for x in a["sequenza"])
    if "cingolo" in a:
        return a["cingolo"].get("tempo_ms", 1500) / 1000 + 0.3
    if "cingoli" in a:
        return a["cingoli"].get("tempo_ms", 1500) / 1000 + 0.3
    if "gira" in a:
        g = a["gira"]
        return g.get("gradi", 90) / max(1.0, 90 * g.get("vel", 40) / 100) + 0.7
    if "pose" in a:
        return a.get("tempo_ms", 700) / 1000 + 0.2
    if "comportamento" in a:
        d = ((cat or {}).get("durate_ms") or {}).get(a["comportamento"])
        return (d / 1000 if d else 1.5) + 0.4
    if "verso" in a:
        return 1.0
    if "pausa" in a:
        return float(a["pausa"])
    return 0.0


def _attesa(seq, x, cat):
    """Pausa DOPO il passo x di una sequenza: la sua 'attesa_s', altrimenti la 'pausa_s' della sequenza, altrimenti la sua durata."""
    if "attesa_s" in x:
        return float(x["attesa_s"])
    if "pausa_s" in seq:
        return float(seq["pausa_s"])
    return durata_azione(x, cat)


def inverti(a):
    """L'azione al contrario (cingoli e curve): avanti<->indietro, destra<->sinistra, sequenza in ordine inverso. None se non si puo'."""
    if "cingolo" in a:
        k = dict(a["cingolo"], vel=-a["cingolo"]["vel"])
        return dict(a, cingolo=k, descr="al contrario: " + a.get("descr", "cingoli"))
    if "cingoli" in a:
        k = a["cingoli"]
        return dict(a, cingoli=dict(k, velocita={m: -v for m, v in k["velocita"].items()}), descr="al contrario: " + a.get("descr", "curva"))
    if "gira" in a:
        g = a["gira"]
        return dict(a, gira=dict(g, dir="SX" if g["dir"] == "DX" else "DX"), descr="al contrario: " + a.get("descr", "giro"))
    if "sequenza" in a:
        passi = [y for y in (inverti(x) for x in reversed(a["sequenza"])) if y]
        return dict(a, sequenza=passi, descr="al contrario: " + a.get("descr", "sequenza")) if passi else None
    return None


def _dormi(secondi, dormi, gen):
    """Dorme a pezzetti di 0,1 s, cosi' uno STOP ferma subito una sequenza anche durante l'attesa. False = interrotta."""
    if gen is None:
        dormi(secondi)
        return True
    fine = time.monotonic() + secondi
    while time.monotonic() < fine:
        if _GEN[0] != gen:
            return False
        dormi(min(0.1, max(0.0, fine - time.monotonic())))
    return _GEN[0] == gen


def esegui(a, robot, cat=None, in_missione=False, dormi=None, registra=True):
    """Esegue l'azione. Ritorna (ok, errore). Durante una missione guida il pilota: cingoli e curve manuali non si fanno.
    Un'azione nuova (o uno STOP: annulla_sequenze) interrompe la sequenza ancora in corso. dormi/registra: per la simulazione."""
    gen = None
    if registra:
        with _GEN_LOCK:
            _GEN[0] += 1
            gen = _GEN[0]
    ok, err = _esegui(a, robot, cat, in_missione, dormi or time.sleep, gen)
    if registra and ok and any(k in a for k in CHIAVI_AZIONE) and not a.get("non_ricordare"):
        ULTIMA["a"] = copy.deepcopy(a)
    return ok, err


def _esegui(a, robot, cat, in_missione, dormi, gen):
    if "sequenza" in a:
        for x in a["sequenza"]:
            if gen is not None and _GEN[0] != gen:
                return True, ""                           # interrotta da uno STOP o da un comando nuovo
            ok, err = _esegui(x, robot, cat, in_missione, dormi, gen)
            if not ok:
                return ok, err
            if not _dormi(_attesa(a, x, cat), dormi, gen):
                return True, ""
        return True, ""
    if "animazione" in a:
        from pc import animazioni as A
        m = A.motore_globale()
        return m.avvia(a["animazione"]) if m else (False, "il motore delle animazioni non e' attivo")
    if ("cingolo" in a or "cingoli" in a or "gira" in a) and in_missione:
        return False, "durante una missione guida il pilota: di' stop prima"
    if "cingolo" in a:
        k = a["cingolo"]
        return robot.cingolo(k["id"], k["vel"], k["tempo_ms"])
    if "cingoli" in a:
        k = a["cingoli"]
        return robot.cingoli(k["velocita"], k.get("tempo_ms", 1500))
    if "gira" in a:
        k = a["gira"]
        return robot.gira(k["dir"], k["gradi"], k.get("vel", 40))
    if "pose" in a:
        return robot.muovi(a["pose"], a.get("tempo_ms", 700))
    if "occhi" in a and "comportamento" not in a:
        o = a["occhi"]
        return robot.esprimi(occhi_sx=o.get("sx") or o.get("dx"), occhi_dx=o.get("dx") or o.get("sx"))
    if "pausa" in a:
        _dormi(float(a["pausa"]), dormi, gen)
        return True, ""
    if "imposta_velocita" in a:
        if gen is not None:
            STATO["vel"] = int(a["imposta_velocita"])
        robot.show(chat=f"velocita' dei comandi manuali: {int(a['imposta_velocita'])}", tipo="sys")
        return True, ""
    if "memoria" in a:                      # ricordare / dire cosa ricorda / dimenticare (pc/funzioni_memoria.py); in simulazione scrive solo cosa farebbe
        from pc import funzioni_memoria as _fm
        return _fm.esegui_memoria(a["memoria"], robot, simulato=(gen is None), cat=cat)
    if "info" in a:
        for r in a["info"][:8]:
            robot.show(chat=r, tipo="sys")
        return True, ""
    if "verso" in a:
        clip, emo = _clip(cat or {}, a["verso"])
        if not clip:
            return False, "il robot non ha suoni per questa emozione"
        return robot.esprimi(suono=clip, emozione=emo)
    if "comportamento" in a:
        campi = {"comportamento": a["comportamento"]}
        if a.get("emozione"):
            clip, emo = _clip(cat or {}, a["emozione"])
            if clip:
                campi.update(suono=clip, emozione=emo)
        if a.get("occhi"):
            campi.update(occhi_sx=a["occhi"], occhi_dx=a["occhi"])
        return robot.esprimi(**campi)
    return False, "azione sconosciuta"


# ---------------------------------------------------------------------------------------------------------------------
#  SIMULAZIONE: cosa farebbe il robot con quest'azione, passo per passo, SENZA muovere niente (per la finestra "Funzioni")
# ---------------------------------------------------------------------------------------------------------------------
def _segno(v):
    return "avanti" if v >= 0 else "indietro"


class RobotSimulato:
    """Finto robot: registra cosa verrebbe comandato e QUANDO, con un orologio virtuale (non dorme davvero)."""

    def __init__(self):
        self.t = 0.0
        self.fine = 0.0              # quando finisce l'ultimo comando (inizio + durata): la durata totale vera
        self.eventi = []

    def dormi(self, s):
        self.t += max(0.0, s)

    def _r(self, testo, durata=0.0):
        self.eventi.append((round(self.t, 1), testo))
        self.fine = max(self.fine, self.t + durata)
        return True, ""

    def cingolo(self, id, vel, tempo_ms=1500):
        chi = "tutti e due i cingoli" if id == "entrambi" else id.replace("_", " ")
        if vel == 0:
            return self._r(f"{chi}: fermi")
        return self._r(f"{chi} {_segno(vel)} a {abs(vel)} per {tempo_ms / 1000:.1f} s", tempo_ms / 1000)

    def cingoli(self, velocita, tempo_ms=1500):
        sx, dx = velocita.get("cingolo_sinistro", 0), velocita.get("cingolo_destro", 0)
        if sx * dx < 0:
            tipo = f"rotazione sul posto verso {'destra' if sx > 0 else 'sinistra'}"
        elif abs(sx) == abs(dx):
            tipo = f"dritto {_segno(sx)}"
        else:
            tipo = f"curva verso {'destra' if abs(sx) > abs(dx) else 'sinistra'} ({_segno(max(sx, dx, key=abs))})"
        return self._r(f"cingolo sinistro {sx:+d} · cingolo destro {dx:+d} per {tempo_ms / 1000:.1f} s  ->  {tipo}", tempo_ms / 1000)

    def gira(self, dir, gradi, vel=40):
        return self._r(f"giro sul posto a {'destra' if dir == 'DX' else 'sinistra'} di {gradi} gradi (velocita' {vel})",
                       gradi / max(1.0, 90 * vel / 100))

    def muovi(self, pose, tempo_ms=700):
        return self._r("muove: " + ", ".join(f"{k} -> {v}" for k, v in pose.items()) + f" in {tempo_ms / 1000:.1f} s", tempo_ms / 1000)

    def esprimi(self, **f):
        parti = []
        if f.get("comportamento"):
            parti.append(f"gesto '{f['comportamento']}'")
        if f.get("occhi_sx") or f.get("occhi_dx"):
            sx, dx = f.get("occhi_sx"), f.get("occhi_dx")
            parti.append(f"occhi {sx}" if sx == dx else f"occhio sinistro {sx}, destro {dx}")
        if f.get("suono"):
            parti.append(f"suono {f['suono']}" + (f" ({f['emozione']})" if f.get("emozione") else ""))
        return self._r(" + ".join(parti) or "espressione")

    def show(self, chat=None, tipo=None, **k):
        if chat:
            self._r(f"scrive sul display: {chat}")
        return True

    def stop(self):
        return self._r("STOP")


def simula(a, cat=None):
    """(eventi, durata_s): eventi = [(secondo, testo)] di quello che l'azione farebbe. Non muove niente e non cambia lo stato."""
    r = RobotSimulato()
    try:
        esegui(a, r, cat, False, dormi=r.dormi, registra=False)
    except Exception as ex:
        r._r(f"(errore nella simulazione: {ex!r})")
    return r.eventi, round(max(r.t, r.fine), 1)


def catalogo():
    """Elenco per la finestra 'Funzioni': [{priorita, gruppo, nome, esempi, descrizione}] in ordine di priorita'."""
    out = []
    for pr, g, nome, esempi, f in REGISTRO:
        doc = " ".join((f.__doc__ or "").split())
        out.append({"priorita": pr, "gruppo": g, "nome": nome, "esempi": list(esempi), "descrizione": doc})
    return out


def main():
    print("FUNZIONI VOCALI (per gruppo, con la priorita' tra parentesi quadre):\n")
    gruppo = None
    for pr, g, nome, esempi, f in sorted(REGISTRO, key=lambda r: (r[1], r[0])):
        if g != gruppo:
            print(f"== {g.upper()}")
            gruppo = g
        print(f"  [{pr:2d}] {nome}")
        for e in esempi:
            print(f"        \"{e}\"")
    print(f"\n{len(REGISTRO)} funzioni. Frasi che nessuna riconosce vanno all'LLM (missioni, conversazione, emozioni).")


from pc import funzioni_extra  # noqa: E402,F401  (registra le funzioni extra: stesso registro, altro file)
from pc import funzioni_memoria  # noqa: E402,F401  (e quelle della memoria: mi chiamo..., ricordati che..., cosa sai di me...)

if __name__ == "__main__":
    sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
    from pc.funzioni import main as _main        # il modulo "vero" (con le extra), non questa copia eseguita come __main__
    _main()
