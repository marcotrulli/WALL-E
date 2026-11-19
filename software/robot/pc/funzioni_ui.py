"""Scheda "Funzioni" dell'app: tutto quello che il robot capisce a parole (senza LLM), con cosa fa ognuna.

  - a sinistra l'elenco per GRUPPI (con ricerca e filtro); a destra la funzione scelta: cosa fa, frasi d'esempio e priorita';
  - cliccando una frase d'esempio (o scrivendone una in alto) si vede cosa FAREBBE il robot, passo per passo e con i tempi:
    e' una SIMULAZIONE, non muove niente. Il pulsante "Esegui sul robot" la manda davvero (con conferma se muove i cingoli).
Funziona anche senza robot collegato (usa il catalogo di config/robot.json). Le funzioni stanno in pc/funzioni.py e
pc/funzioni_extra.py: per aggiungerne una basta un blocco @funzione, e qui compare da sola.
"""
import json
import os
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

from pc import funzioni as F

BG, PANEL, PANEL2, FG, DIM = "#14110d", "#1e1a15", "#2a241c", "#efe4cf", "#9a8c76"
OK, BAD, WARN, ACC = "#7fdc4a", "#ff5a4a", "#ffc93d", "#ffb52e"
CARD, RIGA = "#241f18", "#2f281f"
CFG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "robot.json")
NOMI_GRUPPO = {"animazioni": "Animazioni (create nell'app)", "cingoli": "Cingoli per nome", "motori": "Motori per nome", "movimento": "Movimento",
               "percorsi": "Percorsi e figure", "posizioni": "Posizioni", "gesti": "Gesti e braccia", "espressioni": "Espressioni",
               "suoni": "Suoni", "braccia": "Braccia (a parole)", "testa": "Testa (a parole)", "sguardo": "Occhi e sguardo",
               "emozioni": "Emozioni e versi", "informazioni": "Informazioni sul display", "controllo": "Controllo", "memoria": "Memoria e persone"}
ORDINE = ["movimento", "percorsi", "cingoli", "motori", "testa", "braccia", "gesti", "sguardo", "espressioni", "emozioni", "suoni", "posizioni",
          "animazioni", "memoria", "informazioni", "controllo"]


def _catalogo_locale():
    """Catalogo del robot letto da config/robot.json (serve quando il robot non e' collegato)."""
    c = json.load(open(CFG, encoding="utf-8"))
    return {"motori": {k: {"parte": m["parte"], "giunto": m["giunto"], "min": m["min"], "max": m["max"], "riposo": m.get("riposo")}
                       for k, m in c["motori"].items() if not k.startswith("cingolo_")},
            "comportamenti": {k: v.get("descrizione", "") for k, v in c["comportamenti"].items()},
            "durate_ms": {k: sum(int(f.get("durata_ms", 0)) for f in v.get("fotogrammi", [])) for k, v in c["comportamenti"].items()},
            "occhi": c["occhi"], "cingoli": sorted(k for k in c["motori"] if k.startswith("cingolo_")),
            "emozioni": {"Felice": ["-"], "Triste": ["-"], "Curioso": ["-"], "Spaventato": ["-"], "Arrabbiato": ["-"],
                         "Innamorato": ["-"], "Pensieroso": ["-"], "Stupito": ["-"]}}


def _passi(a):
    """Tutti i passi (appiattiti) di un'azione."""
    if "sequenza" in a:
        for y in a["sequenza"]:
            yield from _passi(y)
    else:
        yield a


def _muove_cingoli(a):
    return any(("cingolo" in p) or ("cingoli" in p) or ("gira" in p) for p in _passi(a))


def _muove_corpo(a):
    return any(k in p for p in _passi(a) for k in ("pose", "comportamento"))


class FunzioniTab(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=PANEL)
        self.app = app
        self.voci = []                 # catalogo corrente
        self.sel = None                # funzione scelta (dict del catalogo)
        self.bottoni = {}
        self._costruisci()
        self.ricarica()
        self.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ dati
    @property
    def cat(self):
        return getattr(self.app, "cat", None) or self._locale()

    def _locale(self):
        if not hasattr(self, "_cat_locale"):
            try:
                self._cat_locale = _catalogo_locale()
            except Exception:
                self._cat_locale = {"motori": {}, "comportamenti": {}, "cingoli": [], "emozioni": {}}
        return self._cat_locale

    @property
    def tel(self):
        r = getattr(self.app, "robot", None)
        return getattr(r, "tel", None) if r else None

    def ricarica(self):
        """Rilegge il registro (e le frasi delle animazioni, che cambiano quando le modifichi nella scheda Animazioni)."""
        self.voci = F.catalogo()
        for v in self.voci:
            if v["nome"] == "animazione_vocale":
                try:
                    from pc import animazioni as A
                    frasi = [f for f, _ in A.frasi_vocali()]
                    v["esempi"] = frasi[:30] or ["(nessuna animazione con frasi: creane una nella scheda Animazioni)"]
                    v["descrizione"] = ("Ogni animazione a fasi che crei nella scheda Animazioni si chiama a voce con le sue frasi. "
                                        "Ha la priorita' piu' alta: se la frase e' di un'animazione, parte quella.")
                except Exception:
                    pass
        self._ridisegna_lista()
        if self.sel:
            self._scegli(next((v for v in self.voci if v["nome"] == self.sel["nome"]), None))
        n_extra = sum(1 for v in self.voci)
        self.l_conta.configure(text=f"{n_extra} funzioni")

    # ------------------------------------------------------------------ costruzione
    def _costruisci(self):
        alto = ctk.CTkFrame(self, fg_color=PANEL)
        alto.pack(fill="x", padx=8, pady=(8, 2))
        ctk.CTkLabel(alto, text="FUNZIONI VOCALI", text_color=ACC, font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.l_conta = ctk.CTkLabel(alto, text="", text_color=DIM)
        self.l_conta.pack(side="left", padx=10)
        ctk.CTkButton(alto, text="Aggiorna", width=80, command=self.ricarica, fg_color="#3a2f20", hover_color="#54432c").pack(side="right")
        ctk.CTkLabel(self, text="Quello che il robot capisce a parole senza passare dall'IA. Scegli una funzione, oppure scrivi una frase in "
                                "basso per vedere cosa FAREBBE (simulazione: non muove niente).", text_color=DIM, wraplength=760, justify="left",
                     font=ctk.CTkFont(size=12)).pack(fill="x", padx=10, pady=(0, 4))

        corpo = ctk.CTkFrame(self, fg_color=PANEL)
        corpo.pack(fill="both", expand=True, padx=6, pady=2)
        corpo.grid_columnconfigure(0, weight=2, uniform="f")
        corpo.grid_columnconfigure(1, weight=3, uniform="f")
        corpo.grid_rowconfigure(0, weight=1)

        # ---- sinistra: ricerca + elenco
        sx = ctk.CTkFrame(corpo, fg_color=PANEL)
        sx.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self.v_cerca = tk.StringVar()
        self.v_cerca.trace_add("write", lambda *_: self._ridisegna_lista())
        ctk.CTkEntry(sx, textvariable=self.v_cerca, placeholder_text="cerca (nome, frase, cosa fa)...", fg_color=PANEL2, text_color=FG).pack(fill="x", pady=(0, 4))
        self.lista = ctk.CTkScrollableFrame(sx, fg_color=CARD)
        self.lista.pack(fill="both", expand=True)

        # ---- destra: dettaglio + prova
        dx = ctk.CTkFrame(corpo, fg_color=PANEL)
        dx.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self.t_titolo = ctk.CTkLabel(dx, text="Scegli una funzione a sinistra", text_color=FG, font=ctk.CTkFont(size=17, weight="bold"), anchor="w")
        self.t_titolo.pack(fill="x", padx=6, pady=(2, 0))
        self.t_meta = ctk.CTkLabel(dx, text="", text_color=DIM, anchor="w", font=ctk.CTkFont(size=12))
        self.t_meta.pack(fill="x", padx=6)
        self.t_desc = ctk.CTkLabel(dx, text="", text_color=FG, wraplength=470, justify="left", anchor="w")
        self.t_desc.pack(fill="x", padx=6, pady=(4, 4))
        ctk.CTkLabel(dx, text="FRASI D'ESEMPIO  (clic = simula)", text_color=ACC, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).pack(fill="x", padx=6)
        self.esempi = ctk.CTkScrollableFrame(dx, fg_color=CARD, height=120)
        self.esempi.pack(fill="x", padx=4, pady=(0, 4))

        prova = ctk.CTkFrame(dx, fg_color=PANEL)
        prova.pack(fill="x", padx=4)
        ctk.CTkLabel(prova, text="PROVA UNA FRASE", text_color=ACC, font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=2)
        riga = ctk.CTkFrame(prova, fg_color=PANEL)
        riga.pack(fill="x")
        self.v_frase = tk.StringVar()
        e = ctk.CTkEntry(riga, textvariable=self.v_frase, placeholder_text="es. fai un quadrato, vai a destra per 3 secondi...", fg_color=PANEL2, text_color=FG)
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _e: self._simula_frase())
        ctk.CTkButton(riga, text="Simula", width=70, command=self._simula_frase, fg_color="#6b4a1a", hover_color="#8a5f22").pack(side="left", padx=4)
        self.b_esegui = ctk.CTkButton(riga, text="Esegui sul robot", width=120, command=self._esegui, fg_color="#7a2a22", hover_color="#a8372c")
        self.b_esegui.pack(side="left")

        self.out = ctk.CTkTextbox(dx, fg_color=CARD, text_color=FG, font=("Consolas", 12), height=170, wrap="word")
        self.out.pack(fill="both", expand=True, padx=4, pady=4)
        for tag, col in (("bad", BAD), ("warn", WARN), ("ok", OK), ("dim", DIM), ("acc", ACC)):
            self.out.tag_config(tag, foreground=col)
        self._scrivi([("Qui compare cosa farebbe il robot: funzione che scatta, azione, passi con i tempi e durata totale.", "dim")])

    # ------------------------------------------------------------------ elenco
    def _ridisegna_lista(self):
        for w in self.lista.winfo_children():
            w.destroy()
        self.bottoni = {}
        q = self.v_cerca.get().strip().lower()
        gruppi = {}
        for v in self.voci:
            if q and q not in (v["nome"] + " " + v["gruppo"] + " " + v["descrizione"] + " " + " ".join(v["esempi"])).lower():
                continue
            gruppi.setdefault(v["gruppo"], []).append(v)
        ordine = [g for g in ORDINE if g in gruppi] + [g for g in gruppi if g not in ORDINE]
        for g in ordine:
            ctk.CTkLabel(self.lista, text=f"{NOMI_GRUPPO.get(g, g.upper())}  ({len(gruppi[g])})", text_color=ACC, anchor="w",
                         font=ctk.CTkFont(size=12, weight="bold")).pack(fill="x", padx=4, pady=(8, 1))
            for v in gruppi[g]:
                b = ctk.CTkButton(self.lista, text=f"{v['nome'].replace('_', ' ')}", anchor="w", height=26, fg_color=RIGA, hover_color="#443826",
                                  text_color=FG, command=lambda v=v: self._scegli(v))
                b.pack(fill="x", padx=2, pady=1)
                self.bottoni[v["nome"]] = b
        if not gruppi:
            ctk.CTkLabel(self.lista, text="nessuna funzione trovata", text_color=DIM).pack(pady=12)
        if self.sel and self.sel["nome"] in self.bottoni:
            self.bottoni[self.sel["nome"]].configure(fg_color="#6b4a1a")

    def _scegli(self, v):
        if not v:
            return
        self.sel = v
        for n, b in self.bottoni.items():
            b.configure(fg_color="#6b4a1a" if n == v["nome"] else RIGA)
        self.t_titolo.configure(text=v["nome"].replace("_", " "))
        self.t_meta.configure(text=f"gruppo: {NOMI_GRUPPO.get(v['gruppo'], v['gruppo'])}   ·   priorita' {v['priorita']} (piu' bassa = provata prima)   ·   nome: {v['nome']}")
        self.t_desc.configure(text=v["descrizione"] or "(nessuna descrizione: aggiungi una docstring alla funzione)")
        for w in self.esempi.winfo_children():
            w.destroy()
        for e in v["esempi"]:
            ctk.CTkButton(self.esempi, text=f"“{e}”", anchor="w", height=24, fg_color=RIGA, hover_color="#443826", text_color=FG,
                          command=lambda e=e: self._prova(e)).pack(fill="x", padx=2, pady=1)
        if v["esempi"]:
            self._prova(v["esempi"][0])

    # ------------------------------------------------------------------ simulazione
    def _prova(self, frase):
        self.v_frase.set(frase.replace("'", "'"))
        self._simula_frase()

    def _scrivi(self, parti):
        self.out.configure(state="normal")
        self.out.delete("1.0", "end")
        for testo, tag in parti:
            self.out.insert("end", testo + "\n", tag)
        self.out.configure(state="disabled")

    def _azione(self, frase):
        return F.interpreta(frase, self.cat, self.tel)

    def _simula_frase(self):
        frase = self.v_frase.get().strip()
        if not frase:
            return
        a = self._azione(frase)
        if not a:
            self._scrivi([(f"“{frase}”", "acc"), ("Nessuna funzione la riconosce: andrebbe all'IA (missione, conversazione o piano).", "warn"),
                          ("(se e' un ordine di movimento che dovrebbe essere diretto, e' un caso da aggiungere)", "dim")])
            return
        eventi, durata = F.simula(a, self.cat)
        righe = [(f"“{frase}”", "acc"),
                 (f"funzione: {a.get('funzione')}  ({NOMI_GRUPPO.get(a.get('gruppo'), a.get('gruppo'))})", "ok"),
                 (f"azione:   {a.get('descr', '')}", "ok"), ""]
        righe = [(r, "ok") if isinstance(r, str) else r for r in righe]
        if not eventi:
            righe.append(("(l'azione non manda comandi al robot)", "dim"))
        for t, testo in eventi:
            righe.append((f"{t:5.1f} s   {testo}", "warn" if ("cingol" in testo or "giro" in testo or "rotazione" in testo or "curva" in testo) else "ok"))
        righe.append(("", "dim"))
        righe.append((f"durata stimata: {durata:.1f} s", "acc"))
        if _muove_cingoli(a):
            righe.append(("⚠ muove i CINGOLI: il robot si sposta (STOP o Esc lo fermano)", "warn"))
        elif _muove_corpo(a):
            righe.append(("muove testa/braccia (non i cingoli)", "dim"))
        in_miss = bool(getattr(self.app, "regista", None) and self.app.regista.active)
        if in_miss and _muove_cingoli(a):
            righe.append(("durante la missione in corso questo comando verrebbe RIFIUTATO (di' stop prima)", "bad"))
        self._scrivi(righe)

    # ------------------------------------------------------------------ esecuzione vera
    def _esegui(self):
        frase = self.v_frase.get().strip()
        if not frase:
            return
        if not getattr(self.app, "robot", None):
            messagebox.showinfo("Funzioni", "Il robot non e' collegato: qui puoi solo simulare.")
            return
        a = self._azione(frase)
        if not a:
            messagebox.showinfo("Funzioni", "Nessuna funzione riconosce questa frase.")
            return
        if _muove_cingoli(a) and not messagebox.askyesno(
                "Esegui sul robot", f"Questa azione muove i cingoli:\n\n{a.get('descr', frase)}\n\nIl robot e' libero di muoversi? Eseguo?"):
            return
        self.app.handle_phrase(frase)
