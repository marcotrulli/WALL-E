"""Scheda "Animazioni" dell'app: crea, modifica, prova e salva i gruppi di animazioni a fasi (vedi pc/animazioni.py).

I campi di ogni azione e condizione si generano dalle tabelle AZIONI / CONDIZIONI di pc/animazioni.py: per aggiungere un tipo
nuovo basta una riga li' (e il metodo nel Motore), questa finestra lo mostra da sola.
"""
import copy
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

from pc import animazioni as A

BG, PANEL, PANEL2, FG, DIM = "#14110d", "#1e1a15", "#2a241c", "#efe4cf", "#9a8c76"
OK, BAD, WARN, ACC = "#7fdc4a", "#ff5a4a", "#ffc93d", "#ffb52e"
CARD, RIGA = "#241f18", "#2f281f"


class AnimazioniTab(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=PANEL)
        self.app = app
        self.dati = A.carica()
        self.gruppi = self.dati.setdefault("gruppi", [])
        self.sel = 0 if self.gruppi else None
        self.sporco = False
        self._costruisci()
        self._ridisegna_lista()
        self._carica_gruppo()
        self.pack(fill="both", expand=True)
        self.after(500, self._poll)

    # ------------------------------------------------------------------ dati dal robot
    @property
    def cat(self):
        return getattr(self.app, "cat", None) or {}

    def _scelte(self, genere, con_qualsiasi=False):
        c = self.cat
        if genere == "motore":
            v = sorted(c.get("motori", {})) or ["smart_servo_1"]
        elif genere == "cingolo":
            v = list(c.get("cingoli", [])) or ["cingolo_destro", "cingolo_sinistro"]
        elif genere == "gesto":
            v = list(c.get("comportamenti", {})) or ["saluto"]
        elif genere == "occhi":
            v = list(c.get("occhi", {})) or ["aperti"]
        elif genere == "suono":
            v = [""] + list(c.get("suoni", []))
        elif genere == "emozione":
            v = [""] + list(c.get("emozioni", {}))
        elif genere == "classe":
            v = ["qualsiasi"] + A.CLASSI
        elif genere in A.GENERI_SCELTA:
            v = list(A.GENERI_SCELTA[genere])
        elif genere.startswith("scelta:"):
            v = genere.split(":", 1)[1].split("|")
        else:
            v = []
        if con_qualsiasi and "qualsiasi" not in v:
            v = ["qualsiasi"] + v
        return v

    # ------------------------------------------------------------------ struttura della finestra
    def _costruisci(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        # --- sinistra: elenco dei gruppi
        sx = ctk.CTkFrame(self, fg_color=PANEL, width=190)
        sx.grid(row=0, column=0, sticky="ns", padx=(6, 4), pady=6)
        sx.grid_propagate(False)
        ctk.CTkLabel(sx, text="ANIMAZIONI", text_color=ACC, font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=6, pady=(4, 2))
        self.lista = ctk.CTkScrollableFrame(sx, fg_color=PANEL2, width=170, height=360)
        self.lista.pack(fill="both", expand=True, padx=4)
        for t, cmd in (("+ Nuova", self._nuovo), ("Duplica", self._duplica), ("Elimina", self._elimina)):
            ctk.CTkButton(sx, text=t, command=cmd, fg_color=PANEL2, hover_color="#4a3a22", text_color=FG, height=26).pack(fill="x", padx=4, pady=2)
        # --- destra: editor
        dx = ctk.CTkFrame(self, fg_color=PANEL)
        dx.grid(row=0, column=1, sticky="nsew", padx=(4, 6), pady=6)
        dx.grid_columnconfigure(0, weight=1)
        dx.grid_rowconfigure(2, weight=1)
        r1 = ctk.CTkFrame(dx, fg_color=PANEL)
        r1.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(r1, text="Nome", text_color=DIM).pack(side="left", padx=(4, 4))
        self.v_nome = tk.StringVar()
        ctk.CTkEntry(r1, textvariable=self.v_nome, width=150).pack(side="left")
        ctk.CTkLabel(r1, text="Frasi vocali (separate da ;)", text_color=DIM).pack(side="left", padx=(10, 4))
        self.v_frasi = tk.StringVar()
        ctk.CTkEntry(r1, textvariable=self.v_frasi, width=240).pack(side="left", fill="x", expand=True)
        r2 = ctk.CTkFrame(dx, fg_color=PANEL)
        r2.grid(row=1, column=0, sticky="ew", pady=(4, 2))
        self.v_desc = tk.StringVar()
        rd = ctk.CTkFrame(dx, fg_color=PANEL)
        rd.grid(row=4, column=0, sticky="ew", pady=(2, 0))
        ctk.CTkLabel(rd, text="Descrizione per l'IA (cosa fa e quando usarla)", text_color=DIM).pack(side="left", padx=(4, 6))
        ctk.CTkEntry(rd, textvariable=self.v_desc).pack(side="left", fill="x", expand=True)
        self.v_desc.trace_add("write", lambda *_: self._campi_gruppo())
        ctk.CTkLabel(r2, text="Ripeti", text_color=DIM).pack(side="left", padx=(4, 4))
        self.v_ripeti = tk.StringVar(value="1")
        ctk.CTkOptionMenu(r2, variable=self.v_ripeti, values=["1", "2", "3", "5", "10", "sempre"], width=84, fg_color=PANEL2,
                          button_color="#6b4a1a", command=lambda *_: self._campi_gruppo()).pack(side="left")
        self.v_riposo = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(r2, text="a riposo alla fine", variable=self.v_riposo, fg_color="#6b4a1a", command=self._campi_gruppo).pack(side="left", padx=10)
        for t, cmd, col in (("▶ Prova sul robot", self._prova, "#2d5a1f"), ("■ Ferma", self._ferma, "#8a2a22"), ("Salva", self._salva, "#6b4a1a")):
            ctk.CTkButton(r2, text=t, command=cmd, fg_color=col, hover_color="#4a3a22", text_color=FG, width=110, height=28).pack(side="right", padx=3)
        self.l_stato = ctk.CTkLabel(dx, text="", text_color=DIM, anchor="w", justify="left", wraplength=700)
        self.l_stato.grid(row=3, column=0, sticky="ew", padx=4, pady=(2, 0))
        self.fasi = ctk.CTkScrollableFrame(dx, fg_color=BG)
        self.fasi.grid(row=2, column=0, sticky="nsew", pady=4)
        self.fasi.grid_columnconfigure(0, weight=1)
        for v in (self.v_nome, self.v_frasi):
            v.trace_add("write", lambda *_: self._campi_gruppo())

    # ------------------------------------------------------------------ elenco gruppi
    def _ridisegna_lista(self):
        for w in self.lista.winfo_children():
            w.destroy()
        for i, g in enumerate(self.gruppi):
            ctk.CTkButton(self.lista, text=g["nome"] or "(senza nome)", anchor="w", height=28,
                          fg_color="#6b4a1a" if i == self.sel else PANEL, hover_color="#4a3a22", text_color=FG,
                          command=lambda i=i: self._scegli(i)).pack(fill="x", pady=1)

    def _scegli(self, i):
        self.sel = i
        self._ridisegna_lista()
        self._carica_gruppo()

    def _g(self):
        return self.gruppi[self.sel] if self.sel is not None and self.sel < len(self.gruppi) else None

    def _nuovo(self):
        n = 1
        nomi = {g["nome"] for g in self.gruppi}
        while f"animazione_{n}" in nomi:
            n += 1
        self.gruppi.append(A.nuovo_gruppo(f"animazione_{n}"))
        self.sporco = True
        self._scegli(len(self.gruppi) - 1)

    def _duplica(self):
        g = self._g()
        if g:
            c = copy.deepcopy(g)
            c["nome"] = g["nome"] + "_copia"
            self.gruppi.append(c)
            self.sporco = True
            self._scegli(len(self.gruppi) - 1)

    def _elimina(self):
        g = self._g()
        if g and messagebox.askyesno("Elimina", f"Eliminare l'animazione '{g['nome']}'?"):
            self.gruppi.pop(self.sel)
            self.sel = 0 if self.gruppi else None
            self.sporco = True
            self._ridisegna_lista()
            self._carica_gruppo()

    # ------------------------------------------------------------------ campi del gruppo
    def _carica_gruppo(self):
        g = self._g()
        self._ignora = True
        self.v_nome.set(g["nome"] if g else "")
        self.v_frasi.set("; ".join(g.get("frasi", [])) if g else "")
        self.v_desc.set(g.get("descrizione", "") if g else "")
        r = (g or {}).get("ripeti", 1)
        self.v_ripeti.set("sempre" if r == 0 else str(r))
        self.v_riposo.set(bool((g or {}).get("riposo_alla_fine")))
        self._ignora = False
        self._ridisegna_fasi()

    def _campi_gruppo(self):
        g = self._g()
        if not g or getattr(self, "_ignora", False):
            return
        g["nome"] = self.v_nome.get().strip()
        g["frasi"] = [f.strip() for f in self.v_frasi.get().split(";") if f.strip()]
        g["descrizione"] = self.v_desc.get().strip()
        r = self.v_ripeti.get()
        g["ripeti"] = 0 if r == "sempre" else int(r)
        g["riposo_alla_fine"] = bool(self.v_riposo.get())
        self.sporco = True

    # ------------------------------------------------------------------ fasi
    def _ridisegna_fasi(self, mantieni=True):
        try:
            y = self.fasi._parent_canvas.yview()[0] if mantieni else 0
        except Exception:
            y = 0
        for w in self.fasi.winfo_children():
            w.destroy()
        g = self._g()
        if not g:
            return
        for i, f in enumerate(g["fasi"]):
            self._scheda_fase(i, f)
        ctk.CTkButton(self.fasi, text="+ Nuova fase", command=self._nuova_fase, fg_color="#6b4a1a", hover_color="#8a5f22",
                      text_color=FG).grid(row=len(g["fasi"]), column=0, sticky="ew", padx=6, pady=8)
        self.after(30, lambda: self.fasi._parent_canvas.yview_moveto(y))

    def _nuova_fase(self):
        g = self._g()
        g["fasi"].append(A.nuova_fase(len(g["fasi"]) + 1))
        self.sporco = True
        self._ridisegna_fasi()

    def _muovi_fase(self, i, d):
        f = self._g()["fasi"]
        j = i + d
        if 0 <= j < len(f):
            f[i], f[j] = f[j], f[i]
            self.sporco = True
            self._ridisegna_fasi()

    def _elimina_fase(self, i):
        f = self._g()["fasi"]
        if len(f) > 1:
            f.pop(i)
            self.sporco = True
            self._ridisegna_fasi()

    def _scheda_fase(self, i, f):
        card = ctk.CTkFrame(self.fasi, fg_color=CARD, border_width=1, border_color="#4a3a22")
        card.grid(row=i, column=0, sticky="ew", padx=4, pady=5)
        card.grid_columnconfigure(0, weight=1)
        h = ctk.CTkFrame(card, fg_color="#3a2e1c")
        h.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(h, text=f"FASE {i + 1}", text_color=ACC, font=ctk.CTkFont(weight="bold")).pack(side="left", padx=8)
        v = tk.StringVar(value=f.get("nome", ""))
        v.trace_add("write", lambda *_, f=f, v=v: (f.__setitem__("nome", v.get()), setattr(self, "sporco", True)))
        ctk.CTkEntry(h, textvariable=v, width=220, height=24).pack(side="left", padx=4, pady=3)
        for t, cmd in (("✕", lambda i=i: self._elimina_fase(i)), ("↓", lambda i=i: self._muovi_fase(i, 1)), ("↑", lambda i=i: self._muovi_fase(i, -1))):
            ctk.CTkButton(h, text=t, command=cmd, width=28, height=24, fg_color=PANEL2, hover_color="#4a3a22", text_color=FG).pack(side="right", padx=2)
        # --- azioni
        ctk.CTkLabel(card, text="Fa, tutto insieme:", text_color=DIM, anchor="w").grid(row=1, column=0, sticky="w", padx=8, pady=(6, 0))
        box = ctk.CTkFrame(card, fg_color=CARD)
        box.grid(row=2, column=0, sticky="ew", padx=6)
        box.grid_columnconfigure(0, weight=1)
        for k, a in enumerate(f["azioni"]):
            self._riga(box, k, a, f["azioni"], {t: (v[0], v[1]) for t, v in A.AZIONI.items()}, A.nuova_azione, False)
        bar = ctk.CTkFrame(card, fg_color=CARD)
        bar.grid(row=3, column=0, sticky="w", padx=6, pady=3)
        for testo, tipo in (("+ motore", "muovi_motore"), ("+ cingolo", "cingolo"), ("+ gesto", "gesto"), ("+ occhi", "occhi"), ("+ verso", "suono"),
                            ("+ altra azione", "messaggio")):
            ctk.CTkButton(bar, text=testo, command=lambda f=f, t=tipo: self._aggiungi(f["azioni"], A.nuova_azione(t)),
                          width=80 if testo != "+ altra azione" else 110, height=24, fg_color="#3a2e1c" if testo == "+ motore" else PANEL2,
                          hover_color="#4a3a22", text_color=FG).pack(side="left", padx=2)
        # --- condizione
        c = f["condizione"]
        ctk.CTkLabel(card, text="Poi passa alla fase dopo quando:", text_color=DIM, anchor="w").grid(row=4, column=0, sticky="w", padx=8, pady=(6, 0))
        mrow = ctk.CTkFrame(card, fg_color=CARD)
        mrow.grid(row=5, column=0, sticky="ew", padx=6)
        vm = tk.StringVar(value="tutte queste" if c.get("modo") == "tutte" else "una qualsiasi di queste")
        ctk.CTkOptionMenu(mrow, variable=vm, values=["una qualsiasi di queste", "tutte queste"], width=190, height=24, fg_color=PANEL2, button_color="#6b4a1a",
                          command=lambda x, c=c: (c.__setitem__("modo", "tutte" if x.startswith("tutte") else "una"), setattr(self, "sporco", True))).pack(side="left")
        cbox = ctk.CTkFrame(card, fg_color=CARD)
        cbox.grid(row=6, column=0, sticky="ew", padx=6)
        cbox.grid_columnconfigure(0, weight=1)
        for k, cd in enumerate(c["condizioni"]):
            self._riga(cbox, k, cd, c["condizioni"], {t: (v[0], v[1]) for t, v in A.CONDIZIONI.items()}, A.nuova_condizione, True)
        ctk.CTkButton(card, text="+ condizione", command=lambda c=c: self._aggiungi(c["condizioni"], A.nuova_condizione("tempo")),
                      width=110, height=24, fg_color=PANEL2, hover_color="#4a3a22", text_color=FG).grid(row=7, column=0, sticky="w", padx=8, pady=3)
        # --- timeout e salto
        t = ctk.CTkFrame(card, fg_color=CARD)
        t.grid(row=8, column=0, sticky="ew", padx=6, pady=(2, 8))
        ctk.CTkLabel(t, text="ma al massimo dopo", text_color=DIM).pack(side="left", padx=(2, 4))
        vt = tk.StringVar(value="" if not c.get("timeout_s") else str(c["timeout_s"]))
        vt.trace_add("write", lambda *_, c=c, vt=vt: (c.__setitem__("timeout_s", self._num_o_none(vt.get())), setattr(self, "sporco", True)))
        ctk.CTkEntry(t, textvariable=vt, width=56, height=24, placeholder_text="mai").pack(side="left")
        ctk.CTkLabel(t, text="s, e allora", text_color=DIM).pack(side="left", padx=4)
        va = tk.StringVar(value=c.get("al_timeout", "continua"))
        ctk.CTkOptionMenu(t, variable=va, values=A.AL_TIMEOUT, width=120, height=24, fg_color=PANEL2, button_color="#6b4a1a",
                          command=lambda x, c=c: (c.__setitem__("al_timeout", x), setattr(self, "sporco", True))).pack(side="left")
        ctk.CTkLabel(t, text="   poi vai alla fase", text_color=DIM).pack(side="left", padx=4)
        vv = tk.StringVar(value=str(f.get("vai_a") or ""))
        vv.trace_add("write", lambda *_, f=f, vv=vv: (f.__setitem__("vai_a", int(vv.get()) if vv.get().strip().isdigit() else 0), setattr(self, "sporco", True)))
        ctk.CTkEntry(t, textvariable=vv, width=44, height=24, placeholder_text="dopo").pack(side="left")

    @staticmethod
    def _num_o_none(s):
        s = s.strip().replace(",", ".")
        try:
            return float(s) if s else None
        except ValueError:
            return s

    def _aggiungi(self, lista, nuovo):
        lista.append(nuovo)
        self.sporco = True
        self._ridisegna_fasi()

    # ------------------------------------------------------------------ una riga azione/condizione (campi generati dalla tabella)
    def _riga(self, box, k, d, lista, tabella, nuovo, cond):
        riga = ctk.CTkFrame(box, fg_color=RIGA)
        riga.grid(row=k, column=0, sticky="ew", pady=2)
        etichette = {t: v[0] for t, v in tabella.items()}
        inv = {v: t for t, v in etichette.items()}
        vt = tk.StringVar(value=etichette.get(d["tipo"], d["tipo"]))

        def cambia_tipo(x, d=d):
            t = inv[x]
            d.clear()
            d.update(nuovo(t))
            self.sporco = True
            self._ridisegna_fasi()
        ctk.CTkOptionMenu(riga, variable=vt, values=list(etichette.values()), width=210, height=24, fg_color="#3a2e1c", button_color="#6b4a1a",
                          command=cambia_tipo).pack(side="left", padx=(4, 6), pady=3)
        for chiave, genere, default, etichetta in tabella[d["tipo"]][1]:
            ctk.CTkLabel(riga, text=etichetta, text_color=DIM, font=ctk.CTkFont(size=11)).pack(side="left", padx=(4, 2))
            self._campo(riga, d, chiave, genere, cond)
        ctk.CTkButton(riga, text="✕", width=26, height=22, fg_color=PANEL2, hover_color="#8a2a22", text_color=FG,
                      command=lambda d=d: self._togli(lista, d)).pack(side="right", padx=4)

    def _togli(self, lista, d):
        if len(lista) > 1:
            lista.remove(d)
            self.sporco = True
            self._ridisegna_fasi()

    def _campo(self, riga, d, chiave, genere, cond):
        def imposta(x, kind=genere):
            if kind in ("num", "pct"):
                try:
                    x = float(str(x).replace(",", "."))
                    x = int(x) if x == int(x) and kind == "pct" else x
                except ValueError:
                    pass
            elif kind == "int":
                try:
                    x = int(float(str(x).replace(",", ".")))
                except ValueError:
                    pass
            d[chiave] = x
            self.sporco = True
        if genere in ("num", "int", "pct", "testo"):
            v = tk.StringVar(value=str(d.get(chiave, "")))
            v.trace_add("write", lambda *_, v=v: imposta(v.get()))
            ctk.CTkEntry(riga, textvariable=v, width=64 if genere != "testo" else 150, height=24).pack(side="left")
        elif genere == "classe":
            vals = self._scelte("classe")
            w = ctk.CTkComboBox(riga, values=vals, width=130, height=24, fg_color=PANEL2, button_color="#6b4a1a",
                                command=imposta)
            w.set(str(d.get(chiave, "")))
            w.bind("<KeyRelease>", lambda e, w=w: imposta(w.get()))
            w.pack(side="left")
        else:
            vals = self._scelte(genere, con_qualsiasi=cond and genere == "motore")
            v = tk.StringVar(value=str(d.get(chiave, "")) if str(d.get(chiave, "")) in vals else (vals[0] if vals else ""))
            if str(d.get(chiave, "")) not in vals and vals:
                d[chiave] = vals[0] if d.get(chiave) in (None, "") else d[chiave]
            ctk.CTkOptionMenu(riga, variable=v, values=vals or [""], width=140 if genere in ("motore", "gesto", "suono") else 100, height=24,
                              fg_color=PANEL2, button_color="#6b4a1a", command=imposta).pack(side="left")

    def ricarica(self):
        """Un'animazione nuova (creata dall'IA) e' stata scritta su file: la mostro (se non stai modificando altro, ricarico tutto)."""
        disco = A.carica()
        nomi = {g["nome"].lower() for g in self.gruppi}
        for g in disco.get("gruppi", []):
            if g["nome"].lower() not in nomi:
                self.gruppi.append(g)
        self._ridisegna_lista()

    # ------------------------------------------------------------------ prova, ferma, salva
    def _problemi(self):
        g = self._g()
        return A.valida(g, self.cat) if g else ["nessuna animazione"]

    def _prova(self):
        g = self._g()
        if not g:
            return
        errs = self._problemi()
        if errs:
            self._stato("Da correggere: " + "; ".join(errs[:4]), BAD)
            return
        ok, err = self.app.anim.avvia(g)
        self._stato("▶ in corso..." if ok else err, OK if ok else BAD)

    def _ferma(self):
        self.app.anim.ferma(stop_robot=True)
        self._stato("fermata", WARN)

    def _salva(self):
        for g in A.carica().get("gruppi", []):                   # non perdo i piani creati dall'IA mentre la finestra era aperta
            if g.get("creata_da_ia") and g["nome"].lower() not in {x["nome"].lower() for x in self.gruppi}:
                self.gruppi.append(g)
        nomi = [g["nome"].strip().lower() for g in self.gruppi]
        if len(set(nomi)) != len(nomi):
            self._stato("Due animazioni hanno lo stesso nome", BAD)
            return
        brutti = [f"{g['nome']}: {A.valida(g, self.cat)[0]}" for g in self.gruppi if A.valida(g, self.cat)]
        A.salva(self.dati)
        self.sporco = False
        self._ridisegna_lista()
        self._stato("Salvato in config/animazioni.json" + (f"  (attenzione: {brutti[0]})" if brutti else ""), WARN if brutti else OK)
        self.app.event("animazioni salvate", "ok")

    def _stato(self, t, col=DIM):
        self.l_stato.configure(text=t, text_color=col)

    def _poll(self):
        """Aggiorna lo stato dell'animazione in corso (fase, cosa aspetta)."""
        try:
            s = self.app.anim.stato
            if s.get("attivo"):
                self._stato(f"▶ '{s['gruppo']}' · fase {s['fase']}/{s['fasi']}" + (f" · giro {s['giro']}" if s.get("giro", 1) > 1 else "")
                            + f"\n{s.get('testo', '')}\naspetta: {s.get('attesa', '')}", OK)
            elif s.get("testo") and s.get("gruppo") and self.l_stato.cget("text").startswith("▶"):
                self._stato(f"'{s['gruppo']}': {s['testo']}", DIM)
        except Exception:
            pass
        self.after(400, self._poll)
