"""EDITOR DEGLI OCCHI: un mini paint/CAD per disegnare le espressioni dei due display rotondi di WALL-E (occhi.py ne spiega il formato).

  - DUE OCCHI indipendenti (SX e DX, ognuno con i suoi livelli); oppure "specchia" e il destro e' il sinistro riflesso.
  - A MANO LIBERA: penna, secchiello, gomma.   CAD: linea, cerchio, ellisse, rettangolo, arco, poligono = forme QUOTATE: ogni numero (raggio, spessore,
    posizione, angolo...) si cambia dal pannello a destra e puo' essere una VARIABILE o una formula ("120 + sguardo*30").
  - LIVELLI = i pezzi dell'animazione, uno dopo l'altro: finito il primo disegno aggiungi un livello e quello di prima resta visibile in trasparenza
    ("cipolla") per disegnare il seguente; ogni livello ha la sua durata e puo' "interpolare" verso il successivo (le forme con lo stesso nome si trasformano).
  - Riproduci per vedere l'animazione; le VARIABILI si provano con gli slider; Salva scrive config/occhi.json; "Invia al robot" la manda al Pi
    (senza riavviare niente): da quel momento l'IA e i comandi a voce possono usare l'espressione per nome.

Si apre dalla scheda "Occhi" dell'app, oppure da solo:   python -m pc.occhi_ui   (dalla cartella robot)
"""
import copy
import math
import os
import sys
import time
import tkinter as tk
from tkinter import colorchooser, messagebox, simpledialog

import customtkinter as ctk
from PIL import Image, ImageTk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import occhi as O  # noqa: E402

BG, PANEL, PANEL2, FG, DIM = "#14110d", "#1e1a15", "#2a241c", "#efe4cf", "#9a8c76"
OK, BAD, WARN, ACC = "#7fdc4a", "#ff5a4a", "#ffc93d", "#ffb52e"
CARD, RIGA, SEL = "#241f18", "#2f281f", "#6b4a1a"
CANV = 340                                    # lato del disegno sullo schermo (240 px reali)
K = CANV / O.LATO
CHIUSE = ("cerchio", "ellisse", "rettangolo", "poligono")
STRUMENTI_MANO = [("penna", "✎ Penna libera"), ("secchiello", "🪣 Secchiello"), ("gomma", "⌫ Gomma")]
STRUMENTI_CAD = [("seleziona", "⇱ Seleziona / sposta"), ("linea", "╱ Linea"), ("cerchio", "◯ Cerchio"), ("ellisse", "⬭ Ellisse"),
                 ("rettangolo", "▭ Rettangolo"), ("arco", "◠ Arco"), ("poligono", "⬠ Poligono")]
NOMI_PARAM = {"cx": "centro x", "cy": "centro y", "r": "raggio", "rx": "raggio x", "ry": "raggio y", "rot": "rotazione (gradi)", "x": "x", "y": "y", "w": "larghezza",
              "h": "altezza", "raggio": "angoli arrotondati", "x1": "x1", "y1": "y1", "x2": "x2", "y2": "y2", "a0": "angolo inizio", "a1": "angolo fine"}


def _semplifica(punti, eps=1.3):
    """Ramer-Douglas-Peucker: toglie i punti inutili di un tratto a mano libera."""
    if len(punti) < 3:
        return punti
    (x1, y1), (x2, y2) = punti[0], punti[-1]
    dx, dy = x2 - x1, y2 - y1
    n = math.hypot(dx, dy) or 1e-9
    dmax, im = 0.0, 0
    for i in range(1, len(punti) - 1):
        d = abs(dy * punti[i][0] - dx * punti[i][1] + x2 * y1 - y2 * x1) / n
        if d > dmax:
            dmax, im = d, i
    if dmax > eps:
        return _semplifica(punti[:im + 1], eps)[:-1] + _semplifica(punti[im:], eps)
    return [punti[0], punti[-1]]


def _dist_seg(px, py, a, b):
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _dentro_poligono(px, py, pts):
    dentro = False
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1 + 1e-12) + x1:
            dentro = not dentro
    return dentro


def tocca(f, x, y, tol=7.0):
    """True se il punto (x, y) e' sulla forma risolta `f` (dentro se e' piena, vicino al bordo se e' vuota)."""
    t, ri = f["tipo"], f["riempimento"]
    sp = max(f["spessore"], 1) / 2 + tol
    if t == "cerchio":
        d = math.hypot(x - f["cx"], y - f["cy"])
        return d <= f["r"] + tol if ri else abs(d - f["r"]) <= sp
    if t == "ellisse":
        c, s = math.cos(math.radians(-f["rot"])), math.sin(math.radians(-f["rot"]))
        dx, dy = x - f["cx"], y - f["cy"]
        u, v = dx * c - dy * s, dx * s + dy * c
        rx, ry = max(f["rx"], 1e-6), max(f["ry"], 1e-6)
        q = (u / rx) ** 2 + (v / ry) ** 2
        return q <= (1 + tol / min(rx, ry)) ** 2 if ri else abs(math.sqrt(q) - 1) * min(rx, ry) <= sp
    if t == "rettangolo":
        pts = O._punti_rettangolo(f["x"], f["y"], f["w"], f["h"], f["raggio"], f["rot"])
        return _dentro_poligono(x, y, pts) or any(_dist_seg(x, y, pts[i], pts[(i + 1) % len(pts)]) <= sp for i in range(len(pts))) if ri else \
            any(_dist_seg(x, y, pts[i], pts[(i + 1) % len(pts)]) <= sp for i in range(len(pts)))
    if t == "linea":
        return _dist_seg(x, y, (f["x1"], f["y1"]), (f["x2"], f["y2"])) <= sp
    if t == "penna":
        p = f["punti"]
        return any(_dist_seg(x, y, p[i], p[i + 1]) <= sp for i in range(len(p) - 1)) or (len(p) == 1 and math.hypot(x - p[0][0], y - p[0][1]) <= sp)
    if t == "poligono":
        p = f["punti"]
        if len(p) < 2:
            return False
        return (ri and _dentro_poligono(x, y, p)) or any(_dist_seg(x, y, p[i], p[(i + 1) % len(p)]) <= sp for i in range(len(p)))
    if t == "arco":
        d = math.hypot(x - f["cx"], y - f["cy"])
        a = math.degrees(math.atan2(y - f["cy"], x - f["cx"])) % 360
        a0, a1 = f["a0"] % 360, f["a1"] % 360
        nell = (a0 <= a <= a1) if a0 <= a1 else (a >= a0 or a <= a1)
        return nell and (abs(d - f["r"]) <= sp or (ri and d <= f["r"]))
    return False


def maniglie(f):
    """[(nome, x, y)] dei punti da trascinare per cambiare la forma."""
    t = f["tipo"]
    if t == "cerchio":
        return [("c", f["cx"], f["cy"]), ("r", f["cx"] + f["r"], f["cy"])]
    if t == "ellisse":
        return [("c", f["cx"], f["cy"]), ("rx", f["cx"] + f["rx"], f["cy"]), ("ry", f["cx"], f["cy"] + f["ry"])]
    if t == "rettangolo":
        return [("p0", f["x"], f["y"]), ("p1", f["x"] + f["w"], f["y"] + f["h"])]
    if t == "linea":
        return [("p1", f["x1"], f["y1"]), ("p2", f["x2"], f["y2"])]
    if t == "arco":
        return [("c", f["cx"], f["cy"]), ("a0", f["cx"] + f["r"] * math.cos(math.radians(f["a0"])), f["cy"] + f["r"] * math.sin(math.radians(f["a0"]))),
                ("a1", f["cx"] + f["r"] * math.cos(math.radians(f["a1"])), f["cy"] + f["r"] * math.sin(math.radians(f["a1"])))]
    if t == "poligono":
        return [(f"v{i}", x, y) for i, (x, y) in enumerate(f["punti"])]
    return []


class Ev:
    """Evento finto (per le prove senza mouse)."""

    def __init__(self, x, y):
        self.x, self.y = x, y


class OcchiEditor(ctk.CTkToplevel):
    def __init__(self, parent=None, app=None, path=None):
        super().__init__(parent)
        self.app, self.path = app, path
        self.title("WALL-E · Editor degli occhi")
        self.geometry("1380x880")
        self.configure(fg_color=BG)
        self.dati = O.carica(path)
        self.i_esp = 0 if self.dati["espressioni"] else None
        self.lato = "sx"
        self.idx = {"sx": 0, "dx": 0}
        self.sel = None
        self.strumento = "seleziona"
        self.colore_riemp, self.colore_cont, self.spessore = "#ffffff", "#ffffff", 4
        self.nessun_riemp = tk.BooleanVar(value=True)
        self.onion = tk.BooleanVar(value=True)
        self.undo, self.redo = [], []
        self.sporco = False
        self.var_test = {}
        self.provv = None                 # forma in costruzione (non ancora nel disegno)
        self.punti_poli = []
        self.trascina = None
        self.play = None
        self._foto = {}
        self._thumbs = []
        self._costruisci()
        if self.i_esp is None:
            self._nuova()
        self._carica_esp()
        self.bind("<Control-z>", lambda e: self._annulla())
        self.bind("<Control-y>", lambda e: self._ripristina())
        self.bind("<Delete>", lambda e: self._elimina_forma())
        self.bind("<Escape>", lambda e: self._annulla_provv())
        self.bind("<Return>", lambda e: self._chiudi_poligono())
        self.bind("<Left>", lambda e: self._vai_livello(-1) if self.focus_get() is None or not isinstance(self.focus_get(), (tk.Entry,)) else None)
        self.bind("<Right>", lambda e: self._vai_livello(1) if self.focus_get() is None or not isinstance(self.focus_get(), (tk.Entry,)) else None)
        self.protocol("WM_DELETE_WINDOW", self._chiudi)

    # ================================================================================================================ dati
    @property
    def esp(self):
        return self.dati["espressioni"][self.i_esp] if self.i_esp is not None and self.i_esp < len(self.dati["espressioni"]) else None

    def livelli(self, lato=None):
        return O.livelli_occhio(self.esp, lato or self.lato) if self.esp else []

    def liv(self):
        L = self.livelli()
        self.idx[self.lato] = max(0, min(self.idx[self.lato], len(L) - 1))
        return L[self.idx[self.lato]] if L else None

    def forme(self):
        l = self.liv()
        return l["forme"] if l else []

    def _modificabile(self):
        if self.lato == "dx" and self.esp and self.esp.get("specchia"):
            self._stato("L'occhio destro e' lo specchio del sinistro: per disegnarlo a parte clicca 'Stacca il destro'.", WARN)
            return False
        if self.play:
            self._stato("Ferma la riproduzione per modificare.", WARN)
            return False
        return self.esp is not None

    def _snap(self):
        self.undo.append(copy.deepcopy(self.esp))
        del self.undo[:-60]
        self.redo.clear()
        self.sporco = True

    def _annulla(self):
        if self.undo and self.esp is not None:
            self.redo.append(copy.deepcopy(self.esp))
            self.dati["espressioni"][self.i_esp] = self.undo.pop()
            self.sel = None
            self._ridisegna(tutto=True)

    def _ripristina(self):
        if self.redo and self.esp is not None:
            self.undo.append(copy.deepcopy(self.esp))
            self.dati["espressioni"][self.i_esp] = self.redo.pop()
            self.sel = None
            self._ridisegna(tutto=True)

    # ================================================================================================================ interfaccia
    def _costruisci(self):
        alto = ctk.CTkFrame(self, fg_color=PANEL)
        alto.pack(fill="x", padx=8, pady=(8, 2))
        self.v_esp = tk.StringVar()
        self.menu_esp = ctk.CTkOptionMenu(alto, variable=self.v_esp, values=["-"], width=220, command=self._scegli_esp, fg_color=PANEL2, button_color=SEL)
        self.menu_esp.pack(side="left", padx=4)
        for t, c in (("Nuova", self._nuova), ("Duplica", self._duplica), ("Elimina", self._elimina_esp)):
            ctk.CTkButton(alto, text=t, width=70, command=c, fg_color="#3a2f20", hover_color="#54432c").pack(side="left", padx=2)
        self.v_nome = tk.StringVar()
        e = ctk.CTkEntry(alto, textvariable=self.v_nome, width=180, placeholder_text="nome (lo usa l'IA)", fg_color=PANEL2, text_color=FG)
        e.pack(side="left", padx=(12, 2))
        e.bind("<Return>", lambda _e: self._rinomina())
        e.bind("<FocusOut>", lambda _e: self._rinomina())
        self.v_desc = tk.StringVar()
        e = ctk.CTkEntry(alto, textvariable=self.v_desc, width=330, placeholder_text="descrizione (la legge l'IA per sapere quando usarla)", fg_color=PANEL2, text_color=FG)
        e.pack(side="left", padx=2)
        e.bind("<FocusOut>", lambda _e: self._campo_esp("descrizione", self.v_desc.get()))
        ctk.CTkButton(alto, text="Invia al robot", width=110, command=self._invia, fg_color="#7a4a1a", hover_color="#a8662a").pack(side="right", padx=2)
        ctk.CTkButton(alto, text="Salva", width=70, command=self._salva, fg_color="#2f6b2f", hover_color="#3f8f3f").pack(side="right", padx=2)
        self.l_stato = ctk.CTkLabel(self, text="", text_color=DIM, anchor="w", font=ctk.CTkFont(size=12))
        self.l_stato.pack(fill="x", padx=12)

        centro = ctk.CTkFrame(self, fg_color=BG)
        centro.pack(fill="both", expand=True, padx=8, pady=2)
        # ---- strumenti
        sx = ctk.CTkFrame(centro, fg_color=PANEL, width=170)
        sx.pack(side="left", fill="y", padx=(0, 6))
        sx.pack_propagate(False)
        self.bt = {}
        ctk.CTkLabel(sx, text="A MANO LIBERA", text_color=ACC, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=8, pady=(8, 2))
        for k, t in STRUMENTI_MANO:
            self.bt[k] = ctk.CTkButton(sx, text=t, anchor="w", height=28, fg_color=RIGA, hover_color="#443826", text_color=FG, command=lambda k=k: self._strumento(k))
            self.bt[k].pack(fill="x", padx=6, pady=1)
        ctk.CTkLabel(sx, text="CAD · FORME QUOTATE", text_color=ACC, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=8, pady=(10, 2))
        for k, t in STRUMENTI_CAD:
            self.bt[k] = ctk.CTkButton(sx, text=t, anchor="w", height=28, fg_color=RIGA, hover_color="#443826", text_color=FG, command=lambda k=k: self._strumento(k))
            self.bt[k].pack(fill="x", padx=6, pady=1)
        ctk.CTkLabel(sx, text="COLORI E TRATTO", text_color=ACC, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=8, pady=(10, 2))
        r = ctk.CTkFrame(sx, fg_color=PANEL)
        r.pack(fill="x", padx=6)
        ctk.CTkLabel(r, text="contorno", text_color=DIM, width=60, anchor="w").pack(side="left")
        self.sw_cont = tk.Label(r, width=6, bg=self.colore_cont, relief="solid", bd=1)
        self.sw_cont.pack(side="left", padx=2)
        self.sw_cont.bind("<Button-1>", lambda e: self._scegli_colore("cont"))
        r = ctk.CTkFrame(sx, fg_color=PANEL)
        r.pack(fill="x", padx=6, pady=2)
        ctk.CTkLabel(r, text="riempim.", text_color=DIM, width=60, anchor="w").pack(side="left")
        self.sw_riemp = tk.Label(r, width=6, bg=self.colore_riemp, relief="solid", bd=1)
        self.sw_riemp.pack(side="left", padx=2)
        self.sw_riemp.bind("<Button-1>", lambda e: self._scegli_colore("riemp"))
        ctk.CTkCheckBox(sx, text="forme vuote", variable=self.nessun_riemp, width=20, text_color=DIM).pack(anchor="w", padx=8, pady=2)
        ctk.CTkLabel(sx, text="spessore del tratto", text_color=DIM, anchor="w").pack(anchor="w", padx=8)
        self.sl_sp = ctk.CTkSlider(sx, from_=1, to=40, number_of_steps=39, command=lambda v: setattr(self, "spessore", int(v)), button_color=SEL, progress_color=SEL)
        self.sl_sp.set(self.spessore)
        self.sl_sp.pack(fill="x", padx=8)
        ctk.CTkLabel(sx, text="occhio attivo = quello che\nclicchi. Gli strumenti lavorano\nsul livello selezionato.", text_color=DIM, justify="left",
                     font=ctk.CTkFont(size=11)).pack(anchor="w", padx=8, pady=10)
        # ---- i due occhi
        mezzo = ctk.CTkFrame(centro, fg_color=BG)
        mezzo.pack(side="left", fill="both", expand=True)
        occhi = ctk.CTkFrame(mezzo, fg_color=BG)
        occhi.pack(anchor="n")
        self.cv, self.tit = {}, {}
        for lato, nome in (("sx", "OCCHIO SINISTRO"), ("dx", "OCCHIO DESTRO")):
            f = ctk.CTkFrame(occhi, fg_color=PANEL)
            f.pack(side="left", padx=4)
            self.tit[lato] = ctk.CTkLabel(f, text=nome, text_color=FG, font=ctk.CTkFont(size=12, weight="bold"))
            self.tit[lato].pack(pady=(4, 0))
            c = tk.Canvas(f, width=CANV, height=CANV, bg="#050505", highlightthickness=3, highlightbackground=PANEL, cursor="crosshair")
            c.pack(padx=6, pady=6)
            c.bind("<ButtonPress-1>", lambda e, l=lato: self._premi(l, e))
            c.bind("<B1-Motion>", lambda e, l=lato: self._muovi(l, e))
            c.bind("<ButtonRelease-1>", lambda e, l=lato: self._rilascia(l, e))
            c.bind("<Double-Button-1>", lambda e, l=lato: self._doppio(l, e))
            c.bind("<Motion>", lambda e, l=lato: self._passa(l, e))
            c.bind("<Button-3>", lambda e: self._annulla_provv())
            self.cv[lato] = c
        barra = ctk.CTkFrame(mezzo, fg_color=BG)
        barra.pack(fill="x", pady=2)
        self.b_play = ctk.CTkButton(barra, text="▶ Riproduci", width=110, command=self._riproduci, fg_color="#2f6b2f", hover_color="#3f8f3f")
        self.b_play.pack(side="left", padx=4)
        self.v_spec = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(barra, text="Specchia: il destro e' il sinistro riflesso", variable=self.v_spec, command=self._cambia_specchio, width=20, text_color=FG).pack(side="left", padx=12)
        ctk.CTkButton(barra, text="Stacca il destro", width=110, command=self._stacca, fg_color="#3a2f20", hover_color="#54432c").pack(side="left", padx=2)
        ctk.CTkButton(barra, text="Copia SX → DX", width=110, command=self._copia_sx_dx, fg_color="#3a2f20", hover_color="#54432c").pack(side="left", padx=2)
        ctk.CTkLabel(barra, text="fps", text_color=DIM).pack(side="left", padx=(14, 2))
        self.v_fps = tk.StringVar(value="15")
        e = ctk.CTkEntry(barra, textvariable=self.v_fps, width=44, fg_color=PANEL2, text_color=FG)
        e.pack(side="left")
        e.bind("<FocusOut>", lambda _e: self._numero_esp("fps", self.v_fps, 1, O.LIM["fps"]))
        ctk.CTkLabel(barra, text="ripeti (0 = sempre)", text_color=DIM).pack(side="left", padx=(10, 2))
        self.v_rip = tk.StringVar(value="1")
        e = ctk.CTkEntry(barra, textvariable=self.v_rip, width=44, fg_color=PANEL2, text_color=FG)
        e.pack(side="left")
        e.bind("<FocusOut>", lambda _e: self._numero_esp("ripeti", self.v_rip, 0, 99))
        barra2 = ctk.CTkFrame(mezzo, fg_color=BG)
        barra2.pack(fill="x", pady=2)
        ctk.CTkLabel(barra2, text="frasi a voce per chiamarla", text_color=DIM).pack(side="left", padx=(8, 4))
        self.v_frasi = tk.StringVar()
        e = ctk.CTkEntry(barra2, textvariable=self.v_frasi, width=420, placeholder_text="es. fai gli occhi da gatto; occhi da gatto  (separate da ;)", fg_color=PANEL2, text_color=FG)
        e.pack(side="left")
        e.bind("<FocusOut>", lambda _e: self._campo_esp("frasi", [x.strip() for x in self.v_frasi.get().split(";") if x.strip()]))
        # ---- pannello destro
        dx = ctk.CTkFrame(centro, fg_color=PANEL, width=330)
        dx.pack(side="right", fill="y", padx=(6, 0), before=mezzo)           # prima del centro: tiene sempre la sua larghezza
        dx.pack_propagate(False)
        ctk.CTkLabel(dx, text="FORME DEL LIVELLO", text_color=ACC, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=8, pady=(6, 0))
        self.lista_forme = ctk.CTkScrollableFrame(dx, fg_color=CARD, height=92)
        self.lista_forme.pack(fill="x", padx=6, pady=2)
        rr = ctk.CTkFrame(dx, fg_color=PANEL)
        rr.pack(fill="x", padx=6)
        for t, c in (("▲", lambda: self._ordina(1)), ("▼", lambda: self._ordina(-1)), ("Duplica", self._duplica_forma), ("Elimina", self._elimina_forma)):
            ctk.CTkButton(rr, text=t, width=40 if len(t) == 1 else 70, height=24, command=c, fg_color="#3a2f20", hover_color="#54432c").pack(side="left", padx=1)
        ctk.CTkLabel(dx, text="QUOTE DELLA FORMA SELEZIONATA", text_color=ACC, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=8, pady=(8, 0))
        self.pannello = ctk.CTkScrollableFrame(dx, fg_color=CARD, height=200)
        self.pannello.pack(fill="x", padx=6, pady=2)
        ctk.CTkLabel(dx, text="VARIABILI (slider = prova)", text_color=ACC, font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=8, pady=(8, 0))
        ctk.CTkButton(dx, text="+ Variabile", height=24, command=self._aggiungi_variabile, fg_color="#3a2f20", hover_color="#54432c").pack(side="bottom", fill="x", padx=6, pady=(0, 6))
        self.pannello_var = ctk.CTkScrollableFrame(dx, fg_color=CARD, height=110)
        self.pannello_var.pack(fill="both", expand=True, padx=6, pady=2)
        # ---- livelli
        base = ctk.CTkFrame(self, fg_color=PANEL)
        base.pack(fill="x", padx=8, pady=(2, 8))
        top = ctk.CTkFrame(base, fg_color=PANEL)
        top.pack(fill="x", padx=4, pady=2)
        self.l_liv = ctk.CTkLabel(top, text="LIVELLI occhio SX", text_color=ACC, font=ctk.CTkFont(size=11, weight="bold"))
        self.l_liv.pack(side="left", padx=4)
        for t, c in (("+ Livello vuoto", lambda: self._nuovo_livello(False)), ("+ Copia", lambda: self._nuovo_livello(True)), ("Elimina", self._elimina_livello),
                     ("◀", lambda: self._sposta_livello(-1)), ("▶", lambda: self._sposta_livello(1))):
            ctk.CTkButton(top, text=t, width=40 if len(t) == 1 else (105 if "vuoto" in t else 70), height=24, command=c, fg_color="#3a2f20", hover_color="#54432c").pack(side="left", padx=2)
        ctk.CTkLabel(top, text="durata ms", text_color=DIM).pack(side="left", padx=(8, 2))
        self.v_dur = tk.StringVar(value="300")
        e = ctk.CTkEntry(top, textvariable=self.v_dur, width=60, fg_color=PANEL2, text_color=FG)
        e.pack(side="left")
        e.bind("<FocusOut>", lambda _e: self._durata())
        e.bind("<Return>", lambda _e: self._durata())
        self.v_interp = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(top, text="interpola col successivo", variable=self.v_interp, command=self._cambia_interp, width=20, text_color=FG).pack(side="left", padx=12)
        ctk.CTkCheckBox(top, text="precedente in trasparenza", variable=self.onion, command=lambda: self._ridisegna(), width=20, text_color=FG).pack(side="left", padx=4)
        ctk.CTkLabel(top, text="sfondo", text_color=DIM).pack(side="left", padx=(12, 2))
        self.sw_sfondo = tk.Label(top, width=5, bg="#000000", relief="solid", bd=1)
        self.sw_sfondo.pack(side="left")
        self.sw_sfondo.bind("<Button-1>", lambda e: self._scegli_sfondo())
        self.strip = ctk.CTkScrollableFrame(base, fg_color=CARD, height=118, orientation="horizontal")
        self.strip.pack(fill="x", padx=4, pady=2)
        self._strumento("seleziona")

    # ================================================================================================================ stato / piccoli aiuti
    def _stato(self, testo, colore=DIM):
        self.l_stato.configure(text=testo, text_color=colore)

    def _strumento(self, k):
        self._annulla_provv()
        self.strumento = k
        for n, b in self.bt.items():
            b.configure(fg_color=SEL if n == k else RIGA)
        self.cv[self.lato].configure(cursor="arrow" if k == "seleziona" else "crosshair")
        aiuto = {"seleziona": "Clic su una forma per selezionarla; trascina per spostarla; trascina i quadratini per cambiarne la misura.",
                 "penna": "Trascina per disegnare a mano libera.", "secchiello": "Clic dentro una forma per riempirla; clic nel vuoto per cambiare lo sfondo del livello.",
                 "gomma": "Clic su una forma per cancellarla.", "linea": "Trascina dal primo al secondo punto (poi cambi spessore e coordinate a destra).",
                 "cerchio": "Trascina dal centro: la distanza e' il raggio (poi lo cambi a destra).", "ellisse": "Trascina un riquadro: l'ellisse ci sta dentro.",
                 "rettangolo": "Trascina un riquadro.", "arco": "Trascina dal centro: la distanza e' il raggio; angoli da cambiare a destra.",
                 "poligono": "Clic per ogni vertice; doppio clic o Invio per chiudere; Esc annulla."}
        self._stato(aiuto.get(k, ""))

    def _scegli_colore(self, quale):
        c = colorchooser.askcolor(color=self.colore_cont if quale == "cont" else self.colore_riemp, parent=self)[1]
        if c:
            if quale == "cont":
                self.colore_cont = c
                self.sw_cont.configure(bg=c)
            else:
                self.colore_riemp = c
                self.sw_riemp.configure(bg=c)
                self.nessun_riemp.set(False)

    def _scegli_sfondo(self):
        if not self._modificabile() or not self.liv():
            return
        c = colorchooser.askcolor(color=self.liv().get("sfondo", "#000000"), parent=self)[1]
        if c:
            self._snap()
            self.liv()["sfondo"] = c
            self._ridisegna(tutto=True)

    def _numero_esp(self, campo, var, lo, hi):
        if not self.esp:
            return
        try:
            v = int(float(var.get()))
        except ValueError:
            v = self.esp.get(campo, lo)
        v = max(lo, min(hi, v))
        var.set(str(v))
        if self.esp.get(campo) != v:
            self._snap()
            self.esp[campo] = v

    def _campo_esp(self, campo, valore):
        if self.esp and self.esp.get(campo) != valore:
            self._snap()
            self.esp[campo] = valore

    # ================================================================================================================ espressioni
    def _aggiorna_menu(self):
        nomi = [e["nome"] for e in self.dati["espressioni"]] or ["-"]
        self.menu_esp.configure(values=nomi)
        self.v_esp.set(self.esp["nome"] if self.esp else "-")

    def _scegli_esp(self, nome):
        for i, e in enumerate(self.dati["espressioni"]):
            if e["nome"] == nome:
                self.i_esp = i
                self.idx = {"sx": 0, "dx": 0}
                self.sel = None
                self.undo.clear()
                self.redo.clear()
                self._carica_esp()
                return

    def _nome_libero(self, base):
        nomi = {e["nome"].lower() for e in self.dati["espressioni"]}
        n, nome = 1, base
        while nome.lower() in nomi:
            n += 1
            nome = f"{base} {n}"
        return nome

    def _nuova(self):
        self.dati["espressioni"].append(O.nuova_espressione(self._nome_libero("espressione")))
        self.i_esp = len(self.dati["espressioni"]) - 1
        self.idx = {"sx": 0, "dx": 0}
        self.sel = None
        self.undo.clear()
        self.redo.clear()
        self.sporco = True
        self._carica_esp()
        self._stato("Nuova espressione: disegna il primo livello, poi aggiungi altri livelli per le fasi dell'animazione.", OK)

    def _duplica(self):
        if self.esp:
            e = copy.deepcopy(self.esp)
            e["nome"] = self._nome_libero(e["nome"])
            self.dati["espressioni"].append(e)
            self.i_esp = len(self.dati["espressioni"]) - 1
            self.sporco = True
            self._carica_esp()

    def _elimina_esp(self):
        if self.esp and messagebox.askyesno("Elimina", f"Elimino l'espressione '{self.esp['nome']}'? (non si annulla)", parent=self):
            del self.dati["espressioni"][self.i_esp]
            self.i_esp = (min(self.i_esp, len(self.dati["espressioni"]) - 1) if self.dati["espressioni"] else None)
            self.sporco = True
            if self.i_esp is None:
                self._nuova()
            self.undo.clear()
            self._carica_esp()

    def _rinomina(self):
        if not self.esp:
            return
        nuovo = self.v_nome.get().strip()
        if nuovo == self.esp["nome"]:
            return
        if not O.NOME_OK.match(nuovo):
            self._stato("Nome non valido: 2-40 caratteri, lettere, numeri, spazio, _ - '", BAD)
            self.v_nome.set(self.esp["nome"])
        elif any(e["nome"].lower() == nuovo.lower() for i, e in enumerate(self.dati["espressioni"]) if i != self.i_esp):
            self._stato("Esiste gia' un'espressione con questo nome.", BAD)
            self.v_nome.set(self.esp["nome"])
        else:
            self._snap()
            self.esp["nome"] = nuovo
            self._aggiorna_menu()

    def _carica_esp(self):
        e = self.esp
        self._aggiorna_menu()
        if not e:
            return
        self.v_nome.set(e["nome"])
        self.v_desc.set(e.get("descrizione", ""))
        self.v_fps.set(str(e.get("fps", 15)))
        self.v_rip.set(str(e.get("ripeti", 1)))
        self.v_frasi.set("; ".join(e.get("frasi", [])))
        self.v_spec.set(bool(e.get("specchia")))
        self.var_test = O.valori_variabili(e)
        self._ridisegna(tutto=True)

    def _cambia_specchio(self):
        if self.esp and bool(self.esp.get("specchia")) != self.v_spec.get():
            self._snap()
            self.esp["specchia"] = self.v_spec.get()
            self._ridisegna(tutto=True)

    def _stacca(self):
        if self.esp and self.esp.get("specchia"):
            self._snap()
            self.esp["occhi"]["dx"] = {"livelli": O.livelli_occhio(self.esp, "dx")}
            self.esp["specchia"] = False
            self.v_spec.set(False)
            self._ridisegna(tutto=True)
            self._stato("Occhio destro staccato: ora lo disegni a parte.", OK)

    def _copia_sx_dx(self):
        if self.esp:
            self._snap()
            self.esp["occhi"]["dx"] = {"livelli": [dict(l, forme=[O.specchia_forma(f) for f in l.get("forme", [])]) for l in copy.deepcopy(self.esp["occhi"]["sx"]["livelli"])]}
            self.esp["specchia"] = False
            self.v_spec.set(False)
            self._ridisegna(tutto=True)
            self._stato("Copiato il sinistro sul destro (riflesso).", OK)

    # ================================================================================================================ disegno a schermo
    def _compone(self, lato, forma_extra=None):
        e = self.esp
        L = O.livelli_occhio(e, lato) if e else []
        if not L:
            return Image.new("RGB", (O.LATO, O.LATO), (0, 0, 0))
        i = max(0, min(self.idx[lato], len(L) - 1))
        cur = copy.copy(L[i])
        if forma_extra is not None:
            cur["forme"] = list(cur.get("forme", [])) + [forma_extra]
        v = self.var_test
        bg = Image.new("RGB", (O.LATO, O.LATO), O.colore(cur.get("sfondo"), (0, 0, 0)))
        if self.onion.get() and i > 0 and not self.play:
            ghost = O.disegna_livello(L[i - 1], v, trasparente=True)
            ghost.putalpha(ghost.getchannel("A").point(lambda a: int(a * 0.35)))
            bg.paste(ghost, (0, 0), ghost)
        top = O.disegna_livello(cur, v, trasparente=True)
        bg.paste(top, (0, 0), top)
        return bg

    def _mostra(self, lato, img):
        c = self.cv[lato]
        ft = ImageTk.PhotoImage(O.maschera_tonda(img, (5, 5, 5)).resize((CANV, CANV), Image.LANCZOS))
        self._foto[lato] = ft
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=ft)
        c.create_oval(1, 1, CANV - 1, CANV - 1, outline="#5a4a30", width=2)
        c.create_line(CANV / 2, 0, CANV / 2, CANV, fill="#3a3020", dash=(2, 6))
        c.create_line(0, CANV / 2, CANV, CANV / 2, fill="#3a3020", dash=(2, 6))

    def _ridisegna(self, tutto=False):
        if not self.esp:
            return
        for lato in ("sx", "dx"):
            self.cv[lato].configure(highlightbackground=SEL if lato == self.lato else PANEL)
            self.tit[lato].configure(text=("OCCHIO SINISTRO" if lato == "sx" else "OCCHIO DESTRO" + ("  (specchio del sinistro)" if self.esp.get("specchia") else "")) +
                                     ("   ◀ attivo" if lato == self.lato else ""))
            if not self.play:
                self._mostra(lato, self._compone(lato, self.provv if lato == self.lato else None))
        if not self.play:
            self._maniglie()
        l = self.liv()
        if l is not None:
            self.v_dur.set(str(int(l.get("durata_ms", 300))))
            self.v_interp.set(bool(l.get("interpola")))
            self.sw_sfondo.configure(bg=l.get("sfondo", "#000000"))
        self.l_liv.configure(text=f"LIVELLI · occhio {'SINISTRO' if self.lato == 'sx' else 'DESTRO'} · livello {self.idx[self.lato] + 1} di {len(self.livelli())}")
        if tutto:
            self._striscia()
            self._elenco_forme()
            self._pannello_forma()
            self._pannello_variabili()
        p = O.valida(self.esp)
        self.title(("* " if self.sporco else "") + f"WALL-E · Editor degli occhi · {self.esp['nome']}" + (f"   ⚠ {len(p)} problemi" if p else ""))
        if p and not self.provv:
            self._stato("⚠ " + p[0] + (f"  (+{len(p) - 1})" if len(p) > 1 else ""), WARN)

    def _maniglie(self):
        if self.sel is None or self.play:
            return
        F = self.forme()
        if not (0 <= self.sel < len(F)):
            return
        r = O.risolvi_forma(F[self.sel], self.var_test)
        c = self.cv[self.lato]
        if not r:
            return
        for nome, x, y in maniglie(r):
            c.create_rectangle(x * K - 5, y * K - 5, x * K + 5, y * K + 5, fill="#ffb52e", outline="#000000")
        if r["tipo"] in ("penna",):
            xs, ys = [p[0] for p in r["punti"]], [p[1] for p in r["punti"]]
            if xs:
                c.create_rectangle(min(xs) * K - 4, min(ys) * K - 4, max(xs) * K + 4, max(ys) * K + 4, outline="#ffb52e", dash=(3, 3))

    # ================================================================================================================ mouse
    @staticmethod
    def _pos(e):
        return max(-30.0, min(270.0, e.x / K)), max(-30.0, min(270.0, e.y / K))

    def _premi(self, lato, e):
        if self.play:
            return
        if lato != self.lato:
            self.lato = lato
            self.sel = None
            self._strumento(self.strumento)
            self._ridisegna(tutto=True)
        if not self._modificabile() or not self.liv():
            return
        x, y = self._pos(e)
        t = self.strumento
        if t == "seleziona":
            return self._premi_seleziona(x, y)
        if t == "secchiello":
            return self._secchiello(x, y)
        if t == "gomma":
            return self._gomma(x, y)
        if t == "poligono":
            self.punti_poli.append([round(x, 1), round(y, 1)])
            self._provv_poligono(x, y)
            return
        self.trascina = {"tipo": t, "x0": x, "y0": y, "punti": [[round(x, 1), round(y, 1)]]}

    def _stile(self):
        return {"riempimento": None if self.nessun_riemp.get() else self.colore_riemp, "contorno": self.colore_cont, "spessore": self.spessore}

    def _forma_da_drag(self, t, x0, y0, x1, y1, punti=None):
        st = self._stile()
        if t == "penna":
            return O.nuova_forma("penna", id_=self._nuovo_id("penna"), punti=punti or [[x0, y0]], riempimento=None, contorno=st["contorno"], spessore=st["spessore"])
        if t == "linea":
            return O.nuova_forma("linea", id_=self._nuovo_id("linea"), x1=round(x0, 1), y1=round(y0, 1), x2=round(x1, 1), y2=round(y1, 1), contorno=st["contorno"], spessore=st["spessore"])
        if t in ("cerchio", "arco"):
            r = round(math.hypot(x1 - x0, y1 - y0), 1)
            kw = dict(cx=round(x0, 1), cy=round(y0, 1), r=max(1.0, r), riempimento=st["riempimento"], contorno=st["contorno"], spessore=st["spessore"])
            return O.nuova_forma(t, id_=self._nuovo_id(t), **kw)
        if t == "ellisse":
            return O.nuova_forma("ellisse", id_=self._nuovo_id("ellisse"), cx=round((x0 + x1) / 2, 1), cy=round((y0 + y1) / 2, 1), rx=max(1.0, round(abs(x1 - x0) / 2, 1)),
                                 ry=max(1.0, round(abs(y1 - y0) / 2, 1)), riempimento=st["riempimento"], contorno=st["contorno"], spessore=st["spessore"])
        if t == "rettangolo":
            return O.nuova_forma("rettangolo", id_=self._nuovo_id("rettangolo"), x=round(min(x0, x1), 1), y=round(min(y0, y1), 1), w=max(1.0, round(abs(x1 - x0), 1)),
                                 h=max(1.0, round(abs(y1 - y0), 1)), riempimento=st["riempimento"], contorno=st["contorno"], spessore=st["spessore"])
        return None

    def _nuovo_id(self, tipo):
        usati = {f.get("id") for f in self.forme()}
        n = 1
        while f"{tipo}{n}" in usati:
            n += 1
        return f"{tipo}{n}"

    def _muovi(self, lato, e):
        if self.play or lato != self.lato:
            return
        x, y = self._pos(e)
        if self.trascina:
            d = self.trascina
            if d["tipo"] == "sposta":
                self._trascina_sposta(x, y)
                return
            if d["tipo"] == "maniglia":
                self._trascina_maniglia(x, y)
                return
            if d["tipo"] == "penna":
                u = d["punti"][-1]
                if math.hypot(x - u[0], y - u[1]) >= 2.5:
                    d["punti"].append([round(x, 1), round(y, 1)])
                self.provv = self._forma_da_drag("penna", d["x0"], d["y0"], x, y, list(d["punti"]))
            else:
                self.provv = self._forma_da_drag(d["tipo"], d["x0"], d["y0"], x, y)
            self._mostra(self.lato, self._compone(self.lato, self.provv))
        elif self.strumento == "poligono" and self.punti_poli:
            self._provv_poligono(x, y)

    def _passa(self, lato, e):
        if lato == self.lato and self.strumento == "poligono" and self.punti_poli and not self.play:
            self._provv_poligono(*self._pos(e))

    def _rilascia(self, lato, e):
        d, self.trascina = self.trascina, None
        if self.play or not d or lato != self.lato:
            return
        if d["tipo"] in ("sposta", "maniglia"):
            self._ridisegna(tutto=True)
            return
        x, y = self._pos(e)
        f = self._forma_da_drag(d["tipo"], d["x0"], d["y0"], x, y, list(d.get("punti", [])))
        self.provv = None
        if f is None:
            return self._ridisegna()
        if f["tipo"] == "penna":
            if len(f["punti"]) < 2:
                return self._ridisegna()
            f["punti"] = _semplifica([tuple(p) for p in f["punti"]])
            f["punti"] = [[round(p[0], 1), round(p[1], 1)] for p in f["punti"]]
        elif d["tipo"] not in ("cerchio", "arco") and math.hypot(x - d["x0"], y - d["y0"]) < 2:
            return self._ridisegna()
        elif d["tipo"] in ("cerchio", "arco") and f["r"] < 2:
            return self._ridisegna()
        self._aggiungi_forma(f)

    def _aggiungi_forma(self, f):
        self._snap()
        self.forme().append(f)
        self.sel = len(self.forme()) - 1
        self._ridisegna(tutto=True)

    def _provv_poligono(self, x, y):
        pts = self.punti_poli + [[round(x, 1), round(y, 1)]]
        st = self._stile()
        self.provv = O.nuova_forma("poligono", id_="provvisoria", punti=pts, riempimento=None, contorno=st["contorno"], spessore=max(1, min(st["spessore"], 6)))
        self._mostra(self.lato, self._compone(self.lato, self.provv))

    def _doppio(self, lato, e):
        if self.strumento == "poligono" and self.punti_poli and lato == self.lato:
            if len(self.punti_poli) > 1:
                self.punti_poli.pop()                      # il doppio clic ha aggiunto lo stesso punto due volte
            self._chiudi_poligono()

    def _chiudi_poligono(self):
        if self.strumento != "poligono" or len(self.punti_poli) < 3 or not self._modificabile():
            return
        st = self._stile()
        f = O.nuova_forma("poligono", id_=self._nuovo_id("poligono"), punti=self.punti_poli, riempimento=st["riempimento"], contorno=st["contorno"], spessore=st["spessore"])
        self.punti_poli, self.provv = [], None
        self._aggiungi_forma(f)

    def _annulla_provv(self):
        self.punti_poli, self.provv, self.trascina = [], None, None
        if self.esp and not self.play:
            self._ridisegna()

    # ---- seleziona / sposta / maniglie
    def _risolte(self):
        return [O.risolvi_forma(f, self.var_test) for f in self.forme()]

    def _premi_seleziona(self, x, y):
        F = self.forme()
        if self.sel is not None and 0 <= self.sel < len(F):
            r = O.risolvi_forma(F[self.sel], self.var_test)
            for nome, mx, my in (maniglie(r) if r else []):
                if abs(mx - x) <= 6 and abs(my - y) <= 6:
                    self._snap()
                    if nome == "c":                                   # la maniglia del centro sposta tutta la forma (e conserva le formule)
                        self.trascina = {"tipo": "sposta", "x": x, "y": y}
                    else:
                        self.trascina = {"tipo": "maniglia", "nome": nome}
                    return
        for i in range(len(F) - 1, -1, -1):
            r = O.risolvi_forma(F[i], self.var_test)
            if r and tocca(r, x, y):
                self.sel = i
                self._snap()
                self.trascina = {"tipo": "sposta", "x": x, "y": y}
                self._ridisegna(tutto=True)
                return
        self.sel = None
        self._ridisegna(tutto=True)

    @staticmethod
    def _sposta_val(v, delta):
        """Sposta una quota di `delta`: un numero si somma; una formula diventa '(formula) + delta' (e se lo era gia', si aggiorna il numero)."""
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return round(v + delta, 1)
        s = str(v)
        import re
        m = re.fullmatch(r"\((.*)\) \+ (-?\d+(?:\.\d+)?)", s)
        if m:
            return f"({m.group(1)}) + {round(float(m.group(2)) + delta, 1)}"
        return f"({s}) + {round(delta, 1)}"

    def _trascina_sposta(self, x, y):
        d = self.trascina
        dx, dy = x - d["x"], y - d["y"]
        d["x"], d["y"] = x, y
        f = self.forme()[self.sel]
        for kx, ky in (("cx", "cy"), ("x", "y"), ("x1", "y1"), ("x2", "y2")):
            if kx in f:
                f[kx] = self._sposta_val(f[kx], dx)
                f[ky] = self._sposta_val(f[ky], dy)
        if "punti" in f:
            f["punti"] = [[self._sposta_val(p[0], dx), self._sposta_val(p[1], dy)] for p in f["punti"]]
        self.sporco = True
        self._mostra(self.lato, self._compone(self.lato))
        self._maniglie()

    def _trascina_maniglia(self, x, y):
        f = self.forme()[self.sel]
        r = O.risolvi_forma(f, self.var_test)
        n = self.trascina["nome"]
        R = lambda v: round(v, 1)   # noqa: E731
        if r["tipo"] == "cerchio":
            if n == "c":
                f["cx"], f["cy"] = R(x), R(y)
            else:
                f["r"] = max(1.0, R(math.hypot(x - r["cx"], y - r["cy"])))
        elif r["tipo"] == "ellisse":
            if n == "c":
                f["cx"], f["cy"] = R(x), R(y)
            elif n == "rx":
                f["rx"] = max(1.0, R(abs(x - r["cx"])))
            else:
                f["ry"] = max(1.0, R(abs(y - r["cy"])))
        elif r["tipo"] == "rettangolo":
            if n == "p0":
                x2, y2 = r["x"] + r["w"], r["y"] + r["h"]
                f["x"], f["y"], f["w"], f["h"] = R(min(x, x2 - 1)), R(min(y, y2 - 1)), R(max(1.0, x2 - x)), R(max(1.0, y2 - y))
            else:
                f["w"], f["h"] = R(max(1.0, x - r["x"])), R(max(1.0, y - r["y"]))
        elif r["tipo"] == "linea":
            kx, ky = ("x1", "y1") if n == "p1" else ("x2", "y2")
            f[kx], f[ky] = R(x), R(y)
        elif r["tipo"] == "arco":
            if n == "c":
                f["cx"], f["cy"] = R(x), R(y)
            else:
                f["a0" if n == "a0" else "a1"] = R(math.degrees(math.atan2(y - r["cy"], x - r["cx"])) % 360)
        elif r["tipo"] == "poligono" and n.startswith("v"):
            i = int(n[1:])
            if 0 <= i < len(f["punti"]):
                f["punti"][i] = [R(x), R(y)]
        self.sporco = True
        self._mostra(self.lato, self._compone(self.lato))
        self._maniglie()

    def _secchiello(self, x, y):
        F = self.forme()
        for i in range(len(F) - 1, -1, -1):
            r = O.risolvi_forma(F[i], self.var_test)
            if r and tocca(r, x, y):
                self._snap()
                if F[i]["tipo"] in ("linea", "penna"):
                    F[i]["contorno"] = self.colore_riemp if not self.nessun_riemp.get() else self.colore_cont
                else:
                    F[i]["riempimento"] = None if self.nessun_riemp.get() else self.colore_riemp
                self.sel = i
                return self._ridisegna(tutto=True)
        self._snap()
        self.liv()["sfondo"] = self.colore_riemp
        self._ridisegna(tutto=True)

    def _gomma(self, x, y):
        F = self.forme()
        for i in range(len(F) - 1, -1, -1):
            r = O.risolvi_forma(F[i], self.var_test)
            if r and tocca(r, x, y):
                self._snap()
                del F[i]
                self.sel = None
                return self._ridisegna(tutto=True)

    # ================================================================================================================ elenco forme e quote
    def _elenco_forme(self):
        for w in self.lista_forme.winfo_children():
            w.destroy()
        F = self.forme()
        for i in range(len(F) - 1, -1, -1):
            f = F[i]
            r = ctk.CTkFrame(self.lista_forme, fg_color=SEL if i == self.sel else RIGA)
            r.pack(fill="x", padx=1, pady=1)
            vis = f.get("visibile", True)
            ctk.CTkButton(r, text="👁" if vis is not False else "–", width=26, height=22, fg_color="transparent", hover_color="#443826",
                          command=lambda i=i: self._visibile(i)).pack(side="left")
            ctk.CTkButton(r, text=f"{f.get('id') or f['tipo']}  ·  {f['tipo']}", anchor="w", height=22, fg_color="transparent", hover_color="#443826", text_color=FG,
                          command=lambda i=i: self._seleziona_forma(i)).pack(side="left", fill="x", expand=True)
        if not F:
            ctk.CTkLabel(self.lista_forme, text="(nessuna forma: scegli uno strumento e disegna)", text_color=DIM).pack(pady=6)

    def _seleziona_forma(self, i):
        self.sel = i
        self._ridisegna(tutto=True)

    def _visibile(self, i):
        if not self._modificabile():
            return
        f = self.forme()[i]
        self._snap()
        f["visibile"] = False if f.get("visibile", True) is not False else True
        self._ridisegna(tutto=True)

    def _ordina(self, d):
        F = self.forme()
        if self.sel is None or not self._modificabile():
            return
        j = self.sel + d
        if 0 <= j < len(F):
            self._snap()
            F[self.sel], F[j] = F[j], F[self.sel]
            self.sel = j
            self._ridisegna(tutto=True)

    def _duplica_forma(self):
        F = self.forme()
        if self.sel is None or not self._modificabile():
            return
        f = copy.deepcopy(F[self.sel])
        f["id"] = self._nuovo_id(f["tipo"])
        self._aggiungi_forma(f)

    def _elimina_forma(self):
        F = self.forme()
        if self.sel is not None and 0 <= self.sel < len(F) and self._modificabile() and not isinstance(self.focus_get(), tk.Entry):
            self._snap()
            del F[self.sel]
            self.sel = None
            self._ridisegna(tutto=True)

    def _pannello_forma(self):
        for w in self.pannello.winfo_children():
            w.destroy()
        F = self.forme()
        if self.sel is None or not (0 <= self.sel < len(F)):
            ctk.CTkLabel(self.pannello, text="Seleziona una forma (strumento 'Seleziona')\nper cambiarne le quote.", text_color=DIM, justify="left").pack(pady=10, padx=6)
            return
        f = F[self.sel]
        self._riga_testo("nome (id)", f.get("id", ""), lambda v: self._set_id(f, v), formula=False)
        ctk.CTkLabel(self.pannello, text=f"tipo: {f['tipo']}   ·   numeri o formule con le variabili", text_color=DIM, anchor="w", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=6)
        for k in O.PARAMETRI[f["tipo"]]:
            self._riga_testo(NOMI_PARAM.get(k, k), f.get(k, O.PARAMETRI[f["tipo"]][k]), lambda v, k=k: self._set_param(f, k, v))
        if f["tipo"] in ("poligono", "penna"):
            ctk.CTkLabel(self.pannello, text=f"{len(f.get('punti', []))} punti (trascina per spostare la forma)", text_color=DIM, anchor="w").pack(anchor="w", padx=6)
        self._riga_testo("spessore", f.get("spessore", 0), lambda v: self._set_param(f, "spessore", v))
        vis = f.get("visibile", True)
        self._riga_testo("visibile (vero/falso o formula)", "vero" if vis is True else ("falso" if vis is False else vis), lambda v: self._set_visibile(f, v))
        for k, nome in (("contorno", "colore contorno"), ("riempimento", "colore riempimento")):
            r = ctk.CTkFrame(self.pannello, fg_color=CARD)
            r.pack(fill="x", padx=4, pady=1)
            ctk.CTkLabel(r, text=nome, width=120, anchor="w", text_color=DIM).pack(side="left")
            sw = tk.Label(r, width=6, bg=f.get(k) or "#222222", relief="solid", bd=1)
            sw.pack(side="left", padx=2)
            sw.bind("<Button-1>", lambda e, k=k: self._colore_forma(f, k))
            ctk.CTkButton(r, text="nessuno", width=60, height=22, fg_color="#3a2f20", hover_color="#54432c", command=lambda k=k: self._colore_forma(f, k, vuoto=True)).pack(side="left", padx=2)

    def _riga_testo(self, nome, valore, cb, formula=True):
        r = ctk.CTkFrame(self.pannello, fg_color=CARD)
        r.pack(fill="x", padx=4, pady=1)
        ctk.CTkLabel(r, text=nome, width=120, anchor="w", text_color=DIM).pack(side="left")
        v = tk.StringVar(value=str(valore))
        e = ctk.CTkEntry(r, textvariable=v, width=150, height=24, fg_color=PANEL2, text_color=FG)
        e.pack(side="left", padx=2)
        e.bind("<Return>", lambda _e: cb(v.get()))
        e.bind("<FocusOut>", lambda _e: cb(v.get()))
        return e

    def _set_id(self, f, v):
        v = v.strip()
        if v == f.get("id") or not self._modificabile():
            return
        if not O.ID_OK.match(v) or any(g is not f and g.get("id") == v for g in self.forme()):
            self._stato("Nome della forma non valido o gia' usato in questo livello (lettere, numeri, _; non inizia con un numero).", BAD)
            return
        self._snap()
        f["id"] = v
        self._ridisegna(tutto=True)

    def _valore(self, testo):
        t = testo.strip()
        try:
            return float(t) if ("." in t or "e" in t.lower()) and t.replace(".", "", 1).lstrip("-").replace("e", "", 1).replace("-", "", 1).isdigit() else int(t)
        except ValueError:
            return t

    def _set_param(self, f, k, testo):
        if not self._modificabile():
            return
        v = self._valore(testo)
        if v == f.get(k):
            return
        if isinstance(v, str):
            try:
                mancanti = O.variabili_usate(v) - set(self.esp.get("variabili", {})) - {"pi", "vero", "falso"}
                if mancanti:
                    self._stato(f"Variabile non definita: {sorted(mancanti)}. Aggiungila nel riquadro VARIABILI.", BAD)
                    return
                O.valuta(v, self.var_test)
            except O.FormulaErrore as ex:
                self._stato(str(ex), BAD)
                return
        self._snap()
        f[k] = v
        self._ridisegna(tutto=True)

    def _set_visibile(self, f, testo):
        t = testo.strip()
        if t.lower() in ("true", "vero", "si", "1", ""):
            v = True
        elif t.lower() in ("false", "falso", "no", "0"):
            v = False
        else:
            v = t
        if v == f.get("visibile", True) or not self._modificabile():
            return
        if isinstance(v, str):
            try:
                if O.variabili_usate(v) - set(self.esp.get("variabili", {})) - {"pi", "vero", "falso"}:
                    self._stato("Variabile non definita nella condizione.", BAD)
                    return
            except O.FormulaErrore as ex:
                self._stato(str(ex), BAD)
                return
        self._snap()
        f["visibile"] = v
        self._ridisegna(tutto=True)

    def _colore_forma(self, f, k, vuoto=False):
        if not self._modificabile():
            return
        if vuoto:
            c = None
        else:
            c = colorchooser.askcolor(color=f.get(k) or "#ffffff", parent=self)[1]
            if not c:
                return
        self._snap()
        f[k] = c
        self._ridisegna(tutto=True)

    # ================================================================================================================ variabili
    def _aggiungi_variabile(self):
        if not self.esp or not self._modificabile():
            return
        nome = simpledialog.askstring("Variabile", "Nome della variabile (lettere, numeri, _): es. sguardo, apertura, raggio_base", parent=self)
        if not nome:
            return
        nome = nome.strip()
        if not O.ID_OK.match(nome) or nome in O._FUNZ or nome in ("pi", "vero", "falso") or nome in self.esp.get("variabili", {}):
            self._stato("Nome di variabile non valido o gia' usato.", BAD)
            return
        if len(self.esp.get("variabili", {})) >= O.LIM["varie"]:
            self._stato(f"Al massimo {O.LIM['varie']} variabili.", BAD)
            return
        self._snap()
        self.esp.setdefault("variabili", {})[nome] = {"min": -1, "max": 1, "default": 0, "descr": ""}
        self.var_test = O.valori_variabili(self.esp, self.var_test)
        self._pannello_variabili()

    def _pannello_variabili(self):
        for w in self.pannello_var.winfo_children():
            w.destroy()
        e = self.esp
        vs = (e or {}).get("variabili", {})
        if not vs:
            ctk.CTkLabel(self.pannello_var, text="Nessuna variabile. Servono per far cambiare un disegno\n(es. 'sguardo' sposta la pupilla): scrivila nelle quote,\nper esempio  120 + sguardo * 30.", text_color=DIM, justify="left",
                         font=ctk.CTkFont(size=11)).pack(pady=6, padx=6)
        for nome, d in vs.items():
            r = ctk.CTkFrame(self.pannello_var, fg_color=RIGA)
            r.pack(fill="x", padx=2, pady=2)
            top = ctk.CTkFrame(r, fg_color=RIGA)
            top.pack(fill="x")
            ctk.CTkLabel(top, text=nome, text_color=ACC, width=90, anchor="w").pack(side="left", padx=4)
            val = ctk.CTkLabel(top, text=f"{self.var_test.get(nome, d.get('default', 0)):.2f}", text_color=FG, width=44)
            val.pack(side="left")
            for campo in ("min", "max", "default"):
                v = tk.StringVar(value=str(d.get(campo, 0)))
                en = ctk.CTkEntry(top, textvariable=v, width=44, height=22, fg_color=PANEL2, text_color=FG)
                en.pack(side="left", padx=1)
                en.bind("<Return>", lambda _e, n=nome, c=campo, v=v: self._campo_var(n, c, v))
                en.bind("<FocusOut>", lambda _e, n=nome, c=campo, v=v: self._campo_var(n, c, v))
            ctk.CTkButton(top, text="×", width=22, height=22, fg_color="#7a2a22", hover_color="#a8372c", command=lambda n=nome: self._togli_variabile(n)).pack(side="right", padx=2)
            lo, hi = float(d.get("min", -1)), float(d.get("max", 1))
            sl = ctk.CTkSlider(r, from_=min(lo, hi), to=max(lo, hi) if hi != lo else lo + 1, height=14, button_color=SEL, progress_color=SEL,
                               command=lambda x, n=nome, lab=val: self._prova_var(n, x, lab))
            sl.set(self.var_test.get(nome, d.get("default", 0)))
            sl.pack(fill="x", padx=6, pady=(0, 3))

    def _prova_var(self, nome, x, lab):
        self.var_test[nome] = float(x)
        lab.configure(text=f"{float(x):.2f}")
        if not self.play:
            for lato in ("sx", "dx"):
                self._mostra(lato, self._compone(lato))
            self._maniglie()

    def _campo_var(self, nome, campo, var):
        d = self.esp.get("variabili", {}).get(nome)
        if d is None or not self._modificabile():
            return
        try:
            v = float(var.get().replace(",", "."))
        except ValueError:
            var.set(str(d.get(campo, 0)))
            return
        if d.get(campo) != v:
            self._snap()
            d[campo] = v
            self.var_test = O.valori_variabili(self.esp, self.var_test)
            self._ridisegna(tutto=True)

    def _togli_variabile(self, nome):
        if not self._modificabile():
            return
        self._snap()
        self.esp["variabili"].pop(nome, None)
        self.var_test.pop(nome, None)
        self._ridisegna(tutto=True)

    # ================================================================================================================ livelli
    def _striscia(self):
        for w in self.strip.winfo_children():
            w.destroy()
        self._thumbs = []
        L = self.livelli()
        for i, l in enumerate(L):
            cella = ctk.CTkFrame(self.strip, fg_color=SEL if i == self.idx[self.lato] else RIGA)
            cella.pack(side="left", padx=3, pady=2)
            img = O.maschera_tonda(O.disegna_livello(l, self.var_test, lato=84, ss=1), (5, 5, 5))
            ft = ImageTk.PhotoImage(img)
            self._thumbs.append(ft)
            lb = tk.Label(cella, image=ft, bg=SEL if i == self.idx[self.lato] else RIGA, bd=0)
            lb.pack(padx=3, pady=(3, 0))
            lb.bind("<Button-1>", lambda e, i=i: self._vai(i))
            t = ctk.CTkLabel(cella, text=f"{i + 1} · {int(l.get('durata_ms', 300))} ms" + (" ⇢" if l.get("interpola") else ""), text_color=FG, font=ctk.CTkFont(size=11))
            t.pack(pady=(0, 2))
            t.bind("<Button-1>", lambda e, i=i: self._vai(i))

    def _vai(self, i):
        L = self.livelli()
        if 0 <= i < len(L):
            self.idx[self.lato] = i
            self.sel = None
            self._annulla_provv()
            self._ridisegna(tutto=True)

    def _vai_livello(self, d):
        self._vai(self.idx[self.lato] + d)

    def _nuovo_livello(self, copia):
        if not self._modificabile() or not self.esp:
            return
        L = self.esp["occhi"][self.lato]["livelli"]
        if len(L) >= O.LIM["livelli"]:
            self._stato(f"Al massimo {O.LIM['livelli']} livelli.", WARN)
            return
        self._snap()
        base = L[self.idx[self.lato]]
        nuovo = copy.deepcopy(base) if copia else {"nome": "", "durata_ms": base.get("durata_ms", 300), "sfondo": base.get("sfondo", "#000000"), "interpola": False, "forme": []}
        nuovo["nome"] = str(len(L) + 1)
        base["interpola"] = base.get("interpola", False) or copia          # una copia serve di solito a trasformare le stesse forme
        L.insert(self.idx[self.lato] + 1, nuovo)
        self.idx[self.lato] += 1
        self.sel = None
        self._ridisegna(tutto=True)
        self._stato("Nuovo livello: quello di prima si vede in trasparenza sotto il tuo disegno." if not copia else
                    "Copia del livello: cambia le forme (stesso nome = si trasformano con continuita' se 'interpola' e' acceso).", OK)

    def _duplica_livello(self):
        self._nuovo_livello(True)

    def _elimina_livello(self):
        if not self._modificabile() or not self.esp:
            return
        L = self.esp["occhi"][self.lato]["livelli"]
        if len(L) <= 1:
            self._stato("Serve almeno un livello.", WARN)
            return
        self._snap()
        del L[self.idx[self.lato]]
        self.idx[self.lato] = max(0, self.idx[self.lato] - 1)
        self.sel = None
        self._ridisegna(tutto=True)

    def _sposta_livello(self, d):
        if not self._modificabile() or not self.esp:
            return
        L = self.esp["occhi"][self.lato]["livelli"]
        i, j = self.idx[self.lato], self.idx[self.lato] + d
        if 0 <= j < len(L):
            self._snap()
            L[i], L[j] = L[j], L[i]
            self.idx[self.lato] = j
            self._ridisegna(tutto=True)

    def _durata(self):
        l = self.liv()
        if l is None or not self._modificabile():
            return
        try:
            v = max(O.LIM["durata_min"], min(O.LIM["durata_max"], int(float(self.v_dur.get()))))
        except ValueError:
            v = int(l.get("durata_ms", 300))
        self.v_dur.set(str(v))
        if l.get("durata_ms") != v:
            self._snap()
            l["durata_ms"] = v
            self._striscia()

    def _cambia_interp(self):
        l = self.liv()
        if l is not None and self._modificabile() and bool(l.get("interpola")) != self.v_interp.get():
            self._snap()
            l["interpola"] = self.v_interp.get()
            self._striscia()

    # ================================================================================================================ riproduzione
    def _riproduci(self):
        if self.play:
            return self._ferma()
        if not self.esp:
            return
        p = O.valida(self.esp)
        if p:
            self._stato("Non si puo' riprodurre: " + p[0], BAD)
            return
        self.play = {"t0": time.monotonic(), "an": {l: O.Animatore(self.esp, l, self.var_test, ss=1, lato_px=O.LATO) for l in ("sx", "dx")}}
        self.b_play.configure(text="■ Ferma", fg_color="#7a2a22", hover_color="#a8372c")
        self._tick()

    def _tick(self):
        if not self.play:
            return
        t = (time.monotonic() - self.play["t0"]) * 1000
        for lato, an in self.play["an"].items():
            self._mostra(lato, an.immagine(t))
        fine = all(an.finita(t) for an in self.play["an"].values())
        if fine and t > max(an.totale for an in self.play["an"].values()) * max(1, int(self.esp.get("ripeti", 1))) + 400:
            return self._ferma()
        self.after(int(1000 / max(1, int(self.esp.get("fps", 15)))), self._tick)

    def _ferma(self):
        self.play = None
        self.b_play.configure(text="▶ Riproduci", fg_color="#2f6b2f", hover_color="#3f8f3f")
        self._ridisegna(tutto=True)

    # ================================================================================================================ file e robot
    def _salva(self, silenzioso=False):
        problemi = [(e["nome"], p) for e in self.dati["espressioni"] for p in O.valida(e)]
        try:
            O.salva(self.dati, self.path)
        except OSError as ex:
            self._stato(f"Salvataggio non riuscito: {ex}", BAD)
            return False
        self.sporco = False
        self._ridisegna()                                   # prima il disegno (aggiorna anche il titolo), poi il messaggio: resta quello che leggi
        if problemi:
            self._stato(f"Salvato, ma '{problemi[0][0]}' ha dei problemi e il robot non la usera': {problemi[0][1]}", WARN)
        elif not silenzioso:
            self._stato(f"Salvato in {O.CONFIG if not self.path else self.path}: {len(self.dati['espressioni'])} espressioni.", OK)
        return True

    def _invia(self):
        if not self._salva(silenzioso=True):
            return
        buone = {"versione": 1, "espressioni": [e for e in self.dati["espressioni"] if not O.valida(e)]}
        app = self.app
        robot = getattr(app, "robot", None) if app else None
        if app is not None and getattr(app, "cat", None) is not None:
            O.aggiungi_al_catalogo(app.cat.setdefault("occhi", {}), buone)
        if robot is None:
            self._stato("Salvato sul PC (l'assistente le legge da solo). Il robot non e' collegato: invia di nuovo quando lo e'.", WARN)
            return

        def manda():
            ok, err = robot.send_cmd("occhi_sync", dati=buone)
            self.after(0, lambda: self._stato(f"Inviate al robot {len(buone['espressioni'])} espressioni." if ok else f"Il robot non le ha accettate: {err}", OK if ok else BAD))
        import threading
        threading.Thread(target=manda, daemon=True).start()
        self._stato("Invio al robot...", DIM)

    def _chiudi(self):
        if self.sporco:
            r = messagebox.askyesnocancel("Occhi", "Ci sono modifiche non salvate. Salvo prima di chiudere?", parent=self)
            if r is None:
                return
            if r and not self._salva():
                return
        self._ferma_se()
        self.destroy()

    def _ferma_se(self):
        self.play = None


class OcchiTab(ctk.CTkFrame):
    """Scheda 'Occhi' dell'app: elenco delle espressioni e il pulsante che apre l'editor in una finestra grande."""

    def __init__(self, parent, app):
        super().__init__(parent, fg_color=PANEL)
        self.app, self.ed = app, None
        ctk.CTkLabel(self, text="OCCHI", text_color=ACC, font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10, 0))
        ctk.CTkLabel(self, text="Disegna le espressioni dei due display rotondi, ognuno con le sue fasi (livelli), forme quotate e variabili. "
                                "Le espressioni salvate diventano occhi che l'IA e i comandi a voce possono usare per nome.", text_color=DIM, wraplength=620, justify="left",
                     font=ctk.CTkFont(size=12)).pack(anchor="w", padx=10, pady=4)
        ctk.CTkButton(self, text="✎ Apri l'editor degli occhi", height=40, command=self.apri, fg_color=SEL, hover_color="#8a5f22",
                      font=ctk.CTkFont(size=15, weight="bold")).pack(fill="x", padx=10, pady=8)
        self.l = ctk.CTkLabel(self, text="", text_color=FG, justify="left", anchor="w")
        self.l.pack(fill="x", padx=10)
        self.lista = ctk.CTkScrollableFrame(self, fg_color=CARD)
        self.lista.pack(fill="both", expand=True, padx=10, pady=8)
        ctk.CTkButton(self, text="Aggiorna elenco", width=130, command=self.ricarica, fg_color="#3a2f20", hover_color="#54432c").pack(anchor="e", padx=10, pady=(0, 8))
        self.ricarica()

    def apri(self):
        if self.ed is not None and self.ed.winfo_exists():
            self.ed.lift()
            self.ed.focus_force()
            return
        self.ed = OcchiEditor(self.winfo_toplevel(), self.app)
        self.ed.bind("<Destroy>", lambda e: self.after(300, self.ricarica) if e.widget is self.ed else None)

    def ricarica(self):
        for w in self.lista.winfo_children():
            w.destroy()
        dati = O.carica()
        es = dati["espressioni"]
        self.l.configure(text=f"{len(es)} espressioni disegnate · file {O.CONFIG}")
        for e in es:
            p = O.valida(e)
            n = max(len(O.livelli_occhio(e, "sx")), len(O.livelli_occhio(e, "dx")))
            ctk.CTkLabel(self.lista, text=f"{e['nome']}   ·   {n} livelli" + (f"   ·   ⚠ {p[0]}" if p else "") + (f"\n     {e['descrizione']}" if e.get("descrizione") else ""),
                         text_color=WARN if p else FG, anchor="w", justify="left").pack(fill="x", padx=6, pady=2)
        if not es:
            ctk.CTkLabel(self.lista, text="Nessuna espressione ancora. Apri l'editor e premi 'Nuova'.", text_color=DIM).pack(pady=14)


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    root = ctk.CTk()
    root.withdraw()
    ed = OcchiEditor(root)
    ed.bind("<Destroy>", lambda e: root.after(100, root.destroy) if e.widget is ed else None)
    root.mainloop()
