#!/usr/bin/env python3
"""WALL-E - finestra di GESTIONE sul Raspberry (la "GUI del programma principale").

Solo tkinter (niente browser, niente librerie pesanti). Mostra:
  - stato del robot, comportamento in corso, PC collegato o no, grande pulsante STOP
  - salute dei sottoprogrammi (rx, pc_link, state_manager, intera, loco, debug, display) e dei dispositivi
  - tabella motori dal riassunto di Rx (pos, temp, coppia, stato, misurato/stimato)
  - eventi (riflessi, limiti, guasti, righe scartate dall'SFS)
  - comandi a mano: comportamento, occhi SX/DX, verso di un'emozione, salute
Ascolta il bus: "salute", "stato", "loco.stato", "pc.tel", "pc.out", "debug.sfs", "pc.collegato", "pc.perso",
"intera.occhi". Comanda pubblicando "pc.cmd" come farebbe il PC (Intera e State Manager reagiscono uguale).
"""
import queue
import random
import time
import tkinter as tk
from tkinter import ttk

from common import load_config, make_log, sound_catalog
from pi.bus import BusClient

BG, PANEL, FG, DIM, OK, BAD, WARN, ACC = "#16130f", "#221d17", "#efe4cf", "#9a8c76", "#7fdc4a", "#ff5a4a", "#ffc93d", "#ffb52e"
PROCS = ["rx", "pc_link", "state_manager", "intera", "loco", "debug", "display"]


class Gui(tk.Tk):
    def __init__(self, cfg, log):
        super().__init__()
        self.cfg, self.log = cfg, log
        self.title("WALL-E gestione")
        self.configure(bg=BG)
        self.geometry("900x620+400+10")
        self.minsize(700, 480)
        self.q = queue.Queue()
        self.seen = {}
        self.cat = sound_catalog(cfg)
        self.motors = cfg["motori"]
        self.sfs = 0
        self._style()
        self._build()
        self.bus = BusClient("gui", ["salute", "stato", "loco.stato", "pc.tel", "pc.out", "debug.sfs",
                                     "pc.collegato", "pc.perso", "intera.occhi"], cfg["bus"]["porta"],
                             lambda t, d, da: self.q.put((t, d)), log=log)
        self.bind("<Escape>", lambda e: self.stop())
        self.after(100, self.tick)
        self.after(1000, self.health)

    # ------------------------------------------------------------ aspetto
    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=PANEL, font=("DejaVu Sans", 10))
        s.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=20, borderwidth=0)
        s.configure("Treeview.Heading", background="#2e271f", foreground=ACC, font=("DejaVu Sans", 9, "bold"))
        s.map("Treeview", background=[("selected", "#4a3a22")])
        s.configure("TCombobox", fieldbackground=PANEL, background="#2e271f", foreground=FG, arrowcolor=ACC)
        s.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", FG)],
              selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", FG)])
        self.option_add("*TCombobox*Listbox.background", PANEL)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        s.configure("TButton", background="#2e271f", foreground=FG, borderwidth=1, padding=4)
        s.map("TButton", background=[("active", "#4a3a22")])

    def _label(self, parent, text, **kw):
        return tk.Label(parent, text=text, bg=kw.pop("bg", BG), fg=kw.pop("fg", FG), font=kw.pop("font", ("DejaVu Sans", 10)), **kw)

    def _build(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=10, pady=(10, 6))
        self.lamp = tk.Canvas(top, width=22, height=22, bg=BG, highlightthickness=0)
        self.lamp_item = self.lamp.create_oval(3, 3, 19, 19, fill=DIM, outline="")
        self.lamp.pack(side="left")
        self.l_state = self._label(top, "standby", font=("DejaVu Sans", 18, "bold"), fg=ACC)
        self.l_state.pack(side="left", padx=8)
        self.l_moving = self._label(top, "", fg=DIM, font=("DejaVu Sans", 11))
        self.l_moving.pack(side="left", padx=8)
        tk.Button(top, text="■  STOP", command=self.stop, bg="#b3261e", fg="white", activebackground="#e53935",
                  font=("DejaVu Sans", 14, "bold"), relief="flat", padx=18, pady=4).pack(side="right")
        self.l_pc = self._label(top, "PC: assente", fg=BAD, font=("DejaVu Sans", 11, "bold"))
        self.l_pc.pack(side="right", padx=14)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=10)
        left = tk.Frame(body, bg=PANEL, padx=8, pady=6)
        left.pack(side="left", fill="y")
        self._label(left, "SOTTOPROGRAMMI", bg=PANEL, fg=ACC, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        self.proc_labels = {}
        for p in PROCS:
            l = self._label(left, f"●  {p}", bg=PANEL, fg=DIM, anchor="w")
            l.pack(anchor="w", fill="x")
            self.proc_labels[p] = l
        self._label(left, "", bg=PANEL).pack()
        self._label(left, "DISPOSITIVI", bg=PANEL, fg=ACC, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        self.dev_labels = {}
        for d in self.cfg["dispositivi"]:
            l = self._label(left, f"●  {d}", bg=PANEL, fg=DIM, anchor="w")
            l.pack(anchor="w", fill="x")
            self.dev_labels[d] = l
        self.l_sfs = self._label(left, "righe scartate: 0", bg=PANEL, fg=DIM, anchor="w")
        self.l_sfs.pack(anchor="w", pady=(6, 0))
        self._label(left, "", bg=PANEL).pack()
        self._label(left, "OCCHI", bg=PANEL, fg=ACC, font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        self.l_eyes = self._label(left, "SX aperti\nDX aperti", bg=PANEL, anchor="w", justify="left")
        self.l_eyes.pack(anchor="w")

        mid = tk.Frame(body, bg=BG)
        mid.pack(side="left", fill="both", expand=True, padx=(10, 0))
        cols = ("parte", "pos", "temp", "coppia", "stato", "src")
        self.tree = ttk.Treeview(mid, columns=cols, height=17)
        self.tree.heading("#0", text="motore")
        self.tree.column("#0", width=110, stretch=False)
        for c, w in zip(cols, (170, 60, 50, 60, 110, 40)):
            self.tree.heading(c, text=c)
            self.tree.column(c, width=w, anchor="w" if c in ("parte", "stato") else "e")
        for mid_, m in self.motors.items():
            self.tree.insert("", "end", iid=mid_, text=mid_, values=(f"{m['parte']}, {m['giunto']}"[:30], "", "", "", "", ""))
        self.tree.tag_configure("bad", foreground=BAD)
        self.tree.tag_configure("move", foreground=WARN)
        self.tree.pack(fill="both", expand=True)

        ctl = tk.Frame(self, bg=PANEL, padx=8, pady=6)
        ctl.pack(fill="x", padx=10, pady=6)
        self.v_comp = tk.StringVar(value="saluto")
        self.v_sx = tk.StringVar(value="felici")
        self.v_dx = tk.StringVar(value="felici")
        self.v_emo = tk.StringVar(value=next(iter(self.cat["emozioni"]), ""))
        self._label(ctl, "comportamento", bg=PANEL, fg=DIM).grid(row=0, column=0, sticky="w")
        ttk.Combobox(ctl, textvariable=self.v_comp, values=list(self.cfg["comportamenti"]), width=16, state="readonly").grid(row=1, column=0, padx=(0, 6))
        ttk.Button(ctl, text="Esegui", command=self.run_behaviour).grid(row=1, column=1, padx=(0, 16))
        self._label(ctl, "occhi SX / DX", bg=PANEL, fg=DIM).grid(row=0, column=2, sticky="w")
        ttk.Combobox(ctl, textvariable=self.v_sx, values=list(self.cfg["occhi"]), width=12, state="readonly").grid(row=1, column=2)
        ttk.Combobox(ctl, textvariable=self.v_dx, values=list(self.cfg["occhi"]), width=12, state="readonly").grid(row=1, column=3, padx=4)
        ttk.Button(ctl, text="Occhi", command=self.set_eyes).grid(row=1, column=4, padx=(0, 16))
        self._label(ctl, "verso", bg=PANEL, fg=DIM).grid(row=0, column=5, sticky="w")
        ttk.Combobox(ctl, textvariable=self.v_emo, values=list(self.cat["emozioni"]), width=12, state="readonly").grid(row=1, column=5)
        ttk.Button(ctl, text="Suona", command=self.play).grid(row=1, column=6, padx=(4, 16))
        ttk.Button(ctl, text="Riposo", command=lambda: self.cmd(comportamento="riposo")).grid(row=1, column=7)
        ttk.Button(ctl, text="Salute", command=lambda: self.bus.pub("pc.cmd", {"cmd": "salute", "id": "gui"})).grid(row=1, column=8, padx=4)

        self.events = tk.Listbox(self, height=7, bg=PANEL, fg=FG, selectbackground="#4a3a22", borderwidth=0,
                                 highlightthickness=0, font=("DejaVu Sans Mono", 9))
        self.events.pack(fill="x", padx=10, pady=(0, 10))

    # ------------------------------------------------------------ comandi
    def cmd(self, **fields):
        self.bus.pub("pc.cmd", {"cmd": "esprimi", "id": "gui", **fields})

    def run_behaviour(self):
        self.cmd(comportamento=self.v_comp.get())

    def set_eyes(self):
        self.cmd(occhi_sx=self.v_sx.get(), occhi_dx=self.v_dx.get())

    def play(self):
        clips = self.cat["emozioni"].get(self.v_emo.get())
        if clips:
            self.cmd(suono=random.choice(clips), emozione=self.v_emo.get())

    def stop(self):
        self.bus.pub("pc.cmd", {"cmd": "stop", "id": "gui"})
        self.event("STOP dalla finestra di gestione", BAD)

    def event(self, text, color=FG):
        self.events.insert(0, time.strftime("%H:%M:%S  ") + text)
        self.events.itemconfigure(0, fg=color)
        if self.events.size() > 300:
            self.events.delete(300, "end")

    # ------------------------------------------------------------ dati
    def handle(self, t, d):
        if t == "salute":
            self.seen[d.get("nome")] = time.monotonic()
        elif t == "stato":
            st = d.get("stato", "?")
            self.l_state.configure(text=st)
            self.lamp.itemconfigure(self.lamp_item, fill={"standby": DIM, "movimento": WARN, "dormendo": DIM}.get(st, OK))
        elif t == "loco.stato":
            self.l_moving.configure(text=f"▶ {d.get('comportamento')}" if d.get("fase") == "inizio" else "")
            if d.get("fase") == "errore":
                self.event(f"{d.get('comportamento')}: {d.get('motivo')}", BAD)
        elif t == "pc.collegato":
            self.l_pc.configure(text="PC: collegato", fg=OK)
            self.event("PC collegato", OK)
        elif t == "pc.perso":
            self.l_pc.configure(text="PC: assente", fg=BAD)
            self.event("PC sparito: motori fermi, standby", BAD)
        elif t == "intera.occhi":
            self.l_eyes.configure(text=f"SX {d.get('sx')}\nDX {d.get('dx')}")
        elif t == "debug.sfs":
            self.sfs += 1
            self.l_sfs.configure(text=f"righe scartate: {self.sfs}", fg=WARN)
            self.event(f"SFS {d.get('dev')}: {d.get('motivo')}", WARN)
        elif t == "pc.tel":
            for dev, st in (d.get("dispositivi") or {}).items():
                if dev in self.dev_labels:
                    self.dev_labels[dev].configure(text=f"●  {dev}: {st}", fg=OK if st == "ok" else BAD)
            for mid, s in (d.get("dati") or {}).items():
                if not self.tree.exists(mid):
                    continue
                v = list(self.tree.item(mid, "values"))
                pos = s.get("pos")
                v[1:] = [("" if pos is None else f"{pos:.1f}" if isinstance(pos, float) else pos),
                         s.get("temp", "") if s.get("temp") is not None else "", s.get("coppia", "") or "",
                         s.get("stato", ""), s.get("src", "")]
                if [str(x) for x in v] == [str(x) for x in self.tree.item(mid, "values")]:
                    continue                          # niente di nuovo: non ridisegno (CPU del Pi)
                bad = s.get("stato") in ("TEMP_ALTA", "NON_RISPONDE", "SOVRACCARICO", "NON_AZZERATO")
                self.tree.item(mid, values=v, tags=("bad",) if bad else (("move",) if s.get("stato") in ("MOVIMENTO", "AVANTI", "INDIETRO") else ()))
        elif t == "pc.out" and d.get("t") == "evt":
            e = d.get("evt")
            if e == "STATO":
                return
            extra = {k: v for k, v in d.items() if k not in ("t", "evt", "dev", "id_motore")}
            color = BAD if e in ("TEMP_ALTA", "NON_RISPONDE", "COMPORTAMENTO_FALLITO", "DISPOSITIVO_MUTO", "WATCHDOG", "COMANDO_RIFIUTATO") else (
                WARN if e in ("LIMITE", "FORZA", "RIFLESSO") else FG)
            if e == "SALUTE":
                self.event(f"SALUTE processi={d.get('processi')} eventi={d.get('eventi')}", OK)
            else:
                self.event(f"{e} {extra}", color)

    def health(self):
        now = time.monotonic()
        for p, l in self.proc_labels.items():
            t = self.seen.get(p)
            if t is None:
                l.configure(text=f"●  {p}", fg=DIM)
            elif now - t < 3:
                l.configure(text=f"●  {p}", fg=OK)
            else:
                l.configure(text=f"●  {p}  (muto {now - t:.0f}s)", fg=BAD)
        self.after(1000, self.health)

    def tick(self):
        """Svuota la coda; della telemetria (5 volte al secondo) e dei battiti conta solo l'ULTIMO messaggio: ridisegnare 17 righe per ogni
        messaggio faceva consumare alla finestra quasi un quinto del Pi 3A+."""
        ultimi, resto = {}, []
        try:
            for _ in range(200):
                t, d = self.q.get_nowait()
                if t in ("pc.tel", "intera.occhi"):
                    ultimi[t] = d
                elif t == "salute":
                    self.seen[d.get("nome")] = time.monotonic()
                else:
                    resto.append((t, d))
        except queue.Empty:
            pass
        for t, d in resto:
            self.handle(t, d)
        for t, d in ultimi.items():
            self.handle(t, d)
        self.after(200, self.tick)


def main():
    cfg = load_config()
    Gui(cfg, make_log("gui", "\033[97m")).mainloop()


if __name__ == "__main__":
    main()
