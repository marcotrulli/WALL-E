"""FUNZIONI VOCALI EXTRA di WALL-E: percorsi, velocita', curve, sguardo, gesti, emozioni, informazioni, controllo.

Stesso registro di pc/funzioni.py (decoratore @funzione): questo file e' solo piu' ordinato da tenere separato. Per vedere
cosa fa ognuna con le frasi d'esempio:  finestra "Funzioni" dell'app, oppure  python -m pc.funzioni.

Regole comuni (pensate per un robot che ancora non e' montato, quindi prudenti):
  - tutto e' BREVE: ogni comando ai cingoli dura al massimo 4 s (il Pi lo limita comunque); i percorsi sono catene di comandi brevi;
  - le sequenze si fermano con STOP o con un comando nuovo (vedi pc/funzioni.py: annulla_sequenze);
  - velocita' dei movimenti = STATO["vel"] (40 di base, la cambia "velocita' bassa/alta/normale");
  - "vai avanti" da solo e' una MISSIONE (pilota + regista) e non e' qui; qui solo frasi con durata, passi o forma;
  - una funzione ritorna None quando la frase non e' per lei: allora tocca alla prossima o, in fondo, all'LLM.
Le azioni sono dizionari (vedi la docstring di pc/funzioni.py): cingolo, cingoli (velocita' diverse = curva), gira, comportamento,
occhi, pausa, sequenza (con "attesa_s" per passo), info, imposta_velocita.
"""
import copy
import re
import time

import ast
import inspect
import os
import textwrap

from pc import funzioni as F
from pc.corpo import DX, NA, POCO, SX, TANTO
from pc.funzioni import NON_CINGOLI, _secondi, funzione as _funzione

# =====================================================================================================================
#  ATTREZZI COMUNI
# =====================================================================================================================
PIANO = {"piano", "lento", "lentamente", "adagio", "pianissimo", "delicatamente", "dolcemente"}
VELOCE = {"veloce", "velocemente", "rapido", "rapidamente", "presto", "scattante"}
INDIETRO = {"indietro", "indietreggia", "arretra", "retromarcia", "dietro", "indietreggiare"}
AVANTI = {"avanti", "avanza", "avanzare", "vai", "va", "cammina", "procedi", "muoviti", "marcia", "corri"}
FARE = {"fai", "fammi", "esegui", "disegna", "percorri", "traccia", "fa", "facciamo", "cammina", "vai", "prova"}
GIRARE = {"gira", "girati", "ruota", "ruotati", "voltati", "volta"}
OCCHI_MAP = {"felici": "felici", "contenti": "felici", "sorridenti": "felici", "tristi": "tristi", "curiosi": "curiosi",
             "sorpresi": "sorpresi", "spalancati": "sorpresi", "stupiti": "sorpresi", "spaventati": "spaventati", "impauriti": "spaventati",
             "arrabbiati": "arrabbiati", "cattivi": "arrabbiati", "furiosi": "arrabbiati", "innamorati": "innamorati", "dolci": "innamorati",
             "cuore": "innamorati", "pensierosi": "pensierosi", "assonnati": "assonnati", "stanchi": "assonnati", "assonnato": "assonnati",
             "normali": "aperti", "aperti": "aperti", "chiusi": "chiusi", "socchiusi": "assonnati"}
OCCHI_FALLBACK = {"aperti": "occhi normali, attenti", "chiusi": "occhi chiusi", "ammicca": "occhiolino / palpebre", "felici": "occhi sorridenti",
                  "tristi": "occhi bassi e tristi", "curiosi": "occhi grandi che scrutano", "sorpresi": "occhi spalancati",
                  "spaventati": "occhi tremolanti", "arrabbiati": "occhi stretti", "innamorati": "occhi a cuore",
                  "pensierosi": "occhi in alto, pensierosi", "assonnati": "occhi socchiusi", "guarda_sinistra": "pupille a sinistra",
                  "guarda_destra": "pupille a destra"}


# Parole che si possono sempre dire in un comando (riempitivi, numeri, unita', lati, velocita'): oltre al vocabolario della funzione stessa.
RIEMPITIVI = {"wall", "walle", "e", "per", "favore", "piacere", "ti", "prego", "dai", "su", "ora", "adesso", "subito", "mi", "puoi", "potresti",
              "vuoi", "me", "lo", "la", "un", "una", "po", "il", "l", "a", "i", "gli", "le", "di", "ancora", "anche", "con",
              "secondi", "secondo", "sec", "volte", "volta", "gradi", "passi", "passo", "a", "al", "alla", "del", "della", "dei", "delle",
              "un", "uno", "poco", "pochino", "molto", "tanto", "piu", "meno"}


def _parole_funzione(f):
    """Tutte le parole scritte (tra virgolette) nel codice della funzione, docstring e frasi di risposta escluse: il suo VOCABOLARIO."""
    try:
        albero = ast.parse(textwrap.dedent(inspect.getsource(f)))
    except (OSError, TypeError, SyntaxError):
        return None
    saltare = set()
    for nodo in ast.walk(albero):
        if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)) and nodo.body and isinstance(nodo.body[0], ast.Expr)                 and isinstance(getattr(nodo.body[0], "value", None), ast.Constant):
            saltare.add(id(nodo.body[0].value))                # la docstring
        if isinstance(nodo, ast.JoinedStr):
            saltare.update(id(v) for v in ast.walk(nodo) if isinstance(v, ast.Constant))      # frasi f"..." (descrizioni dell'azione)
        if isinstance(nodo, ast.Dict):
            for k, v in zip(nodo.keys, nodo.values):
                if isinstance(k, ast.Constant) and k.value in ("descr", "info") and v is not None:
                    saltare.update(id(x) for x in ast.walk(v) if isinstance(x, ast.Constant))
    parole = set()
    for nodo in ast.walk(albero):
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and id(nodo) not in saltare:
            parole.update(re.findall(r"[a-z0-9]+", nodo.value.lower()))
    return parole


def _vocabolario_comune():
    v = set(RIEMPITIVI) | PIANO | VELOCE | INDIETRO | AVANTI | FARE | set(OCCHI_MAP) | DX | SX | POCO | TANTO
    return v | {"destra", "sinistra", "sx", "dx", "destro", "sinistro"}


def funzione(gruppo, nome, esempi=(), priorita=50):
    """Come @funzione di pc/funzioni.py, ma la funzione scatta SOLO se OGNI parola della frase e' nel suo vocabolario (le parole che
    usa il suo codice + quelle degli esempi + riempitivi/numeri/lati). Una frase di conversazione ("canta bene il tuo amico",
    "facciamo due passi in giardino") ha parole fuori vocabolario e va all'LLM invece di muovere il robot. Sbagliare per eccesso
    di prudenza costa poco (risponde l'LLM), sbagliare per eccesso di fiducia fa muovere il robot da solo."""
    def deco(f):
        vocab = _parole_funzione(f)
        for e in esempi:
            vocab = (vocab or set()) | set(re.findall(r"[a-z0-9]+", e.lower().replace("'", " ")))

        def g(c):
            if vocab is not None:
                ammesse = vocab | _vocabolario_comune()
                if any(t not in ammesse and not t.isdigit() for t in c.t.split()):
                    return None
            return f(c)
        g.__doc__ = f.__doc__
        g.__name__ = f.__name__
        g.vocabolario = vocab
        _funzione(gruppo, nome, esempi, priorita)(g)
        return f
    return deco


def _lato(c):
    """'DX' / 'SX' se la frase nomina UN solo lato, altrimenti None."""
    if c.lato_dx and not c.lato_sx:
        return "DX"
    if c.lato_sx and not c.lato_dx:
        return "SX"
    return None


def _nome_lato(d):
    return "destra" if d == "DX" else "sinistra"


def _vel_parola(c):
    """20 se dice 'piano/lento', 60 se 'veloce/di corsa', altrimenti None."""
    if c.w & PIANO:
        return 20
    if c.w & VELOCE or re.search(r"di corsa|a tutta velocita|a razzo|\bcorri\b", c.t):
        return 60
    return None


def _cing(vel, sec, attesa=None):
    sec = max(0.3, min(4.0, sec))
    p = {"cingolo": {"id": "entrambi", "vel": int(vel), "tempo_ms": int(sec * 1000)}}
    if attesa is not None:
        p["attesa_s"] = attesa
    return p


def _arco(vsx, vdx, sec, attesa=None):
    """Curva: i due cingoli vanno avanti (o indietro) a velocita' DIVERSE; il piu' lento e' dal lato verso cui si curva."""
    sec = max(0.3, min(4.0, sec))
    p = {"cingoli": {"velocita": {"cingolo_sinistro": int(vsx), "cingolo_destro": int(vdx)}, "tempo_ms": int(sec * 1000)}}
    if attesa is not None:
        p["attesa_s"] = attesa
    return p


def _giro(d, gradi, vel=40):
    return {"gira": {"dir": d, "gradi": int(gradi), "vel": int(vel)}}


def _o(c, sx, dx=None, attesa=0.0):
    """Passo 'occhi' (None se il robot non ha quell'espressione)."""
    elenco = c.cat.get("occhi") if isinstance(c.cat, dict) else None
    if elenco and (sx not in elenco or (dx or sx) not in elenco):
        return None
    return {"occhi": {"sx": sx, "dx": dx or sx}, "attesa_s": attesa}


def _g(c, nome, emozione=None, occhi=None):
    """Passo 'gesto del catalogo' (None se il robot non ce l'ha)."""
    a = c.comp(nome)
    if not a:
        return None
    if emozione:
        a["emozione"] = emozione
    if occhi:
        elenco = c.cat.get("occhi")
        if not elenco or occhi in elenco:
            a["occhi"] = occhi
    return a


def _emo(c, nome, ripiego="Curioso"):
    em = c.cat.get("emozioni") or {}
    return nome if (not em or nome in em) else (ripiego if ripiego in em else None)


def _pausa(s):
    return {"pausa": s, "attesa_s": 0}


def _seq(passi, descr, **extra):
    """Sequenza dei passi non nulli; dopo l'ultimo non si aspetta. None se non resta niente (il robot non ha quei gesti)."""
    passi = [p for p in passi if p]
    if not passi:
        return None
    passi[-1] = dict(passi[-1], attesa_s=0)
    return dict({"sequenza": passi, "descr": descr}, **extra)


def _righe(titolo, nomi, larghezza=230):
    righe, cur = [], titolo + ": "
    for x in nomi:
        if len(cur) + len(x) + 2 > larghezza:
            righe.append(cur.rstrip(", "))
            cur = "   "
        cur += x + ", "
    righe.append(cur.rstrip(", "))
    return righe[:8]


def _v():
    return F.STATO["vel"]


def _domanda(c):
    """True se sembra una domanda o una frase (perche piangi? non dormi mai, come ridi): non e' un comando."""
    return bool(c.w & {"perche", "come", "quando", "mai", "non", "sempre", "chi", "dove", "quanto"})


def _fuori(c):
    """True se la frase parla di altro (testa, braccia, motori...): le funzioni dei cingoli non la toccano."""
    return bool(c.w & NON_CINGOLI)


# =====================================================================================================================
#  MOVIMENTO: velocita', passi, curve
# =====================================================================================================================
@funzione("movimento", "avanza_con_velocita",
          ["vai avanti piano per 3 secondi", "avanza veloce per 2 secondi", "corri per 3 secondi", "cammina lentamente per 4 secondi"], 31)
def avanza_con_velocita(c):
    """Avanti per un tempo detto, ma LENTO (velocita' 20) o VELOCE (60): entrambi i cingoli alla stessa velocita'. Senza i secondi
    ('vai avanti piano') e' una missione e passa al regista."""
    if _fuori(c) or c.w & INDIETRO or _lato(c) or not (c.w & AVANTI):
        return None
    vel = _vel_parola(c)
    if vel is None:
        return None
    sec, esplicito = _secondi(c, 2.0)
    if not esplicito:
        return None
    return {"cingolo": {"id": "entrambi", "vel": vel, "tempo_ms": int(sec * 1000)},
            "descr": f"avanti {'piano' if vel < 40 else 'veloce'} (velocita' {vel}) per {sec:.1f} s"}


@funzione("movimento", "indietreggia_con_velocita",
          ["indietreggia piano", "vai indietro veloce per 2 secondi", "arretra lentamente"], 31)
def indietreggia_con_velocita(c):
    """Indietro, lento (20) o veloce (60), 1,5 s o i secondi detti. Attenzione: la camera guarda avanti, dietro il robot non vede."""
    if _fuori(c) or not (c.w & INDIETRO):
        return None
    vel = _vel_parola(c)
    if vel is None:
        return None
    sec, _ = _secondi(c, 1.5)
    return {"cingolo": {"id": "entrambi", "vel": -vel, "tempo_ms": int(sec * 1000)},
            "descr": f"indietro {'piano' if vel < 40 else 'veloce'} (velocita' {vel}) per {sec:.1f} s"}


@funzione("movimento", "passi_multipli", ["fai 3 passi avanti", "fai 5 passi indietro", "fammi 4 passi"], 33)
def passi_multipli(c):
    """N passi (2-8) uno dopo l'altro, ognuno 0,8 s alla velocita' base con una piccola pausa. Avanti, o indietro se lo dici."""
    m = re.search(r"(\d+)\s+passi" + NA, c.t)
    if _fuori(c) or not m or not (c.w & (FARE | AVANTI | INDIETRO)):
        return None
    n = int(m.group(1))
    if n < 2:
        return None
    n = min(n, 8)
    indietro = bool(c.w & INDIETRO)
    v = -_v() if indietro else _v()
    return _seq([_cing(v, 0.8, 1.1) for _ in range(n)], f"{n} passi {'indietro' if indietro else 'avanti'}")


@funzione("movimento", "passo_lungo", ["fai un passo lungo avanti", "fai un passo grande indietro", "un passo gigante"], 33)
def passo_lungo(c):
    """Un passo grande: 2,5 s di cingoli alla velocita' base (avanti, o indietro se lo dici)."""
    if _fuori(c) or "passo" not in c.w or not (c.w & {"lungo", "lunga", "grande", "gigante", "enorme", "largo"}):
        return None
    indietro = bool(c.w & INDIETRO)
    return {"cingolo": {"id": "entrambi", "vel": -_v() if indietro else _v(), "tempo_ms": 2500},
            "descr": f"passo lungo {'indietro' if indietro else 'avanti'} (2,5 s)"}


@funzione("movimento", "passo_piccolo", ["fai un passettino avanti", "un mezzo passo indietro", "fai un piccolo passo"], 33)
def passo_piccolo(c):
    """Un passo minuscolo: 0,4 s di cingoli alla velocita' base."""
    if _fuori(c) or not (c.w & {"passo", "passetto", "passettino", "micropasso"}):
        return None
    if not (c.w & {"piccolo", "piccola", "corto", "corta", "mezzo", "mezza", "minuscolo", "passettino", "micropasso"}):
        return None
    indietro = bool(c.w & INDIETRO)
    return {"cingolo": {"id": "entrambi", "vel": -_v() if indietro else _v(), "tempo_ms": 400},
            "descr": f"passettino {'indietro' if indietro else 'avanti'} (0,4 s)"}


@funzione("movimento", "curva_ampia",
          ["fai una curva larga a destra", "curva dolce a sinistra", "svolta ampia a destra"], 29)
def curva_ampia(c):
    """Curva LARGA mentre avanza (non sul posto): i due cingoli avanti a velocita' diverse (50 e 20) per 3 s."""
    d = _lato(c)
    if _fuori(c) or not d or not (c.w & {"curva", "curvare", "svolta", "sterza", "sterzata"}) \
            or not (c.w & {"larga", "ampia", "dolce", "morbida", "aperta", "larghe"}):
        return None
    esterno = min(60, round(_v() * 1.25))
    interno = round(esterno * 0.4)
    vsx, vdx = (esterno, interno) if d == "DX" else (interno, esterno)
    return dict(_arco(vsx, vdx, 3.0), descr=f"curva larga a {_nome_lato(d)} (cingoli {vsx}/{vdx}, 3 s)")


@funzione("movimento", "curva_stretta",
          ["fai una curva stretta a destra", "svolta secca a sinistra", "curva chiusa a destra"], 29)
def curva_stretta(c):
    """Curva STRETTA mentre avanza: un cingolo quasi fermo (45 e 5) per 2 s."""
    d = _lato(c)
    if _fuori(c) or not d or not (c.w & {"curva", "curvare", "svolta", "sterza", "sterzata"}) \
            or not (c.w & {"stretta", "chiusa", "secca", "netta", "strette"}):
        return None
    esterno = min(60, round(_v() * 1.1))
    interno = round(esterno * 0.1)
    vsx, vdx = (esterno, interno) if d == "DX" else (interno, esterno)
    return dict(_arco(vsx, vdx, 2.0), descr=f"curva stretta a {_nome_lato(d)} (cingoli {vsx}/{vdx}, 2 s)")


@funzione("movimento", "gira_un_po",
          ["gira un po' a destra", "girati un pochino a sinistra", "ruota leggermente a destra", "gira tanto a sinistra", "voltati un po a destra", "ruotati un pochino a sinistra"], 29)
def gira_un_po(c):
    """Giro sul posto 'a occhio': POCO (un po', pochino, leggermente) = 20 gradi, TANTO (molto, parecchio) = 180 gradi."""
    d = _lato(c)
    if _fuori(c) or not d or not (c.w & GIRARE) or re.search(r"\d+\s*(gradi|gr)", c.t):
        return None
    poco = c.poco or bool(c.w & {"pochettino", "pochissimo", "leggera", "leggero"})
    tanto = bool(c.w & {"tanto", "molto", "parecchio", "completamente", "tantissimo"})
    if not (poco or tanto) or (poco and tanto):
        return None
    gradi = 20 if poco else 180
    return dict(_giro(d, gradi), descr=f"giro a {_nome_lato(d)} di {gradi} gradi ({'poco' if poco else 'tanto'})")


@funzione("movimento", "trottola", ["fai la trottola", "fai una piroetta", "fai la trottola a sinistra"], 29)
def trottola(c):
    """Giri veloci sul posto: 'trottola' = 2 giri completi (720 gradi) a velocita' 60; 'piroetta' = 1 giro (360) a 50."""
    if _fuori(c) or not (c.w & {"trottola", "trottolina", "piroetta", "piroette"}):
        return None
    d = _lato(c) or "DX"
    if c.w & {"piroetta", "piroette"}:
        return dict(_giro(d, 360, 50), descr=f"piroetta a {_nome_lato(d)} (360 gradi)")
    return dict(_giro(d, 720, 60), descr=f"trottola a {_nome_lato(d)} (720 gradi, veloce)")


# =====================================================================================================================
#  PERCORSI E MOVIMENTI A SEQUENZA
# =====================================================================================================================
@funzione("percorsi", "zigzag", ["fai lo zigzag", "vai a zig zag", "fai uno slalom a sinistra", "serpeggia"], 34)
def zigzag(c):
    """Quattro curve alternate (destra, sinistra, destra, sinistra) di 1,2 s, i cingoli a 45 e 15: avanza serpeggiando."""
    if _fuori(c) or not (re.search(r"zig\s*zag", c.t) or c.w & {"slalom", "serpeggia", "serpenteggia", "serpeggiando"}):
        return None
    d = _lato(c) or "DX"
    esterno = min(60, round(_v() * 1.1))
    interno = round(esterno * 0.33)
    passi = []
    for i in range(4):
        verso = d if i % 2 == 0 else ("SX" if d == "DX" else "DX")
        vsx, vdx = (esterno, interno) if verso == "DX" else (interno, esterno)
        passi.append(_arco(vsx, vdx, 1.2, 1.4))
    return _seq(passi, f"zigzag (parte a {_nome_lato(d)}: 4 curve alternate)")


@funzione("percorsi", "dondola", ["dondola", "ondeggia", "fai il dondolo"], 34)
def dondola(c):
    """Dondola avanti e indietro: tre volte avanti 0,4 s e indietro 0,4 s a velocita' 30 (resta quasi nello stesso punto)."""
    if _fuori(c) or not (c.w & {"dondola", "dondolati", "ondeggia", "oscilla", "ciondola", "dondolo"}):
        return None
    passi = []
    for _ in range(3):
        passi += [_cing(30, 0.4, 0.6), _cing(-30, 0.4, 0.6)]
    return _seq(passi, "dondolo avanti e indietro (3 volte)")


@funzione("percorsi", "trema", ["trema", "scuotiti", "fai il brivido"], 34)
def trema(c):
    """Trema di paura: occhi spaventati e otto scatti rapidi (0,3 s) alternati a destra e a sinistra sul posto, poi occhi normali."""
    if _fuori(c) or not (c.w & {"trema", "tremi", "tremare", "scuotiti", "brivido", "rabbrividisci"}):
        return None
    passi = [_o(c, "spaventati", attesa=0.2)]
    for i in range(8):
        passi.append(_arco(55, -55, 0.3, 0.4) if i % 2 == 0 else _arco(-55, 55, 0.3, 0.4))
    passi.append(_o(c, "aperti"))
    return _seq(passi, "tremo di paura")


def _percorso(c, parola, lati, gradi_giro, nome):
    if _fuori(c) or parola not in c.w or not (c.w & FARE):
        return None
    d = _lato(c) or "DX"
    sec, _ = _secondi(c, 1.5)
    v = _v()
    passi = []
    for _ in range(lati):
        passi += [_cing(v, sec), _giro(d, gradi_giro)]
    return _seq(passi, f"{nome}: {lati} lati da {sec:.1f} s, giri a {_nome_lato(d)} di {gradi_giro} gradi")


@funzione("percorsi", "quadrato", ["fai un quadrato", "percorri un quadrato a sinistra", "fai un quadrato con lati di 2 secondi"], 36)
def quadrato(c):
    """Un quadrato: 4 volte (avanti 1,5 s + giro sul posto di 90 gradi). Con 'per N secondi' cambia la lunghezza dei lati."""
    return _percorso(c, "quadrato", 4, 90, "quadrato")


@funzione("percorsi", "triangolo", ["fai un triangolo", "percorri un triangolo a sinistra"], 36)
def triangolo(c):
    """Un triangolo: 3 volte (avanti 1,5 s + giro sul posto di 120 gradi)."""
    return _percorso(c, "triangolo", 3, 120, "triangolo")


@funzione("percorsi", "cerchio", ["fai un cerchio", "fai un giro tondo a sinistra", "percorri un cerchio a destra"], 28)
def cerchio(c):
    """Un cerchio avanzando: due curve da 4 s con i cingoli a 50 e 17 (la grandezza vera dipende dal robot, da misurare)."""
    if _fuori(c) or not (c.w & {"cerchio", "cerchi", "tondo", "circolare"}) or not (c.w & FARE):
        return None
    d = _lato(c) or "DX"
    esterno = min(60, round(_v() * 1.25))
    interno = round(esterno * 0.35)
    vsx, vdx = (esterno, interno) if d == "DX" else (interno, esterno)
    return _seq([_arco(vsx, vdx, 4.0), _arco(vsx, vdx, 4.0)], f"cerchio a {_nome_lato(d)} (2 curve da 4 s)")


@funzione("percorsi", "avanti_e_indietro", ["vai avanti e indietro", "fai avanti e indietro 3 volte", "avanti e indietro"], 33)
def avanti_e_indietro(c):
    """Avanti 0,8 s e indietro 0,8 s a velocita' 30, ripetuto 2 volte (o '3 volte', massimo 5)."""
    if _fuori(c) or not re.search(r"avanti e (indietro|dietro)|avanti indietro", c.t):
        return None
    m = re.search(r"(\d+)\s+volte", c.t)
    n = max(1, min(5, int(m.group(1)))) if m else 2
    passi = []
    for _ in range(n):
        passi += [_cing(30, 0.8, 1.1), _cing(-30, 0.8, 1.1)]
    return _seq(passi, f"avanti e indietro, {n} volte")


# =====================================================================================================================
#  OCCHI E SGUARDO
# =====================================================================================================================
@funzione("sguardo", "occhi_per_nome",
          ["fai gli occhi tristi", "chiudi gli occhi", "apri gli occhi", "spalanca gli occhi", "occhi innamorati", "occhi a sinistra", "muovi gli occhi a destra"], 38)
def occhi_per_nome(c):
    """Cambia l'espressione dei due occhi (display rotondi): felici, tristi, curiosi, sorpresi, spaventati, arrabbiati, innamorati,
    pensierosi, assonnati, aperti, chiusi; 'occhi a sinistra/destra' sposta le pupille. Non muove nient'altro."""
    if not (c.w & {"occhi", "occhio"}) or c.w & {"strizza", "ammicca", "occhiolino", "incrocia", "incrociati", "storti"}:
        return None
    stato = None
    if c.w & {"spalanca", "spalancali", "spalancare", "spalancati"}:
        stato = "sorpresi"
    elif c.w & {"chiudi", "chiudere", "chiudili", "chiusi"}:
        stato = "chiusi"
    elif c.w & {"apri", "aprire", "aprili"}:
        stato = "aperti"
    else:
        for w in c.t.split():
            if w in OCCHI_MAP:
                stato = OCCHI_MAP[w]
                break
    if stato is None:
        d = _lato(c)
        if d:
            stato = "guarda_sinistra" if d == "SX" else "guarda_destra"
    if stato is None:
        return None
    p = _o(c, stato)
    return dict(p, descr=f"occhi {stato.replace('_', ' ')}") if p else None


_CACHE_OCCHI = {"mtime": None, "dati": []}


def _espressioni_disegnate():
    """Le espressioni di config/occhi.json (riletto solo se il file cambia)."""
    try:
        import occhi as _O
        m = os.path.getmtime(_O.CONFIG) if os.path.exists(_O.CONFIG) else None
        if m != _CACHE_OCCHI["mtime"]:
            _CACHE_OCCHI.update(mtime=m, dati=[e for e in _O.carica()["espressioni"] if not _O.valida(e)])
    except Exception:
        _CACHE_OCCHI.update(mtime=None, dati=[])
    return _CACHE_OCCHI["dati"]


@_funzione("sguardo", "occhi_disegnati", ["occhi da gatto", "fai l'espressione occhi da gatto", "metti gli occhi stellati"], 37)
def occhi_disegnati(c):
    """Usa un'espressione degli occhi che hai DISEGNATO nell'editor (scheda Occhi), dicendone il nome ("occhi da gatto", "fai l'espressione X") o una delle
    sue 'frasi a voce'. Solo se il nome o la frase c'e' per intero: niente indovinelli. Funziona se il robot l'ha ricevuta (Salva/Invia nell'editor)."""
    esp = _espressioni_disegnate()
    if not esp or _fuori(c) and not (c.w & {"occhi", "occhio", "espressione", "sguardo"}):
        return None
    from pc.corpo import norm
    t = re.sub(r"^(wall e |walle )", "", c.t)
    t = re.sub(r"( per favore| per piacere| adesso| ora)+$", "", t).strip()
    nudo = re.sub(r"^((fai|metti|mostra|usa|fammi|prova|attiva|ora|adesso) )?((l |gli |le |lo |la |un |una |il )?(espressione|occhi|occhio|sguardo) )?", "", t).strip()
    elenco = (c.cat.get("occhi") or {})
    for e in esp:
        nome = norm(e["nome"])
        frasi = [norm(f) for f in e.get("frasi", []) if f.strip()]
        senza_verbo = re.sub(r"^(fai|metti|mostra|usa|fammi|prova|attiva|ora|adesso)( (l|gli|le|lo|la|un|una|il))? ", "", t)
        if t in frasi or senza_verbo in frasi or t == nome or nudo == nome or t in (f"occhi {nome}", f"espressione {nome}", f"gli occhi {nome}", f"fai gli occhi {nome}"):
            if e["nome"] not in elenco:                                   # disegnata ma non ancora arrivata al robot
                return {"info": [f"L'espressione '{e['nome']}' non e' ancora sul robot: nell'editor degli occhi premi 'Invia al robot'."],
                        "descr": f"espressione '{e['nome']}' da inviare", "non_ricordare": True}
            return {"occhi": {"sx": e["nome"], "dx": e["nome"]}, "descr": f"occhi '{e['nome']}'"}
    return None


@funzione("sguardo", "occhiolino", ["fai l'occhiolino", "ammicca", "strizza l'occhio sinistro"], 38)
def occhiolino(c):
    """Occhiolino: un occhio ammicca (il destro, o il sinistro se lo dici) per 1,2 s, poi tornano normali."""
    if not (c.w & {"occhiolino", "strizza", "ammicca", "ammiccare"}):
        return None
    sx_ok = _lato(c) == "SX"
    primo = _o(c, "ammicca", "aperti") if sx_ok else _o(c, "aperti", "ammicca")
    return _seq([dict(primo, attesa_s=1.2) if primo else None, _o(c, "aperti")], f"occhiolino con l'occhio {'sinistro' if sx_ok else 'destro'}")


@funzione("sguardo", "occhi_incrociati", ["fai gli occhi incrociati", "fai lo strabico", "occhi storti"], 38)
def occhi_incrociati(c):
    """Faccia buffa: le pupille guardano verso il naso (occhi incrociati) per 2 s, poi tornano normali."""
    if not (re.search(r"occhi (incrociati|storti)|strabic|strabismo|incrocia gli occhi", c.t)):
        return None
    primo = _o(c, "guarda_destra", "guarda_sinistra")
    return _seq([dict(primo, attesa_s=2.0) if primo else None, _o(c, "aperti")], "occhi incrociati per 2 s")


@funzione("sguardo", "sbatti_palpebre", ["sbatti le palpebre", "batti le ciglia", "sbatti gli occhi"], 38)
def sbatti_palpebre(c):
    """Sbatte le palpebre due volte: occhi chiusi e aperti, 0,3 s l'uno."""
    if not re.search(r"palpebre|ciglia|sbatti gli occhi|sbatti l occhio", c.t):
        return None
    return _seq([_o(c, "chiusi", attesa=0.3), _o(c, "aperti", attesa=0.3), _o(c, "chiusi", attesa=0.3), _o(c, "aperti")],
                "sbatto le palpebre due volte")


@funzione("sguardo", "guardati_intorno", ["guardati intorno", "dai un'occhiata in giro", "guarda in giro"], 46)
def guardati_intorno(c):
    """Si guarda intorno: occhi curiosi, testa a sinistra, a destra, poi dritta. Non muove i cingoli."""
    if not re.search(r"guardati intorno|guarda (in )?giro|guarda intorno|occhiata (in giro|intorno)|osserva la stanza", c.t):
        return None
    return _seq([_o(c, "curiosi"), _g(c, "guarda_sinistra"), _g(c, "guarda_destra"), _g(c, "guarda_avanti"), _o(c, "aperti")],
                "mi guardo intorno: sinistra, destra, avanti")


@funzione("sguardo", "guarda_su_giu", ["guarda su e giu", "guarda in alto e in basso", "guarda in alto e in basso con la testa"], 46)
def guarda_su_giu(c):
    """La testa guarda in alto, poi in basso, poi torna dritta."""
    if not re.search(r"guarda (in )?(su|alto) e (in )?(giu|basso)|su e giu con la testa", c.t):
        return None
    return _seq([_g(c, "guarda_su"), _g(c, "guarda_giu"), _g(c, "guarda_avanti")], "guardo su, poi giu, poi avanti")


@funzione("sguardo", "confuso", ["fai il confuso", "sembra perplesso", "mostrati dubbioso", "fai finta di essere confuso"], 46)
def confuso(c):
    """Faccia da 'non ho capito': occhi pensierosi, la testa si inclina a sinistra e poi a destra, poi torna dritta."""
    if not (c.w & {"confuso", "confusa", "perplesso", "perplessa", "dubbioso", "dubbiosa"}) or not (c.w & {"fai", "fingi", "mostrati", "sii", "sembra", "comportati", "fammi", "mostra", "finta"}):
        return None
    return _seq([_o(c, "pensierosi"), _g(c, "inclina_testa_sinistra"), _g(c, "inclina_testa_destra"), _g(c, "guarda_avanti")],
                "faccio il confuso (testa inclinata a sinistra e a destra)")


@funzione("sguardo", "sbircia", ["sbircia a destra", "sbircia a sinistra", "sbircia"], 46)
def sbircia(c):
    """Sbircia da un lato (1,5 s) e torna dritto; senza lato guarda prima a sinistra e poi a destra."""
    if not (c.w & {"sbircia", "spia", "occhieggia", "sbirciare"}):
        return None
    d = _lato(c)
    if d:
        nome = "guarda_sinistra" if d == "SX" else "guarda_destra"
        return _seq([_g(c, nome), _pausa(1.5), _g(c, "guarda_avanti")], f"sbircio a {_nome_lato(d)}")
    return _seq([_g(c, "guarda_sinistra"), _g(c, "guarda_destra"), _g(c, "guarda_avanti")], "sbircio a sinistra e a destra")


# =====================================================================================================================
#  GESTI E BRACCIA (combinano i gesti del catalogo: il robot non ha bisogno di pose nuove)
# =====================================================================================================================
@funzione("gesti", "vai_a_dormire", ["vai a dormire", "fai la nanna", "dormi", "fai un pisolino"], 47)
def vai_a_dormire(c):
    """Va a dormire: occhi assonnati, posizione di riposo, poi occhi chiusi (restano chiusi finche' non lo svegli)."""
    if c.w & {"non", "perche", "mai"}:
        return None
    if not (c.w & {"dormire", "nanna", "pisolino", "buonanotte"} and c.w & {"vai", "fai", "mettiti", "ora", "adesso", "buonanotte"}) \
            and c.t not in ("dormi", "wall e dormi", "dormi ora"):
        return None
    return _seq([_o(c, "assonnati", attesa=1.2), _g(c, "riposo"), _o(c, "chiusi")], "vado a dormire (occhi chiusi)")


@funzione("gesti", "svegliati", ["svegliati", "risvegliati", "alzati"], 47)
def svegliati(c):
    """Si sveglia: apre gli occhi, guarda avanti e fa la faccia curiosa con un verso curioso."""
    if not (c.w & {"svegliati", "sveglia", "risvegliati", "alzati"}) or c.w & {"non", "perche", "mai"}:
        return None
    return _seq([_o(c, "aperti", attesa=0.6), _g(c, "guarda_avanti"), _g(c, "curioso", emozione=_emo(c, "Curioso"), occhi="curiosi")],
                "mi sveglio")


@funzione("gesti", "saluta_entrambe", ["saluta con entrambe le braccia", "saluta con tutte e due le mani", "saluta con le due braccia"], 48)
def saluta_entrambe(c):
    """Saluta con tutti e due i bracci, uno dopo l'altro (prima il destro, poi il sinistro)."""
    if not re.search(r"salut\w* .*(entrambe|entrambi|tutte e (due|2)|tutti e (due|2)|(due|2) braccia|(due|2) mani)", c.t):
        return None
    return _seq([_g(c, "saluto"), _g(c, "saluta_sinistra")], "saluto con tutte e due le braccia")


@funzione("gesti", "inchinati", ["inchinati", "fai un inchino", "fai la riverenza"], 48)
def inchinati(c):
    """Inchino: la testa si abbassa per 1,2 s e poi torna in riposo."""
    if not (c.w & {"inchinati", "inchino", "riverenza", "inchinarti"}):
        return None
    return _seq([_g(c, "guarda_giu"), _pausa(1.2), _g(c, "riposo")], "faccio un inchino")


@funzione("gesti", "esulta", ["esulta", "festeggia", "evviva", "urra"], 49)
def esulta(c):
    """Esulta: alza le braccia con occhi felici e un verso felice, poi torna a riposo dopo 2 s."""
    if not (c.w & {"esulta", "esultare", "festeggia", "festeggiare", "evviva", "urra", "hurra"}):
        return None
    return _seq([_g(c, "alza_braccia", emozione=_emo(c, "Felice"), occhi="felici"), _pausa(2.0), _g(c, "riposo")], "esulto")


@funzione("gesti", "mani_in_alto", ["mani in alto", "arrenditi", "alza le mani"], 49)
def mani_in_alto(c):
    """'Mani in alto!': alza le braccia con occhi spaventati e un verso spaventato, poi torna a riposo dopo 2,5 s."""
    if not (re.search(r"mani in alto|alza le mani|arrenditi|mi arrendo|ti arrendi", c.t)):
        return None
    return _seq([_g(c, "alza_braccia", emozione=_emo(c, "Spaventato"), occhi="spaventati"), _pausa(2.5), _g(c, "riposo")], "alzo le mani")


@funzione("gesti", "dammi_il_cinque", ["dammi il cinque", "batti il cinque", "high five"], 49)
def dammi_il_cinque(c):
    """'Dammi il cinque': alza il braccio destro (gesto del saluto) con occhi felici."""
    if not re.search(r"(dammi|dai|batti|fammi|picchia|facciamo) (il )?(cinque|5)|high five", c.t):
        return None
    a = _g(c, "saluto", emozione=_emo(c, "Felice"), occhi="felici")
    return dict(a, descr="porgo la mano per il cinque") if a else None


@funzione("gesti", "stringi_la_mano", ["stringimi la mano", "dammi la mano", "stretta di mano"], 49)
def stringi_la_mano(c):
    """Stretta di mano: stende il braccio destro, apre la pinza, aspetta 1,5 s, la chiude, aspetta 1 s e torna a riposo."""
    if not re.search(r"(stringi|stringimi|dammi|porgi|porgimi|dai|stendi) (la )?mano|stretta di mano|stringiamoci la mano", c.t):
        return None
    return _seq([_g(c, "stendi_braccio_destro"), _g(c, "apri_pinza_destro"), _pausa(1.5), _g(c, "chiudi_pinza_destro"), _pausa(1.0),
                 _g(c, "riposo")], "stretta di mano col braccio destro")


@funzione("gesti", "passa_oggetto", ["passami l'oggetto", "porgimi l'oggetto", "dammi l'oggetto"], 49)
def passa_oggetto(c):
    """Passa un oggetto: lo prende, stende il braccio destro, lo lascia e torna a riposo."""
    if not re.search(r"passami|porgimi|dammi (l )?(oggetto|cosa)|porta(mi)? (l )?oggetto", c.t):
        return None
    return _seq([_g(c, "prendi_oggetto"), _g(c, "stendi_braccio_destro"), _g(c, "lascia_oggetto"), _g(c, "riposo")],
                "prendo l'oggetto, lo porgo e lo lascio")


@funzione("gesti", "indica", ["indica a destra", "indica a sinistra", "indicami la sinistra"], 49)
def indica(c):
    """Indica un lato: stende il braccio da quel lato e guarda da quella parte per 2,5 s, poi torna a riposo."""
    d = _lato(c)
    if not d or not (c.w & {"indica", "indicami", "indicalo", "indicare"}):
        return None
    lato = "sinistro" if d == "SX" else "destro"
    return _seq([_g(c, f"stendi_braccio_{lato}"), _g(c, "guarda_sinistra" if d == "SX" else "guarda_destra"), _pausa(2.5), _g(c, "riposo")],
                f"indico a {_nome_lato(d)}")


@funzione("gesti", "ginnastica", ["fai un po' di ginnastica", "fai stretching", "fai il riscaldamento"], 50)
def ginnastica(c):
    """Ginnastica: alza e abbassa le braccia due volte, poi fa si' e no con la testa."""
    if not (c.w & {"ginnastica", "stretching", "riscaldamento", "esercizi", "esercizio"}) or not (c.w & FARE | c.w & {"un", "po"}):
        return None
    return _seq([_g(c, "alza_braccia"), _g(c, "riposo"), _g(c, "alza_braccia"), _g(c, "riposo"), _g(c, "annuisci"), _g(c, "scuoti_testa")],
                "ginnastica: braccia su e giu (2 volte), si' e no con la testa")


@funzione("gesti", "apri_chiudi_pinze", ["apri e chiudi le pinze", "fai il granchio", "batti le pinze"], 50)
def apri_chiudi_pinze(c):
    """Apre e chiude le due pinze insieme, due volte (1 s tra l'apertura e la chiusura)."""
    if not re.search(r"apri e chiudi (le |la )?(pinze|pinza|mani|mano)|fai il granchio|batti le pinze|pizzica", c.t):
        return None
    passi = []
    for _ in range(2):
        passi += [_g(c, "apri_pinza_destro"), _g(c, "apri_pinza_sinistro"), _pausa(1.0), _g(c, "chiudi_pinza_destro"),
                  _g(c, "chiudi_pinza_sinistro"), _pausa(1.0)]
    return _seq(passi, "apro e chiudo le pinze (2 volte)")


@funzione("gesti", "agita_braccia", ["agita le braccia", "sventola le braccia", "fai il matto"], 50)
def agita_braccia(c):
    """Agita le braccia: le alza e le abbassa due volte con occhi spaventati, poi occhi normali."""
    if not re.search(r"agita le braccia|sventola le braccia|fai il matto|dimena le braccia", c.t):
        return None
    return _seq([_o(c, "spaventati"), _g(c, "alza_braccia"), _g(c, "riposo"), _g(c, "alza_braccia"), _g(c, "riposo"), _o(c, "aperti")],
                "agito le braccia")


# =====================================================================================================================
#  EMOZIONI E VERSI (un gesto + occhi + un suono della categoria giusta)
# =====================================================================================================================
def _emozione_azione(c, gesto, emo, occhi, descr):
    a = _g(c, gesto, emozione=_emo(c, emo), occhi=occhi)
    return dict(a, descr=descr) if a else None


@funzione("emozioni", "ridi", ["ridi", "fai una risata", "sorridi", "sghignazza"], 44)
def ridi(c):
    """Ride: gesto felice, occhi felici e un verso felice."""
    if _domanda(c) or not (c.w & {"ridi", "ridacchia", "sghignazza", "sorridi"} or ("risata" in c.w and c.w & {"fai", "fammi"})):
        return None
    return _emozione_azione(c, "felice", "Felice", "felici", "rido")


@funzione("emozioni", "piangi", ["piangi", "fai finta di piangere", "singhiozza"], 44)
def piangi(c):
    """Piange: gesto triste, occhi tristi e un verso triste."""
    if _domanda(c) or not (c.w & {"piangi", "piangere", "singhiozza", "singhiozzare"} or ("lacrime" in c.w and c.w & {"fai", "fammi", "versa"})):
        return None
    return _emozione_azione(c, "triste", "Triste", "tristi", "piango")


@funzione("emozioni", "sospira", ["sospira", "fai un sospiro"], 44)
def sospira(c):
    """Sospira: occhi assonnati, un verso triste, poi occhi normali dopo 1,5 s."""
    if _domanda(c) or not (c.w & {"sospira", "sospirare", "sospiro"}):
        return None
    return _seq([_o(c, "assonnati"), {"verso": _emo(c, "Triste")}, _pausa(1.5), _o(c, "aperti")], "sospiro")


@funzione("emozioni", "ruggisci", ["ruggisci", "ringhia", "fai il cattivo"], 44)
def ruggisci(c):
    """Fa il cattivo: gesto arrabbiato, occhi arrabbiati e un verso arrabbiato."""
    if _domanda(c) or not (c.w & {"ruggisci", "ringhia", "ringhiare", "minaccia"} or (c.w & {"cattivo", "cattivone"} and c.w & {"fai", "fammi"})):
        return None
    return _emozione_azione(c, "arrabbiato", "Arrabbiato", "arrabbiati", "faccio il cattivo")


@funzione("emozioni", "fai_il_dolce", ["innamorati", "fai il dolce", "fai il tenero", "fai il carino"], 44)
def fai_il_dolce(c):
    """Fa il dolce: gesto da innamorato, occhi a cuore e un verso tenero."""
    if not (c.w & {"innamorati", "dolce", "tenero", "carino"}) or not (c.w & {"fai", "fammi", "innamorati", "sii"}):
        return None
    return _emozione_azione(c, "innamorato", "Innamorato", "innamorati", "faccio il dolce")


@funzione("emozioni", "sbadiglia", ["sbadiglia", "fai uno sbadiglio"], 44)
def sbadiglia(c):
    """Sbadiglia: occhi assonnati per 2 s e poi di nuovo aperti."""
    if _domanda(c) or not (c.w & {"sbadiglia", "sbadigliare", "sbadiglio"}):
        return None
    return _seq([_o(c, "assonnati", attesa=2.0), _o(c, "aperti")], "sbadiglio")


@funzione("emozioni", "stupisciti", ["stupisciti", "sorprenditi", "fai il sorpreso", "fai una faccia stupita"], 44)
def stupisciti(c):
    """Si stupisce: occhi spalancati, gesto curioso e un verso di stupore (o curioso)."""
    if not (c.w & {"stupisciti", "sorprenditi", "stupirti"} or re.search(r"fai (il |lo )?(sorpreso|stupito)|faccia (sorpresa|stupita)", c.t)):
        return None
    return _emozione_azione(c, "curioso", "Stupito", "sorpresi", "mi stupisco")


@funzione("emozioni", "canta", ["canta", "canticchia", "fischietta"], 45)
def canta(c):
    """Canta (a modo suo): un verso allegro mentre muove la testa, con occhi felici."""
    if _domanda(c) or not (c.w & {"canta", "cantare", "canticchia", "fischietta", "cantaci", "cantami"}):
        return None
    return _emozione_azione(c, "muovi_testa", "Felice", "felici", "canto")


@funzione("emozioni", "vergognati", ["vergognati", "fai il timido", "fai l'imbarazzato"], 45)
def vergognati(c):
    """Si vergogna: occhi tristi e testa bassa per 2 s, poi torna dritto."""
    if not (c.w & {"vergognati", "timido", "timida", "imbarazzato", "imbarazzata"}) or not (c.w & {"fai", "fammi", "vergognati", "sii", "mostrati"}):
        return None
    return _seq([_o(c, "tristi"), _g(c, "guarda_giu"), _pausa(2.0), _g(c, "guarda_avanti"), _o(c, "aperti")], "mi vergogno")


# =====================================================================================================================
#  INFORMAZIONI (scrivono sul display, non muovono niente)
# =====================================================================================================================
GIORNI = ["lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica"]
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"]


@funzione("informazioni", "ora_e_data", ["che ore sono", "che giorno e oggi", "che data e", "quanti ne abbiamo"], 82)
def ora_e_data(c):
    """Scrive sul display l'ora e la data di oggi (dall'orologio del PC)."""
    resto = re.sub(r"^(wall e |walle )?", "", c.t)
    if not re.fullmatch(r"(che ore sono|che ora e|che ora fai|che giorno e|che data e|che data|quanti ne abbiamo|dimmi l ora|dimmi la data)"
                        r"( adesso| ora| oggi| per favore)*", resto):
        return None
    t = time.localtime()
    return {"info": [f"sono le {t.tm_hour:02d}:{t.tm_min:02d}", f"oggi e {GIORNI[t.tm_wday]} {t.tm_mday} {MESI[t.tm_mon - 1]} {t.tm_year}"],
            "descr": "ora e data"}


@funzione("informazioni", "consumo", ["quanto consumi", "che tensione hai", "come va la batteria", "quanti watt usi"], 83)
def consumo(c):
    """Scrive sul display tensione, corrente e potenza del Raspberry (misurate con l'INA219 se c'e', altrimenti stimate)."""
    if not (c.w & {"consumo", "consumi", "consuma", "batteria", "tensione", "corrente", "watt", "ampere", "alimentazione", "assorbimento"}
            and c.w & {"quanto", "quanta", "quanti", "che", "dimmi", "come", "qual", "quale", "mostra", "controlla", "va"}) or _fuori(c):
        return None
    p = (c.tel or {}).get("pi") or {}
    if p.get("W") is None:
        return {"info": ["consumo: non ho ancora una misura dal Raspberry"], "descr": "consumo (nessun dato)"}
    righe = [f"Raspberry: {p['V']:.2f} V, {p['A']:.2f} A, {p['W']:.1f} W" + (" (stima)" if p.get("fonte") == "stima" else " (misura)")]
    if p.get("sottotensione"):
        righe.append("ATTENZIONE: sottotensione, l'alimentatore non regge")
    return {"info": righe, "descr": "consumo del Raspberry"}


@funzione("informazioni", "dispositivi", ["che dispositivi sono collegati", "cosa hai collegato", "dimmi i dispositivi"], 84)
def dispositivi(c):
    """Scrive sul display quali schede sono collegate al Raspberry (ESP32, scheda stampante) e se rispondono."""
    if not (c.w & {"dispositivi", "collegati", "collegato", "collegata", "connessi"} and c.w & {"quali", "che", "cosa", "dimmi", "elenca", "sono", "hai"}):
        return None
    d = (c.tel or {}).get("dispositivi") or {}
    if not d:
        return {"info": ["dispositivi: non ho ancora informazioni dal Raspberry"], "descr": "dispositivi (nessun dato)"}
    return {"info": ["dispositivi: " + ", ".join(f"{k} {v}" for k, v in d.items())], "descr": "dispositivi collegati"}


@funzione("informazioni", "elenca_gesti", ["che gesti sai fare", "elenca i gesti", "quali movimenti conosci"], 85)
def elenca_gesti(c):
    """Scrive sul display i nomi di tutti i gesti (comportamenti) che il robot conosce."""
    if not re.search(r"(che|quali) (gesti|movimenti|comportamenti)|elenca (i )?(gesti|movimenti|comportamenti)|(gesti|movimenti) (che )?(sai|conosci|hai)", c.t):
        return None
    nomi = sorted(k for k in (c.cat.get("comportamenti") or {}) if k != "nessuno")
    return {"info": _righe(f"gesti ({len(nomi)})", nomi), "descr": f"{len(nomi)} gesti"}


@funzione("informazioni", "elenca_occhi", ["che occhi sai fare", "elenca le espressioni", "quali espressioni hai"], 85)
def elenca_occhi(c):
    """Scrive sul display le espressioni degli occhi che il robot sa fare."""
    if not re.search(r"(che|quali) (occhi|espressioni)|elenca (gli )?occhi|elenca le espressioni|(occhi|espressioni) (che )?(sai|hai|conosci)", c.t):
        return None
    occhi = c.cat.get("occhi") or OCCHI_FALLBACK
    nomi = sorted(occhi)
    return {"info": _righe(f"occhi ({len(nomi)})", nomi), "descr": f"{len(nomi)} espressioni degli occhi"}


@funzione("informazioni", "elenca_suoni", ["che suoni hai", "quali versi sai fare", "quali emozioni hai"], 85)
def elenca_suoni(c):
    """Scrive sul display le categorie di versi (emozioni) e quanti suoni ha per ognuna."""
    if not re.search(r"(che|quali) (suoni|versi|emozioni)|elenca (i )?(suoni|versi|emozioni)|quanti (suoni|versi)", c.t):
        return None
    em = c.cat.get("emozioni") or {}
    if not em:
        return {"info": ["suoni: non ho il catalogo dei suoni"], "descr": "suoni (nessun dato)"}
    tot = sum(len(v) for v in em.values())
    return {"info": _righe(f"{tot} suoni in {len(em)} emozioni", [f"{k} ({len(v)})" for k, v in sorted(em.items())]), "descr": f"{tot} suoni"}


@funzione("informazioni", "elenca_animazioni", ["che animazioni hai", "elenca le animazioni", "quali animazioni conosci"], 85)
def elenca_animazioni(c):
    """Scrive sul display le animazioni a fasi create nell'app (scheda Animazioni) con la frase per chiamarle."""
    if not re.search(r"(che|quali) animazioni|elenca (le )?animazioni|animazioni (che )?(sai|hai|conosci)", c.t):
        return None
    try:
        from pc import animazioni as A
        gruppi = A.carica().get("gruppi", [])
    except Exception:
        gruppi = []
    if not gruppi:
        return {"info": ["animazioni: non ne hai ancora create (scheda Animazioni dell'app)"], "descr": "animazioni (nessuna)"}
    righe = [f"{g['nome']}: \"{(g.get('frasi') or [g['nome']])[0]}\"" for g in gruppi]
    return {"info": _righe(f"animazioni ({len(gruppi)})", righe, 230), "descr": f"{len(gruppi)} animazioni"}


@funzione("informazioni", "elenca_motori", ["che motori hai", "quanti motori ci sono", "elenca i motori"], 85)
def elenca_motori(c):
    """Scrive sul display quanti motori ha il robot, divisi per parte del corpo."""
    if not re.search(r"(che|quali) motori|elenca (i )?motori|quanti motori|motori (che )?(hai|ci sono)", c.t):
        return None
    parti = {}
    for k, m in (c.cat.get("motori") or {}).items():
        parti.setdefault(m.get("parte", "?"), []).append(k)
    for k in c.cat.get("cingoli") or []:
        parti.setdefault("cingoli", []).append(k)
    return {"info": _righe(f"{sum(len(v) for v in parti.values())} motori", [f"{p} ({len(v)})" for p, v in sorted(parti.items())]),
            "descr": "motori per parte"}


# =====================================================================================================================
#  CONTROLLO: velocita' dei movimenti manuali, ripeti, contrario
# =====================================================================================================================
@funzione("controllo", "regola_velocita",
          ["velocita' bassa", "imposta la velocita' alta", "velocita' normale", "metti la velocita' lenta"], 25)
def regola_velocita(c):
    """Cambia la velocita' dei movimenti MANUALI (passi, curve, percorsi): bassa 25, normale 40, alta 55. Serve la parola
    'velocita': 'vai piu' piano' da solo va al regista, perche' in missione la velocita' la decide il pilota."""
    if "velocita" not in c.w or _fuori(c) or c.w & {"secondi", "passi", "gradi"}:
        return None
    if c.w & {"bassa", "lenta", "ridotta", "minima", "piano", "lento", "dimezza", "dimezzata"}:
        v = 25
    elif c.w & {"alta", "veloce", "massima", "rapida", "raddoppia", "raddoppiata"}:
        v = 55
    elif c.w & {"normale", "standard", "media", "normali"}:
        v = 40
    else:
        return None
    return {"imposta_velocita": v, "descr": f"velocita' dei movimenti manuali: {v}", "non_ricordare": True}


def _pulita(c):
    return " ".join(w for w in c.t.split() if w not in {"wall", "walle", "per", "favore", "piacere", "dai", "su", "ti", "prego", "e"})


@funzione("controllo", "ripeti", ["ripeti", "rifallo", "ripeti 3 volte", "di nuovo", "un'altra volta"], 26)
def ripeti(c):
    """Ripete l'ULTIMA azione eseguita (anche un percorso), 1 volta o N volte (massimo 5). Se non ha fatto ancora niente lo dice."""
    m = re.fullmatch(r"(ripeti|ripetilo|ripetila|rifallo|rifalla|rifai|fallo di nuovo|fallo ancora|ancora una volta|un altra volta|di nuovo|bis)"
                     r"(?: (\d+) volte)?", _pulita(c))
    if not m:
        return None
    a = F.ULTIMA["a"]
    if not a:
        return {"info": ["non ho ancora fatto niente da ripetere"], "descr": "niente da ripetere", "non_ricordare": True}
    n = max(1, min(5, int(m.group(2)))) if m.group(2) else 1
    if n == 1:
        return dict(copy.deepcopy(a), descr="ripeto: " + a.get("descr", "l'ultima azione"), non_ricordare=True)
    return {"sequenza": [copy.deepcopy(a) for _ in range(n)], "pausa_s": 0.5, "descr": f"ripeto {n} volte: " + a.get("descr", "l'ultima azione"),
            "non_ricordare": True}


@funzione("controllo", "contrario", ["fai il contrario", "rifai al contrario", "inverti il movimento"], 26)
def contrario(c):
    """Fa il CONTRARIO dell'ultimo movimento ai cingoli: avanti<->indietro, destra<->sinistra; un percorso lo rifa' al rovescio.
    Dirlo due volte torna al movimento di prima. Non vale per gesti, occhi o suoni."""
    if not re.fullmatch(r"(fai il contrario|rifai al contrario|fallo al contrario|al contrario|inverti( il movimento)?|disfa( il movimento)?)", _pulita(c)):
        return None
    a = F.ULTIMA["a"]
    inv = F.inverti(a) if a else None
    if not inv:
        return {"info": ["non c'e' un movimento ai cingoli da invertire"], "descr": "niente da invertire", "non_ricordare": True}
    return inv
