"""OCCHI DISEGNATI di WALL-E: forme quotate + variabili + livelli, disegnate sui due display rotondi GC9A01 (240x240) o in anteprima nell'app.

Questo file e' usato SIA dal PC (editor "Occhi" dell'app, pc/occhi_ui.py) SIA dal Raspberry (pi/occhi_driver.py): stesso disegno, stessi numeri.

UN'ESPRESSIONE (config/occhi.json) ha un nome (quello che l'IA e i comandi a voce usano: "occhi_sx": "felice_grande"), una descrizione, delle
VARIABILI, e per OGNI occhio (sx / dx, indipendenti) una sequenza di LIVELLI = i pezzi dell'animazione, uno dopo l'altro:

    {"nome": "ammicca_dolce", "descrizione": "occhi dolci che ammiccano", "frasi": ["fai gli occhi dolci"],
     "fps": 20, "ripeti": 1,                      # ripeti 0 = in loop
     "variabili": {"sguardo": {"min": -1, "max": 1, "default": 0, "descr": "dove guardano"}},
     "specchia": false,                           # true: l'occhio destro e' lo specchio del sinistro (e non si disegna)
     "occhi": {"sx": {"livelli": [LIVELLO, LIVELLO, ...]}, "dx": {"livelli": [...]}}}

    LIVELLO = {"nome": "1", "durata_ms": 300, "sfondo": "#000000", "interpola": true, "forme": [FORMA, ...]}
        interpola: dal livello al SUCCESSIVO le forme con lo stesso "id" e tipo si trasformano con continuita' (raggio, posizione, colore...)
    FORMA = {"id": "pupilla", "tipo": "cerchio", "cx": "120 + sguardo*30", "cy": 120, "r": 25, "riempimento": "#ffffff", "contorno": null,
             "spessore": 0, "visibile": true}
        tipi: cerchio(cx,cy,r) · ellisse(cx,cy,rx,ry,rot) · rettangolo(x,y,w,h,raggio,rot) · linea(x1,y1,x2,y2) · arco(cx,cy,r,a0,a1) ·
              poligono(punti) · penna(punti: tratto a mano libera)
        ogni numero puo' essere una VARIABILE o una formula: "120 + sguardo*30", "r_base*0.8", "max(10, apertura*60)" (solo + - * / // %, parentesi,
        abs min max sin cos sqrt round clamp mix, e le variabili dell'espressione). "visibile" accetta anche una condizione: "apertura > 0.5".

Coordinate in pixel 0..240, centro (120,120), y verso il basso; angoli dell'arco in gradi, 0 = destra, in senso orario. Tutto e' pensato per il Pi 3A+:
al massimo 60 livelli, 150 forme per livello, 25 fps; il disegno e' con antialiasing (si disegna a doppia risoluzione e si riduce).
"""
import ast
import collections
import copy
import functools
import json
import math
import os
import re
import tempfile

from PIL import Image, ImageDraw

LATO = 240
SS = 2                                       # supersampling dell'antialiasing
TIPI = ("cerchio", "ellisse", "rettangolo", "linea", "arco", "poligono", "penna")
PARAMETRI = {                                # parametri numerici di ogni tipo, con il valore di partenza
    "cerchio": {"cx": 120, "cy": 120, "r": 40},
    "ellisse": {"cx": 120, "cy": 120, "rx": 60, "ry": 35, "rot": 0},
    "rettangolo": {"x": 80, "y": 80, "w": 80, "h": 60, "raggio": 0, "rot": 0},
    "linea": {"x1": 60, "y1": 120, "x2": 180, "y2": 120},
    "arco": {"cx": 120, "cy": 120, "r": 50, "a0": 0, "a1": 180},
    "poligono": {},
    "penna": {},
}
STILE = ("riempimento", "contorno", "spessore", "visibile")
CACHE_MAX = 24                               # immagini tenute da un Animatore (24 x 170 KB = 4 MB)
LIM = {"livelli": 60, "forme": 150, "punti": 400, "fps": 25, "durata_min": 30, "durata_max": 20000, "varie": 12, "frame_totali": 150}
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "occhi.json")
NOME_OK = re.compile(r"^[A-Za-z0-9_ À-ÿ'\-]{2,40}$")
ID_OK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}$")


# ====================================================================================================================== formule
class FormulaErrore(ValueError):
    pass


_FUNZ = {"abs": abs, "min": min, "max": max, "sin": math.sin, "cos": math.cos, "sqrt": lambda x: math.sqrt(max(0.0, x)), "round": round,
         "clamp": lambda x, lo, hi: max(lo, min(hi, x)), "mix": lambda a, b, t: a + (b - a) * t}
_OPERATORI = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b if b else 0.0,
              ast.FloorDiv: lambda a, b: a // b if b else 0.0, ast.Mod: lambda a, b: a % b if b else 0.0}
_CONFRONTI = {ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
              ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}


@functools.lru_cache(maxsize=512)
def _compila(testo):
    try:
        albero = ast.parse(testo.strip(), mode="eval")
    except SyntaxError as ex:
        raise FormulaErrore(f"formula non valida: {testo!r}") from ex
    nomi = set()

    def controlla(n):
        if isinstance(n, ast.Expression):
            return controlla(n.body)
        if isinstance(n, ast.Constant):
            if isinstance(n.value, bool) or isinstance(n.value, (int, float)):
                return
            raise FormulaErrore(f"solo numeri nelle formule: {testo!r}")
        if isinstance(n, ast.Name):
            nomi.add(n.id)
            return
        if isinstance(n, ast.BinOp) and type(n.op) in _OPERATORI:
            controlla(n.left)
            controlla(n.right)
            return
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd, ast.Not)):
            return controlla(n.operand)
        if isinstance(n, ast.Compare) and all(type(o) in _CONFRONTI for o in n.ops):
            controlla(n.left)
            for c in n.comparators:
                controlla(c)
            return
        if isinstance(n, ast.BoolOp):
            for v in n.values:
                controlla(v)
            return
        if isinstance(n, ast.IfExp):
            controlla(n.test)
            controlla(n.body)
            controlla(n.orelse)
            return
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNZ and not n.keywords and len(n.args) <= 4:
            for a in n.args:
                controlla(a)
            return
        raise FormulaErrore(f"nella formula {testo!r} c'e' qualcosa che non si puo' usare ({type(n).__name__}): solo numeri, variabili, + - * / // %, "
                            "confronti, abs min max sin cos sqrt round clamp mix")
    controlla(albero)
    return albero, frozenset(nomi)


def variabili_usate(testo):
    return set(_compila(str(testo))[1])


def valuta(testo, variabili=None):
    """Valore (numero) di una formula con le variabili date. Solleva FormulaErrore se non valida o con variabili sconosciute."""
    if isinstance(testo, bool):
        return float(testo)
    if isinstance(testo, (int, float)):
        return float(testo)
    albero, nomi = _compila(str(testo))
    v = {"pi": math.pi, "vero": 1.0, "falso": 0.0}
    v.update(variabili or {})
    for n in nomi:
        if n not in v:
            raise FormulaErrore(f"variabile sconosciuta '{n}' nella formula {testo!r}")

    def calcola(n):
        if isinstance(n, ast.Expression):
            return calcola(n.body)
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            return float(v[n.id])
        if isinstance(n, ast.BinOp):
            return float(_OPERATORI[type(n.op)](calcola(n.left), calcola(n.right)))
        if isinstance(n, ast.UnaryOp):
            x = calcola(n.operand)
            return float(not x) if isinstance(n.op, ast.Not) else (-x if isinstance(n.op, ast.USub) else x)
        if isinstance(n, ast.Compare):
            a = calcola(n.left)
            for o, c in zip(n.ops, n.comparators):
                b = calcola(c)
                if not _CONFRONTI[type(o)](a, b):
                    return 0.0
                a = b
            return 1.0
        if isinstance(n, ast.BoolOp):
            vals = [calcola(x) for x in n.values]
            return float(all(vals) if isinstance(n.op, ast.And) else any(vals))
        if isinstance(n, ast.IfExp):
            return calcola(n.body) if calcola(n.test) else calcola(n.orelse)
        if isinstance(n, ast.Call):
            return float(_FUNZ[n.func.id](*[calcola(a) for a in n.args]))
        raise FormulaErrore("formula non valida")
    try:
        r = calcola(albero)
    except (ArithmeticError, TypeError) as ex:
        raise FormulaErrore(f"formula non calcolabile: {testo!r} ({ex})") from ex
    if r != r or r in (float("inf"), float("-inf")):
        raise FormulaErrore(f"la formula {testo!r} non da' un numero")
    return max(-1e6, min(1e6, r))


# ====================================================================================================================== colori
def colore(c, default=None):
    """'#rrggbb' (o '#rgb') -> (r,g,b); None / '' / 'nessuno' -> default."""
    if c in (None, "", "nessuno", "nessun"):
        return default
    if isinstance(c, (list, tuple)) and len(c) >= 3:
        return tuple(max(0, min(255, int(x))) for x in c[:3])
    s = str(c).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in s):
        return default
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def esadecimale(rgb):
    return "#%02x%02x%02x" % tuple(rgb) if rgb else None


# ====================================================================================================================== variabili e risoluzione
def valori_variabili(esp, override=None):
    """{nome: valore} con i valori di partenza, sovrascritti da `override` e tenuti nei limiti min/max."""
    out = {}
    for nome, d in (esp.get("variabili") or {}).items():
        try:
            lo, hi = float(d.get("min", -1e6)), float(d.get("max", 1e6))
            x = float((override or {}).get(nome, d.get("default", 0)))
        except (TypeError, ValueError):
            lo, hi, x = -1e6, 1e6, 0.0
        out[nome] = max(min(lo, hi), min(max(lo, hi), x))
    return out


def _num(v, vars_, default=0.0):
    try:
        return valuta(v, vars_)
    except FormulaErrore:
        return default


def risolvi_forma(f, vars_):
    """La forma con tutti i numeri calcolati (le formule diventano numeri): quello che si disegna e si interpola. None se non visibile."""
    t = f.get("tipo")
    if t not in TIPI:
        return None
    vis = f.get("visibile", True)
    if vis is False or (not isinstance(vis, bool) and not _num(vis, vars_, 1.0)):
        return None
    r = {"id": f.get("id", ""), "tipo": t, "riempimento": colore(f.get("riempimento")), "contorno": colore(f.get("contorno")),
         "spessore": max(0.0, _num(f.get("spessore", 0), vars_, 0.0))}
    for k, d in PARAMETRI[t].items():
        r[k] = _num(f.get(k, d), vars_, float(d))
    if t in ("poligono", "penna"):
        r["punti"] = [(_num(p[0], vars_), _num(p[1], vars_)) for p in (f.get("punti") or [])[:LIM["punti"]] if isinstance(p, (list, tuple)) and len(p) >= 2]
    return r


def risolvi_livello(liv, vars_):
    return {"sfondo": colore(liv.get("sfondo"), (0, 0, 0)), "forme": [r for r in (risolvi_forma(f, vars_) for f in liv.get("forme", [])) if r]}


# ====================================================================================================================== disegno
def _ruota(punti, cx, cy, gradi):
    if not gradi:
        return punti
    c, s = math.cos(math.radians(gradi)), math.sin(math.radians(gradi))
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in punti]


def _punti_ellisse(cx, cy, rx, ry, rot, n=72):
    return _ruota([(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)], cx, cy, rot)


def _punti_rettangolo(x, y, w, h, raggio, rot):
    r = max(0.0, min(raggio, abs(w) / 2, abs(h) / 2))
    if r <= 0.5:
        p = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    else:
        p = []
        for (ccx, ccy, a0) in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(9):
                a = math.radians(a0 + 90 * i / 8)
                p.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
    return _ruota(p, x + w / 2, y + h / 2, rot)


def _disegna(d, forma, k):
    """Disegna una forma risolta su ImageDraw `d` con scala k (supersampling)."""
    t, ri, co, sp = forma["tipo"], forma["riempimento"], forma["contorno"], forma["spessore"] * k
    S = lambda pts: [(x * k, y * k) for x, y in pts]       # noqa: E731
    if t in ("cerchio", "ellisse", "rettangolo", "poligono"):
        if t == "cerchio":
            pts = _punti_ellisse(forma["cx"], forma["cy"], forma["r"], forma["r"], 0)
        elif t == "ellisse":
            pts = _punti_ellisse(forma["cx"], forma["cy"], forma["rx"], forma["ry"], forma["rot"])
        elif t == "rettangolo":
            pts = _punti_rettangolo(forma["x"], forma["y"], forma["w"], forma["h"], forma["raggio"], forma["rot"])
        else:
            pts = forma["punti"]
        if len(pts) < 3:
            return
        if ri:
            d.polygon(S(pts), fill=ri)
        if co and sp > 0:
            d.line(S(pts + [pts[0]]), fill=co, width=max(1, int(round(sp))), joint="curve")
        return
    if t in ("linea", "penna"):
        pts = [(forma["x1"], forma["y1"]), (forma["x2"], forma["y2"])] if t == "linea" else forma["punti"]
        col = co or ri
        if not col or len(pts) < 1:
            return
        w = max(1, int(round(sp if sp > 0 else k)))
        if len(pts) >= 2:
            d.line(S(pts), fill=col, width=w, joint="curve")
        for x, y in (pts[0], pts[-1]) if w > 2 * k else ():                 # estremita' arrotondate
            r = w / 2
            d.ellipse([x * k - r, y * k - r, x * k + r, y * k + r], fill=col)
        return
    if t == "arco":
        cx, cy, r = forma["cx"] * k, forma["cy"] * k, forma["r"] * k
        if r <= 0:
            return
        box = [cx - r, cy - r, cx + r, cy + r]
        if ri:
            d.pieslice(box, forma["a0"], forma["a1"], fill=ri)
        if co and sp > 0:
            # PIL disegna lo spessore verso l'INTERNO: allargo il riquadro di mezzo spessore cosi' il tratto e' centrato sul raggio, come per il cerchio
            e = sp / 2
            d.arc([cx - r - e, cy - r - e, cx + r + e, cy + r + e], forma["a0"], forma["a1"], fill=co, width=max(1, int(round(sp))))


def disegna_risolto(ris, lato=LATO, trasparente=False, ss=SS):
    """Immagine di un livello gia' risolto. trasparente=True: RGBA senza sfondo (per sovrapporre il livello precedente in trasparenza)."""
    n = lato * ss
    img = Image.new("RGBA" if trasparente else "RGB", (n, n), (0, 0, 0, 0) if trasparente else ris["sfondo"])
    d = ImageDraw.Draw(img)
    k = n / LATO
    for f in ris["forme"]:
        try:
            _disegna(d, f, k)
        except (ValueError, TypeError, OverflowError):
            continue                                         # una forma strana non deve fermare il disegno degli altri
    return img.resize((lato, lato), Image.LANCZOS) if ss != 1 else img


def disegna_livello(liv, vars_=None, lato=LATO, trasparente=False, ss=SS):
    return disegna_risolto(risolvi_livello(liv, vars_ or {}), lato, trasparente, ss)


def maschera_tonda(img, fuori=(0, 0, 0)):
    """Il vetro del display e' rotondo: fuori dal cerchio non si vede niente."""
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).ellipse([0, 0, img.size[0] - 1, img.size[1] - 1], fill=255)
    base = Image.new("RGB", img.size, fuori)
    base.paste(img.convert("RGB"), (0, 0), m)
    return base


def a_rgb565(img):
    """Immagine -> byte RGB565 (big-endian) come li vuole il GC9A01."""
    import numpy as np
    a = np.asarray(img.convert("RGB"), dtype=np.uint16)
    v = ((a[..., 0] & 0xF8) << 8) | ((a[..., 1] & 0xFC) << 3) | (a[..., 2] >> 3)
    return v.astype(">u2").tobytes()


# ====================================================================================================================== interpolazione
def _mescola(a, b, t):
    return a + (b - a) * t


def _mescola_colore(a, b, t):
    if a is None and b is None:
        return None
    a, b = a or b, b or a
    return tuple(int(round(_mescola(x, y, t))) for x, y in zip(a, b))


def interpola(r0, r1, t):
    """Livello risolto intermedio tra r0 (t=0) e r1 (t=1): le forme con lo stesso id e tipo si trasformano, le altre compaiono/spariscono a meta'."""
    t = max(0.0, min(1.0, t))
    forme = []
    per_id = {f["id"]: f for f in r1["forme"] if f["id"]}
    usati = set()
    for f in r0["forme"]:
        g = per_id.get(f["id"]) if f["id"] else None
        if g is not None and g["tipo"] == f["tipo"]:
            usati.add(f["id"])
            m = dict(f)
            for k, v in f.items():
                if k in ("riempimento", "contorno"):
                    m[k] = _mescola_colore(v, g[k], t)
                elif k == "punti":
                    if len(v) == len(g[k]) and v:
                        m[k] = [(_mescola(a[0], b[0], t), _mescola(a[1], b[1], t)) for a, b in zip(v, g[k])]
                    elif t >= 0.5:
                        m[k] = g[k]
                elif isinstance(v, (int, float)) and isinstance(g.get(k), (int, float)):
                    m[k] = _mescola(v, g[k], t)
            forme.append(m)
        elif t < 0.5:
            forme.append(f)
    for f in r1["forme"]:
        if t >= 0.5 and not (f["id"] and f["id"] in usati):          # forme che nel livello di prima non c'erano (o erano di un altro tipo)
            forme.append(f)
    return {"sfondo": _mescola_colore(r0["sfondo"], r1["sfondo"], t), "forme": forme}


# ====================================================================================================================== espressioni
def specchia_forma(f):
    """La forma riflessa a destra/sinistra (x -> 240 - x): per l'occhio destro che e' lo specchio del sinistro."""
    g = copy.deepcopy(f)

    def sp(v):
        if isinstance(v, (int, float)):
            return LATO - v
        return f"{LATO} - ({v})"
    for k in ("cx", "x1", "x2"):
        if k in g:
            g[k] = sp(g[k])
    if g.get("tipo") == "rettangolo":
        g["x"] = f"{LATO} - ({f.get('x', 80)}) - ({f.get('w', 80)})"
    for k in ("rot",):
        if k in g:
            g[k] = f"-({g[k]})"
    if g.get("tipo") == "arco":
        g["a0"], g["a1"] = f"180 - ({f.get('a1', 180)})", f"180 - ({f.get('a0', 0)})"
    if "punti" in g:
        g["punti"] = [[sp(p[0]), p[1]] for p in g["punti"]]
    return g


def livelli_occhio(esp, lato):
    """I livelli dell'occhio 'sx' o 'dx'. Con esp['specchia'] il destro e' il sinistro riflesso."""
    occ = esp.get("occhi", {})
    if lato == "dx" and esp.get("specchia"):
        out = copy.deepcopy((occ.get("sx") or {}).get("livelli", []))
        for liv in out:
            liv["forme"] = [specchia_forma(f) for f in liv.get("forme", [])]
        return out
    return (occ.get(lato) or {}).get("livelli", [])


def durata_totale_ms(esp, lato):
    return sum(int(l.get("durata_ms", 300)) for l in livelli_occhio(esp, lato))


class Animatore:
    """Chi anima UN occhio: dato il tempo trascorso dice quale immagine mostrare. Usato dal Pi (driver dei display) e dall'anteprima dell'app."""

    def __init__(self, esp, lato, variabili=None, ss=SS, lato_px=LATO):
        self.esp, self.lato = esp, lato
        self.liv = livelli_occhio(esp, lato)
        self.fps = max(1, min(LIM["fps"], int(esp.get("fps", 15))))
        self.ripeti = int(esp.get("ripeti", 1))
        self.ss, self.lato_px = ss, lato_px
        self.variabili = valori_variabili(esp, variabili)
        self.durate = [max(LIM["durata_min"], min(LIM["durata_max"], int(l.get("durata_ms", 300)))) for l in self.liv]
        self.totale = sum(self.durate)
        self._cache = collections.OrderedDict()          # al massimo CACHE_MAX immagini (il tempo va avanti: le vecchie non servono piu')

    def imposta(self, variabili):
        self.variabili = valori_variabili(self.esp, {**self.variabili, **(variabili or {})})
        self._cache.clear()

    def finita(self, t_ms):
        return self.ripeti > 0 and t_ms >= self.totale * self.ripeti

    def immagine(self, t_ms):
        """L'immagine al tempo t_ms (0 = inizio). Dopo la fine resta l'ultimo livello (o riparte, se ripeti = 0)."""
        if not self.liv:
            return disegna_risolto({"sfondo": (0, 0, 0), "forme": []}, self.lato_px, ss=1)
        if self.ripeti == 0:
            t_ms = t_ms % self.totale if self.totale else 0
        elif t_ms >= self.totale * self.ripeti:
            t_ms = self.totale - 1
        else:
            t_ms = t_ms % self.totale
        acc = 0
        for i, d in enumerate(self.durate):
            if t_ms < acc + d or i == len(self.durate) - 1:
                break
            acc += d
        liv = self.liv[i]
        succ = self.liv[i + 1] if i + 1 < len(self.liv) else (self.liv[0] if self.ripeti == 0 and len(self.liv) > 1 else None)
        if liv.get("interpola") and succ is not None and d > 0:
            p = max(0.0, min(1.0, (t_ms - acc) / d))
            passo = max(1, int(round(d * self.fps / 1000)))
            q = min(passo - 1, int(p * passo)) / passo                    # tanti passi quanti ne servono a questo fps, non uno per ogni ms
            chiave = (i, int(q * 1000))
            if chiave not in self._cache:
                self._cache[chiave] = disegna_risolto(interpola(risolvi_livello(liv, self.variabili), risolvi_livello(succ, self.variabili), q),
                                                      self.lato_px, ss=self.ss)
                self._pota()
            return self._cache[chiave]
        if (i, -1) not in self._cache:
            self._cache[(i, -1)] = disegna_livello(liv, self.variabili, self.lato_px, ss=self.ss)
            self._pota()
        return self._cache[(i, -1)]

    def _pota(self):
        while len(self._cache) > CACHE_MAX:
            self._cache.popitem(last=False)


# ====================================================================================================================== file e controlli
def nuova_espressione(nome="nuova espressione"):
    liv = {"nome": "1", "durata_ms": 400, "sfondo": "#000000", "interpola": False, "forme": []}
    return {"nome": nome, "descrizione": "", "frasi": [], "fps": 15, "ripeti": 1, "variabili": {}, "specchia": False,
            "occhi": {"sx": {"livelli": [copy.deepcopy(liv)]}, "dx": {"livelli": [copy.deepcopy(liv)]}}}


def nuova_forma(tipo, id_=None, **kw):
    f = {"id": id_ or tipo, "tipo": tipo, "riempimento": None, "contorno": "#ffffff", "spessore": 3, "visibile": True}
    f.update(copy.deepcopy(PARAMETRI[tipo]))
    f.update(kw)
    return f


def valida(esp):
    """Elenco dei problemi di un'espressione (vuoto = va bene). Non solleva mai: serve all'editor e al Pi prima di usarla."""
    err = []
    if not isinstance(esp, dict):
        return ["l'espressione non e' un dizionario"]
    nome = esp.get("nome")
    if not isinstance(nome, str) or not NOME_OK.match(nome):
        err.append("nome non valido (2-40 caratteri: lettere, numeri, spazio, _ - ')")
    variabili = esp.get("variabili") or {}
    if not isinstance(variabili, dict) or len(variabili) > LIM["varie"]:
        err.append(f"variabili: al massimo {LIM['varie']}")
        variabili = {}
    for v, d in variabili.items():
        if not ID_OK.match(str(v)) or str(v) in _FUNZ or str(v) in ("pi", "vero", "falso"):
            err.append(f"nome di variabile non valido: {v!r}")
        elif not isinstance(d, dict) or not all(isinstance(d.get(k, 0), (int, float)) for k in ("min", "max", "default")):
            err.append(f"variabile {v}: min, max e default devono essere numeri")
    if not isinstance(esp.get("fps", 15), (int, float)) or not 1 <= esp.get("fps", 15) <= LIM["fps"]:
        err.append(f"fps tra 1 e {LIM['fps']}")
    if not isinstance(esp.get("ripeti", 1), int) or esp.get("ripeti", 1) < 0:
        err.append("ripeti: 0 (sempre) o un numero intero")
    conosciute = set(variabili) | {"pi", "vero", "falso"}
    for lato in ("sx", "dx"):
        if lato == "dx" and esp.get("specchia"):
            continue
        liv = ((esp.get("occhi") or {}).get(lato) or {}).get("livelli")
        if not isinstance(liv, list) or not liv:
            err.append(f"occhio {lato}: serve almeno un livello")
            continue
        if len(liv) > LIM["livelli"]:
            err.append(f"occhio {lato}: al massimo {LIM['livelli']} livelli")
        if sum(1 for _ in liv) * 1 > LIM["frame_totali"]:
            err.append(f"occhio {lato}: troppi livelli")
        for n, l in enumerate(liv[:LIM["livelli"]], 1):
            d = l.get("durata_ms", 300)
            if not isinstance(d, (int, float)) or not LIM["durata_min"] <= d <= LIM["durata_max"]:
                err.append(f"occhio {lato}, livello {n}: durata tra {LIM['durata_min']} e {LIM['durata_max']} ms")
            if colore(l.get("sfondo"), "x") == "x":
                err.append(f"occhio {lato}, livello {n}: colore di sfondo non valido")
            forme = l.get("forme", [])
            if len(forme) > LIM["forme"]:
                err.append(f"occhio {lato}, livello {n}: al massimo {LIM['forme']} forme")
            ids = set()
            for fm in forme[:LIM["forme"]]:
                dove = f"occhio {lato}, livello {n}, forma {fm.get('id') or fm.get('tipo')}"
                if fm.get("tipo") not in TIPI:
                    err.append(f"{dove}: tipo sconosciuto {fm.get('tipo')!r}")
                    continue
                if fm.get("id"):
                    if not ID_OK.match(str(fm["id"])):
                        err.append(f"{dove}: id non valido")
                    elif fm["id"] in ids:
                        err.append(f"{dove}: id ripetuto nello stesso livello (l'interpolazione si confonde)")
                    ids.add(fm.get("id"))
                valori = [fm.get(k, PARAMETRI[fm["tipo"]].get(k)) for k in list(PARAMETRI[fm["tipo"]]) + ["spessore", "visibile"]]
                for p in fm.get("punti", []) if isinstance(fm.get("punti"), list) else []:
                    valori += list(p[:2]) if isinstance(p, (list, tuple)) else [None]
                if isinstance(fm.get("punti"), list) and len(fm["punti"]) > LIM["punti"]:
                    err.append(f"{dove}: al massimo {LIM['punti']} punti")
                for v in valori:
                    if v is None or isinstance(v, (bool, int, float)):
                        continue
                    try:
                        mancanti = variabili_usate(v) - conosciute
                    except FormulaErrore as ex:
                        err.append(f"{dove}: {ex}")
                        continue
                    if mancanti:
                        err.append(f"{dove}: variabile non definita {sorted(mancanti)} in {v!r}")
                for k in ("riempimento", "contorno"):
                    if fm.get(k) not in (None, "") and colore(fm.get(k), "x") == "x":
                        err.append(f"{dove}: colore {k} non valido")
    return err


def carica(path=None):
    """Il file delle espressioni ({"versione": 1, "espressioni": [...]}); se manca o e' rovinato, vuoto."""
    path = path or CONFIG
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("espressioni"), list):
            d["espressioni"] = [e for e in d["espressioni"] if isinstance(e, dict) and isinstance(e.get("nome"), str)]
            return d
    except (OSError, ValueError):
        pass
    return {"versione": 1, "espressioni": []}


def salva(dati, path=None):
    """Scrittura atomica (file temporaneo + rinomina): una caduta di corrente non lascia il file a meta'."""
    path = path or CONFIG
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".tmp", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dati, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def trova(nome, dati=None):
    nome = (nome or "").strip().lower()
    for e in (dati or carica())["espressioni"]:
        if e["nome"].strip().lower() == nome:
            return e
    return None


def aggiungi_al_catalogo(occhi_cat, dati=None):
    """Aggiunge al catalogo degli occhi ({nome: descrizione}) le espressioni disegnate valide, senza sovrascrivere i nomi gia' presenti: cosi' l'IA,
    i comandi a voce e il Pi le vedono come tutte le altre."""
    for e in (dati or carica())["espressioni"]:
        if not valida(e) and e["nome"] not in occhi_cat:
            occhi_cat[e["nome"]] = (e.get("descrizione") or "espressione disegnata a mano").strip()
    return occhi_cat


# ====================================================================================================================== occhi di base
LENTE, CERCHIO_LENTE, IRIDE, LUCE = "#0d141c", "#8da0b3", "#2f5f8f", "#cfe6ff"


def _lente(px=0, py=0, r_iride=58, r_pupilla=26, extra=(), sfondo="#000000", durata=400, interpola=False):
    """Un occhio 'lente' alla WALL-E (vetro scuro, anello, iride blu, pupilla, riflesso) con la pupilla spostata di (px, py); `extra` si disegna sopra (palpebre)."""
    forme = [nuova_forma("cerchio", id_="lente", riempimento=LENTE, contorno=CERCHIO_LENTE, spessore=6, cx=120, cy=120, r=104),
             nuova_forma("cerchio", id_="iride", riempimento=IRIDE, contorno=None, spessore=0, cx=120 + px, cy=120 + py, r=r_iride),
             nuova_forma("cerchio", id_="pupilla", riempimento="#000000", contorno=None, spessore=0, cx=120 + px, cy=120 + py, r=r_pupilla),
             nuova_forma("cerchio", id_="luce", riempimento=LUCE, contorno=None, spessore=0, cx=120 + px - 16, cy=120 + py - 18, r=10)]
    forme += list(extra)
    return {"nome": "", "durata_ms": durata, "sfondo": sfondo, "interpola": interpola, "forme": forme}


def _espr(nome, descr, livelli_sx, specchia=False, fps=15, ripeti=1, livelli_dx=None):
    return {"nome": nome, "descrizione": descr, "frasi": [], "fps": fps, "ripeti": ripeti, "variabili": {}, "specchia": specchia,
            "occhi": {"sx": {"livelli": livelli_sx}, "dx": {"livelli": livelli_dx or copy.deepcopy(livelli_sx)}}, "base": True}


def _palpebra(punti, id_="palpebra"):
    return nuova_forma("poligono", id_=id_, riempimento="#000000", contorno=None, spessore=0, punti=punti)


def espressioni_base():
    """I disegni di partenza per i nomi di occhi gia' nel catalogo (aperti, chiusi, tristi...): servono al display vero finche' non ne disegni di tuoi
    (un'espressione disegnata con lo stesso nome ha la precedenza). {nome: espressione}."""
    chiuso = {"nome": "chiuso", "durata_ms": 400, "sfondo": "#000000", "interpola": False,
              "forme": [nuova_forma("arco", id_="palpebra_chiusa", riempimento=None, contorno=CERCHIO_LENTE, spessore=10, cx=120, cy=70, r=95, a0=55, a1=125)]}
    E = [
        _espr("aperti", "occhi normali, attenti", [_lente()]),
        _espr("chiusi", "occhi chiusi", [chiuso]),
        _espr("ammicca", "ammicca: chiude e riapre gli occhi", [_lente(durata=600), dict(copy.deepcopy(chiuso), durata_ms=130), _lente(durata=300)]),
        _espr("felici", "occhi sorridenti", [{"nome": "", "durata_ms": 400, "sfondo": "#000000", "interpola": False,
                                              "forme": [nuova_forma("arco", id_="sorriso", riempimento=None, contorno=LUCE, spessore=16, cx=120, cy=175, r=80, a0=205, a1=335)]}]),
        _espr("tristi", "occhi bassi e tristi", [_lente(py=18, extra=[_palpebra([(0, 0), (240, 0), (240, 70), (0, 135)])])], specchia=True),
        _espr("curiosi", "occhi grandi che scrutano", [_lente(r_iride=70, r_pupilla=34)]),
        _espr("sorpresi", "occhi spalancati", [_lente(r_iride=46, r_pupilla=13)]),
        _espr("spaventati", "occhi tremolanti, spaventati", [_lente(px=-5, r_iride=44, r_pupilla=10, durata=70, interpola=True),
                                                             _lente(px=5, r_iride=44, r_pupilla=10, durata=70, interpola=True)], ripeti=0, fps=20),
        _espr("arrabbiati", "occhi stretti, arrabbiati", [_lente(extra=[_palpebra([(0, 0), (240, 0), (240, 130), (0, 70)])])], specchia=True),
        _espr("innamorati", "occhi a cuore", [{"nome": "", "durata_ms": 400, "sfondo": "#000000", "interpola": False, "forme": [
            nuova_forma("cerchio", id_="c1", riempimento="#ff3b6b", contorno=None, spessore=0, cx=92, cy=95, r=40),
            nuova_forma("cerchio", id_="c2", riempimento="#ff3b6b", contorno=None, spessore=0, cx=148, cy=95, r=40),
            nuova_forma("poligono", id_="punta", riempimento="#ff3b6b", contorno=None, spessore=0, punti=[[56, 112], [184, 112], [120, 200]])]}]),
        _espr("pensierosi", "occhi che guardano in alto, pensierosi", [_lente(px=-24, py=-34)]),
        _espr("assonnati", "occhi socchiusi, stanchi", [_lente(py=16, extra=[nuova_forma("rettangolo", id_="palpebra", riempimento="#000000", contorno=None, spessore=0,
                                                                                         x=0, y=0, w=240, h=112)])]),
        _espr("guarda_sinistra", "pupille a sinistra", [_lente(px=-36)]),
        _espr("guarda_destra", "pupille a destra", [_lente(px=36)]),
    ]
    for e in E:
        for lato in ("sx", "dx"):
            for i, l in enumerate(e["occhi"][lato]["livelli"], 1):
                l["nome"] = str(i)
    return {e["nome"]: e for e in E}


def espressione_per_nome(nome, dati=None):
    """Quella disegnata (config/occhi.json) se c'e', altrimenti quella di base; None se il nome non e' ne' l'una ne' l'altra."""
    return trova(nome, dati) or espressioni_base().get(nome)
