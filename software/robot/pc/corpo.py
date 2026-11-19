"""Lato PC: comandi al CORPO a voce, capiti SENZA l'LLM (subito e sempre uguali).

  "muovi la testa", "gira la testa a destra", "guarda su", "inclina la testa a sinistra", "no con la testa"
  "alza il braccio sinistro", "abbassa il braccio destro", "piega il gomito destro", "apri la pinza sinistra"
  "alza le braccia", "saluta con la sinistra", "ruota il polso destro"
  "muovi lo smart servo 3 a 20 gradi", "servo 2 di 10 gradi in piu'", "braccio stepper destro al massimo", "motore 4 a riposo"

interpreta() ritorna  {"pose": {id: pos}, "tempo_ms": n, "descr": testo}   (movimento diretto, comando 'muovi')
              oppure  {"comportamento": nome, "descr": testo}               (gesto del catalogo del robot)
              oppure  None  (non e' un comando al corpo: ci pensa l'LLM).
Nomi dei motori, parti e limiti vengono dal catalogo del Pi (cat["motori"]): si cambia robot.json e il PC si adegua.
"""
import re
import unicodedata

SX = {"sinistra", "sinistro", "sx", "sin", "left"}
DX = {"destra", "destro", "dx", "right"}
SU = {"su", "alto", "alza", "alzare", "solleva", "sollevare", "sopra"}
GIU = {"giu", "basso", "abbassa", "abbassare", "sotto"}
PIU = {"piu", "avanti", "ancora", "oltre"}
MENO = {"meno", "indietro"}
POCO = {"po", "poco", "leggermente", "appena", "pochino"}
TANTO = {"molto", "tanto", "tutto", "tutta", "completamente", "massimo", "fino"}
MOVE = {"gira", "ruota", "volta", "muovi", "porta", "sposta", "guarda", "giralo", "girala", "mettila", "metti", "punta",
        "inclina"}


UNITA = {"zero": 0, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8,
         "nove": 9, "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13, "quattordici": 14, "quindici": 15,
         "sedici": 16, "diciassette": 17, "diciotto": 18, "diciannove": 19}
DECINE = {"venti": 20, "trenta": 30, "quaranta": 40, "cinquanta": 50, "sessanta": 60, "settanta": 70, "ottanta": 80,
          "novanta": 90}
PRIMA_DI_NUMERO = {"s", "b", "servo", "motore", "numero", "n", "meno", "a", "di", "gradi"}


def _parola_numero(w):
    """'quarantacinque' -> 45, 'centoventi' -> 120, 'duecento' -> 200, 'ventuno' -> 21; None se non e' un numero."""
    if w in UNITA:
        return UNITA[w]
    if w in DECINE:
        return DECINE[w]
    if w == "cento":
        return 100
    if w.endswith("cento") and w[:-5] in UNITA and 2 <= UNITA[w[:-5]] <= 9:
        return UNITA[w[:-5]] * 100
    if w.startswith("cent") and w[4:5] == "o" and w[4:] != "ocento":          # "centottanta" = cento + ottanta (elisione)
        r = _parola_numero(w[4:])
        if r is not None and r < 100:
            return 100 + r
    if w.startswith("cento") and len(w) > 5:
        r = _parola_numero(w[5:])
        return 100 + r if r is not None and r < 100 else None
    if w.endswith("cento") is False:
        for dec, v in DECINE.items():
            for pre in (dec, dec[:-1]):                   # "venti"+"uno" -> "ventuno", "trenta"+"otto" -> "trentotto"
                if w.startswith(pre) and len(w) > len(pre) and w[len(pre):] in UNITA and 1 <= UNITA[w[len(pre):]] <= 9:
                    return v + UNITA[w[len(pre):]]
    for k in ("duecento", "trecento", "quattrocento", "cinquecento", "seicento", "settecento", "ottocento", "novecento"):
        if w.startswith(k) and len(w) > len(k):
            r = _parola_numero(w[len(k):])
            return _parola_numero(k) + r if r is not None and r < 100 else None
    return None


def parole_a_cifre(t):
    """Numeri detti a parole -> cifre ('s uno' -> 's 1', 'a trenta gradi' -> 'a 30 gradi', 'cento venti' -> '120').
    'un/una' e 'sei' (verbo) restano parole se non c'e' un contesto da numero."""
    tok, out, i = t.split(), [], 0
    while i < len(tok):
        w = tok[i]
        v = _parola_numero(w) if w not in ("un",) else None
        ambiguo = w in ("uno", "una", "sei", "zero")
        prec = tok[i - 1] if i else ""
        succ = tok[i + 1] if i + 1 < len(tok) else ""
        if v is not None and ambiguo and not (prec in PRIMA_DI_NUMERO or succ in ("gradi", "mm", "millimetri")):
            v = None
        if v is None:
            out.append(w)
            i += 1
            continue
        j = i + 1
        while j < len(tok):                              # "cento venti", "venti cinque"
            n = _parola_numero(tok[j])
            if n is None or tok[j] in ("uno", "una", "sei") and not (v % 10 == 0 and v >= 20):
                break
            if (v >= 100 and v % 100 == 0 and n < 100) or (20 <= v < 100 and v % 10 == 0 and 1 <= n <= 9):
                v += n
                j += 1
            else:
                break
        out.append(str(v))
        i = j
    return " ".join(out)


def norm(t):
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z0-9_ ]", " ", t.replace("'", " ").replace("°", " gradi "))
    t = re.sub(r"\s+", " ", t).strip()
    # forme PARLATE dei nomi dei motori: "servo trattino basso uno", "braccio stepper destro", "cingolo_destro"
    t = re.sub(r"(?<![a-z0-9_])(?:trattino\s+basso|trattino|underscore|sottolineato|lineetta)(?![a-z0-9_])", " ", t)
    t = re.sub(r"(?<![a-z0-9_])st[ae]pp?er(?![a-z0-9_])", "stepper", t)
    t = re.sub(r"(?<![a-z0-9_])d\s+x(?![a-z0-9_])", "dx", t)
    t = re.sub(r"(?<![a-z0-9_])s\s+x(?![a-z0-9_])", "sx", t)
    t = parole_a_cifre(t)
    return re.sub(r"\s+", " ", t).strip()


def _num(t):
    m = re.search(r"(-?\d+)\s*(?:gradi|gr)?", t)
    return int(m.group(1)) if m else None


def _pos(tel, mid, default=0.0):
    try:
        v = tel["dati"][mid]["pos"]
        return float(v) if v is not None else default
    except (TypeError, KeyError):
        return default


def _clamp(cat, mid, v):
    m = cat["motori"][mid]
    return round(max(m["min"], min(m["max"], v)))


def _motori_parte(cat, parte, giunto_in):
    """id dei motori con quella parte del corpo il cui giunto contiene una delle parole."""
    return [k for k, m in cat["motori"].items()
            if m["parte"] == parte and any(w in m["giunto"] for w in giunto_in)]


SEP = r"[\s_\-]*"
NB, NA = r"(?<![a-z0-9_])", r"(?![a-z0-9_])"


def _lato(g):
    return "destro" if g in ("destro", "destra", "dx") else "sinistro"


def _trova_id(t, cat):
    """Id del motore nominato, come si dice (spazi, trattini o underscore indifferenti):
       'smart servo 3' / 'motore 3'  -> smart_servo_3        'servo 2' / 'servo_2'  -> servo_2
       'braccio stepper destro' / 'stepper dx' -> braccio_stepper_destro           (i cingoli: vedi _cingolo)
    Ritorna (id, testo_senza_il_nome) oppure (None, t)."""
    ids = cat["motori"]
    # 1) braccio stepper destro / sinistro (anche 'stepper dx')
    m = re.search(NB + r"(?:braccio" + SEP + r")?stepper" + SEP + r"(destro|destra|dx|sinistro|sinistra|sx)" + NA, t)
    if m:
        mid = "braccio_stepper_" + _lato(m.group(1))
        if mid in ids:
            return mid, t[:m.start()] + " " + t[m.end():]
    # 2) smart servo N / motore N  (prima: "smart servo 3" contiene "servo 3")
    m = re.search(NB + r"(?:smart" + SEP + r"servo|motore)\s*(?:numero\s*|n\s*)?(?:_\s*)?(\d)" + NA, t)
    if m and f"smart_servo_{int(m.group(1))}" in ids:
        return f"smart_servo_{int(m.group(1))}", t[:m.start()] + " " + t[m.end():]
    # 3) servo N  (i servo normali)
    m = re.search(NB + r"servo" + SEP + r"(?:numero\s*|n\s*)?(\d)" + NA, t)
    if m and f"servo_{int(m.group(1))}" in ids:
        return f"servo_{int(m.group(1))}", t[:m.start()] + " " + t[m.end():]
    return None, t


def _motore_diretto(w, t, cat, tel):
    """Un motore nominato per id + un valore: 'porta braccio stepper destro a 30', 'smart servo 3 a 20 gradi', 'servo 2 di 10 gradi in piu'',
    'servo 2 al massimo', 'motore 4 a riposo'."""
    mid, rest = _trova_id(t, cat)
    if mid is None:
        return None
    mo = cat["motori"][mid]
    rw = set(rest.split())
    n = _num(rest)
    cur = _pos(tel, mid, mo.get("riposo") or 0)
    um = "mm" if mid.startswith("braccio_stepper") else "gradi"
    if "massimo" in rw:
        v = mo["max"]
    elif "minimo" in rw:
        v = mo["min"]
    elif rw & {"riposo", "centro", "zero", "dritto", "home"}:
        v = mo.get("riposo") or 0
    elif n is not None and (re.search(r"\bdi\s+-?\d+", rest) or rw & (PIU | MENO | SU | GIU)):
        sign = -1 if rw & (MENO | GIU) else 1
        v = cur + sign * abs(n)
    elif n is not None:
        v = n
    else:
        sign = -1 if rw & (MENO | GIU | SX) else 1
        v = cur + sign * (10 if um == "mm" else 15)
    v = _clamp(cat, mid, v)
    return {"pose": {mid: v}, "tempo_ms": 800 if um == "mm" else 600,
            "descr": f"{mid} ({mo['parte']}, {mo['giunto']}) -> {v} {um}"}


GIUNTI = (  # (parole che lo nominano, testo da cercare nel giunto del catalogo)
    (("spalla",), "spalla"), (("gomito",), "gomito"), (("pinza", "artiglio"), "pinza"),
    (("asse", "slitta", "estensione", "stepper"), "asse"),
)


def _giunto_valore(w, t, cat, tel):
    """'gomito destro a 40', 'spalla sinistra a 90 gradi', 'polso flessione dx a 100', 'asse destro a 80', 'collo base a 20':
    parte + giunto + numero -> posizione assoluta (o relativa con 'di N')."""
    n = _num(t)
    if n is None:
        return None
    lato = "sx" if w & SX else ("dx" if w & DX else None)
    cand, nome = None, ""
    for parole, key in GIUNTI:
        if w & set(parole):
            cand, nome = key, parole[0]
    if "polso" in w:
        cand, nome = ("flessione" if re.search(r"fless|piega", t) else "rotazione"), "polso"
    if cand and lato:
        parte = "braccio_" + lato
        ids = [k for k, m in cat["motori"].items() if m["parte"] == parte and cand in m["giunto"]]
        if nome == "polso":
            ids = [k for k in ids if "polso" in cat["motori"][k]["giunto"]]
        if len(ids) == 1:
            return _applica(ids[0], n, t, w, cat, tel, f"{nome} {parte}")
    if w & {"collo", "testa"} and re.search(r"base|rotazione|inclinazione|gira|giro", t):
        if re.search(r"inclinazione\s+bassa|chino|chinati", t):
            ids = _motori_parte(cat, "collo", ["bassa"])
        elif re.search(r"inclinazione|inclina", t):
            ids = _motori_parte(cat, "collo", ["testa"])
        else:
            ids = _motori_parte(cat, "collo", ["base"])
        if len(ids) == 1:
            return _applica(ids[0], n, t, w, cat, tel, "collo")
    return None


def _applica(mid, n, t, w, cat, tel, nome):
    cur = _pos(tel, mid, cat["motori"][mid].get("riposo") or 0)
    rel = re.search(r"\bdi\s+-?\d+", t) and (w & (PIU | MENO | SU | GIU))
    v = cur + (-1 if w & (MENO | GIU) else 1) * abs(n) if rel else n
    v = _clamp(cat, mid, v)
    um = "mm" if mid.startswith("braccio_stepper") else "gradi"
    return {"pose": {mid: v}, "tempo_ms": 800, "descr": f"{nome}: {mid} -> {v} {um}"}


def _cingolo(w, t, cat):
    """'muovi cingolo_destro', 'cingolo sinistro indietro a 30 per due secondi', 'cingoli avanti': un cingolo (o tutti e due)
    a velocita' costante per un tempo BREVE (default 1,5 s, max 4 s); il Pi limita la velocita' e lo ferma da solo."""
    nomi = cat.get("cingoli") or []
    m = re.search(NB + r"cingol([oi])" + SEP + r"(destro|destra|dx|sinistro|sinistra|sx)?" + NA, t)
    if not m:
        return None
    if m.group(1) == "i" or not m.group(2):
        mid = "entrambi"
    else:
        mid = "cingolo_" + _lato(m.group(2))
    if mid != "entrambi" and mid not in nomi:
        return None
    mt = re.search(r"per\s+(\d+(?:\s*[.,]\s*\d+)?)\s*(?:secondi|secondo|sec|s)" + NA, t)
    tempo = int(float(mt.group(1).replace(" ", "").replace(",", ".")) * 1000) if mt else 1500
    tempo = max(300, min(4000, tempo))
    rest = t[:m.start()] + " " + t[m.end():]
    rest = re.sub(r"per\s+\d+(?:\s*[.,]\s*\d+)?\s*(?:secondi|secondo|sec|s)" + NA, " ", rest)
    n = _num(rest)
    vel = n if n is not None else 40
    vel = max(0, min(100, abs(vel)))
    if w & {"indietro", "retro", "dietro", "reverse"} or w & MENO:
        vel = -vel
    if w & {"stop", "ferma", "fermo", "fermati"}:
        vel, tempo = 0, 300
    nome = {"cingolo_destro": "cingolo destro", "cingolo_sinistro": "cingolo sinistro", "entrambi": "tutti e due i cingoli"}[mid]
    return {"cingolo": {"id": mid, "vel": vel, "tempo_ms": tempo},
            "descr": f"{nome} {'indietro' if vel < 0 else 'avanti'} a {abs(vel)} per {tempo / 1000:.1f} s"}


class Ctx:
    """Il testo di una frase, gia' normalizzato, con gli attributi che servono a tutte le funzioni."""

    def __init__(self, text, cat, tel=None):
        self.text, self.cat, self.tel = text, cat, tel
        self.t = norm(text)
        self.w = set(self.t.split())
        self.n = _num(self.t)
        self.poco, self.tanto = bool(self.w & POCO), bool(self.w & TANTO)
        self.lato_sx, self.lato_dx = bool(self.w & SX), bool(self.w & DX)

    def comp(self, nome, descr=None):
        """Azione 'esegui un gesto del catalogo' (None se il robot non ha quel comportamento)."""
        return {"comportamento": nome, "descr": descr or nome} if nome in self.cat.get("comportamenti", {}) else None


def braccia(c):
    """Braccia, gomiti, pinze, polsi, saluti: 'alza il braccio sinistro', 'apri la pinza destra', 'saluta'."""
    w, cat, tel, n = c.w, c.cat, c.tel, c.n
    poco, tanto, lato_sx, lato_dx, comp = c.poco, c.tanto, c.lato_sx, c.lato_dx, c.comp
    # --- BRACCIA / mani / pinze / polsi / gomiti
    if w & {"braccio", "braccia", "gomito", "spalla", "pinza", "pinze", "polso", "mano", "mani"} or w & {"saluta", "salutami"}:
        if w & {"saluta", "salutami"}:
            return comp("saluta_sinistra", "saluto col braccio sinistro") if lato_sx else comp("saluto", "saluto col braccio destro")
        both = bool(w & {"braccia", "entrambe", "entrambi", "mani", "pinze", "tutte", "tutti", "due"}) or not (lato_sx or lato_dx)
        sides = [s for s, on in (("braccio_sx", lato_sx or both), ("braccio_dx", lato_dx or both)) if on]
        if both and "braccia" in w and w & (SU | {"alza", "solleva"}) and not (w & {"gomito", "polso", "pinza"}):
            return comp("alza_braccia", "alzo entrambe le braccia")
        pose, nomi = {}, []
        for s in sides:
            lato = "sinistro" if s.endswith("sx") else "destro"
            sp = _motori_parte(cat, s, ["spalla"])
            go = _motori_parte(cat, s, ["gomito"])
            pi = _motori_parte(cat, s, ["pinza"])
            if w & {"pinza", "pinze", "mano", "mani"} and w & {"apri", "aprila", "aprire", "apre"}:
                pose.update({k: _clamp(cat, k, cat["motori"][k]["max"]) for k in pi})
                nomi.append(f"apro pinza {lato}")
            elif w & {"pinza", "pinze", "mano", "mani"} and w & {"chiudi", "chiudila", "chiudere", "stringi"}:
                pose.update({k: _clamp(cat, k, cat["motori"][k]["min"]) for k in pi})
                nomi.append(f"chiudo pinza {lato}")
            elif "polso" in w and w & {"ruota", "gira", "muovi"}:
                return comp(f"ruota_polso_{lato}", f"ruoto il polso {lato}")
            elif "gomito" in w or w & {"piega", "piegare", "flette"}:
                v = n if n is not None else (cat["motori"][go[0]]["max"] if tanto else 90)
                pose.update({k: _clamp(cat, k, v) for k in go})
                nomi.append(f"piego gomito {lato}")
            elif w & {"stendi", "tendi", "allunga", "distendi", "estendi"}:
                return comp(f"stendi_braccio_{lato}", f"stendo il braccio {lato}")
            elif w & (SU | {"alza", "solleva", "sollevare", "alzare"}):
                cur = _pos(tel, sp[0], 0) if sp else 0
                v = (cur + (n if n is not None else 25)) if (poco or n is not None) else (
                    cat["motori"][sp[0]]["max"] if tanto else 100)
                pose.update({k: _clamp(cat, k, v) for k in sp})
                nomi.append(f"alzo braccio {lato}")
                pose.update({k: _clamp(cat, k, 10) for k in go})
            elif w & (GIU | {"abbassa", "abbassare", "riposo"}):
                cur = _pos(tel, sp[0], 0) if sp else 0
                parziale = poco or n is not None
                v = (cur - (n if n is not None else 25)) if parziale else 0
                pose.update({k: _clamp(cat, k, v) for k in sp})
                nomi.append(f"abbasso braccio {lato}")
                if not parziale:
                    pose.update({k: _clamp(cat, k, cat["motori"][k].get("riposo") or 0) for k in go})
        if pose:
            return {"pose": pose, "tempo_ms": 800, "descr": ", ".join(nomi)}
        return None


def testa(c):
    """Testa, collo, sguardo: 'gira la testa a destra', 'guarda su', 'inclina la testa', 'muovi la testa'."""
    t, w, cat, tel, n = c.t, c.w, c.cat, c.tel, c.n
    poco, tanto, lato_sx, lato_dx, comp = c.poco, c.tanto, c.lato_sx, c.lato_dx, c.comp
    # --- TESTA / collo / sguardo
    if w & {"testa", "collo", "sguardo", "occhi", "guarda", "capo", "testolina"}:
        if re.search(r"\bno\b.*\btesta\b|\bscuoti\b", t):
            return comp("scuoti_testa", "scuoto la testa")
        if "annuisci" in w or re.search(r"\bsi\b.*\btesta\b", t):
            return comp("annuisci", "annuisco")
        base, incl = _motori_parte(cat, "collo", ["base"]), _motori_parte(cat, "collo", ["bassa"])
        tilt = _motori_parte(cat, "collo", ["testa"])
        if not (base and incl and tilt):
            return None
        b, i2, t3 = base[0], incl[0], tilt[0]
        cur_b = _pos(tel, b, 0)
        amount = n if n is not None else (25 if poco else (85 if tanto else 60))
        if "inclina" in w and (lato_sx or lato_dx):
            f = 0.5 if poco else (1.4 if tanto else 1.0)
            v = _clamp(cat, t3, (-25 if lato_sx else 25) * f)
            return {"pose": {t3: v}, "tempo_ms": 600, "descr": f"inclino la testa a {'sinistra' if lato_sx else 'destra'}"}
        if (lato_sx or lato_dx) and (w & MOVE or w & {"testa", "collo"}):
            rel = bool(w & (PIU | {"ulteriormente"})) or bool(re.search(r"\bdi\s+\d+", t))
            sign = 1 if lato_sx else -1                      # smart_servo_1: + = sinistra
            v = _clamp(cat, b, cur_b + sign * amount if rel else sign * amount)
            return {"pose": {b: v}, "tempo_ms": 600, "descr": f"giro la testa a {'sinistra' if lato_sx else 'destra'} ({v} gradi)"}
        if w & SU:
            return {"pose": {i2: _clamp(cat, i2, 20), t3: _clamp(cat, t3, -25)}, "tempo_ms": 600, "descr": "guardo su"}
        if w & GIU:
            return {"pose": {i2: _clamp(cat, i2, -15), t3: _clamp(cat, t3, 30)}, "tempo_ms": 600, "descr": "guardo giu'"}
        if w & {"dritta", "dritto", "centro", "davanti", "avanti", "normale", "riposo"}:
            return comp("guarda_avanti", "testa dritta")
        if w & {"muovi", "muovere", "muove", "agita"} and w & {"testa", "collo"}:
            return comp("muovi_testa", "muovo la testa")
    return None


def interpreta(text, cat, tel=None):
    """Compatibilita': l'elenco delle funzioni vocali sta in pc/funzioni.py."""
    from pc.funzioni import interpreta as _interpreta
    return _interpreta(text, cat, tel)


def sembra_corpo(text, cat):
    """True se la frase parla chiaramente di un motore (id, 'servo', 'motore', 'gradi', 'mm') anche se non l'ho capita:
    meglio dirlo che lasciare all'LLM la scelta (spesso muove la testa a caso)."""
    t = norm(text)
    w = set(t.split())
    if w & {"servo", "motore", "motori", "gradi", "mm", "millimetri", "smart"}:
        return True
    return bool(cat and cat.get("motori") and _trova_id(t, cat)[0])
