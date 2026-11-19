"""Scheda "Memoria" dell'app: cosa ricorda WALL-E, tutto visibile e cancellabile.

  Persone    chi conosce (nome, quante volte l'ha vista, quanti volti ha imparato) e i FATTI che sa; puoi aggiungerne, toglierne,
             rinominare o cancellare la persona (nome + volto + fatti).
  Episodi    le ultime cose fatte (missioni con i passi nell'ordine, azioni, animazioni, dialoghi) e com'e' andata.
  Cerca      la ricerca RAG: scrivi una domanda e vedi quali ricordi riceverebbe l'LLM.
I volti non sono foto: sono 128 numeri per volto. Il database e' D:\\WALL-E\\memoria\\memoria.db.
"""
import time
import tkinter as tk
from tkinter import messagebox, simpledialog

import customtkinter as ctk

from pc import persone as P
from pc.memoria import memoria, quando

BG, PANEL, PANEL2, FG, DIM = "#14110d", "#1e1a15", "#2a241c", "#efe4cf", "#9a8c76"
OK, BAD, WARN, ACC = "#7fdc4a", "#ff5a4a", "#ffc93d", "#ffb52e"
CARD, RIGA = "#241f18", "#2f281f"
COLORI_ESITO = {"ok": OK, "fallita": BAD, "parziale": WARN, "interrotta": DIM, "in corso": ACC}


class MemoriaTab(ctk.CTkFrame):
    def __init__(self, parent, app, mem=None):
        super().__init__(parent, fg_color=PANEL)
        self.app = app
        self.mem = mem or memoria()
        self.sel_persona = None
        self.sel_ep = None
        self._costruisci()
        self.pack(fill="both", expand=True)
        if self.mem is not None:
            self.mem.osservatori.append(lambda: self.after(0, self._aggiorna_se_serve))
        self._ultimo_agg = 0.0
        self.mostra("Persone")
        self.after(5000, self._poll)

    # ------------------------------------------------------------------ costruzione
    def _costruisci(self):
        alto = ctk.CTkFrame(self, fg_color=PANEL)
        alto.pack(fill="x", padx=8, pady=(8, 2))
        ctk.CTkLabel(alto, text="MEMORIA", text_color=ACC, font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.l_stat = ctk.CTkLabel(alto, text="", text_color=DIM)
        self.l_stat.pack(side="left", padx=10)
        self.sez = ctk.CTkSegmentedButton(alto, values=["Persone", "Episodi", "Cerca"], command=self.mostra, selected_color="#6b4a1a",
                                          selected_hover_color="#8a5f22", unselected_color="#3a2f20")
        self.sez.pack(side="right")
        ctk.CTkLabel(self, text="Quello che WALL-E ricorda e usa quando ti risponde. Si riempie da solo; qui lo vedi e lo cancelli. "
                                "I volti sono numeri, non foto.", text_color=DIM, wraplength=760, justify="left", font=ctk.CTkFont(size=12)).pack(fill="x", padx=10)
        self.corpo = ctk.CTkFrame(self, fg_color=PANEL)
        self.corpo.pack(fill="both", expand=True, padx=6, pady=4)
        self.f = {n: ctk.CTkFrame(self.corpo, fg_color=PANEL) for n in ("Persone", "Episodi", "Cerca")}
        self._persone_ui(self.f["Persone"])
        self._episodi_ui(self.f["Episodi"])
        self._cerca_ui(self.f["Cerca"])

    def _persone_ui(self, f):
        f.grid_columnconfigure(0, weight=2, uniform="p")
        f.grid_columnconfigure(1, weight=3, uniform="p")
        f.grid_rowconfigure(0, weight=1)
        self.lista_p = ctk.CTkScrollableFrame(f, fg_color=CARD)
        self.lista_p.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        dx = ctk.CTkFrame(f, fg_color=PANEL)
        dx.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self.p_nome = ctk.CTkLabel(dx, text="Scegli una persona", text_color=FG, font=ctk.CTkFont(size=17, weight="bold"), anchor="w")
        self.p_nome.pack(fill="x", padx=6)
        self.p_meta = ctk.CTkLabel(dx, text="", text_color=DIM, anchor="w", justify="left", wraplength=470, font=ctk.CTkFont(size=12))
        self.p_meta.pack(fill="x", padx=6)
        ctk.CTkLabel(dx, text="COSA SA DI LEI/LUI", text_color=ACC, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).pack(fill="x", padx=6, pady=(6, 0))
        self.lista_f = ctk.CTkScrollableFrame(dx, fg_color=CARD, height=170)
        self.lista_f.pack(fill="both", expand=True, padx=4, pady=2)
        riga = ctk.CTkFrame(dx, fg_color=PANEL)
        riga.pack(fill="x", padx=4, pady=2)
        self.v_fatto = tk.StringVar()
        e = ctk.CTkEntry(riga, textvariable=self.v_fatto, placeholder_text="aggiungi un fatto (es. gli piace il caffe')", fg_color=PANEL2, text_color=FG)
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _e: self._aggiungi_fatto())
        ctk.CTkButton(riga, text="Aggiungi", width=80, command=self._aggiungi_fatto, fg_color="#6b4a1a", hover_color="#8a5f22").pack(side="left", padx=4)
        riga2 = ctk.CTkFrame(dx, fg_color=PANEL)
        riga2.pack(fill="x", padx=4, pady=(0, 4))
        ctk.CTkButton(riga2, text="Rinomina", width=90, command=self._rinomina, fg_color="#3a2f20", hover_color="#54432c").pack(side="left")
        ctk.CTkButton(riga2, text="Dimentica questa persona", width=190, command=self._elimina_persona, fg_color="#7a2a22", hover_color="#a8372c").pack(side="right")

    def _episodi_ui(self, f):
        f.grid_columnconfigure(0, weight=3, uniform="e")
        f.grid_columnconfigure(1, weight=2, uniform="e")
        f.grid_rowconfigure(0, weight=1)
        self.lista_e = ctk.CTkScrollableFrame(f, fg_color=CARD)
        self.lista_e.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        dx = ctk.CTkFrame(f, fg_color=PANEL)
        dx.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self.e_testo = ctk.CTkTextbox(dx, fg_color=CARD, text_color=FG, font=("Consolas", 12), wrap="word")
        self.e_testo.pack(fill="both", expand=True, padx=2, pady=2)
        for tag, col in COLORI_ESITO.items():
            self.e_testo.tag_config(tag, foreground=col)
        self.e_testo.tag_config("acc", foreground=ACC)
        ctk.CTkButton(dx, text="Dimentica questo episodio", command=self._elimina_ep, fg_color="#7a2a22", hover_color="#a8372c").pack(fill="x", padx=2, pady=2)
        ctk.CTkButton(dx, text="Cancella tutti i dialoghi (cosa mi hai detto)", command=self._elimina_dialoghi, fg_color="#3a2f20",
                      hover_color="#54432c").pack(fill="x", padx=2, pady=(0, 2))

    def _cerca_ui(self, f):
        riga = ctk.CTkFrame(f, fg_color=PANEL)
        riga.pack(fill="x", padx=4, pady=4)
        self.v_cerca = tk.StringVar()
        e = ctk.CTkEntry(riga, textvariable=self.v_cerca, placeholder_text="una domanda, es. com'e' andata la ricerca della palla? / cosa piace a Marco?",
                         fg_color=PANEL2, text_color=FG)
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _e: self._cerca())
        ctk.CTkButton(riga, text="Cerca", width=70, command=self._cerca, fg_color="#6b4a1a", hover_color="#8a5f22").pack(side="left", padx=4)
        self.c_out = ctk.CTkTextbox(f, fg_color=CARD, text_color=FG, font=("Consolas", 12), wrap="word")
        self.c_out.pack(fill="both", expand=True, padx=4, pady=4)
        self.c_out.tag_config("acc", foreground=ACC)
        self.c_out.tag_config("dim", foreground=DIM)

    # ------------------------------------------------------------------ sezioni
    def mostra(self, nome):
        self.sez.set(nome)
        for n, fr in self.f.items():
            fr.pack_forget()
        self.f[nome].pack(fill="both", expand=True)
        self.ricarica()

    def _aggiorna_se_serve(self):
        if time.time() - self._ultimo_agg > 1.5:
            self.ricarica()

    def _poll(self):
        try:
            if self.winfo_ismapped():
                self.ricarica()
        except Exception:
            pass
        self.after(5000, self._poll)

    def ricarica(self):
        self._ultimo_agg = time.time()
        if self.mem is None:
            self.l_stat.configure(text="memoria non disponibile (disco D:?)", text_color=BAD)
            return
        s = self.mem.statistiche()
        self.l_stat.configure(text=f"{s['persone']} persone · {s['fatti']} fatti · {s['volti']} volti · {s['episodi']} episodi", text_color=DIM)
        sezione = self.sez.get()
        if sezione == "Persone":
            self._lista_persone()
        elif sezione == "Episodi":
            self._lista_episodi()

    # ------------------------------------------------------------------ persone
    def _lista_persone(self):
        for w in self.lista_p.winfo_children():
            w.destroy()
        ps = self.mem.persone()
        for p in ps:
            ctk.CTkButton(self.lista_p, text=f"{p['nome']}   ·   {p['n_visite']} {'visita' if p['n_visite'] == 1 else 'visite'}   ·   {quando(p['vista'])}", anchor="w", height=28,
                          fg_color="#6b4a1a" if p["id"] == self.sel_persona else RIGA, hover_color="#443826", text_color=FG,
                          command=lambda i=p["id"]: self._scegli_persona(i)).pack(fill="x", padx=2, pady=1)
        if not ps:
            ctk.CTkLabel(self.lista_p, text="Non conosce ancora nessuno.\nQuando vede una persona nuova le chiede il nome,\noppure di' 'mi chiamo ...'.",
                         text_color=DIM, justify="left").pack(pady=14, padx=8)
        if self.sel_persona and not self.mem.persona(self.sel_persona):
            self.sel_persona = None
        self._dettaglio_persona()

    def _scegli_persona(self, pid):
        self.sel_persona = pid
        self._lista_persone()

    def _dettaglio_persona(self):
        for w in self.lista_f.winfo_children():
            w.destroy()
        p = self.mem.persona(self.sel_persona) if self.sel_persona else None
        if not p:
            self.p_nome.configure(text="Scegli una persona")
            self.p_meta.configure(text="")
            return
        n_volti = self.mem._q("SELECT COUNT(*) c FROM volti WHERE persona_id=?", (p["id"],), uno=True)["c"]
        self.p_nome.configure(text=p["nome"])
        self.p_meta.configure(text=f"vista {p['n_visite']} {'volta' if p['n_visite'] == 1 else 'volte'}, l'ultima {quando(p['vista'])} · conosciuta {quando(p['creata'])} · "
                                   f"{n_volti} impronte del volto" + ("" if n_volti else " (nessuna: la riconosce solo se glielo dici)"))
        fatti = self.mem.fatti(p["id"])
        for x in fatti:
            r = ctk.CTkFrame(self.lista_f, fg_color=RIGA)
            r.pack(fill="x", padx=2, pady=1)
            ctk.CTkLabel(r, text=f"{x['testo']}   ({quando(x['t'])})", text_color=FG, anchor="w", justify="left", wraplength=360).pack(side="left", fill="x", expand=True, padx=6, pady=2)
            ctk.CTkButton(r, text="×", width=26, height=22, fg_color="#7a2a22", hover_color="#a8372c", command=lambda i=x["id"]: self._togli_fatto(i)).pack(side="right", padx=3)
        if not fatti:
            ctk.CTkLabel(self.lista_f, text="Ancora niente: lo ricordera' quando le racconta qualcosa\no con 'ricordati che ...'.", text_color=DIM, justify="left").pack(pady=10)

    def _aggiungi_fatto(self):
        t = self.v_fatto.get().strip()
        if t and self.sel_persona:
            p = self.mem.persona(self.sel_persona)
            self.mem.fatto_aggiungi(self.sel_persona, f"{p['nome']}: {t}", fonte="app", importanza=0.7)
            self.v_fatto.set("")
            self._dettaglio_persona()

    def _togli_fatto(self, fid):
        self.mem.fatto_elimina(fid)
        self._dettaglio_persona()

    def _rinomina(self):
        p = self.mem.persona(self.sel_persona) if self.sel_persona else None
        if not p:
            return
        nuovo = simpledialog.askstring("Rinomina", f"Nuovo nome per {p['nome']}:", parent=self)
        if nuovo and not self.mem.persona_rinomina(p["id"], nuovo):
            messagebox.showinfo("Memoria", "Nome non valido (2-24 lettere).")
        self._lista_persone()

    def _elimina_persona(self):
        p = self.mem.persona(self.sel_persona) if self.sel_persona else None
        if p and messagebox.askyesno("Dimentica", f"Cancello {p['nome']}: nome, volto e tutto quello che so di lei/lui.\nNon si puo' annullare. Procedo?"):
            self.mem.persona_elimina(p["id"])
            P.dimentica_stato(p["id"])
            self.sel_persona = None
            self.ricarica()

    # ------------------------------------------------------------------ episodi
    def _lista_episodi(self):
        for w in self.lista_e.winfo_children():
            w.destroy()
        eps = self.mem.recenti(60)
        for e in eps:
            col = COLORI_ESITO.get(e["esito"], FG)
            b = ctk.CTkButton(self.lista_e, text=self.mem.descrivi(e, passi=False)[:110], anchor="w", height=26,
                              fg_color="#6b4a1a" if e["id"] == self.sel_ep else RIGA, hover_color="#443826", text_color=col,
                              command=lambda i=e["id"]: self._scegli_ep(i))
            b.pack(fill="x", padx=2, pady=1)
        if not eps:
            ctk.CTkLabel(self.lista_e, text="Nessun episodio ancora: si riempie con missioni, comandi a voce e animazioni.", text_color=DIM).pack(pady=14, padx=8)
        self._dettaglio_ep()

    def _scegli_ep(self, eid):
        self.sel_ep = eid
        self._lista_episodi()

    def _dettaglio_ep(self):
        self.e_testo.configure(state="normal")
        self.e_testo.delete("1.0", "end")
        e = self.mem.episodio(self.sel_ep) if self.sel_ep else None
        if not e:
            self.e_testo.insert("end", "Scegli un episodio a sinistra.", "acc")
        else:
            self.e_testo.insert("end", f"{e['tipo'].upper()}  {e['compito'] or ''}\n", "acc")
            self.e_testo.insert("end", f"{quando(e['t'])}" + (f", durata {int((e['fine'] or e['t']) - e['t'])} s" if e.get("fine") else "") + "\n")
            self.e_testo.insert("end", f"esito: {e['esito']}\n", e["esito"] if e["esito"] in COLORI_ESITO else "acc")
            if e.get("lezione"):
                self.e_testo.insert("end", f"lezione: {e['lezione']}\n")
            if e.get("testo"):
                self.e_testo.insert("end", f"\n{e['testo']}\n")
            if e["passi"]:
                self.e_testo.insert("end", "\nSEQUENZA\n", "acc")
                for i, p in enumerate(e["passi"], 1):
                    self.e_testo.insert("end", f"{i:2d}. {p}\n")
        self.e_testo.configure(state="disabled")

    def _elimina_ep(self):
        if self.sel_ep and messagebox.askyesno("Dimentica", "Cancello questo episodio dalla memoria?"):
            self.mem.episodio_elimina(self.sel_ep)
            self.sel_ep = None
            self.ricarica()

    def _elimina_dialoghi(self):
        n = self.mem._q("SELECT COUNT(*) c FROM episodi WHERE tipo='dialogo'", uno=True)["c"]
        if n and messagebox.askyesno("Dimentica", f"Cancello i {n} dialoghi ricordati (le frasi che gli hai detto)?\nMissioni, persone e fatti restano."):
            for r in self.mem._q("SELECT id FROM episodi WHERE tipo='dialogo'"):
                self.mem.episodio_elimina(r["id"])
            self.ricarica()

    # ------------------------------------------------------------------ ricerca RAG
    def _cerca(self):
        q = self.v_cerca.get().strip()
        self.c_out.configure(state="normal")
        self.c_out.delete("1.0", "end")
        if not q:
            self.c_out.insert("end", "Scrivi una domanda: vedi i ricordi che WALL-E userebbe per rispondere.", "dim")
        elif self.mem is None:
            self.c_out.insert("end", "memoria non disponibile", "dim")
        else:
            r = self.mem.cerca(q, k=6)
            if not r:
                self.c_out.insert("end", "Non ricorda niente di pertinente.", "dim")
            for x in r:
                riga = self.mem._riga_ricordo(x)
                if riga:
                    self.c_out.insert("end", f"[{x['punteggio']:.2f}] ", "acc")
                    self.c_out.insert("end", riga + "\n\n")
            pres = [p for p in P.presenti()]
            ctx = self.mem.contesto(q, persone=pres[:3], max_chars=650)
            self.c_out.insert("end", "COSA RICEVEREBBE L'LLM (blocchetto 'ricordi'):\n", "acc")
            self.c_out.insert("end", ctx or "(niente)")
        self.c_out.configure(state="disabled")
