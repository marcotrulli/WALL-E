"""ANIMAZIONI A FASI di WALL-E: gruppi di fasi, ognuna con piu' azioni INSIEME e una CONDIZIONE che dice quando passare avanti.

  gruppo "saluto curioso"   (frasi vocali: "saluta curioso"; ripeti 1 volta)
    fase 1:  muovi smart_servo_4 a 30 gradi (velocita' 50/100)  +  cingolo destro avanti per 4 s  +  muovi servo_2 a 40 (velocita' 30/100)
             poi aspetta:  [ la persona e' vista ]  oppure  [ passano 10 s ]
    fase 2:  gesto "saluto"  +  verso felice          poi aspetta:  [ comando vocale "grazie" ]
    ...

Il gruppo si salva in config/animazioni.json (si modifica dalla scheda "Animazioni" dell'app, o a mano). Si lancia dall'app, a voce
(una delle frasi del gruppo) o dal codice:  Motore.avvia("nome").  STOP / "stop" ferma tutto subito.

Per AGGIUNGERE un tipo di azione o di condizione basta una riga nelle tabelle AZIONI / CONDIZIONI (campi per la finestra) e un
metodo nel Motore:  _a_<tipo>(azione, stato)  oppure  _c_<tipo>(condizione, stato)  (vedi gli esempi qui sotto).
"""
import copy
import json
import os
import random
import re
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PERCORSO = os.path.join(os.path.dirname(HERE), "config", "animazioni.json")

CLASSI = ["person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light", "fire hydrant",
          "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe",
          "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite", "baseball bat",
          "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl",
          "banana", "apple", "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
          "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone", "microwave",
          "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush"]
# (la porta NON e' tra le 80 classi di YOLO: per "vai alla porta" si usano ostacolo davanti, tempi, persone, ecc.)
CLASSI_IT = {"persona": "person", "bottiglia": "bottle", "tazza": "cup", "sedia": "chair", "divano": "couch", "letto": "bed",
             "tavolo": "dining table", "televisore": "tv", "computer portatile": "laptop", "telefono": "cell phone", "libro": "book",
             "zaino": "backpack", "gatto": "cat", "cane": "dog", "pianta": "potted plant", "vaso": "vase", "orologio": "clock",
             "palla": "sports ball", "mela": "apple", "banana": "banana", "bicchiere": "wine glass", "ciotola": "bowl"}
LATI = ["qualsiasi", "sinistra", "centro", "destra"]
# parti di un oggetto (frazione dell'altezza del riquadro, dall'alto). Per le PERSONE la percezione misura anche la distanza di ogni parte.
PARTI = {"tutto": (0.0, 1.0), "testa": (0.0, 0.22), "busto": (0.22, 0.58), "gambe": (0.55, 1.0), "alto": (0.0, 0.45), "basso": (0.55, 1.0)}
EVENTI = ["FORZA", "TEMP_ALTA", "NON_RISPONDE", "LIMITE", "COMPORTAMENTO_FALLITO", "DISPOSITIVO_MUTO", "WATCHDOG"]

# ---------------------------------------------------------------------------------------------------------------------
#  TABELLE: tipo -> (etichetta, [ (chiave, genere, default, etichetta) ])      generi: motore cingolo gesto occhi suono emozione
#           classe lato evento scelta:a|b|c num int pct testo
# ---------------------------------------------------------------------------------------------------------------------
AZIONI = {
    "muovi_motore": ("Muovi un motore", [("motore", "motore", "smart_servo_4", "motore"), ("posizione", "num", 30, "a (gradi / mm)"),
                                          ("velocita", "pct", 50, "velocita' %")]),
    "cingolo": ("Muovi un cingolo", [("cingolo", "cingolo", "cingolo_destro", "cingolo"), ("direzione", "scelta:avanti|indietro", "avanti", "verso"),
                                     ("velocita", "pct", 40, "velocita' % (max 60)"), ("durata_s", "num", 4, "per (secondi)")]),
    "gira": ("Gira sul posto", [("direzione", "scelta:destra|sinistra", "destra", "verso"), ("gradi", "int", 90, "di (gradi)"),
                                ("velocita", "pct", 40, "velocita' %")]),
    "gesto": ("Fai un gesto", [("gesto", "gesto", "saluto", "gesto del catalogo")]),
    "occhi": ("Cambia gli occhi", [("sx", "occhi", "aperti", "occhio SINISTRO"), ("dx", "occhi", "aperti", "occhio DESTRO")]),
    "suono": ("Fai un verso", [("emozione", "emozione", "Felice", "emozione"), ("file", "suono", "", "oppure un file preciso")]),
    "messaggio": ("Scrivi sul display", [("testo", "testo", "Ciao!", "testo")]),
    # --- compiti con la visione: il robot guarda e si muove da solo finche' la fase non finisce
    "scansiona": ("Cerca guardandosi intorno (scansione)", [("classe", "classe", "person", "cosa cerco"), ("parte", "parte", "tutto", "quale parte"),
                                                           ("modo", "scelta:testa|corpo|entrambi", "entrambi", "muovo")]),
    "raggiungi": ("Raggiungi il bersaglio", [("classe", "classe", "person", "bersaglio"), ("parte", "parte", "gambe", "parte"),
                                             ("distanza_m", "num", 0.6, "fermati a (m)"), ("velocita", "pct", 35, "velocita' % (max 60)")]),
}
AZIONI_VISIONE = ("scansiona", "raggiungi")

CONDIZIONI = {
    # --- tempo e azioni
    "fine_azioni": ("Quando le azioni sono finite", [], False),
    "tempo": ("Aspetta N secondi", [("secondi", "num", 3, "secondi")], False),
    "casuale": ("Aspetta un tempo a caso", [("min_s", "num", 2, "da (s)"), ("max_s", "num", 6, "a (s)")], False),
    "sempre": ("Subito (nessuna attesa)", [], False),
    "ora_del_giorno": ("Dopo una certa ora", [("ora", "testo", "18:00", "ora (HH:MM)")], False),
    # --- voce
    "voce_qualsiasi": ("Quando dico qualcosa", [], False),
    "voce_frase": ("Quando dico una di queste parole", [("parole", "testo", "vai, si, ok", "parole (separate da virgola)")], False),
    # --- visione (camera + YOLO)
    "persona_vista": ("Vede una persona", [("minimo", "int", 1, "almeno N"), ("lato", "lato", "qualsiasi", "da")], True),
    "nessuna_persona": ("Non vede nessuna persona", [("per_s", "num", 3, "da (secondi)")], True),
    "oggetto_visto": ("Vede un oggetto", [("classe", "classe", "bottle", "oggetto"), ("lato", "lato", "qualsiasi", "da"),
                                          ("conf", "num", 0.4, "sicurezza minima 0-1")], True),
    "oggetto_non_visto": ("Non vede piu' un oggetto", [("classe", "classe", "bottle", "oggetto"), ("per_s", "num", 3, "da (secondi)")], True),
    "oggetto_vicino": ("Un oggetto e' vicino", [("classe", "classe", "person", "oggetto"), ("distanza_m", "num", 1.0, "piu' vicino di (m)")], True),
    "ostacolo_davanti": ("C'e' un ostacolo davanti", [("ostacolo", "classe", "qualsiasi", "di che tipo"), ("soglia_m", "num", 0.8, "piu' vicino di (m)")], True),
    "bersaglio_visto": ("Vede il bersaglio", [("classe", "classe", "person", "bersaglio"), ("parte", "parte", "tutto", "parte"),
                                              ("lato", "lato", "qualsiasi", "da"), ("conf", "num", 0.4, "sicurezza 0-1")], True),
    "bersaglio_raggiunto": ("Ha raggiunto il bersaglio", [("classe", "classe", "person", "bersaglio"), ("parte", "parte", "tutto", "parte"),
                                                          ("distanza_m", "num", 0.6, "piu' vicino di (m)")], True),
    "bersaglio_perso": ("Ha perso il bersaglio", [("classe", "classe", "person", "bersaglio"), ("parte", "parte", "tutto", "parte"),
                                                  ("per_s", "num", 3, "da (secondi)")], True),
    "via_libera": ("La strada davanti e' libera", [("soglia_m", "num", 1.5, "libera oltre (m)")], True),
    # --- robot
    "motore_posizione": ("Un motore ha raggiunto una posizione", [("motore", "motore", "smart_servo_4", "motore"),
                                                                  ("op", "scelta:>=|<=", ">=", "e'"), ("valore", "num", 30, "valore")], False),
    "temperatura_motore": ("Un motore e' caldo", [("motore", "motore", "qualsiasi", "motore"), ("soglia_c", "num", 55, "oltre (gradi C)")], False),
    "evento_robot": ("Succede un evento del robot", [("evento", "evento", "FORZA", "evento")], False),
    "stato_robot": ("Il robot e' in uno stato", [("stato", "testo", "fermo", "stato")], False),
    "consumo_pi": ("Il consumo del Raspberry", [("op", "scelta:>=|<=", ">=", "e'"), ("watt", "num", 3.0, "watt")], False),
    "sottotensione": ("Il Raspberry segnala sottotensione", [], False),
}
AL_TIMEOUT = ["continua", "fermati", "ripeti_fase", "ricomincia"]
GENERI_SCELTA = {"lato": LATI, "evento": EVENTI, "parte": list(PARTI)}


def campi_di(tabella, tipo):
    return tabella[tipo][1]


def nuova_azione(tipo="muovi_motore"):
    return {"tipo": tipo, **{k: d for k, g, d, e in campi_di(AZIONI, tipo)}}


def nuova_condizione(tipo="fine_azioni"):
    return {"tipo": tipo, **{k: d for k, g, d, e in campi_di({t: (v[0], v[1]) for t, v in CONDIZIONI.items()}, tipo)}}


def nuova_fase(n=1):
    return {"nome": f"Fase {n}", "azioni": [nuova_azione()],
            "condizione": {"modo": "una", "condizioni": [nuova_condizione("fine_azioni")], "timeout_s": None, "al_timeout": "continua"},
            "vai_a": 0}


def nuovo_gruppo(nome="nuova_animazione"):
    return {"nome": nome, "descrizione": "", "frasi": [], "ripeti": 1, "riposo_alla_fine": False, "fasi": [nuova_fase(1)]}


FINE_AZIONI = {"tipo": "fine_azioni"}


def esempi():
    """Due animazioni di esempio, per vedere come si usano condizioni e fasi."""
    g1 = nuovo_gruppo("saluto curioso")
    g1["descrizione"] = "Guarda in giro, quando vede una persona (o dopo 12 s) la saluta e fa un verso felice."
    g1["frasi"] = ["saluto curioso", "fai il saluto curioso"]
    g1["fasi"] = [
        {"nome": "Guardo in giro", "azioni": [
            {"tipo": "muovi_motore", "motore": "smart_servo_1", "posizione": 40, "velocita": 40},
            {"tipo": "occhi", "sx": "curiosi", "dx": "curiosi"}],
         "condizione": {"modo": "una", "condizioni": [{"tipo": "persona_vista", "minimo": 1, "lato": "qualsiasi"}, {"tipo": "tempo", "secondi": 12}],
                        "timeout_s": None, "al_timeout": "continua"}, "vai_a": 0},
        {"nome": "Saluto", "azioni": [{"tipo": "muovi_motore", "motore": "smart_servo_1", "posizione": 0, "velocita": 60},
                                      {"tipo": "suono", "emozione": "Felice", "file": ""}],
         "condizione": {"modo": "una", "condizioni": [{"tipo": "fine_azioni"}], "timeout_s": None, "al_timeout": "continua"}, "vai_a": 0},
        {"nome": "Faccio il saluto", "azioni": [{"tipo": "gesto", "gesto": "saluto"}],
         "condizione": {"modo": "una", "condizioni": [{"tipo": "fine_azioni"}], "timeout_s": None, "al_timeout": "continua"}, "vai_a": 0}]
    g2 = nuovo_gruppo("ronda")
    g2["descrizione"] = "Gira a destra e a sinistra finche' non sente 'basta ronda' o non trova una bottiglia."
    g2["frasi"] = ["fai la ronda", "ronda"]
    g2["ripeti"] = 0
    g2["riposo_alla_fine"] = True
    g2["fasi"] = [
        {"nome": "Giro a destra", "azioni": [{"tipo": "gira", "direzione": "destra", "gradi": 60, "velocita": 35}],
         "condizione": {"modo": "una", "condizioni": [{"tipo": "oggetto_visto", "classe": "bottle", "lato": "qualsiasi", "conf": 0.4},
                                                      {"tipo": "voce_frase", "parole": "basta ronda"}, {"tipo": "fine_azioni"}],
                        "timeout_s": 15, "al_timeout": "continua"}, "vai_a": 0},
        {"nome": "Giro a sinistra", "azioni": [{"tipo": "gira", "direzione": "sinistra", "gradi": 60, "velocita": 35}],
         "condizione": {"modo": "una", "condizioni": [{"tipo": "oggetto_visto", "classe": "bottle", "lato": "qualsiasi", "conf": 0.4},
                                                      {"tipo": "voce_frase", "parole": "basta ronda"}, {"tipo": "fine_azioni"}],
                        "timeout_s": 15, "al_timeout": "continua"}, "vai_a": 0}]
    g3 = nuovo_gruppo("vai alla porta")
    g3["descrizione"] = "Va dritto verso la porta (o la parete davanti): avanza piano finche' non c'e' un ostacolo vicino, poi si ferma contento."
    g3["frasi"] = ["vai alla porta", "vai verso la porta", "raggiungi la porta"]
    g3["fasi"] = [
        {"nome": "Mi preparo", "azioni": [{"tipo": "gesto", "gesto": "guarda_avanti"}, {"tipo": "occhi", "sx": "curiosi", "dx": "curiosi"}],
         "condizione": {"modo": "una", "condizioni": [FINE_AZIONI], "timeout_s": None, "al_timeout": "continua"}, "vai_a": 0},
        {"nome": "Avanzo", "azioni": [
            {"tipo": "cingolo", "cingolo": "cingolo_destro", "direzione": "avanti", "velocita": 35, "durata_s": 12},
            {"tipo": "cingolo", "cingolo": "cingolo_sinistro", "direzione": "avanti", "velocita": 35, "durata_s": 12}],
         "condizione": {"modo": "una", "condizioni": [{"tipo": "ostacolo_davanti", "soglia_m": 0.7}, {"tipo": "tempo", "secondi": 12}],
                        "timeout_s": None, "al_timeout": "continua"}, "vai_a": 0},
        {"nome": "Arrivato", "azioni": [{"tipo": "occhi", "sx": "felici", "dx": "felici"}, {"tipo": "suono", "emozione": "Felice", "file": ""},
                                        {"tipo": "messaggio", "testo": "Sono arrivato alla porta"}],
         "condizione": {"modo": "una", "condizioni": [FINE_AZIONI], "timeout_s": None, "al_timeout": "continua"}, "vai_a": 0}]
    return [g1, g2, g3]


def trova_bersaglio(sc, classe, parte="tutto", lato="qualsiasi", conf=0.35):
    """Il bersaglio nella scena della percezione: l'oggetto di quella classe (il piu' grande e sicuro) e, se chiesta, una sua PARTE
    (gambe, testa, busto, alto, basso). Ritorna {"cx", "cy", "dist", "box", "classe", "lato"} oppure None."""
    if not sc:
        return None
    cand = [o for o in sc.get("oggetti", []) if classe in ("qualsiasi", o["classe"]) and o["conf"] >= conf
            and lato in ("qualsiasi", None, o["lato"])]
    if not cand:
        return None
    o = max(cand, key=lambda x: x["conf"] * (x["box"][2] - x["box"][0]) * (x["box"][3] - x["box"][1]))
    box, dist = o["box"], o.get("dist")
    if parte and parte != "tutto":
        if parte in (o.get("parti") or {}):
            box, dist = o["parti"][parte]["box"], o["parti"][parte]["dist"]
        elif parte in PARTI:
            fa, fb = PARTI[parte]
            y0, y1 = box[1], box[3]
            box = [box[0], y0 + (y1 - y0) * fa, box[2], y0 + (y1 - y0) * fb]
    return {"cx": (box[0] + box[2]) / 2, "cy": (box[1] + box[3]) / 2, "dist": 99.0 if dist is None else float(dist), "box": box,
            "classe": o["classe"], "lato": o["lato"]}


# ---------------------------------------------------------------------------------------------------------------------
#  FILE
# ---------------------------------------------------------------------------------------------------------------------
_CACHE = {"mtime": None, "dati": None}


def carica():
    """Legge config/animazioni.json (se manca lo crea con due esempi). Ritorna {"gruppi": [...]}."""
    if not os.path.exists(PERCORSO):
        salva({"gruppi": esempi()})
    m = os.path.getmtime(PERCORSO)
    if _CACHE["mtime"] != m:
        with open(PERCORSO, encoding="utf-8") as f:
            _CACHE["dati"] = json.load(f)
        _CACHE["mtime"] = m
    return _CACHE["dati"]


def salva(dati):
    os.makedirs(os.path.dirname(PERCORSO), exist_ok=True)
    tmp = PERCORSO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dati, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PERCORSO)
    _CACHE["mtime"] = None


def trova(nome):
    n = (nome or "").strip().lower()
    for g in carica().get("gruppi", []):
        if g["nome"].strip().lower() == n:
            return g
    return None


def per_ia():
    """[(nome, descrizione, frasi)] di tutte le animazioni: l'IA le conosce e puo' sceglierle da sola."""
    out = []
    for g in carica().get("gruppi", []):
        if not str(g.get("nome", "")).strip():
            continue
        desc = str(g.get("descrizione", "")).strip() or " + ".join(f.get("nome", "") for f in g.get("fasi", []))
        out.append((g["nome"], desc, list(g.get("frasi", []))))
    return out


def frasi_vocali():
    """[(frase normalizzata, nome gruppo)] per riconoscere a voce le animazioni (+ il nome stesso)."""
    from pc.corpo import norm
    out = []
    for g in carica().get("gruppi", []):
        for f in list(g.get("frasi", [])) + [g["nome"]]:
            nf = norm(f)
            if nf:
                out.append((nf, g["nome"]))
    return sorted(out, key=lambda x: -len(x[0]))


# ---------------------------------------------------------------------------------------------------------------------
#  CONTROLLO
# ---------------------------------------------------------------------------------------------------------------------
def _numero(v, nome, errs, minimo=None, massimo=None):
    try:
        x = float(v)
    except (TypeError, ValueError):
        errs.append(f"{nome}: non e' un numero")
        return None
    if x != x or abs(x) == float("inf"):                 # NaN/infinito superano ogni confronto di intervallo
        errs.append(f"{nome}: non e' un numero finito")
        return None
    if (minimo is not None and x < minimo) or (massimo is not None and x > massimo):
        errs.append(f"{nome}: deve stare tra {minimo} e {massimo}")
    return x


def valida(g, cat=None):
    """Lista di problemi del gruppo (vuota = tutto a posto)."""
    errs = []
    if not str(g.get("nome", "")).strip():
        errs.append("manca il nome")
    if not g.get("fasi"):
        errs.append("serve almeno una fase")
    motori = (cat or {}).get("motori", {})
    for i, f in enumerate(g.get("fasi", []), 1):
        p = f"fase {i}"
        tipi = [a.get("tipo") for a in f.get("azioni", [])]
        for a in f.get("azioni", []):
            t = a.get("tipo")
            if t not in AZIONI:
                errs.append(f"{p}: azione sconosciuta {t!r}")
                continue
            if t == "muovi_motore":
                if motori and a.get("motore") not in motori:
                    errs.append(f"{p}: motore sconosciuto {a.get('motore')!r}")
                pos = _numero(a.get("posizione"), f"{p} posizione", errs)
                m = motori.get(a.get("motore"))
                if m and pos is not None and m.get("min") is not None and not m["min"] <= pos <= m["max"]:
                    errs.append(f"{p}: {a['motore']} va da {m['min']} a {m['max']} (hai messo {pos:g})")
                _numero(a.get("velocita"), f"{p} velocita'", errs, 1, 100)
            elif t == "cingolo":
                _numero(a.get("velocita"), f"{p} velocita' cingolo", errs, 1, 100)
                _numero(a.get("durata_s"), f"{p} durata cingolo", errs, 0.3, 600)
            elif t == "gira":
                _numero(a.get("gradi"), f"{p} gradi", errs, 1, 720)
                _numero(a.get("velocita"), f"{p} velocita' curva", errs, 5, 100)
            elif t in AZIONI_VISIONE:
                if not str(a.get("classe", "")).strip():
                    errs.append(f"{p}: {t}: manca cosa cercare")
                if a.get("parte", "tutto") not in PARTI:
                    errs.append(f"{p}: {t}: parte sconosciuta {a.get('parte')!r}")
                if t == "raggiungi":
                    _numero(a.get("distanza_m"), f"{p} distanza", errs, 0.1, 10)
                    _numero(a.get("velocita"), f"{p} velocita'", errs, 1, 100)
            elif t == "gesto" and cat and a.get("gesto") not in cat.get("comportamenti", {}):
                errs.append(f"{p}: gesto sconosciuto {a.get('gesto')!r}")
        if "scansiona" in tipi and ({"gira", "cingolo", "raggiungi", "muovi_motore", "gesto"} & set(tipi)):
            errs.append(f"{p}: 'cerca guardandosi intorno' muove testa e corpo da solo: con occhi, versi e messaggi si', con altri movimenti no")
        if "raggiungi" in tipi and ({"gira", "cingolo", "muovi_motore", "gesto"} & set(tipi)):
            errs.append(f"{p}: 'raggiungi il bersaglio' guida i cingoli da solo: non metterlo con altri movimenti")
        if "gira" in tipi and ({"cingolo", "muovi_motore", "gesto"} & set(tipi)):
            errs.append(f"{p}: 'gira sul posto' va da sola (con occhi, versi e messaggi), non con cingoli, motori o gesti")
        if cat and {"cingolo"} & set(tipi) and len({a.get("cingolo") for a in f["azioni"] if a.get("tipo") == "cingolo"}) < len(
                [a for a in f["azioni"] if a.get("tipo") == "cingolo"]):
            errs.append(f"{p}: lo stesso cingolo due volte")
        c = f.get("condizione") or {}
        if not c.get("condizioni"):
            errs.append(f"{p}: manca la condizione (metti almeno 'quando le azioni sono finite')")
        for cd in c.get("condizioni", []):
            t = cd.get("tipo")
            if t not in CONDIZIONI:
                errs.append(f"{p}: condizione sconosciuta {t!r}")
                continue
            if t == "tempo":
                _numero(cd.get("secondi"), f"{p} secondi", errs, 0, 3600)
            if t in ("bersaglio_visto", "bersaglio_raggiunto", "bersaglio_perso") and cd.get("parte", "tutto") not in PARTI:
                errs.append(f"{p}: parte sconosciuta {cd.get('parte')!r}")
            if t == "ora_del_giorno" and not re.fullmatch(r"\d{1,2}:\d{2}", str(cd.get("ora", ""))):
                errs.append(f"{p}: l'ora va scritta HH:MM")
            if t in ("motore_posizione", "temperatura_motore") and motori and cd.get("motore") not in list(motori) + ["qualsiasi"]:
                errs.append(f"{p}: motore sconosciuto {cd.get('motore')!r}")
        to = c.get("timeout_s")
        if to not in (None, "", 0) and _numero(to, f"{p} timeout", errs, 0.5, 3600) is None:
            pass
        v = f.get("vai_a", 0)
        if v and not 1 <= int(v) <= len(g["fasi"]):
            errs.append(f"{p}: 'vai a fase {v}' non esiste")
    return errs


def descrivi_azione(a):
    t = a.get("tipo")
    if t == "muovi_motore":
        return f"{a.get('motore')} a {a.get('posizione')} (vel {a.get('velocita')}%)"
    if t == "cingolo":
        return f"{a.get('cingolo')} {a.get('direzione')} {a.get('velocita')}% per {a.get('durata_s')} s"
    if t == "gira":
        return f"gira a {a.get('direzione')} di {a.get('gradi')} gradi"
    if t == "gesto":
        return f"gesto {a.get('gesto')}"
    if t == "occhi":
        return f"occhi {a.get('sx')}/{a.get('dx')}"
    if t == "suono":
        return f"verso {a.get('file') or a.get('emozione')}"
    if t == "messaggio":
        return f"scrive '{a.get('testo')}'"
    return str(t)


def descrivi_condizione(c):
    t = c.get("tipo")
    et = CONDIZIONI.get(t, (t,))[0]
    extra = ", ".join(f"{k}={c.get(k)}" for k, g, d, e in CONDIZIONI.get(t, ("", []))[1] if k in c)
    return f"{et}" + (f" ({extra})" if extra else "")


# ---------------------------------------------------------------------------------------------------------------------
#  MOTORE: esegue un gruppo fase per fase
# ---------------------------------------------------------------------------------------------------------------------
_MOTORE = [None]


def imposta_motore(m):
    _MOTORE[0] = m


def motore_globale():
    return _MOTORE[0]


class Motore:
    """robot: RobotClient (o una funzione che lo ritorna), cat: catalogo del Pi, get_perc: funzione che ritorna la percezione
    (o None; riceve ensure=True se serve accenderla), in_missione: funzione -> bool, log: print."""

    def __init__(self, robot, cat, get_perc=None, in_missione=None, log=print, on_stato=None):
        self._robot, self.cat = robot, cat
        self.get_perc = get_perc or (lambda ensure=False: None)
        self.in_missione = in_missione or (lambda: False)
        self.log = log
        self.on_stato = on_stato or (lambda s: None)
        self.lock = threading.Lock()
        self._thr = None
        self._stop = threading.Event()
        self.attivo = False
        self.stato = {"attivo": False, "gruppo": "", "fase": 0, "fasi": 0, "giro": 0, "testo": "", "attesa": ""}
        self._frasi = []
        self._S = {}
        self._ev_compiti = []            # eventi dei compiti con la visione (scansiona / raggiungi) della fase corrente
        self._cing_ev = None             # ferma il thread che rinnova i cingoli della fase corrente
        self._cing_attivi = set()        # cingoli che sto guidando
        self._thr_compiti = []           # thread di scansione / avvicinamento / cingoli: prima di uno STOP devono essere finiti

    @property
    def robot(self):
        return self._robot() if callable(self._robot) else self._robot

    # ------------------------------------------------------------------ controllo
    def avvia(self, nome_o_gruppo, ripeti=None):
        g = nome_o_gruppo if isinstance(nome_o_gruppo, dict) else trova(nome_o_gruppo)
        if not g:
            return False, f"animazione '{nome_o_gruppo}' non trovata"
        if self.attivo or (self._thr and self._thr.is_alive()):
            self.ferma(stop_robot=False)
            if self._thr and self._thr.is_alive():
                return False, "l'animazione di prima si sta ancora fermando: riprova tra un attimo"
        if self.in_missione():
            return False, "c'e' una missione in corso: di' stop prima"
        errs = valida(g, self.cat)
        if errs:
            return False, "animazione non valida: " + "; ".join(errs[:3])
        r = self.robot
        if not r or not getattr(r, "connected", None) or not r.connected.is_set():
            return False, "robot non collegato"
        self._stop.clear()
        self.attivo = True
        self._thr = threading.Thread(target=self._loop, args=(copy.deepcopy(g), g.get("ripeti", 1) if ripeti is None else ripeti), daemon=True)
        self._thr.start()
        return True, ""

    def ferma(self, stop_robot=True):
        was = self.attivo
        self._stop.set()
        if self._thr and self._thr is not threading.current_thread():
            self._thr.join(timeout=5.0)
        # i compiti in background (scansione, avvicinamento, cingoli) devono avere FINITO prima del STOP al robot: uno che manda un ultimo
        # comando dopo lo STOP farebbe muovere i cingoli ancora per mezzo secondo
        for ev in self._ev_compiti:
            ev.set()
        if self._cing_ev is not None:
            self._cing_ev.set()
        for t in list(self._thr_compiti):
            if t is not threading.current_thread():
                t.join(timeout=1.5)
        self._thr_compiti = [t for t in self._thr_compiti if t.is_alive()]
        self.attivo = False
        if was and stop_robot:
            try:
                self.robot.stop()
            except Exception:
                pass
        self._aggiorna(attivo=False, testo="fermata" if was else self.stato.get("testo", ""))

    def frase(self, testo):
        """Una frase detta mentre l'animazione aspetta. Ritorna True se ha soddisfatto una condizione vocale (la frase e' 'consumata')."""
        if not self.attivo:
            return False
        from pc.corpo import norm
        t = norm(testo)
        with self.lock:
            attese = self._S.get("voce")
            if not attese:
                return False
            usata = False
            for c in attese:
                if c["tipo"] == "voce_qualsiasi":
                    usata = True
                elif c["tipo"] == "voce_frase":
                    parole = [norm(p) for p in str(c.get("parole", "")).split(",") if norm(p)]
                    if any(re.search(r"(?<![a-z0-9_])" + re.escape(p) + r"(?![a-z0-9_])", t) for p in parole):
                        usata = True
            if usata:
                self._frasi.append(t)
            return usata

    def _aggiorna(self, **kw):
        self.stato.update(kw)
        try:
            self.on_stato(dict(self.stato))
        except Exception:
            pass

    # ------------------------------------------------------------------ ciclo
    def _loop(self, g, ripeti):
        fasi = g["fasi"]
        giro, passi = 0, 0
        self._interrotta = ""
        try:
            self._aggiorna(attivo=True, gruppo=g["nome"], fasi=len(fasi), giro=1, testo=f"avvio '{g['nome']}'")
            if any(CONDIZIONI[c["tipo"]][2] for f in fasi for c in f["condizione"]["condizioni"]) or any(
                    a["tipo"] in AZIONI_VISIONE for f in fasi for a in f["azioni"]):
                # la visione ci mette ~10 s ad accendersi: la preparo SUBITO in parallelo, cosi' non blocca la fase che la usa
                threading.Thread(target=lambda: self.get_perc(True), daemon=True).start()
            while not self._stop.is_set():
                giro += 1
                i = 0
                while 0 <= i < len(fasi) and not self._stop.is_set():
                    passi += 1
                    if passi > 5000:
                        self.log("animazione: troppi passaggi, mi fermo")
                        return
                    esito = self._fase(g, i, giro)
                    if esito == "stop" or esito == "fermati":
                        if esito == "fermati":
                            self._interrotta = self.stato.get("testo", "fermata")
                        return
                    if esito == "ripeti_fase":
                        continue
                    if esito == "ricomincia":
                        i = 0
                        continue
                    v = int(fasi[i].get("vai_a") or 0)
                    i = (v - 1) if v else i + 1
                if ripeti and giro >= int(ripeti):
                    break
        except Exception as ex:
            self.log("animazione: errore:", repr(ex))
            self._aggiorna(testo=f"errore: {ex}")
        finally:
            fatto = not self._stop.is_set()
            self._ferma_compiti()
            self._ferma_cingoli()
            self.attivo = False
            if fatto and not self._interrotta and g.get("riposo_alla_fine"):
                try:
                    self.robot.esprimi(comportamento="riposo")
                except Exception:
                    pass
            self._aggiorna(attivo=False, testo=(self._interrotta or ("finita" if fatto else self.stato.get("testo", "fermata"))), attesa="")

    # ------------------------------------------------------------------ una fase
    def _fase(self, g, i, giro):
        f = g["fasi"][i]
        self._aggiorna(fase=i + 1, giro=giro, testo=f"{f.get('nome') or 'Fase ' + str(i + 1)}: "
                       + " + ".join(descrivi_azione(a) for a in f["azioni"]))
        S = {"t0": time.time(), "t_fine": time.time(), "stati": {}, "voce": [], "evento_da": time.time(), "casuale": {}}
        for c in f["condizione"]["condizioni"]:
            if c["tipo"] in ("voce_qualsiasi", "voce_frase"):
                S["voce"].append(c)
        with self.lock:
            self._S = S
            self._frasi = []
        if any(CONDIZIONI[c["tipo"]][2] for c in f["condizione"]["condizioni"]) or any(a["tipo"] in AZIONI_VISIONE for a in f["azioni"]):
            self.get_perc(True)                                      # accende la visione se serve
        self._esegui_azioni(f["azioni"], S)
        S["t0"] = time.time()
        cond = f["condizione"]
        modo, to, al = cond.get("modo", "una"), cond.get("timeout_s"), cond.get("al_timeout", "continua")
        attesa = ("tutte: " if modo == "tutte" else "una di: ") + " | ".join(descrivi_condizione(c) for c in cond["condizioni"])
        self._aggiorna(attesa=attesa + (f"  (max {to} s)" if to else ""))
        while not self._stop.is_set():
            ok = [self._cond(c, S) for c in cond["condizioni"]]
            if (all(ok) if modo == "tutte" else any(ok)):
                break
            if to and time.time() - S["t0"] >= float(to):
                self.log(f"animazione: tempo scaduto nella fase {i + 1} ({al})")
                self._aggiorna(testo=f"tempo scaduto nella fase {i + 1}")
                return al if al in ("fermati", "ripeti_fase", "ricomincia") else "ok"
            if not self.robot or not self.robot.connected.is_set():
                self.log("animazione: robot scollegato, mi fermo")
                return "fermati"
            time.sleep(0.1)
        return "stop" if self._stop.is_set() else "ok"

    # ------------------------------------------------------------------ azioni (tutte insieme)
    def _esegui_azioni(self, azioni, S):
        r = self.robot
        self._thr_compiti = [t for t in self._thr_compiti if t.is_alive()]
        self._ferma_compiti()                                         # scansione / avvicinamento della fase prima: finiti
        if not any(a["tipo"] in ("cingolo", "raggiungi") for a in azioni):
            self._ferma_cingoli()                                     # la fase dopo non guida i cingoli: fermo quelli di prima
        pose, tempo_pose, ms_cingoli, vel_cingoli = {}, 0.0, 0.0, {}
        gesto, occhi, suono, msgs, gira = None, {}, None, [], None
        tel = (r.tel or {}).get("dati", {})
        for a in azioni:
            t = a["tipo"]
            if t == "muovi_motore":
                m = self.cat["motori"][a["motore"]]
                pos = float(a["posizione"])
                cur = tel.get(a["motore"], {}).get("pos")
                cur = float(cur) if cur is not None else float(m.get("riposo") or 0)
                vmax = float(m.get("vel_max") or 200)
                dps = max(1.0, vmax * float(a["velocita"]) / 100.0)
                tempo_pose = max(tempo_pose, abs(pos - cur) / dps)
                pose[a["motore"]] = pos
            elif t == "cingolo":
                v = min(60.0, float(a["velocita"])) * (1 if a["direzione"] == "avanti" else -1)
                vel_cingoli[a["cingolo"]] = v
                ms_cingoli = max(ms_cingoli, float(a["durata_s"]))
            elif t == "gira":
                gira = a
            elif t == "gesto":
                gesto = a["gesto"]
            elif t == "occhi":
                occhi = {"occhi_sx": a["sx"], "occhi_dx": a["dx"]}
            elif t == "suono":
                suono = a
            elif t == "messaggio":
                msgs.append(a["testo"])
        t_fine = 0.0
        if pose:                                                     # motori insieme: arrivano tutti nel tempo del piu' lento
            tp = max(0.15, min(5.0, tempo_pose))
            r.muovi(pose, int(tp * 1000))
            t_fine = max(t_fine, tp + 0.25)
        if gesto or occhi or suono:
            campi = dict(occhi)
            if gesto:
                campi["comportamento"] = gesto
            if suono:
                clip = suono.get("file") or None
                emo = suono.get("emozione") or None
                if not clip and emo:
                    chiave = {k.lower(): k for k in self.cat.get("emozioni", {})}.get(str(emo).lower())
                    clips = self.cat.get("emozioni", {}).get(chiave, []) if chiave else []
                    clip = random.choice(clips) if clips else None
                    emo = chiave
                if clip:
                    campi.update(suono=clip, emozione=emo)
            if campi:
                if gesto and pose:                                   # il gesto sostituirebbe il movimento: aspetto che finisca
                    self._stop.wait(t_fine)
                r.esprimi(**campi)
                if gesto:
                    t_fine = max(t_fine, self.cat.get("durate_ms", {}).get(gesto, 800) / 1000.0 + 0.2)
        for m in msgs:
            r.show(chat=str(m), tipo="sys")
        for a in azioni:                                              # compiti con la visione: girano finche' la fase non finisce
            if a["tipo"] in AZIONI_VISIONE:
                ev = threading.Event()
                self._ev_compiti.append(ev)
                fn = self._scansiona if a["tipo"] == "scansiona" else self._raggiungi
                if a["tipo"] == "raggiungi":
                    self._cing_attivi = {"cingolo_destro", "cingolo_sinistro"}
                th = threading.Thread(target=fn, args=(a, S, ev), daemon=True)
                self._thr_compiti.append(th)
                th.start()
        if gira:
            vel = float(gira.get("velocita", 40))
            deg = float(gira["gradi"])
            r.gira("DX" if gira["direzione"] == "destra" else "SX", int(deg), int(vel))
            t_fine = max(t_fine, deg / (90.0 * min(60.0, vel) / 100.0) + 0.5)
        if vel_cingoli:
            if self._cing_ev is not None:
                self._cing_ev.set()                                   # il thread della fase prima smette (senza fermare: ci penso io)
            self._cing_ev = threading.Event()
            self._cing_attivi = set(vel_cingoli)
            th = threading.Thread(target=self._guida_cingoli, args=(vel_cingoli, ms_cingoli, self._cing_ev), daemon=True)
            self._thr_compiti.append(th)
            th.start()
            t_fine = max(t_fine, ms_cingoli)
        S["t_fine"] = time.time() + t_fine

    def _guida_cingoli(self, vels, durata, ev):
        """Il Pi ferma i cingoli da solo dopo 4 s: per durate piu' lunghe rinnovo il comando (con sicurezza se il collegamento cade).
        Si ferma quando la fase finisce (ev) o l'animazione viene fermata."""
        fine = time.time() + durata
        while not ev.is_set() and not self._stop.is_set():
            resto = fine - time.time()
            if resto <= 0:
                break
            self.robot.cingoli(vels, int(min(4.0, resto + 0.3) * 1000))
            ev.wait(min(3.0, max(0.05, resto - 0.3)))
        if not ev.is_set() and not self._stop.is_set():
            self._ferma_cingoli()

    def _ferma_compiti(self):
        for ev in self._ev_compiti:
            ev.set()
        self._ev_compiti = []

    # ------------------------------------------------------------------ compiti con la visione
    def _bersaglio(self, a, lato="qualsiasi", conf=0.35):
        return trova_bersaglio(self._scena(), a.get("classe", "person"), a.get("parte", "tutto"), lato, conf)

    def _aspetta(self, secondi, ev, a=None):
        """Aspetta guardando: ritorna il bersaglio appena si vede (oppure None se passa il tempo / la fase finisce)."""
        fine = time.time() + secondi
        while time.time() < fine and not ev.is_set() and not self._stop.is_set():
            if a is not None:
                t = self._bersaglio(a)
                if t:
                    return t
            time.sleep(0.1)
        return self._bersaglio(a) if a is not None else None

    def _scansiona(self, a, S, ev):
        """Si guarda intorno finche' non vede il bersaglio: muove la TESTA (smart_servo_1) a destra e a sinistra, poi (se 'corpo' o
        'entrambi') gira il corpo di 45 gradi e ripete, fino a un giro completo. Quando lo vede si ferma e allinea il corpo."""
        r, modo = self.robot, a.get("modo", "entrambi")
        testa = "smart_servo_1" if "smart_servo_1" in self.cat.get("motori", {}) else None
        pos_testa, giri = 0, 0
        S["scan_trovato"], S["scan_attiva"], S["scan_pronto"] = False, True, False
        try:
            while not ev.is_set() and not self._stop.is_set():
                t = self._bersaglio(a)
                if not t and testa and modo in ("testa", "entrambi"):
                    for ang in (50, -50, 0):
                        r.muovi({testa: ang}, 1300)
                        pos_testa = ang
                        t = self._aspetta(1.5, ev, a)
                        if t or ev.is_set():
                            break
                if not t and modo in ("corpo", "entrambi") and not ev.is_set():
                    r.gira("DX", 45, 40)
                    giri += 1
                    t = self._aspetta(45 / (90 * 0.40) + 0.8, ev, a)
                    if giri >= 8 and not t:                           # un giro completo senza trovarlo: smetto di girare
                        S["scan_finita"] = True
                        S["scan_attiva"] = False                      # le condizioni tornano normali (scatta il timeout)
                        return
                elif not t and modo == "testa":
                    t = self._aspetta(0.3, ev, a)
                if t:
                    S["scan_trovato"] = True
                    self._allinea(t, pos_testa, testa, ev)
                    S["scan_pronto"] = True
                    return
        except Exception as ex:
            self.log("scansione:", repr(ex))

    def _allinea(self, t, pos_testa, testa, ev):
        """Trovato: porto il corpo verso il bersaglio (se avevo girato la testa, giro di quell'angolo) e rimetto la testa dritta."""
        r = self.robot
        gradi, lato = 0.0, None
        if testa and abs(pos_testa) > 12:
            gradi, lato = abs(pos_testa), ("SX" if pos_testa > 0 else "DX")      # smart_servo_1: + = sinistra
        elif abs(t["cx"] - 0.5) > 0.12:
            gradi, lato = abs(t["cx"] - 0.5) * 60.0, ("DX" if t["cx"] > 0.5 else "SX")   # campo visivo ~60 gradi
        if lato and gradi >= 5 and not ev.is_set():
            r.gira(lato, int(gradi), 40)
            self._aspetta(gradi / (90 * 0.40) + 0.7, ev)
        if testa and abs(pos_testa) > 5 and not ev.is_set():
            r.muovi({testa: 0}, 900)
            self._aspetta(1.1, ev)

    def _raggiungi(self, a, S, ev):
        """Avvicinamento in anello chiuso (5 volte al secondo): guarda il bersaglio, sterza per tenerlo al centro, rallenta
        avvicinandosi e si ferma alla distanza chiesta. Si ferma anche davanti a un ostacolo vicino che non e' il bersaglio."""
        r = self.robot
        dmin = float(a.get("distanza_m", 0.6))
        vel = min(60.0, float(a.get("velocita", 35)))
        S["raggiunto"] = False
        ferma = {"cingolo_destro": 0, "cingolo_sinistro": 0}
        try:
            while not ev.is_set() and not self._stop.is_set():
                sc = self._scena()
                t = trova_bersaglio(sc, a.get("classe", "person"), a.get("parte", "tutto"))
                if not t:
                    r.cingoli(ferma, 400)                              # non lo vedo: fermo (la scansione o la condizione decide)
                elif t["dist"] <= dmin:
                    S["raggiunto"] = True
                    r.cingoli(ferma, 400)
                else:
                    S["raggiunto"] = False
                    err = t["cx"] - 0.5
                    centro = ((sc or {}).get("settori") or {}).get("centro", 99)
                    if centro < 0.35 and t["dist"] > centro + 0.3:    # c'e' qualcosa di piu' vicino del bersaglio: non vado avanti
                        r.cingoli(ferma, 400)
                    elif abs(err) > 0.22:                              # bersaglio lontano dal centro: ruoto sul posto
                        g = vel * 0.6 * (1 if err > 0 else -1)
                        r.cingoli({"cingolo_sinistro": g, "cingolo_destro": -g}, 500)
                    else:
                        sp = vel * max(0.35, min(1.0, (t["dist"] - dmin) / 1.0))
                        r.cingoli({"cingolo_sinistro": sp * (1 + 1.4 * err), "cingolo_destro": sp * (1 - 1.4 * err)}, 500)
                ev.wait(0.2)
        except Exception as ex:
            self.log("avvicinamento:", repr(ex))
        finally:
            if not self._stop.is_set():
                try:
                    r.cingoli(ferma, 300)
                except Exception:
                    pass

    def _ferma_cingoli(self):
        """Ferma i cingoli che sto guidando (fine della durata, fine della fase, fine dell'animazione)."""
        if self._cing_ev is not None:
            self._cing_ev.set()
        if self._cing_attivi:
            try:
                self.robot.cingoli({k: 0 for k in self._cing_attivi}, 300)
            except Exception:
                pass
            self._cing_attivi = set()

    # ------------------------------------------------------------------ condizioni
    def _cond(self, c, S):
        f = getattr(self, "_c_" + c["tipo"], None)
        if not f:
            return False
        try:
            return bool(f(c, S))
        except Exception as ex:
            self.log(f"condizione {c['tipo']}: {ex!r}")
            return False

    def _scena(self):
        p = self.get_perc(False)
        sc = getattr(p, "scene", None) if p else None
        return sc if sc and time.time() - sc.get("t", 0) < 1.0 else None

    def _assente(self, S, chiave, assente, per_s):
        """Vero se 'assente' e' vero da almeno per_s secondi (la scena deve essere fresca: altrimenti non so)."""
        if not assente:
            S["stati"].pop(chiave, None)
            return False
        t = S["stati"].setdefault(chiave, time.time())
        return time.time() - t >= float(per_s)

    def _c_fine_azioni(self, c, S):
        return time.time() >= S["t_fine"]

    def _c_tempo(self, c, S):
        return time.time() - S["t0"] >= float(c["secondi"])

    def _c_casuale(self, c, S):
        k = id(c)
        if k not in S["casuale"]:
            a, b = sorted((float(c["min_s"]), float(c["max_s"])))
            S["casuale"][k] = random.uniform(a, b)
        return time.time() - S["t0"] >= S["casuale"][k]

    def _c_sempre(self, c, S):
        return True

    def _c_ora_del_giorno(self, c, S):
        h, m = (int(x) for x in str(c["ora"]).split(":"))
        n = time.localtime()
        return (n.tm_hour, n.tm_min) >= (h, m)

    def _c_voce_qualsiasi(self, c, S):
        return bool(self._frasi)

    def _c_voce_frase(self, c, S):
        return bool(self._frasi)

    @staticmethod
    def _scan_in_corso(S):
        """In una fase con 'scansiona' le condizioni 'vede...' diventano vere solo quando la scansione ha FINITO di allineare il corpo."""
        return bool(S.get("scan_attiva")) and not S.get("scan_pronto")

    def _c_persona_vista(self, c, S):
        sc = self._scena()
        if not sc or self._scan_in_corso(S):
            return False
        pers = [o for o in sc["oggetti"] if o["classe"] == "person" and (c.get("lato", "qualsiasi") in ("qualsiasi", o["lato"]))]
        return len(pers) >= int(c.get("minimo", 1))

    def _c_nessuna_persona(self, c, S):
        sc = self._scena()
        return self._assente(S, id(c), bool(sc) and sc["persone"] == 0, c.get("per_s", 3)) if sc else False

    def _c_oggetto_visto(self, c, S):
        sc = self._scena()
        if not sc or self._scan_in_corso(S):
            return False
        return any((c["classe"] in ("qualsiasi", o["classe"])) and o["conf"] >= float(c.get("conf", 0.4))
                   and c.get("lato", "qualsiasi") in ("qualsiasi", o["lato"]) for o in sc["oggetti"])

    def _c_oggetto_non_visto(self, c, S):
        sc = self._scena()
        if not sc:
            return False
        return self._assente(S, id(c), not any(c["classe"] in ("qualsiasi", o["classe"]) for o in sc["oggetti"]), c.get("per_s", 3))

    def _c_oggetto_vicino(self, c, S):
        sc = self._scena()
        if not sc:
            return False
        return any((c["classe"] in ("qualsiasi", o["classe"])) and o.get("dist", 99) < float(c["distanza_m"]) for o in sc["oggetti"])

    def _c_ostacolo_davanti(self, c, S):
        """Ostacolo davanti: di QUALSIASI tipo (la mappa di profondita') oppure di un tipo preciso (es. una persona, una sedia) al centro."""
        sc = self._scena()
        if not sc:
            return False
        soglia = float(c.get("soglia_m", 0.8))
        tipo = c.get("ostacolo", "qualsiasi")      # (il campo si chiama "ostacolo": "tipo" e' gia' il tipo della condizione)
        if tipo in ("qualsiasi", "", None):
            return (sc.get("settori") or {}).get("centro", 99) < soglia
        return any(o["classe"] == tipo and o["lato"] == "centro" and o.get("dist", 99) < soglia for o in sc["oggetti"])

    def _c_bersaglio_visto(self, c, S):
        if self._scan_in_corso(S):
            return False
        return trova_bersaglio(self._scena(), c["classe"], c.get("parte", "tutto"), c.get("lato", "qualsiasi"), float(c.get("conf", 0.4))) is not None

    def _c_bersaglio_raggiunto(self, c, S):
        t = trova_bersaglio(self._scena(), c["classe"], c.get("parte", "tutto"))
        return bool(t) and t["dist"] <= float(c.get("distanza_m", 0.6)) and abs(t["cx"] - 0.5) < 0.3

    def _c_bersaglio_perso(self, c, S):
        sc = self._scena()
        if not sc:
            return False
        return self._assente(S, id(c), trova_bersaglio(sc, c["classe"], c.get("parte", "tutto")) is None, c.get("per_s", 3))

    def _c_via_libera(self, c, S):
        sc = self._scena()
        return bool(sc) and (sc.get("settori") or {}).get("centro", 0) > float(c["soglia_m"])

    def _c_motore_posizione(self, c, S):
        pos = ((self.robot.tel or {}).get("dati", {}).get(c["motore"]) or {}).get("pos")
        if pos is None:
            return False
        return pos >= float(c["valore"]) if c.get("op", ">=") == ">=" else pos <= float(c["valore"])

    def _c_temperatura_motore(self, c, S):
        dati = (self.robot.tel or {}).get("dati", {})
        sel = dati.values() if c["motore"] == "qualsiasi" else [dati.get(c["motore"]) or {}]
        return any((m.get("temp") or 0) >= float(c["soglia_c"]) for m in sel)

    def _c_evento_robot(self, c, S):
        return any(e.get("evt") == c["evento"] and e.get("_ricevuto", 0) >= S["evento_da"] for e in list(self.robot.events))

    def _c_stato_robot(self, c, S):
        return str((self.robot.tel or {}).get("stato", "")).lower() == str(c["stato"]).strip().lower()

    def _c_consumo_pi(self, c, S):
        w = ((self.robot.tel or {}).get("pi") or {}).get("W")
        if w is None:
            return False
        return w >= float(c["watt"]) if c.get("op", ">=") == ">=" else w <= float(c["watt"])

    def _c_sottotensione(self, c, S):
        return bool(((self.robot.tel or {}).get("pi") or {}).get("sottotensione"))


# ---------------------------------------------------------------------------------------------------------------------
#  PIANI CREATI DALL'IA: l'IA scrive le fasi come RIGHE DI TESTO ("scansiona classe=person parte=gambe modo=entrambi") e qui diventano
#  un gruppo vero (con controllo e correzioni), che si salva in animazioni.json e si esegue come tutte le altre animazioni.
# ---------------------------------------------------------------------------------------------------------------------
ALIAS_PARTI = {"gamba": "gambe", "piedi": "gambe", "piede": "gambe", "testa": "testa", "faccia": "testa", "volto": "testa", "corpo": "tutto",
               "intero": "tutto", "tronco": "busto", "torso": "busto", "petto": "busto"}
ALIAS_DIR = {"avanti": "avanti", "dritto": "avanti", "indietro": "indietro", "destra": "destra", "dx": "destra", "sinistra": "sinistra", "sx": "sinistra"}


def _dividi_riga(riga):
    import shlex
    try:
        return shlex.split(str(riga))
    except ValueError:
        return str(riga).split()


def _valore(genere, v, cat=None):
    """Porta un valore scritto dall'IA al genere del campo (numeri, classi in italiano, nomi dei motori, lati, parti...)."""
    v = str(v).strip()
    if genere in ("num", "pct"):
        return float(v.replace(",", "."))
    if genere == "int":
        return int(float(v.replace(",", ".")))
    if genere == "classe":
        k = v.lower()
        return CLASSI_IT.get(k, k)
    if genere == "parte":
        k = v.lower()
        return ALIAS_PARTI.get(k, k)
    if genere.startswith("scelta:"):
        k = ALIAS_DIR.get(v.lower(), v.lower())
        return k if k in genere.split(":", 1)[1].split("|") else v
    if genere == "motore":
        k = re.sub(r"[\s\-]+", "_", v.lower())
        m = re.fullmatch(r"(?:smart_?servo|servo)_?(\d)", k)
        if m and k.startswith("smart"):
            return f"smart_servo_{m.group(1)}"
        if m:
            return f"servo_{m.group(1)}"
        return k
    if genere in ("lato",):
        return v.lower()
    return v


def da_riga(riga, tabella, errs, dove):
    """'cingolo cingolo=cingolo_destro direzione=avanti velocita=40 durata_s=4' -> {"tipo": "cingolo", ...} (campi mancanti = default)."""
    tok = _dividi_riga(riga)
    if not tok:
        return None
    tipo = tok[0].strip().lower()
    if tipo not in tabella:
        errs.append(f"{dove}: '{tipo}' non e' un tipo valido")
        return None
    campi = {k: (g, d) for k, g, d, e in tabella[tipo][1]}
    out = {"tipo": tipo}
    for k, (g, d) in campi.items():
        out[k] = d
    for kv in tok[1:]:
        if "=" not in kv:
            continue
        k, v = kv.split("=", 1)
        k = k.strip().lower()
        if k not in campi:
            continue                                        # campo inventato: lo ignoro
        try:
            out[k] = _valore(campi[k][0], v)
        except ValueError:
            errs.append(f"{dove}: {tipo}.{k}: valore {v!r} non valido")
    return out


def gruppo_da_piano(piano, cat=None):
    """piano (dall'IA) = {"nome", "descrizione", "fasi": [{"nome", "azioni": [righe], "condizioni": [righe], "modo", "timeout_s", "al_timeout"}]}
    -> (gruppo, errori)."""
    errs = []
    tab_a = {t: (v[0], v[1]) for t, v in AZIONI.items()}
    tab_c = {t: (v[0], v[1]) for t, v in CONDIZIONI.items()}
    fasi = []
    for i, f in enumerate(piano.get("fasi", []), 1):
        az = [x for x in (da_riga(r, tab_a, errs, f"fase {i}") for r in f.get("azioni", [])) if x]
        co = [x for x in (da_riga(r, tab_c, errs, f"fase {i}") for r in f.get("condizioni", [])) if x]
        if not co:
            co = [nuova_condizione("fine_azioni")]
        to = f.get("timeout_s")
        to = float(to) if to not in (None, "", 0, "0") else None
        if any(a["tipo"] == "raggiungi" for a in az):          # l'avvicinamento ci mette tempo: niente 'tempo' corto come condizione
            co = [c for c in co if not (c["tipo"] == "tempo" and float(c.get("secondi", 0)) < 30)] or [nuova_condizione("fine_azioni")]
            to = to if (to and to >= 30) else 45.0
        fasi.append({"nome": str(f.get("nome") or f"Fase {i}"), "azioni": az or [nuova_azione("messaggio")],
                     "condizione": {"modo": "tutte" if f.get("modo") == "tutte" else "una", "condizioni": co, "timeout_s": to,
                                    "al_timeout": f.get("al_timeout") if f.get("al_timeout") in AL_TIMEOUT else "continua"},
                     "vai_a": 0})
    g = {"nome": str(piano.get("nome") or "piano").strip(), "descrizione": str(piano.get("descrizione") or "").strip(),
         "frasi": [str(x) for x in piano.get("frasi", [])], "ripeti": 1, "riposo_alla_fine": False, "fasi": fasi}
    return g, errs + valida(g, cat)


def salva_creata(g, richiesta=""):
    """Salva un piano creato dall'IA in animazioni.json (visibile e modificabile nella scheda). Se esiste gia' un'animazione con quel nome
    la sostituisce solo se era creata dall'IA; la richiesta originale diventa una frase vocale, cosi' la prossima volta riparte subito."""
    from pc.corpo import norm
    d = carica()
    base = re.sub(r"[^a-z0-9 ]", "", norm(g["nome"]))[:40].strip() or "piano ia"
    nome, n = base, 1
    esist = {x["nome"].lower(): x for x in d["gruppi"]}
    while nome.lower() in esist and not esist[nome.lower()].get("creata_da_ia"):
        n += 1
        nome = f"{base} {n}"
    g = dict(g, nome=nome, creata_da_ia=True)
    g["descrizione"] = (g.get("descrizione") or "") + (f"  [creata dall'IA da: '{richiesta}']" if richiesta else "  [creata dall'IA]")
    if richiesta and norm(richiesta) not in [norm(x) for x in g.get("frasi", [])]:
        g["frasi"] = list(g.get("frasi", [])) + [richiesta]
    d["gruppi"] = [x for x in d["gruppi"] if x["nome"].lower() != nome.lower()] + [g]
    salva(d)
    return g


def vocabolario(cat=None):
    """Testo che spiega all'IA le azioni e le condizioni che puo' usare (generato dalle tabelle: se ne aggiungi una, l'IA la conosce)."""
    def righe(tabella, azione):
        out = []
        for t, v in tabella.items():
            campi = v[1]
            def campo(k, g, d, e):
                if g.startswith("scelta:"):
                    return f"{k}={g.split(':', 1)[1]}"
                if g in GENERI_SCELTA:
                    return f"{k}={'|'.join(GENERI_SCELTA[g])}"
                return f"{k}=<{e}>"
            descr = " ".join(campo(*c) for c in campi)
            out.append(f"  - {t}: {v[0]}" + (f"  ->  {t} {descr}" if descr else f"  ->  {t}"))
        return "\n".join(out)
    cond = {t: (v[0], v[1]) for t, v in CONDIZIONI.items()}
    return ("AZIONI (una fase ne fa piu' di una insieme):\n" + righe({t: v for t, v in AZIONI.items()}, True) +
            "\nCONDIZIONI di fine fase:\n" + righe(cond, False) +
            f"\nPARTI di un oggetto: {', '.join(PARTI)} (per le persone la distanza e' misurata per ogni parte)."
            f"\nCLASSI che la camera riconosce (YOLO): {', '.join(CLASSI)}.")
