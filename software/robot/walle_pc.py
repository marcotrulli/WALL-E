#!/usr/bin/env python3
"""WALL-E - APPLICAZIONE DI CONTROLLO sul PC (programma desktop, niente web app).

  - camera dal vivo del Raspberry (MJPEG), accendi/spegni, foto
  - stato del robot, STOP, comandi a mano (comportamento, occhi SX/DX, verso, stato) e frase per l'LLM
  - motori in tempo reale (posizione, temperatura, coppia, stato; misurato/stimato), salute di processi e dispositivi
  - PARAMETRI: motori (limiti, riposo, velocita', soglie), stati, occhi, riflessi, camera, audio, collegamento
  - COMPORTAMENTI: editor dei fotogrammi chiave, controllo degli errori, prova sul robot
  - ROBOT: installa/riavvia/ferma il programma sul Pi, log, RAM, simulatori di ESP32 e scheda
I parametri si salvano in config/robot.json (con copia di sicurezza in config/backup) e con "Applica al robot"
vengono copiati sul Pi e il programma si riavvia (~15 s).

Uso (dalla cartella robot):  python walle_pc.py      (oppure avvia_pc.bat)
"""
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import messagebox, ttk

import customtkinter as ctk
from PIL import Image, ImageTk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from common import CONFIG_PATH  # noqa: E402
from pc.cervello import Cervello, pick_model  # noqa: E402
from pc.pilota import Pilota  # noqa: E402
from pc.regista import Regista, Umore  # noqa: E402
from pc.registro import Registro  # noqa: E402
from pc.robot_client import RobotClient  # noqa: E402

from common import PI_IP as DEFAULT_PI  # noqa: E402   config/pi_accesso.json o WALLE_PI_IP

BG, PANEL, PANEL2, FG, DIM = "#14110d", "#1e1a15", "#2a241c", "#efe4cf", "#9a8c76"
OK, BAD, WARN, ACC = "#7fdc4a", "#ff5a4a", "#ffc93d", "#ffb52e"
SOI, EOI = b"\xff\xd8", b"\xff\xd9"
NAME_RE = re.compile(r"^[a-z0-9_]+$")


# ====================================================================== configurazione (file)
def load_raw():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def dump_pretty(obj, indent=0, width=170):
    """JSON leggibile: un oggetto va su una riga sola se ci sta, altrimenti si apre (come robot.json scritto a mano)."""
    one = json.dumps(obj, ensure_ascii=False)
    if len(one) + indent <= width or not isinstance(obj, (dict, list)) or not obj:
        return one
    pad, inner = " " * indent, " " * (indent + 2)
    if isinstance(obj, dict):
        items = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {dump_pretty(v, indent + 2, width)}" for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    items = [inner + dump_pretty(v, indent + 2, width) for v in obj]
    return "[\n" + ",\n".join(items) + "\n" + pad + "]"


def save_raw(cfg):
    bdir = os.path.join(os.path.dirname(CONFIG_PATH), "backup")
    os.makedirs(bdir, exist_ok=True)
    shutil.copy2(CONFIG_PATH, os.path.join(bdir, time.strftime("robot-%Y%m%d-%H%M%S.json")))
    old = sorted(f for f in os.listdir(bdir) if f.startswith("robot-"))
    for f in old[:-30]:
        os.remove(os.path.join(bdir, f))
    text = dump_pretty(cfg) + "\n"
    json.loads(text)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        f.write(text)


def validate_cfg(cfg):
    """Lista di errori (vuota = tutto ok)."""
    err = []
    motors = cfg.get("motori", {})
    for mid, m in motors.items():
        if m.get("tipo") == "cingolo":
            continue
        try:
            lo, hi = float(m["min"]), float(m["max"])
            if lo >= hi:
                err.append(f"{mid}: min ({lo}) deve essere minore di max ({hi})")
            if "riposo" in m and not lo <= float(m["riposo"]) <= hi:
                err.append(f"{mid}: riposo {m['riposo']} fuori da [{lo}, {hi}]")
            if float(m.get("vel_max", 1)) <= 0:
                err.append(f"{mid}: vel_max deve essere > 0")
        except (KeyError, ValueError, TypeError) as ex:
            err.append(f"{mid}: valore mancante o non numerico ({ex})")
    for section in ("stati", "occhi"):
        for k in cfg.get(section, {}):
            if not NAME_RE.match(k):
                err.append(f"{section}: nome '{k}' non valido (solo minuscole, cifre e _)")
    for name, b in cfg.get("comportamenti", {}).items():
        if not NAME_RE.match(name):
            err.append(f"comportamento '{name}': nome non valido (solo minuscole, cifre e _)")
        err += [f"{name}: {e}" for e in validate_frames(b.get("fotogrammi"), motors)]
    for ev, r in cfg.get("riflessi", {}).items():
        if ev.startswith("_"):
            continue
        if r.get("occhi") not in cfg.get("occhi", {}):
            err.append(f"riflesso {ev}: occhi '{r.get('occhi')}' non esistono")
    return err


def validate_frames(frames, motors):
    err = []
    if not isinstance(frames, list):
        return ["fotogrammi deve essere una lista"]
    for i, f in enumerate(frames, 1):
        if not isinstance(f, dict):
            err.append(f"fotogramma {i}: deve essere un oggetto {{...}}")
            continue
        d = f.get("durata_ms")
        if not isinstance(d, (int, float)) or not 50 <= d <= 20000:
            err.append(f"fotogramma {i}: durata_ms tra 50 e 20000")
        pose = f.get("pose", {})
        if pose != "RIPOSO":
            if not isinstance(pose, dict):
                err.append(f"fotogramma {i}: pose deve essere {{motore: valore}} oppure \"RIPOSO\"")
            else:
                for mid, v in pose.items():
                    m = motors.get(mid)
                    if not m or m.get("tipo") == "cingolo":
                        err.append(f"fotogramma {i}: motore '{mid}' inesistente o non posizionabile")
                    elif not isinstance(v, (int, float)):
                        err.append(f"fotogramma {i}: {mid} vuole un numero")
                    elif not m["min"] <= v <= m["max"]:
                        err.append(f"fotogramma {i}: {mid}={v} fuori dai limiti [{m['min']}, {m['max']}] (verra' tagliato)")
        c = f.get("cingoli")
        if c is not None:
            if c.get("tipo") == "run":
                if c.get("dir") not in ("AVANTI", "INDIETRO") or not 1 <= c.get("vel", 0) <= 100 or not c.get("durata_ms"):
                    err.append(f"fotogramma {i}: cingoli run vuole dir AVANTI/INDIETRO, vel 1-100, durata_ms")
            elif c.get("tipo") == "turn":
                if c.get("dir") not in ("DX", "SX") or not c.get("gradi") or not 1 <= c.get("vel", 0) <= 100:
                    err.append(f"fotogramma {i}: cingoli turn vuole dir DX/SX, gradi > 0, vel 1-100")
            else:
                err.append(f"fotogramma {i}: cingoli.tipo deve essere run o turn")
    return err


# ====================================================================== camera MJPEG
class Camera:
    def __init__(self):
        self.url = None
        self.jpg, self.n, self.err = None, 0, ""
        self.gen = 0
        self.fps = 0.0

    def start(self, url):
        self.gen += 1
        self.url = url
        threading.Thread(target=self._reader, args=(url, self.gen), daemon=True).start()

    def stop(self):
        self.gen += 1
        self.jpg = None

    def _reader(self, url, gen):
        t0, n0 = time.time(), self.n
        while gen == self.gen:
            try:
                r = urllib.request.urlopen(url, timeout=5)
                self.err = ""
                buf = b""
                while gen == self.gen:
                    chunk = r.read1(65536)
                    if not chunk:
                        break
                    buf += chunk
                    while True:
                        s = buf.find(SOI)
                        e = buf.find(EOI, s + 2) if s >= 0 else -1
                        if s < 0 or e < 0:
                            if s < 0:
                                buf = b""
                            break
                        self.jpg, self.n = buf[s:e + 2], self.n + 1
                        buf = buf[e + 2:]
                    if time.time() - t0 >= 1:
                        self.fps = (self.n - n0) / (time.time() - t0)
                        t0, n0 = time.time(), self.n
                r.close()
            except Exception as ex:
                self.err = str(ex)[:80]
                self.fps = 0.0
                time.sleep(2)


# ====================================================================== tabella modificabile
class EditTable(ttk.Treeview):
    """Treeview con modifica delle celle col doppio clic (colonne in 'editable')."""

    def __init__(self, parent, columns, widths, editable, on_edit=None, **kw):
        super().__init__(parent, columns=columns, show="headings", **kw)
        self.editable, self.on_edit = set(editable), on_edit
        for c, w in zip(columns, widths):
            self.heading(c, text=c)
            self.column(c, width=w, anchor="w")
        self.bind("<Double-1>", self._edit)
        self._entry = None

    def _edit(self, e):
        row, col = self.identify_row(e.y), self.identify_column(e.x)
        if not row or not col:
            return
        name = self["columns"][int(col[1:]) - 1]
        if name not in self.editable:
            return
        x, y, w, h = self.bbox(row, col)
        val = self.set(row, name)
        ent = tk.Entry(self, bg=PANEL2, fg=FG, insertbackground=ACC, relief="flat", font=("Segoe UI", 10))
        ent.insert(0, val)
        ent.select_range(0, "end")
        ent.place(x=x, y=y, width=w, height=h)
        ent.focus_set()

        def done(_=None, save=True):
            if save:
                new = ent.get()
                self.set(row, name, new)
                if self.on_edit:
                    self.on_edit(row, name, new)
            ent.destroy()
        ent.bind("<Return>", done)
        ent.bind("<FocusOut>", done)
        ent.bind("<Escape>", lambda _: done(save=False))


def num(v):
    try:
        f = float(v)
        return int(f) if f == int(f) else f
    except (TypeError, ValueError):
        return v


# ====================================================================== applicazione
class App(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")
        super().__init__()
        self.title("WALL-E - controllo dal PC")
        self.geometry("1500x900")
        self.minsize(1200, 760)
        self.configure(fg_color=BG)
        self.q = []
        self.qlock = threading.Lock()
        self.robot = None
        self.cat = None
        self.brain = None
        self.cfg = load_raw()
        self.dirty = False
        self.cam = Camera()
        self.cam_photo = None
        self.cam_last = -1
        self.sims = []
        self.cur_behaviour = None
        self.salute = {}
        # cervello completo: percezione continua + pilota + regista delle missioni + umore + registro + voce
        self.perc = None
        self.perc_stop = threading.Event()
        self._perc_caricamento = False        # i modelli si stanno caricando: non avviarne un secondo set
        self._perc_fallita = False
        self.pilota = None
        self.regista = None
        self.umore = Umore()
        self.registro = Registro()
        from pc.animazioni import Motore as MotoreAnimazioni, imposta_motore
        self.anim = MotoreAnimazioni(lambda: self.robot, {}, get_perc=self._anim_perc,
                                     in_missione=lambda: bool(self.regista and self.regista.active),
                                     log=lambda *a: self._q(self.event, "animazione: " + " ".join(str(x) for x in a), "warn"))
        imposta_motore(self.anim)
        self.voce = None
        self.mission_info = {}
        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind("<Escape>", lambda e: self.stop())
        self.after(100, self.tick)
        self.after(300, lambda: threading.Thread(target=self._connect_loop, daemon=True).start())
        self.after(3000, self._poll_health)

    def _poll_health(self):
        if self.robot and self.robot.connected.is_set():
            self.robot.notify("salute")          # la risposta arriva come evento SALUTE
        self.after(5000, self._poll_health)

    # ------------------------------------------------------------------ stile
    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=24,
                    borderwidth=0, font=("Segoe UI", 10))
        s.configure("Treeview.Heading", background=PANEL2, foreground=ACC, font=("Segoe UI", 9, "bold"), relief="flat")
        s.map("Treeview", background=[("selected", "#4a3a22")])
        s.configure("Vertical.TScrollbar", background=PANEL2, troughcolor=PANEL, arrowcolor=ACC)

    def _q(self, fn, *a):
        with self.qlock:
            self.q.append((fn, a))

    def lbl(self, parent, text="", **kw):
        kw.setdefault("text_color", FG)
        return ctk.CTkLabel(parent, text=text, **kw)

    def btn(self, parent, text, cmd, color=None, **kw):
        return ctk.CTkButton(parent, text=text, command=cmd, fg_color=color or PANEL2, hover_color="#4a3a22",
                             text_color=FG, corner_radius=6, **kw)

    # ------------------------------------------------------------------ costruzione
    def _build(self):
        top = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, height=60)
        top.pack(fill="x")
        self.lbl(top, "WALL·E", font=ctk.CTkFont(size=22, weight="bold"), text_color=ACC).pack(side="left", padx=16)
        self.lbl(top, "Raspberry", text_color=DIM).pack(side="left", padx=(20, 4))
        self.v_ip = tk.StringVar(value=DEFAULT_PI)
        ctk.CTkEntry(top, textvariable=self.v_ip, width=130).pack(side="left")
        self.l_conn = self.lbl(top, "● non collegato", text_color=BAD, font=ctk.CTkFont(weight="bold"))
        self.l_conn.pack(side="left", padx=12)
        self.l_state = self.lbl(top, "", font=ctk.CTkFont(size=20, weight="bold"), text_color=ACC)
        self.l_state.pack(side="left", padx=20)
        self.l_moving = self.lbl(top, "", text_color=DIM)
        self.l_moving.pack(side="left")
        # consumo del Raspberry in alto a destra: V, A, W (misura vera con un INA219/INA226, altrimenti stima)
        self.l_pow = self.lbl(top, "⚡ — V    — A    — W", text_color=DIM, font=ctk.CTkFont(size=15, weight="bold"))
        self.l_pow.pack(side="right", padx=(0, 18))
        ctk.CTkButton(top, text="■  STOP  (Esc)", command=self.stop, fg_color="#b3261e", hover_color="#e53935",
                      font=ctk.CTkFont(size=16, weight="bold"), width=170, height=40).pack(side="right", padx=14, pady=8)

        body = ctk.CTkFrame(self, fg_color=BG)
        body.pack(fill="both", expand=True, padx=10, pady=8)
        body.grid_columnconfigure(0, weight=5, uniform="col")     # proporzioni fisse: la camera non cambia
        body.grid_columnconfigure(1, weight=6, uniform="col")     # larghezza quando cambi scheda
        body.grid_rowconfigure(0, weight=1)
        self._build_camera(body)
        tabs = ctk.CTkTabview(body, fg_color=PANEL, segmented_button_selected_color="#6b4a1a",
                              segmented_button_selected_hover_color="#8a5f22")
        tabs.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        for name in ("Controllo", "Missione", "Animazioni", "Occhi", "Funzioni", "Memoria", "Motori", "Parametri", "Comportamenti", "Robot"):
            tabs.add(name)
        self._build_control(tabs.tab("Controllo"))
        self._build_mission(tabs.tab("Missione"))
        from pc.animazioni_ui import AnimazioniTab
        self.tab_anim = AnimazioniTab(tabs.tab("Animazioni"), self)
        from pc.occhi_ui import OcchiTab
        self.tab_occhi = OcchiTab(tabs.tab("Occhi"), self)
        from pc.funzioni_ui import FunzioniTab
        self.tab_funz = FunzioniTab(tabs.tab("Funzioni"), self)
        from pc.memoria_ui import MemoriaTab
        self.tab_mem = MemoriaTab(tabs.tab("Memoria"), self)
        self._build_motors(tabs.tab("Motori"))
        self._build_params(tabs.tab("Parametri"))
        self._build_behaviours(tabs.tab("Comportamenti"))
        self._build_robot(tabs.tab("Robot"))

        self.events = ctk.CTkTextbox(self, height=130, fg_color=PANEL, text_color=FG, font=("Consolas", 11))
        self.events.pack(fill="x", padx=10, pady=(0, 10))
        for tag, col in (("bad", BAD), ("warn", WARN), ("ok", OK), ("dim", DIM)):
            self.events.tag_config(tag, foreground=col)

    # ---- camera
    def _build_camera(self, parent):
        f = ctk.CTkFrame(parent, fg_color=PANEL)
        f.grid(row=0, column=0, sticky="nsew")
        bar = ctk.CTkFrame(f, fg_color=PANEL)
        bar.pack(fill="x", padx=8, pady=6)
        self.lbl(bar, "CAMERA", text_color=ACC, font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.v_cam = tk.BooleanVar(value=True)
        self.v_cam_sw = ctk.CTkSwitch(bar, text="accesa", variable=self.v_cam, command=self.toggle_camera, progress_color="#6b4a1a")
        self.v_cam_sw.pack(side="left", padx=14)
        self.v_camsel = tk.StringVar(value="testa")
        self.opt_cam = ctk.CTkOptionMenu(bar, variable=self.v_camsel, values=["testa"], width=96, command=self._cambia_camera, fg_color="#2a241c", button_color="#6b4a1a")
        self.camere = None                                                  # le camere del robot (pc/camere.py); il selettore compare solo se ce n'e' piu' di una
        self.btn(bar, "Foto", self.snapshot, width=70).pack(side="left")
        self.v_ai = tk.BooleanVar(value=False)
        ctk.CTkSwitch(bar, text="Visione AI", variable=self.v_ai, command=self.toggle_perception,
                      progress_color="#6b4a1a").pack(side="left", padx=14)
        self.v_depth = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(bar, text="profondità", variable=self.v_depth, width=20).pack(side="left")
        self.l_fps = self.lbl(f, "", text_color=DIM, anchor="w")
        self.l_fps.pack(fill="x", padx=10)
        self.cam_view = tk.Label(f, bg="#000000", fg=DIM, text="in attesa del video…", font=("Segoe UI", 12))
        self.cam_view.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    # ---- controllo
    def _build_control(self, t):
        g = ctk.CTkFrame(t, fg_color=PANEL)
        g.pack(fill="x", pady=4)
        self.v_comp, self.v_sx, self.v_dx = tk.StringVar(), tk.StringVar(value="felici"), tk.StringVar(value="felici")
        self.v_emo, self.v_stato = tk.StringVar(), tk.StringVar()
        row = 0

        def line(label, widgets):
            nonlocal row
            self.lbl(g, label, text_color=DIM).grid(row=row, column=0, sticky="w", padx=6, pady=4)
            for i, w in enumerate(widgets):
                w.grid(row=row, column=i + 1, sticky="w", padx=4, pady=4)
            row += 1
        self.cb_comp = ctk.CTkComboBox(g, variable=self.v_comp, values=[""], width=200, state="readonly")
        line("comportamento", [self.cb_comp, self.btn(g, "Esegui", lambda: self.esprimi(comportamento=self.v_comp.get()))])
        self.cb_sx = ctk.CTkComboBox(g, variable=self.v_sx, values=[""], width=150, state="readonly")
        self.cb_dx = ctk.CTkComboBox(g, variable=self.v_dx, values=[""], width=150, state="readonly")
        line("occhi SX / DX", [self.cb_sx, self.cb_dx, self.btn(g, "Applica", lambda: self.esprimi(occhi_sx=self.v_sx.get(), occhi_dx=self.v_dx.get()))])
        self.cb_emo = ctk.CTkComboBox(g, variable=self.v_emo, values=[""], width=200, state="readonly")
        line("verso (emozione)", [self.cb_emo, self.btn(g, "Suona", self.play_emotion)])
        self.cb_stato = ctk.CTkComboBox(g, variable=self.v_stato, values=[""], width=200, state="readonly")
        line("stato", [self.cb_stato, self.btn(g, "Imposta", lambda: self.esprimi(stato=self.v_stato.get()))])
        line("", [self.btn(g, "Riposo", lambda: self.esprimi(comportamento="riposo")),
                  self.btn(g, "Salute", lambda: self.robot and self.robot.salute())])

        h = ctk.CTkFrame(t, fg_color=PANEL)
        h.pack(fill="both", expand=True, pady=(10, 0))
        self.lbl(h, "FRASE PER WALL-E (LLM)", text_color=ACC, font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=6)
        r = ctk.CTkFrame(h, fg_color=PANEL)
        r.pack(fill="x", padx=6)
        self.v_api = tk.StringVar(value="http://127.0.0.1:5000/v1")
        self.lbl(r, "server LLM", text_color=DIM).pack(side="left")
        ctk.CTkEntry(r, textvariable=self.v_api, width=230).pack(side="left", padx=6)
        self.l_llm = self.lbl(r, "", text_color=DIM)
        self.l_llm.pack(side="left", padx=6)
        self.v_react = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(r, text="reagisce agli eventi", variable=self.v_react).pack(side="right")
        self.v_mic = tk.BooleanVar(value=False)
        ctk.CTkSwitch(r, text="Microfono Kinect", variable=self.v_mic, command=self.toggle_voice,
                      progress_color="#6b4a1a").pack(side="right", padx=10)
        r2 = ctk.CTkFrame(h, fg_color=PANEL)
        r2.pack(fill="x", padx=6, pady=6)
        self.v_phrase = tk.StringVar()
        e = ctk.CTkEntry(r2, textvariable=self.v_phrase, placeholder_text="es. ciao wall-e, guarda a sinistra…")
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _: self.send_phrase())
        self.btn(r2, "Invia", self.send_phrase, width=80).pack(side="left", padx=6)
        self.llm_log = ctk.CTkTextbox(h, fg_color=PANEL2, text_color=FG, font=("Consolas", 11))
        self.llm_log.pack(fill="both", expand=True, padx=6, pady=(0, 6))

    # ---- missione
    def _build_mission(self, t):
        g = ctk.CTkFrame(t, fg_color=PANEL)
        g.pack(fill="x", pady=4)
        self.btn(g, "Esplora", lambda: self.start_mission("esplora"), color="#6b4a1a", width=110).pack(side="left", padx=4, pady=6)
        self.v_cerca = tk.StringVar()
        ctk.CTkEntry(g, textvariable=self.v_cerca, placeholder_text="cosa cercare (es. bottiglia)", width=200).pack(side="left", padx=(12, 4))
        self.btn(g, "Cerca", lambda: self.start_mission("cerca", self.v_cerca.get().strip()), width=80).pack(side="left")
        self.btn(g, "Seguimi", lambda: self.start_mission("segui"), width=90).pack(side="left", padx=12)
        ctk.CTkButton(g, text="■ Fine missione", command=lambda: self.end_mission("dall'app"), fg_color="#7a2a20",
                      hover_color="#a33", width=130).pack(side="right", padx=6)

        s = ctk.CTkFrame(t, fg_color=PANEL)
        s.pack(fill="x", pady=4)
        s.grid_columnconfigure(1, weight=1)
        self.l_mis = self.lbl(s, "nessuna missione", font=ctk.CTkFont(size=15, weight="bold"), text_color=ACC, anchor="w")
        self.l_mis.grid(row=0, column=0, columnspan=2, sticky="w", padx=6)
        self.l_pil = self.lbl(s, "pilota: fermo", text_color=DIM, anchor="w")
        self.l_pil.grid(row=1, column=0, columnspan=2, sticky="w", padx=6)
        self.l_obs = self.lbl(s, "", anchor="w", justify="left", wraplength=640)
        self.l_obs.grid(row=2, column=0, columnspan=2, sticky="w", padx=6, pady=(2, 6))
        self.mood_bars = {}
        for i, (k, label) in enumerate((("curiosita", "curiosità"), ("gioia", "gioia"), ("paura", "paura"), ("energia", "energia"))):
            self.lbl(s, label, text_color=DIM).grid(row=3 + i, column=0, sticky="w", padx=6)
            b = ctk.CTkProgressBar(s, progress_color={"paura": "#c0503a", "energia": "#4aa3d6"}.get(k, "#d9a23a"))
            b.grid(row=3 + i, column=1, sticky="ew", padx=6, pady=2)
            self.mood_bars[k] = b
        self.l_mood = self.lbl(s, "umore: tranquillo", text_color=ACC, anchor="w")
        self.l_mood.grid(row=7, column=0, columnspan=2, sticky="w", padx=6, pady=(2, 6))

        f = ctk.CTkFrame(t, fg_color=PANEL)
        f.pack(fill="x", pady=4)
        self.lbl(f, "ultima decisione:", text_color=DIM).pack(side="left", padx=6)
        self.btn(f, "👍 giusta", lambda: self.feedback(+1), width=90).pack(side="left", padx=3, pady=6)
        self.btn(f, "👎 sbagliata", lambda: self.feedback(-1), width=100).pack(side="left", padx=3)
        self.v_corr = tk.StringVar()
        ctk.CTkEntry(f, textvariable=self.v_corr, placeholder_text="avrebbe dovuto… (facoltativo)").pack(side="left", fill="x", expand=True, padx=6)
        self.l_reg = self.lbl(f, "", text_color=DIM)
        self.l_reg.pack(side="right", padx=6)
        self.mis_log = ctk.CTkTextbox(t, fg_color=PANEL2, text_color=FG, font=("Consolas", 11))
        self.mis_log.pack(fill="both", expand=True, pady=(4, 0))

    # ---- motori
    def _build_motors(self, t):
        top = ctk.CTkFrame(t, fg_color=PANEL)
        top.pack(fill="x")
        self.l_procs = self.lbl(top, "processi: ?", text_color=DIM, justify="left", anchor="w")
        self.l_procs.pack(anchor="w", padx=6)
        self.l_devs = self.lbl(top, "dispositivi: ?", text_color=DIM, anchor="w")
        self.l_devs.pack(anchor="w", padx=6)
        cols = ("motore", "parte", "pos", "temp", "coppia", "stato", "src")
        self.mt = ttk.Treeview(t, columns=cols, show="headings")
        for c, w in zip(cols, (120, 230, 70, 60, 70, 120, 40)):
            self.mt.heading(c, text=c)
            self.mt.column(c, width=w, anchor="w" if c in ("motore", "parte", "stato") else "e")
        self.mt.tag_configure("bad", foreground=BAD)
        self.mt.tag_configure("move", foreground=WARN)
        self.mt.pack(fill="both", expand=True, pady=6)
        self._fill_motor_rows()

    def _fill_motor_rows(self):
        self.mt.delete(*self.mt.get_children())
        for mid, m in self.cfg["motori"].items():
            self.mt.insert("", "end", iid=mid, values=(mid, f"{m['parte']}, {m['giunto']}", "", "", "", "", ""))

    # ---- parametri
    def _build_params(self, t):
        sub = ctk.CTkTabview(t, fg_color=PANEL, height=10)
        sub.pack(fill="both", expand=True)
        for n in ("Motori", "Stati", "Occhi", "Riflessi", "Generale"):
            sub.add(n)
        mcols = ("id", "gruppo", "tipo", "parte", "giunto", "min", "max", "riposo", "vel_max", "temp_max", "corrente_max")
        self.pm = EditTable(sub.tab("Motori"), mcols, (105, 60, 85, 85, 170, 50, 50, 55, 60, 70, 85),
                            ("giunto", "min", "max", "riposo", "vel_max", "temp_max", "corrente_max"), self._edit_motor)
        self.pm.pack(fill="both", expand=True)
        self.lbl(sub.tab("Motori"), "doppio clic su una cella per modificarla · angoli in gradi, bracci asse X in mm, "
                                    "vel_max in gradi/s (mm/s)", text_color=DIM).pack(anchor="w")
        self.ps = self._kv_editor(sub.tab("Stati"), "stati")
        self.po = self._kv_editor(sub.tab("Occhi"), "occhi")
        self.pr = EditTable(sub.tab("Riflessi"), ("evento", "occhi", "emozione"), (160, 160, 160), ("occhi", "emozione"),
                            self._edit_reflex)
        self.pr.pack(fill="both", expand=True)
        self.lbl(sub.tab("Riflessi"), "reazioni immediate del Pi agli eventi dei motori (prima che decida l'LLM)", text_color=DIM).pack(anchor="w")
        self._build_general(sub.tab("Generale"))
        bar = ctk.CTkFrame(t, fg_color=PANEL)
        bar.pack(fill="x", pady=(6, 0))
        self.l_dirty = self.lbl(bar, "", text_color=WARN)
        self.l_dirty.pack(side="left", padx=6)
        self.btn(bar, "Salva e applica al robot", self.apply_to_robot, color="#6b4a1a").pack(side="right", padx=4)
        self.btn(bar, "Salva", self.save_cfg).pack(side="right", padx=4)
        self.btn(bar, "Ricarica dal file", self.reload_cfg).pack(side="right", padx=4)
        self._fill_params()

    def _kv_editor(self, parent, section):
        tbl = EditTable(parent, ("nome", "descrizione (la legge l'LLM)"), (160, 520), ("descrizione (la legge l'LLM)",),
                        lambda row, col, val: self._edit_kv(section, row, val))
        tbl.pack(fill="both", expand=True)
        bar = ctk.CTkFrame(parent, fg_color=PANEL)
        bar.pack(fill="x")
        v = tk.StringVar()
        ctk.CTkEntry(bar, textvariable=v, placeholder_text="nuovo nome", width=160).pack(side="left", padx=4, pady=4)
        self.btn(bar, "Aggiungi", lambda: self._kv_add(section, v), width=90).pack(side="left")
        self.btn(bar, "Elimina selezionato", lambda: self._kv_del(section, tbl), width=150).pack(side="left", padx=4)
        return tbl

    def _build_general(self, t):
        self.gen_vars = {}
        fields = [("camera", "attiva", "camera accesa all'avvio (true/false)"), ("camera", "larghezza", "larghezza video"),
                  ("camera", "altezza", "altezza video"), ("camera", "fps", "fotogrammi al secondo"),
                  ("camera", "qualita", "qualita' JPEG (1-100)"), ("camera", "rotazione", "rotazione (0 o 180)"),
                  ("audio", "volume", "volume dei versi (0-1)"), ("pc", "tel_hz", "riassunti al PC al secondo"),
                  ("pc", "hb_timeout_s", "secondi senza PC prima dello standby"), ("pc", "chiave", "chiave condivisa PC-Pi"),
                  ("cingoli", "gradi_al_secondo_a_vel_100", "rotazione cingoli a vel 100 (calibrazione)"),
                  ("cingoli", "run_scadenza_ms", "scadenza di un RUN (ms)"), ("cingoli", "run_rinnovo_ms", "rinnovo del RUN (ms)")]
        for i, (sec, key, label) in enumerate(fields):
            self.lbl(t, label, text_color=DIM).grid(row=i, column=0, sticky="w", padx=6, pady=2)
            v = tk.StringVar()
            ent = ctk.CTkEntry(t, textvariable=v, width=200)
            ent.grid(row=i, column=1, sticky="w", padx=6, pady=2)
            v.trace_add("write", lambda *_, s=sec, k=key, var=v: self._edit_general(s, k, var.get()))
            self.gen_vars[(sec, key)] = v

    # ---- comportamenti
    def _build_behaviours(self, t):
        t.grid_columnconfigure(1, weight=1)
        t.grid_rowconfigure(0, weight=1)
        left = ctk.CTkFrame(t, fg_color=PANEL)
        left.grid(row=0, column=0, sticky="ns")
        self.bl = tk.Listbox(left, bg=PANEL2, fg=FG, selectbackground="#6b4a1a", borderwidth=0, highlightthickness=0,
                             font=("Segoe UI", 11), width=22, exportselection=False)
        self.bl.pack(fill="both", expand=True, padx=4, pady=4)
        self.bl.bind("<<ListboxSelect>>", lambda _: self._select_behaviour())
        bb = ctk.CTkFrame(left, fg_color=PANEL)
        bb.pack(fill="x")
        self.btn(bb, "Nuovo", self._new_behaviour, width=60).pack(side="left", padx=2, pady=4)
        self.btn(bb, "Duplica", self._dup_behaviour, width=60).pack(side="left", padx=2)
        self.btn(bb, "Elimina", self._del_behaviour, width=60).pack(side="left", padx=2)
        right = ctk.CTkFrame(t, fg_color=PANEL)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self.l_bname = self.lbl(right, "", text_color=ACC, font=ctk.CTkFont(size=16, weight="bold"))
        self.l_bname.pack(anchor="w", padx=6)
        self.v_bdesc = tk.StringVar()
        ctk.CTkEntry(right, textvariable=self.v_bdesc, placeholder_text="descrizione (la legge l'LLM)").pack(fill="x", padx=6, pady=4)
        self.lbl(right, "fotogrammi, uno per riga:  {\"durata_ms\": 600, \"pose\": {\"smart_servo_1\": 30}}  ·  "
                        "pose \"RIPOSO\"  ·  \"cingoli\": {\"tipo\":\"run\",\"dir\":\"AVANTI\",\"vel\":50,\"durata_ms\":1000} "
                        "o {\"tipo\":\"turn\",\"dir\":\"DX\",\"gradi\":45,\"vel\":50}", text_color=DIM, wraplength=620, justify="left").pack(anchor="w", padx=6)
        self.btext = ctk.CTkTextbox(right, fg_color=PANEL2, text_color=FG, font=("Consolas", 11))
        self.btext.pack(fill="both", expand=True, padx=6, pady=4)
        self.l_berr = self.lbl(right, "", text_color=BAD, wraplength=620, justify="left")
        self.l_berr.pack(anchor="w", padx=6)
        bar = ctk.CTkFrame(right, fg_color=PANEL)
        bar.pack(fill="x", pady=4)
        self.btn(bar, "Controlla", self._check_behaviour).pack(side="left", padx=4)
        self.btn(bar, "Conferma modifiche", self._commit_behaviour).pack(side="left", padx=4)
        self.btn(bar, "Prova sul robot", self._try_behaviour, color="#6b4a1a").pack(side="right", padx=4)
        self.lbl(bar, "poi 'Salva e applica al robot' (scheda Parametri)", text_color=DIM).pack(side="right", padx=8)
        self._fill_behaviours()

    # ---- robot
    def _build_robot(self, t):
        bar = ctk.CTkFrame(t, fg_color=PANEL)
        bar.pack(fill="x")
        self.btn(bar, "Installa e avvia sul Pi", lambda: self.run_tool(["deploy_robot.py"]), color="#6b4a1a").pack(side="left", padx=3, pady=4)
        self.btn(bar, "Ferma sul Pi", lambda: self.run_tool(["deploy_robot.py", "--stop"])).pack(side="left", padx=3)
        self.btn(bar, "Log del Pi", lambda: self.run_tool(["deploy_robot.py", "--log"])).pack(side="left", padx=3)
        self.btn(bar, "RAM del Pi", lambda: self.run_tool(["deploy_robot.py", "--ram"])).pack(side="left", padx=3)
        bar2 = ctk.CTkFrame(t, fg_color=PANEL)
        bar2.pack(fill="x")
        self.btn(bar2, "Avvia simulatori ESP32 + scheda", self.start_sims).pack(side="left", padx=3, pady=4)
        self.btn(bar2, "Chiudi simulatori", self.stop_sims).pack(side="left", padx=3)
        self.lbl(bar2, "(si collegano al Pi indicato in alto; nelle loro finestre: forza, caldo, muto, rumore…)", text_color=DIM).pack(side="left", padx=6)
        self.tool_log = ctk.CTkTextbox(t, fg_color=PANEL2, text_color=FG, font=("Consolas", 11))
        self.tool_log.pack(fill="both", expand=True, pady=6)

    # ================================================================== collegamento
    def _connect_loop(self):
        while True:
            ip = self.v_ip.get().strip()
            if self.robot is None or not self.robot.connected.is_set():
                port = self.cfg.get("pc", {}).get("porta", 8765)
                r = RobotClient(f"ws://{ip}:{port}/", self.cfg["pc"]["chiave"], on_event=lambda e: self._q(self.on_event, e),
                                log=lambda *a: None)
                try:
                    cat = r.connect(timeout=3)
                    self.robot, self.cat = r, cat
                    self.anim.cat = cat
                    self._q(self.on_connected, ip)
                except Exception as ex:
                    self._q(self.on_disconnected, str(ex)[:60])
            time.sleep(2)

    def on_connected(self, ip):
        self.l_conn.configure(text=f"● collegato a {ip}", text_color=OK)
        c = self.cat
        self.cb_comp.configure(values=list(c["comportamenti"]))
        self.cb_sx.configure(values=list(c["occhi"]))
        self.cb_dx.configure(values=list(c["occhi"]))
        self.cb_emo.configure(values=list(c["emozioni"]))
        self.cb_stato.configure(values=list(c["stati"]))
        for v, vals in ((self.v_comp, c["comportamenti"]), (self.v_emo, c["emozioni"]), (self.v_stato, c["stati"])):
            if v.get() not in vals and vals:
                v.set(next(iter(vals)))
        self.event(f"collegato al robot ({len(c['comportamenti'])} comportamenti, {len(c['suoni'])} suoni)", "ok")
        self.brain = None
        from pc.camere import Camere
        self.camere = Camere(ip, c, self.cfg.get("camera", {}).get("porta", 8080))
        self.opt_cam.configure(values=self.camere.nomi())
        if self.v_camsel.get() not in self.camere.nomi():
            self.v_camsel.set(self.camere.principale())
        if len(self.camere.nomi()) > 1:
            self.opt_cam.pack(side="left", padx=6, after=self.v_cam_sw)
        else:
            self.opt_cam.pack_forget()
        if self.v_cam.get():
            self.cam.start(self._url_cam(ip))

    def on_disconnected(self, why):
        self.l_pow.configure(text="⚡ — V    — A    — W", text_color=DIM)
        if not self.l_conn.cget("text").startswith("● non"):
            self.event(f"robot non raggiungibile: {why}", "bad")
        self.l_conn.configure(text="● non collegato", text_color=BAD)

    # ================================================================== comandi
    def esprimi(self, **fields):
        if not self.robot:
            return
        ok, err = self.robot.esprimi(**fields)
        self.event(f"-> esprimi {fields}  {'OK' if ok else 'RIFIUTATO: ' + err}", None if ok else "bad")

    def play_emotion(self):
        clips = (self.cat or {}).get("emozioni", {}).get(self.v_emo.get())
        if clips:
            self.esprimi(suono=random.choice(clips), emozione=self.v_emo.get())

    def stop(self):
        if self.robot:
            threading.Thread(target=self.robot.stop, daemon=True).start()     # PRIMA di tutto: lo STOP non aspetta nient'altro
        # fermare le animazioni attende i loro thread (anche secondi): fuori dal thread della finestra e DOPO aver mandato lo STOP
        threading.Thread(target=lambda: self.anim.ferma(stop_robot=False), daemon=True).start()
        if self.regista and self.regista.active:
            self.regista.active = False                 # fermo subito il ciclo; il Pi chiude la missione con lo stop
            self.regista.info["stato"] = "finita: STOP"
            if self.pilota:
                self.pilota.stop()
        self.event("■ STOP", "bad")

    def _url_cam(self, ip=None):
        """Indirizzo del video della camera scelta nel selettore (con una camera sola: quello di sempre)."""
        ip = ip or self.v_ip.get().strip()
        if self.camere is not None:
            self.camere.host = ip
            return self.camere.url(self.v_camsel.get())
        return f"http://{ip}:{self.cfg.get('camera', {}).get('porta', 8080)}/stream"

    def _campi_camera(self, attiva):
        """Campi del comando 'camera': col nome solo se ci sono piu' camere (un Pi vecchio non lo conosce)."""
        campi = {"attiva": attiva}
        if self.camere is not None and len(self.camere.nomi()) > 1:
            campi["nome"] = self.v_camsel.get()
        return campi

    def _cambia_camera(self, nome):
        """Selettore: si guarda un'altra camera (se e' spenta sul robot, la accendo)."""
        if self.camere is None:
            return
        self.cam.stop()
        attiva = self.camere.attiva(nome)
        self.v_cam.set(attiva)
        if self.robot and not attiva:
            self.robot.send_cmd("camera", attiva=True, nome=nome)
            self.v_cam.set(True)
            self.camere.info.setdefault(nome, {})["attiva"] = True
        self.cam.start(self._url_cam())
        self.event(f"camera: guardo '{nome}'", None)

    def toggle_camera(self):
        on = self.v_cam.get()
        if self.robot:
            self.robot.send_cmd("camera", **self._campi_camera(on))
        if on:
            self.cam.start(self._url_cam())
        else:
            self.cam.stop()
            self.cam_view.configure(image="", text="camera spenta")

    def snapshot(self):
        if self.cam.jpg:
            d = os.path.join(HERE, "foto")
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, time.strftime("walle_%Y%m%d_%H%M%S.jpg"))
            with open(p, "wb") as f:
                f.write(self.cam.jpg)
            self.event(f"foto salvata: {p}", "ok")

    def send_phrase(self):
        text = self.v_phrase.get().strip()
        if not text or not self.robot:
            return
        self.v_phrase.set("")
        self.handle_phrase(text)

    def handle_phrase(self, text):
        """Frase scritta o detta: durante una missione e' un'istruzione per il regista, altrimenti va al cervello."""
        if not self.robot:
            return
        self.robot.show(chat=f"› {text}", tipo="user")
        try:
            from pc.funzioni_memoria import auto_fatto
            auto_fatto(text, self.robot)                                  # "mi piace il caffe'" detto da chi e' stato presentato: lo segna
        except Exception:
            pass
        if self.anim.frase(text):                                     # un'animazione stava aspettando proprio questa frase
            self.robot.show(chat=f"› {text}  (per l'animazione)", tipo="user")
            return
        from pc.funzioni import esegui as esegui_funzione, interpreta as corpo_interpreta
        c = corpo_interpreta(text, self.cat, self.robot.tel)         # "alza il braccio sx", "servo 3 a 20 gradi"...
        if c:
            in_missione = bool(self.regista and self.regista.active)

            def esegui():                                              # in un thread: l'attesa dell'ack non deve bloccare la finestra
                ok, err = esegui_funzione(c, self.robot, self.cat, in_missione)
                self._q(self.llm_line, f"  CORPO: {c['descr']}  {'OK' if ok else 'RIFIUTATO: ' + err}")
                self.robot.show(chat=f"◆ {c['descr']}" + ("" if ok else f"  ! {err}"), tipo="plan" if ok else "err")
            threading.Thread(target=esegui, daemon=True).start()
            return
        from pc.corpo import sembra_corpo
        if sembra_corpo(text, self.cat):                               # parla di un motore ma non l'ho capito: lo dico, non faccio indovinare all'IA
            self.robot.show(chat="! non ho capito il motore: di' es. \"servo 2 a 30\" o \"braccio stepper destro a 30\"", tipo="err")
            self._q(self.llm_line, f"  CORPO: non ho capito quale motore/posizione: {text!r}")
            return
        if self.regista and self.regista.active:
            self._q(self.mis_line, f"› istruzione: {text}")
            self.regista.istruzione(text)
            return
        threading.Thread(target=self._think, args=(text, False), daemon=True).start()

    def _crea_piano(self, richiesta):
        """L'IA crea la funzione (piano a fasi) per il compito detto a voce, la salva nella scheda Animazioni e la esegue."""
        from pc import animazioni as A
        try:
            self.robot.show("penso", "Preparo un piano...", f"◆ preparo un piano per: {richiesta}", "plan")
            g, errs, piano = self.ensure_brain().crea_animazione(richiesta, self.cat)
            if not g or errs:
                self._q(self.llm_line, f"  piano dell'IA non valido: {errs}")
                return
            g = A.salva_creata(g, richiesta)
            self._q(self.tab_anim.ricarica)
            ok, err = self.anim.avvia(g)
            self._q(self.llm_line, f"  piano dell'IA '{g['nome']}' ({len(g['fasi'])} fasi, salvato nella scheda Animazioni): {'parte' if ok else 'NON PARTE: ' + err}")
        except Exception as ex:
            self._q(self.llm_line, f"  piano dell'IA: errore {ex}")

    def _anim_perc(self, ensure=False):
        """Per le condizioni di visione delle animazioni: la percezione dell'app (la accende, se serve, e aspetta)."""
        if ensure and self.perc is None:
            if not getattr(self, "_anim_perc_acceso", False):          # la accendo una volta sola
                self._anim_perc_acceso = True
                self._q(self.v_ai.set, True)
                self._q(self.toggle_perception)
            for _ in range(150):
                if self.perc is not None:
                    break
                time.sleep(0.1)
        return self.perc

    def ensure_brain(self):
        if self.brain is None:
            model = pick_model(self.v_api.get().strip())
            self.brain = Cervello(self.v_api.get().strip(), model, self.cat, parla=True)
            self._q(lambda: self.l_llm.configure(text=f"modello: {model}", text_color=OK))
        return self.brain

    def _think(self, text, from_robot):
        try:
            self.ensure_brain()
            self.robot.show("penso", "Sto pensando…")
            ctx = self.robot.context_text() + " | " + self.umore.testo()
            if self.perc and self.perc.scene:
                ctx += " | " + self.perc.summary_text()
            try:                                                            # memoria RAG: persone che conosce, ricordi pertinenti, ultime cose fatte
                from pc import persone as _pers
                from pc.memoria import memoria as _memoria
                _m = _memoria()
                if _m is not None:
                    _cur = _pers.persona_corrente()
                    _ric = _m.contesto(text, persone=list(dict.fromkeys(([_cur] if _cur is not None else []) + _pers.presenti()))[:3], max_chars=650)
                    if _ric:
                        ctx += " | ricordi: " + _ric
            except Exception:
                pass
            image = None
            if not from_robot and self.cam.jpg and any(w in text.lower() for w in ("vedi", "guarda", "davanti", "cos'è", "cosa c'è")):
                import base64
                im = Image.open(io.BytesIO(self.cam.jpg)).convert("RGB")
                im.thumbnail((768, 768))
                out = io.BytesIO()
                im.save(out, "JPEG", quality=85)
                image = base64.b64encode(out.getvalue()).decode()
            self._q(self.llm_line, f"› {text}" + ("  (con la camera)" if image else ""))
            if not from_robot and image is None:                   # la frase chiede una delle animazioni dell'utente?
                nome = self.brain.scegli_animazione(text)
                if nome != "nessuna":
                    ok, err = self.anim.avvia(nome)
                    self._q(self.llm_line, f"  animazione scelta dall'IA: {nome}  {'OK' if ok else 'NON PARTE: ' + err}")
                    self.robot.show(chat=f"◆ animazione '{nome}'" + ("" if ok else f"  ! {err}"), tipo="plan" if ok else "err")
                    self.robot.show("ascolto", "")
                    return
            plan = self.brain.decide(("[evento dal robot] " if from_robot else "") + text, ctx, image)
            shown = {k: v for k, v in plan.items() if not k.startswith("_")}
            self._q(self.llm_line, f"  LLM {plan['_secondi']}s: {json.dumps(shown, ensure_ascii=False)}"
                    + (f"  corretti: {plan['_corretto']}" if plan["_corretto"] else ""))
            rid = self.registro.log("decisione", {"frase": text, "da_robot": from_robot, "contesto": ctx, "risposta": shown,
                                                  "secondi": plan["_secondi"], "corretti": plan["_corretto"],
                                                  "modello": self.brain.model}, jpg=self.cam.jpg if image else None)
            self._q(lambda: self.l_reg.configure(text=f"registro: {rid}"))
            self.robot.show(chat=f"◆ {plan['comportamento']} · {plan['emozione']} · occhi {plan['occhi_sx']}/{plan['occhi_dx']}"
                            + (f" · missione {plan['missione']}" if plan["missione"] != "nessuna" else "")
                            + f"  ({plan['_secondi']:.1f}s)", tipo="plan")
            if plan["ferma"]:
                self.robot.stop()
            cmd = self.brain.to_command(plan)
            mis = plan["missione"]
            if mis == "piano":
                cmd.pop("comportamento", None)
                cmd.pop("stato", None)
            if mis in ("avanti", "esplora", "cerca", "segui"):
                # con una missione il pilota guida: tolgo i comportamenti che userebbero i cingoli
                if cmd.get("comportamento") not in self.cat.get("comportamenti_fermi", []):
                    cmd.pop("comportamento", None)
                cmd.pop("stato", None)
            anim = plan.get("animazione", "nessuna")
            if anim != "nessuna":                          # l'IA ha scelto un'animazione a fasi
                cmd.pop("comportamento", None)
                cmd.pop("stato", None)
            ok, err = self.robot.esprimi(**cmd)
            if anim != "nessuna":
                ok2, err2 = self.anim.avvia(anim)
                self._q(self.llm_line, f"  animazione scelta dall'IA: {anim}  {'OK' if ok2 else 'NON PARTE: ' + err2}")
            if not ok:
                self._q(self.llm_line, f"  rifiutato dal robot: {err}")
            if plan["parla"]:
                self.robot.show(chat="WALL-E: " + plan["parla"], tipo="say")
            if mis == "piano":
                threading.Thread(target=self._crea_piano, args=(text,), daemon=True).start()
            if mis in ("avanti", "esplora", "cerca", "segui"):
                self._q(self.start_mission, mis, plan["obiettivo"])
            elif mis == "fine_missione":
                self._q(self.end_mission, "chiesto a voce")
            if self.voce:
                self.voce.apri_conversazione()
            self.robot.show("ascolto", "")
        except Exception as ex:
            msg = str(ex)[:50]                           # (dentro il lambda `ex` non esiste piu': Python lo cancella a fine except)
            self.brain = None
            self.robot.show("errore", "L'IA non risponde")
            self._q(lambda: self.l_llm.configure(text=f"LLM non disponibile: {msg}", text_color=BAD))

    # ================================================================== percezione, missioni, voce
    def toggle_perception(self):
        if self.v_ai.get():
            if self.perc is None and not self._perc_caricamento:
                self._perc_caricamento = True
                self.event("carico la visione AI (YOLO26n + profondità) sulla GPU…", "warn")
                threading.Thread(target=self._start_perception, daemon=True).start()
        else:
            self.perc_stop.set()
            self.perc = None
            self._anim_perc_acceso = False
            if self.regista and self.regista.active:
                self.end_mission("visione spenta")

    def _start_perception(self):
        # Un evento di stop PER OGNI istanza, creato prima del caricamento (che dura secondi): se nel frattempo si spegne la visione,
        # il caricamento finito non deve partire; e un'istanza vecchia non resta mai con un evento "orfano" che nessuno puo' fermare.
        ev = self.perc_stop = threading.Event()
        try:
            from pc.percezione import Percezione
            p = Percezione(profondita="fusione")
            if ev.is_set():
                self._q(self.event, "visione AI spenta durante il caricamento", "warn")
                return
            self.perc = p
            threading.Thread(target=p.run, args=(self.cam, None, ev), daemon=True).start()
            self._q(self.event, "visione AI attiva", "ok")
        except Exception as ex:
            self._perc_fallita = True
            self._q(self.event, f"visione AI non disponibile: {ex}", "bad")
            self._q(self.v_ai.set, False)
        finally:
            self._perc_caricamento = False

    def start_mission(self, tipo, obiettivo=""):
        if not self.robot or not self.robot.connected.is_set():
            self.event("missione: robot non collegato", "bad")
            return
        if tipo == "cerca" and not obiettivo:
            obiettivo = "qualcosa di interessante"
        if self.perc is None:
            if self._perc_fallita:                        # il caricamento e' fallito: non si riprova all'infinito ogni 1,5 s
                self._perc_fallita = False
                self.event("missione annullata: la visione AI non si e' avviata", "bad")
                return
            if not self._perc_caricamento:
                self.v_ai.set(True)
                self.toggle_perception()
                self.event("missione: aspetto che la visione AI sia pronta…", "warn")
            self.after(1500, lambda: self.start_mission(tipo, obiettivo))
            return
        threading.Thread(target=self._start_mission_bg, args=(tipo, obiettivo), daemon=True).start()

    def _start_mission_bg(self, tipo, obiettivo):
        try:
            brain = self.ensure_brain()
            if self.pilota is None:
                self.pilota = Pilota(self.robot, self.perc, log=lambda *a: None)
            self.pilota.robot, self.pilota.perc = self.robot, self.perc
            if self.regista is None or self.regista.robot is not self.robot or self.regista.perc is not self.perc:
                self.regista = Regista(brain.api, brain.model, self.cat, self.robot, self.perc, self.pilota, self.umore,
                                       self.registro, reader=self.cam,
                                       log=lambda *a: self._q(self.mis_line, " ".join(str(x) for x in a)),
                                       on_update=lambda info: self._q(self.on_mission_update, info))
            self.regista.start(tipo, obiettivo)
        except Exception as ex:
            self._q(self.event, f"missione non partita: {ex}", "bad")

    def end_mission(self, motivo="stop"):
        if self.regista and self.regista.active:
            threading.Thread(target=self.regista.stop, args=(motivo,), daemon=True).start()

    def on_mission_update(self, info):
        self.mission_info = info
        if info.get("attiva"):
            dur = int(time.time() - info.get("inizio", time.time()))
            self.l_mis.configure(text=f"MISSIONE {info['tipo'].upper()} · {info['obiettivo']} · {dur} s · {info['passi']} passi")
        else:
            self.l_mis.configure(text=f"nessuna missione ({info.get('stato', '')})")
        u = info.get("ultima") or {}
        if u.get("osservazione"):
            self.l_obs.configure(text=f"“{u['osservazione']}”  ({u.get('secondi')} s)")

    def mis_line(self, text):
        self.mis_log.insert("end", time.strftime("%H:%M:%S ") + text + "\n")
        self.mis_log.see("end")

    def feedback(self, voto):
        rid = self.registro.last_id
        if not rid:
            self.event("nessuna decisione da giudicare", "warn")
            return
        self.registro.feedback(rid, voto, self.v_corr.get().strip())
        self.event(f"giudizio {'👍' if voto > 0 else '👎'} salvato per {rid}" + (f": {self.v_corr.get().strip()}" if self.v_corr.get().strip() else ""), "ok")
        self.v_corr.set("")

    def toggle_voice(self):
        if self.v_mic.get():
            from pc.voce import Voce
            r = lambda: self.robot   # noqa: E731
            self.voce = Voce(on_frase=lambda t: self._q(self.handle_phrase, t),
                             on_stop=lambda t: self._q(self.voice_stop, t),
                             on_fase=lambda f, tx="": (r() and r().show(f, tx), self._q(self.l_llm.configure, text=f"microfono: {f} {tx}")),
                             on_livello=lambda v: r() and r().notify("mic", livello=v),
                             on_ignorata=lambda t: r() and r().show(chat=f"› {t}  (non usata)", tipo="ign"),
                             log=lambda *a: self._q(self.llm_line, "  " + " ".join(str(x) for x in a)))
            self.voce.start()
            self.event("microfono Kinect acceso: di' “Wall-E” e parla", "ok")
        elif self.voce:
            self.voce.stop()
            self.voce = None
            self.event("microfono spento")

    def voice_stop(self, text):
        self.event(f"stop a voce: {text}", "bad")
        self.end_mission("stop a voce")
        self.stop()

    def llm_line(self, text):
        self.llm_log.insert("end", text + "\n")
        self.llm_log.see("end")

    # ================================================================== eventi dal robot
    def on_event(self, e):
        ev = e["evt"]
        if ev == "STATO":
            self.l_state.configure(text=e.get("stato", ""))
            return
        if ev == "SALUTE":
            self.salute = e
            procs = e.get("processi", {})
            self.l_procs.configure(text="processi: " + "  ".join(f"{'●' if v == 'ok' else '✖'} {k}" for k, v in procs.items()),
                                   text_color=OK if all(v == "ok" for v in procs.values()) else BAD)
            return
        if ev == "CAMERA":
            if self.camere is not None:
                nome = self.camere.evento(e)
                if nome == self.v_camsel.get():
                    self.v_cam.set(bool(e.get("attiva")))
            else:
                self.v_cam.set(bool(e.get("attiva")))
            return
        extra = {k: v for k, v in e.items() if k not in ("v", "t", "ts", "id", "evt", "_ricevuto", "dev")}
        bad = ev in ("TEMP_ALTA", "NON_RISPONDE", "COMPORTAMENTO_FALLITO", "DISPOSITIVO_MUTO", "WATCHDOG", "COMANDO_RIFIUTATO")
        self.event(f"<- {ev} {json.dumps(extra, ensure_ascii=False)}", "bad" if bad else ("warn" if ev in ("LIMITE", "FORZA", "RIFLESSO") else None))
        if ev in ("FORZA", "TEMP_ALTA", "NON_RISPONDE", "COMPORTAMENTO_FALLITO", "DISPOSITIVO_MUTO", "WATCHDOG"):
            self.registro.log("evento", {"evento": ev, **extra})
        if self.regista and self.regista.active:       # durante una missione ci pensa il regista
            self.regista.evento(e)
            return
        self.umore.evento(ev)
        if self.v_react.get() and ev in ("FORZA", "TEMP_ALTA", "NON_RISPONDE", "COMPORTAMENTO_FALLITO") and self.robot:
            txt = {"FORZA": f"qualcuno ti stringe/spinge: {e.get('parte')} (forza {e.get('val')} kg*cm)",
                   "TEMP_ALTA": f"il motore {e.get('parte')} e' troppo caldo e si e' spento",
                   "NON_RISPONDE": f"il motore {e.get('parte')} non risponde piu'",
                   "COMPORTAMENTO_FALLITO": f"il movimento '{e.get('comportamento')}' non e' riuscito: {e.get('motivo')}"}[ev]
            threading.Thread(target=self._think, args=(txt, True), daemon=True).start()

    def event(self, text, tag=None):
        self.events.insert("1.0", time.strftime("%H:%M:%S  ") + text + "\n", tag or ())
        if int(self.events.index("end").split(".")[0]) > 400:
            self.events.delete("400.0", "end")

    # ================================================================== ciclo
    def tick(self):
        """Aggiorna la finestra 20 volte al secondo. Un errore in UN giro (telemetria strana, immagine) non deve fermare per sempre
        l'aggiornamento di coda, camera, telemetria e stato dello STOP: il prossimo giro e' sempre pianificato."""
        try:
            self._tick_corpo()
        except Exception as ex:
            print("errore GUI (tick):", repr(ex))
        self.after(50, self.tick)

    def _tick_corpo(self):
        with self.qlock:
            items, self.q = self.q, []
        for fn, a in items:
            try:
                fn(*a)
            except Exception as ex:
                print("errore GUI:", ex)
        if self.robot and self.robot.connected.is_set():
            tel = self.robot.tel or {}
            self.l_state.configure(text=tel.get("stato", ""))
            self.l_moving.configure(text=f"▶ {tel['comportamento']}" if tel.get("comportamento") else "")
            p = tel.get("pi") or {}
            if p.get("W") is not None:
                stima = p.get("fonte") == "stima"
                sott = p.get("sottotensione")
                col = BAD if sott else (WARN if p["W"] >= 4.0 else OK)
                self.l_pow.configure(text=f"⚡ {p['V']:.2f} V   {p['A']:.2f} A   {p['W']:.1f} W" + (" (stima)" if stima else "")
                                     + ("  ⚠ SOTTOTENSIONE" if sott else ""), text_color=col)
            devs = tel.get("dispositivi", {})
            if devs:
                self.l_devs.configure(text="dispositivi: " + "   ".join(f"{k}: {v}" for k, v in devs.items()),
                                      text_color=OK if all(v == "ok" for v in devs.values()) else BAD)
            for mid, s in (tel.get("dati") or {}).items():
                if self.mt.exists(mid):
                    v = list(self.mt.item(mid, "values"))
                    pos = s.get("pos")
                    v[2:] = [("" if pos is None else (f"{pos:.1f}" if isinstance(pos, float) else pos)),
                             "" if s.get("temp") is None else s["temp"], "" if s.get("coppia") is None else s["coppia"],
                             s.get("stato") or "", s.get("src", "")]
                    bad = s.get("stato") in ("TEMP_ALTA", "NON_RISPONDE", "NON_AZZERATO")
                    self.mt.item(mid, values=v, tags=("bad",) if bad else (("move",) if s.get("stato") in ("MOVIMENTO", "AVANTI", "INDIETRO") else ()))
        self._draw_camera()
        self._tick_mission()

    def _tick_mission(self):
        now = time.time()
        if now - getattr(self, "_mood_t", 0) < 0.5:
            return
        self._mood_t = now
        self.umore.tick()
        for k, b in self.mood_bars.items():
            b.set(self.umore.v[k])
        self.l_mood.configure(text=f"umore: {self.umore.dominante()}")
        p = self.pilota
        if p:
            self.l_pil.configure(text=f"pilota: {p.goal['modo']} {p.goal['bersaglio'] or ''} · v{p.goal['velocita']} · "
                                      f"cingoli SX {p.cmd[0]:+d} DX {p.cmd[1]:+d} · {p.reason}")
        if self.regista and self.regista.active and self.mission_info.get("inizio"):
            i = self.mission_info
            self.l_mis.configure(text=f"MISSIONE {i['tipo'].upper()} · {i['obiettivo']} · {int(now - i['inizio'])} s · "
                                      f"{self.regista.info.get('passi', 0)} passi")

    def _draw_camera(self):
        c = self.cam
        if not self.v_cam.get():
            return
        if c.jpg and c.n != self.cam_last:
            self.cam_last = c.n
            try:
                img = Image.open(io.BytesIO(c.jpg))
                W, H = max(50, self.cam_view.winfo_width()), max(50, self.cam_view.winfo_height())
                k = min(W / img.width, H / img.height)
                img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.BILINEAR)
                sc = self.perc.scene if self.perc else None
                if sc and time.time() - sc["t"] < 1.0:
                    img = self._overlay(img.convert("RGB"), sc)
                self.cam_photo = ImageTk.PhotoImage(img)
                self.cam_view.configure(image=self.cam_photo, text="")
            except Exception:
                pass
        txt = f"camera {c.fps:.0f} fps" if c.fps else (c.err[:50] if c.err else "")
        if self.perc and self.perc.scene:
            s = self.perc.scene
            txt += f" · visione {s.get('fps', 0):.0f} fps · {s['ms']['yolo'] + s['ms']['prof']:.0f} ms"
        self.l_fps.configure(text=txt)

    def _overlay(self, img, sc):
        """Disegna la scena sopra il video: riquadri, settori (distanza), direzione libera, comandi del pilota."""
        from PIL import ImageDraw
        W, H = img.size
        if self.v_depth.get() and sc.get("profondita") is not None:
            import numpy as np
            d = sc["profondita"]
            near = 1 - (d - d.min()) / max(1e-6, float(d.max() - d.min()))
            rgb = np.stack([near * 255, near * 120, (1 - near) * 90], -1).astype("uint8")
            dm = Image.fromarray(rgb).resize((W // 3, H // 3), Image.NEAREST)
            img.paste(dm, (W - W // 3 - 6, 6))
        dr = ImageDraw.Draw(img, "RGBA")
        for o in sc["oggetti"]:
            x0, y0, x1, y1 = o["box"][0] * W, o["box"][1] * H, o["box"][2] * W, o["box"][3] * H
            col = (255, 90, 60, 255) if o["classe"] == "person" else (255, 190, 50, 255)
            dr.rectangle((x0, y0, x1, y1), outline=col, width=3)
            lab = f"{o['classe']} {o['conf']:.2f}" + (f" · {o['dist']} m" if "dist" in o and sc.get("metrica") else "")
            dr.rectangle((x0, max(0, y0 - 18), x0 + 8 * len(lab), y0), fill=(0, 0, 0, 160))
            dr.text((x0 + 3, max(0, y0 - 16)), lab, fill=col)
        sec = sc.get("settori") or {}
        for i, s in enumerate(("sinistra", "centro", "destra")):
            v = sec.get(s)
            if v is None:
                continue
            ok = v >= sc.get("soglia", 0.8)
            x0 = i * W / 3
            dr.rectangle((x0 + 4, H - 26, x0 + W / 3 - 4, H - 6), fill=(40, 200, 80, 110) if ok else (230, 60, 50, 150))
            dr.text((x0 + 10, H - 22), f"{s} {v}{' m' if sc.get('metrica') else ''}", fill=(255, 255, 255, 255))
        free = sc.get("direzione_libera")
        cx = {"sinistra": W / 6, "centro": W / 2, "destra": 5 * W / 6}.get(free)
        if cx:
            dr.polygon([(cx, H - 70), (cx - 14, H - 40), (cx + 14, H - 40)], fill=(90, 255, 120, 200))
        if self.pilota and self.regista and self.regista.active:
            sx, dx = self.pilota.cmd
            dr.rectangle((6, 6, 330, 30), fill=(0, 0, 0, 150))
            dr.text((12, 11), f"PILOTA {self.pilota.goal['modo']}  SX {sx:+d}  DX {dx:+d}", fill=(255, 200, 80, 255))
        if sc.get("ostacolo_vicino"):
            dr.rectangle((W / 2 - 80, H / 2 - 14, W / 2 + 80, H / 2 + 14), fill=(200, 30, 30, 170))
            dr.text((W / 2 - 60, H / 2 - 6), "OSTACOLO VICINO", fill=(255, 255, 255, 255))
        return img

    # ================================================================== parametri
    def _fill_params(self):
        self.pm.delete(*self.pm.get_children())
        for mid, m in self.cfg["motori"].items():
            self.pm.insert("", "end", iid=mid, values=[mid] + [m.get(k, "") for k in self.pm["columns"][1:]])
        for tbl, sec in ((self.ps, "stati"), (self.po, "occhi")):
            tbl.delete(*tbl.get_children())
            for k, v in self.cfg.get(sec, {}).items():
                tbl.insert("", "end", iid=k, values=(k, v))
        self.pr.delete(*self.pr.get_children())
        for ev, r in self.cfg.get("riflessi", {}).items():
            if not ev.startswith("_"):
                self.pr.insert("", "end", iid=ev, values=(ev, r.get("occhi", ""), r.get("emozione", "")))
        self._loading = True
        for (sec, key), v in self.gen_vars.items():
            val = self.cfg.get(sec, {}).get(key, "")
            v.set(json.dumps(val) if isinstance(val, bool) else str(val))
        self._loading = False

    def mark_dirty(self):
        self.dirty = True
        self.l_dirty.configure(text="● modifiche non salvate")

    def _edit_motor(self, mid, col, val):
        self.cfg["motori"][mid][col] = val if col == "giunto" else num(val)
        self.mark_dirty()

    def _edit_kv(self, sec, key, val):
        self.cfg[sec][key] = val
        self.mark_dirty()

    def _kv_add(self, sec, var):
        k = var.get().strip()
        if not NAME_RE.match(k) or k in self.cfg[sec]:
            messagebox.showerror("Nome non valido", "Usa solo minuscole, cifre e _, e un nome che non esiste gia'.")
            return
        self.cfg[sec][k] = "descrizione…"
        var.set("")
        self._fill_params()
        self.mark_dirty()

    def _kv_del(self, sec, tbl):
        for k in tbl.selection():
            self.cfg[sec].pop(k, None)
        self._fill_params()
        self.mark_dirty()

    def _edit_reflex(self, ev, col, val):
        self.cfg["riflessi"][ev][col] = val
        self.mark_dirty()

    def _edit_general(self, sec, key, val):
        if getattr(self, "_loading", False):
            return
        if val in ("true", "false"):
            v = val == "true"
        else:
            v = num(val)
        self.cfg.setdefault(sec, {})[key] = v
        self.mark_dirty()

    def save_cfg(self, quiet=False):
        self._commit_behaviour(quiet=True)
        errs = validate_cfg(self.cfg)
        hard = [e for e in errs if "verra' tagliato" not in e]
        if hard:
            messagebox.showerror("Parametri non validi", "Correggi prima:\n\n" + "\n".join(hard[:25]))
            return False
        if errs and not quiet and not messagebox.askyesno("Avvisi", "\n".join(errs[:20]) + "\n\nSalvo lo stesso?"):
            return False
        save_raw(self.cfg)
        self.dirty = False
        self.l_dirty.configure(text="salvato (copia di sicurezza in config/backup)")
        self._fill_motor_rows()
        self.event("parametri salvati in config/robot.json", "ok")
        return True

    def reload_cfg(self):
        if self.dirty and not messagebox.askyesno("Ricarica", "Perdi le modifiche non salvate. Continuo?"):
            return
        self.cfg = load_raw()
        self.dirty = False
        self.l_dirty.configure(text="")
        self._fill_params()
        self._fill_behaviours()

    def apply_to_robot(self):
        if self.save_cfg(quiet=True):
            self.event("applico al robot: copio la configurazione e riavvio il programma sul Pi…", "warn")
            self.brain = None
            self.run_tool(["deploy_robot.py"])

    # ================================================================== comportamenti
    def _fill_behaviours(self):
        self.bl.delete(0, "end")
        for n in self.cfg["comportamenti"]:
            self.bl.insert("end", n)
        self.cur_behaviour = None
        self.l_bname.configure(text="")
        self.btext.delete("1.0", "end")

    def _select_behaviour(self):
        sel = self.bl.curselection()
        if not sel:
            return
        if self.cur_behaviour:
            self._commit_behaviour(quiet=True)
        name = self.bl.get(sel[0])
        self.cur_behaviour = name
        b = self.cfg["comportamenti"][name]
        self.l_bname.configure(text=name)
        self.v_bdesc.set(b.get("descrizione", ""))
        self.btext.delete("1.0", "end")
        self.btext.insert("1.0", "\n".join(json.dumps(f, ensure_ascii=False) for f in b.get("fotogrammi", [])))
        self.l_berr.configure(text="")

    def _parse_frames(self):
        frames = []
        for i, line in enumerate(self.btext.get("1.0", "end").splitlines(), 1):
            line = line.strip().rstrip(",")
            if not line:
                continue
            try:
                frames.append(json.loads(line))
            except json.JSONDecodeError as ex:
                raise ValueError(f"riga {i}: JSON non valido ({ex.msg})")
        return frames

    def _check_behaviour(self):
        try:
            errs = validate_frames(self._parse_frames(), self.cfg["motori"])
        except ValueError as ex:
            errs = [str(ex)]
        self.l_berr.configure(text="\n".join(errs) if errs else "✓ nessun errore", text_color=BAD if errs else OK)
        return not [e for e in errs if "verra' tagliato" not in e]

    def _commit_behaviour(self, quiet=False):
        name = self.cur_behaviour
        if not name:
            return True
        try:
            frames = self._parse_frames()
        except ValueError as ex:
            if not quiet:
                self.l_berr.configure(text=str(ex), text_color=BAD)
            return False
        b = self.cfg["comportamenti"][name]
        if frames != b.get("fotogrammi") or self.v_bdesc.get() != b.get("descrizione", ""):
            b["fotogrammi"], b["descrizione"] = frames, self.v_bdesc.get()
            self.mark_dirty()
        if not quiet:
            self._check_behaviour()
        return True

    def _new_behaviour(self, copy_of=None):
        d = ctk.CTkInputDialog(text="Nome del nuovo comportamento (minuscole, cifre, _):", title="Nuovo comportamento")
        name = (d.get_input() or "").strip()
        if not name:
            return
        if not NAME_RE.match(name) or name in self.cfg["comportamenti"]:
            messagebox.showerror("Nome non valido", "Solo minuscole, cifre e _, e non gia' esistente.")
            return
        src = self.cfg["comportamenti"].get(copy_of) if copy_of else None
        self.cfg["comportamenti"][name] = json.loads(json.dumps(src)) if src else \
            {"descrizione": "descrivi cosa fa", "fotogrammi": [{"durata_ms": 800, "pose": {}}]}
        self._fill_behaviours()
        idx = list(self.cfg["comportamenti"]).index(name)
        self.bl.selection_set(idx)
        self._select_behaviour()
        self.mark_dirty()

    def _dup_behaviour(self):
        if self.cur_behaviour:
            self._commit_behaviour(quiet=True)
            self._new_behaviour(copy_of=self.cur_behaviour)

    def _del_behaviour(self):
        n = self.cur_behaviour
        if n and n not in ("nessuno", "riposo") and messagebox.askyesno("Elimina", f"Elimino il comportamento '{n}'?"):
            self.cfg["comportamenti"].pop(n)
            self._fill_behaviours()
            self.mark_dirty()

    def _try_behaviour(self):
        if not self._commit_behaviour() or not self._check_behaviour():
            return
        n = self.cur_behaviour
        if self.cat and n in self.cat["comportamenti"] and not self.dirty:
            self.esprimi(comportamento=n)
        elif messagebox.askyesno("Prova", "Il robot non ha ancora questa versione del comportamento.\n"
                                          "Salvo, applico al robot (riavvio ~15 s) e poi lo provo?"):
            self.apply_to_robot()
            self.after(20000, lambda: self.esprimi(comportamento=n))

    # ================================================================== strumenti
    def run_tool(self, args):
        def run():
            self._q(self.tool_line, f"\n$ python {' '.join(args)}")
            p = subprocess.Popen([sys.executable] + args, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace",
                                 env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in p.stdout:
                self._q(self.tool_line, line.rstrip())
            p.wait()
            self._q(self.tool_line, f"(finito, codice {p.returncode})")
        threading.Thread(target=run, daemon=True).start()

    def tool_line(self, text):
        self.tool_log.insert("end", re.sub(r"\x1b\[[0-9;]*m", "", text) + "\n")
        self.tool_log.see("end")

    def start_sims(self):
        if any(p.poll() is None for p in self.sims):
            self.event("simulatori gia' avviati", "warn")
            return
        ip = self.v_ip.get().strip()
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        for script, title in (("esp32_sim.py", "ESP32 simulato"), ("scheda_sim.py", "scheda simulata")):
            self.sims.append(subprocess.Popen([sys.executable, os.path.join("sim", script), "--collega", ip],
                                              cwd=HERE, creationflags=flags))
        self.event(f"simulatori avviati (si collegano a {ip})", "ok")

    def stop_sims(self):
        for p in self.sims:
            if p.poll() is None:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        self.sims = []
        self.event("simulatori chiusi")

    def on_close(self):
        if self.dirty and not messagebox.askyesno("Esci", "Ci sono parametri non salvati. Esco lo stesso?"):
            return
        if self.regista and self.regista.active:
            self.regista.stop("app chiusa")
        self.anim.ferma(stop_robot=True)                 # un'animazione in corso non resta orfana
        if self.voce:
            self.voce.stop()
        self.perc_stop.set()
        self.cam.stop()
        if self.robot:
            self.robot.close()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
