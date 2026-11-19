#!/usr/bin/env python3
"""WALL-E Display - lo schermo verticale che sta sul busto di WALL-E.

Non e' un programma: e' una lamiera arancione ammaccata con scritte nere incise, come il corpo del robot.
Si disegna tutto su un'unica superficie (niente finestre, pulsanti o loghi, tranne il WALL·E rosso in basso a destra):
  - stato in tempo reale (in ascolto, ti sento, capisco le parole, penso, preparo il suono, suono, parlo...)
  - un "occhio" a LED che pulsa a ritmo del suono, colorato con l'emozione attuale
  - la chat compatta: cosa senti, cosa ha capito (con i tempi), cosa fa

Uso:
  python walle_display.py                 finestra verticale (sul robot: schermo intero con F11)
  python walle_display.py --senza-mic     scrivi le frasi (Invio) invece di parlare
  python walle_display.py --senza-bordo   senza bordo finestra, trascinabile
  + tutte le opzioni di assistente.py (--muto, --volume 0.5, ...)
Comandi: Esc ferma tutto - Spazio ascolto on/off - M solo suoni - Su/Giu volume - Invio scrivi una frase
         F11 schermo intero - clic destro menu.
Font: se in assets/fonts c'e' un .ttf (es. Michroma) lo usa per i titoli, altrimenti Bahnschrift con lettere spaziate.
"""
import ctypes
import math
import os
import queue
import threading
import time
import tkinter as tk
import tkinter.font as tkfont

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageTk

import assistente as asm
import audiofx as fxm
import walle_studio as ws

try:                                    # nitido sugli schermi ad alta risoluzione
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

# ---- colori: lamiera arancione, scritte nere, LED
INK = "#120c05"          # nero caldo delle scritte
INK2 = "#4a2a0c"         # marrone scuro (testi secondari)
INK3 = "#7a1f0c"         # rosso ruggine (suoni)
SOCKET = "#1a120a"       # fondo scuro di occhio e onda
AMBER = "#ffb52e"
LED_ON = "#8cff3a"
STATES = {   # stato -> (colore LED, titolo)
    "avvio": ("#4ad6ff", "Mi sveglio"),
    "ascolto": ("#8cff3a", "In ascolto"),
    "voce": ("#ffe14d", "Ti sento"),
    "trascrivo": ("#4ad6ff", "Capisco le parole"),
    "penso": ("#c39bff", "Sto pensando"),
    "carico": ("#ffe14d", "Preparo il suono"),
    "suono": ("#ffe14d", "Suono"),
    "parlo": ("#ffe14d", "Parlo"),
    "animazione": ("#ffe14d", "Animazione"),
    "pausa": ("#6b5a45", "Ascolto in pausa"),
    "errore": ("#ff4d3d", "Problema"),
}
TAGS = {  # tipo di riga di chat -> (font, colore)
    "user": ("txt", INK), "ign": ("ign", INK2), "plan": ("tiny", INK2), "play": ("txt", INK3),
    "say": ("say", INK), "sys": ("tiny", INK2), "err": ("say", "#8b0000"),
}


def blend(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def register_fonts():
    """Carica i .ttf/.otf di assets/fonts solo per questo programma."""
    d = os.path.join(ws.ASSETS, "fonts")
    if os.path.isdir(d):
        for f in os.listdir(d):
            if f.lower().endswith((".ttf", ".otf")):
                try:
                    ctypes.windll.gdi32.AddFontResourceExW(os.path.join(d, f), 0x10, 0)
                except Exception:
                    pass


# ================================================================== lamiera
def make_texture(W, H):
    """Lamiera arancione bitorzoluta: rilievo a piu' scale, crateri/ammaccature illuminati da alto-sinistra,
    zone incavate piu' marroncine, piccole macchie di ruggine, grana fine e bordi consumati."""
    rng = np.random.default_rng(11)          # stesso aspetto ogni volta

    def noise(sw, sh):
        a = rng.random((max(sh, 2), max(sw, 2))).astype(np.float32)
        im = Image.fromarray((a * 255).astype("uint8")).resize((W, H), Image.BICUBIC)
        return np.asarray(im, dtype=np.float32) / 255

    # rilievo: colline a piu' scale + crateri
    h = (0.42 * noise(W // 46 + 2, H // 46 + 2) + 0.30 * noise(W // 19 + 2, H // 19 + 2)
         + 0.18 * noise(W // 8 + 2, H // 8 + 2) + 0.10 * noise(W // 3 + 2, H // 3 + 2))
    cr = Image.new("L", (W, H), 0)
    dr = ImageDraw.Draw(cr)
    for _ in range(int(W * H / 6500)):
        r = int(rng.integers(7, 30))
        x, y = int(rng.integers(0, W)), int(rng.integers(0, H))
        dr.ellipse((x - r, y - r * rng.uniform(0.6, 1.0), x + r, y + r * rng.uniform(0.6, 1.0)), fill=int(rng.integers(90, 255)))
    cr = np.asarray(cr.filter(ImageFilter.GaussianBlur(3.2)), np.float32) / 255
    h = h - 0.55 * cr                                        # i crateri sono incavi
    gy, gx = np.gradient(h)
    shade = -(gx + gy)
    shade = shade / (float(shade.std()) + 1e-6) * 15        # luce da alto-sinistra, contrasto stabile
    depth = np.clip((0.52 - h) * 2.4, 0, 1)                 # piu' incavato = piu' marroncino
    base = np.array([232, 142, 42], np.float32)             # arancione
    brown = np.array([160, 86, 32], np.float32)             # marroncino
    tb = (depth * 0.60 + np.clip((noise(W // 90 + 2, H // 90 + 2) - 0.5) * 0.5, 0, 0.2))[..., None]
    img = base * (1 - tb) + brown * tb
    img = img + shade[..., None] * np.array([1.0, 0.85, 0.6], np.float32)
    img *= (0.95 + 0.10 * noise(W // 24 + 2, H // 24 + 2))[..., None]
    img += ((noise(W // 2 + 2, H // 2 + 2) - 0.5) * 12)[..., None]               # grana fine
    rust = (np.clip((noise(W // 34 + 2, H // 34 + 2) - 0.70) * 6, 0, 1) * 0.42)[..., None]
    img = img * (1 - rust) + np.array([118, 58, 24], np.float32) * rust         # piccole macchie di ruggine
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.minimum.reduce([xx, W - 1 - xx, yy, H - 1 - yy]).astype(np.float32)
    edge = np.clip(1 - d / (0.07 * min(W, H)), 0, 1) ** 1.6
    img *= (1 - 0.34 * edge)[..., None]                                          # bordi scuriti
    out = Image.fromarray(np.clip(img, 0, 255).astype("uint8")).convert("RGBA")
    sc = ImageDraw.Draw(out, "RGBA")
    for _ in range(int(W * H / 30000)):                                         # graffi
        x, y = int(rng.integers(0, W)), int(rng.integers(0, H))
        L = int(rng.integers(6, 22))
        a = rng.uniform(-0.7, 0.7)
        sc.line((x, y, x + L * math.cos(a), y + L * math.sin(a)), fill=(255, 205, 150, 34), width=1)
    return out


class DisplayApp(tk.Tk):
    def __init__(self, args):
        register_fonts()
        super().__init__()
        self.args = args
        self.typed = args.senza_mic or bool(args.tastiera)
        self.title("WALL-E")
        self.configure(bg="#7a3f12")
        if args.senza_bordo:
            self.overrideredirect(True)
            self.bind("<ButtonPress-1>", self._drag_start)
            self.bind("<B1-Motion>", self._drag_move)
        self.geometry("380x680+40+20")
        self.minsize(220, 400)
        fams = set(tkfont.families())
        self.michroma = "Michroma" in fams
        self.fam_h = "Michroma" if self.michroma else ("Bahnschrift SemiBold" if "Bahnschrift SemiBold" in fams else "Segoe UI Semibold")
        self.fam_b = "Bahnschrift" if "Bahnschrift" in fams else "Segoe UI"
        self.fonts = {
            "title": tkfont.Font(family=self.fam_h, size=-14), "emo": tkfont.Font(family=self.fam_h, size=-14),
            "sub": tkfont.Font(family=self.fam_b, size=-12),
            "txt": tkfont.Font(family=self.fam_b, size=-12), "say": tkfont.Font(family=self.fam_h if self.michroma else "Bahnschrift SemiBold", size=-12),
            "ign": tkfont.Font(family=self.fam_b, size=-12, slant="italic"), "tiny": tkfont.Font(family=self.fam_b, size=-10),
        }
        self.q = queue.Queue()
        self.asst = asm.Assistant(args, emit=lambda kind, **d: self.q.put((kind, d)), typed=self.typed)
        self.cur_state = ("avvio", "")
        self.emotion = None
        self.emotion_at = 0.0
        self.fullscreen = False
        self.level = 0.0
        self.env = None
        self.last_label = None
        self.photo = None
        self.logo_src = None
        self.render_job = None
        self.lines = []
        self.wave_audio = None
        self.entry_shown = False
        self.L = None
        self.mute_var = tk.BooleanVar(value=args.muto)
        self.listen_var = tk.BooleanVar(value=True)
        self.vol = args.volume

        self.cv = tk.Canvas(self, highlightthickness=0, bg="#c9701c")
        self.cv.pack(fill="both", expand=True)
        self.bg_item = self.cv.create_image(0, 0, anchor="nw")
        try:
            self.logo_src = Image.open(os.path.join(ws.ASSETS, "logo.png")).convert("RGBA")
        except Exception:
            pass
        self.entry = tk.Entry(self.cv, bg=SOCKET, fg=AMBER, insertbackground=AMBER, bd=0, highlightthickness=2,
                              highlightbackground="#3a2a18", highlightcolor=AMBER, font=self.fonts["txt"])
        self.entry.bind("<Return>", self.send)
        self.entry.bind("<Escape>", lambda e: self.hide_entry())
        self.entry_win = self.cv.create_window(0, 0, anchor="sw", window=self.entry, state="hidden")
        self.build_menu()
        self.bind_keys()
        self.add("sys", "Mi sto preparando…")
        self.bind("<Configure>", self.on_resize)
        threading.Thread(target=self.worker, daemon=True).start()
        self.after(40, self.tick)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if self.typed:
            self.after(200, self.show_entry)

    # ------------------------------------------------------------ menu e tasti
    def build_menu(self):
        m = tk.Menu(self, tearoff=0, bg="#1a1710", fg="#f0e6d0", activebackground=AMBER, activeforeground="#000", bd=0)
        m.add_command(label="Ferma tutto (Esc)", command=self.stop)
        m.add_checkbutton(label="Ascolto attivo (Spazio)", variable=self.listen_var, command=self.toggle_listen)
        m.add_checkbutton(label="Solo suoni, non parla (M)", variable=self.mute_var, command=self.toggle_mute)
        m.add_command(label="Scrivi una frase (Invio)", command=self.show_entry)
        m.add_separator()
        m.add_command(label="Volume +", command=lambda: self.change_volume(0.05))
        m.add_command(label="Volume −", command=lambda: self.change_volume(-0.05))
        m.add_command(label="Schermo intero (F11)", command=self.toggle_full)
        m.add_command(label="Pulisci la chat", command=self.clear_chat)
        m.add_separator()
        m.add_command(label="Esci", command=self.on_close)
        self.menu = m
        self.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))

    def bind_keys(self):
        self.bind("<Escape>", lambda e: self.stop())
        self.bind("<F11>", lambda e: self.toggle_full())
        self.bind("<space>", lambda e: self.key_if_free(self.flip_listen))
        self.bind("<Key-m>", lambda e: self.key_if_free(self.flip_mute))
        self.bind("<Up>", lambda e: self.change_volume(0.05))
        self.bind("<Down>", lambda e: self.change_volume(-0.05))
        self.bind("<Return>", lambda e: self.show_entry() if self.focus_get() is not self.entry else None)

    def key_if_free(self, fn):
        if self.focus_get() is not self.entry:
            fn()

    def _drag_start(self, e):
        self._dx, self._dy = e.x, e.y

    def _drag_move(self, e):
        self.geometry(f"+{self.winfo_x() + e.x - self._dx}+{self.winfo_y() + e.y - self._dy}")

    # ------------------------------------------------------------ geometria
    def on_resize(self, e):
        if e.widget is not self:
            return
        if self.render_job:
            self.after_cancel(self.render_job)
        self.render_job = self.after(120, self.relayout)

    def compute_layout(self, W, H):
        pad = max(10, int(W * 0.06))
        lamp = max(5, int(W * 0.027))
        title_h = int(W * 0.082)
        sub_h = int(W * 0.05)
        top = pad + title_h + sub_h + int(H * 0.012)
        logo_w = int(W * 0.46)
        logo_h = int(logo_w * (self.logo_src.height / self.logo_src.width)) if self.logo_src else int(W * 0.09)
        bottom_y = H - pad
        wave_h = max(26, int(H * 0.062))
        wave_bottom = bottom_y - logo_h - int(H * 0.04)
        wave_top = wave_bottom - wave_h
        orb_h = int(H * 0.22)
        orb_r = int(min(orb_h / 2, W * 0.34))
        return {
            "W": W, "H": H, "pad": pad, "lamp": lamp, "title_h": title_h, "sub_h": sub_h,
            "orb_c": (W // 2, top + orb_h // 2), "orb_r": orb_r, "orb_top": top, "orb_bottom": top + orb_h,
            "name_y": top + orb_h + int(H * 0.012), "logo": (W - pad - logo_w, bottom_y - logo_h, logo_w, logo_h),
            "wave": (pad, wave_top, W - pad, wave_bottom), "prog": (pad, wave_bottom + 6, W - pad, wave_bottom + 10),
            "chat_w": W - 2 * pad, "wave_top": wave_top,
        }

    def relayout(self):
        self.render_job = None
        W, H = self.winfo_width(), self.winfo_height()
        if W < 150 or H < 250:
            return
        self.L = self.compute_layout(W, H)
        self.apply_fonts(W)
        self.render_plate()
        self.place_items()
        self.render_chat()
        self.draw_wave()

    def apply_fonts(self, W):
        k = 0.78 if self.michroma else 1.0      # Michroma e' molto larga
        px = lambda f: -max(9, int(W * f))
        self.fonts["title"].configure(size=px(0.060 * k))
        self.fonts["emo"].configure(size=px(0.074 * k))
        self.fonts["sub"].configure(size=px(0.040))
        self.fonts["txt"].configure(size=px(0.046))
        self.fonts["say"].configure(size=px(0.048 * (0.85 if self.michroma else 1)))
        self.fonts["ign"].configure(size=px(0.042))
        self.fonts["tiny"].configure(size=px(0.036))

    def heading(self, text):
        """Titoli in maiuscolo; senza un font largo le lettere vengono spaziate per un look industriale."""
        text = text.upper()
        if self.michroma:
            return text
        return "   ".join(" ".join(w) for w in text.split(" "))

    # ------------------------------------------------------------ lamiera + parti incise
    def render_plate(self):
        L = self.L
        W, H, pad = L["W"], L["H"], L["pad"]
        img = make_texture(W, H)
        d = ImageDraw.Draw(img, "RGBA")
        s = max(1.0, W / 380)
        # bordo inciso a doppia linea e quattro viti
        d.rounded_rectangle((3 * s, 3 * s, W - 4 * s, H - 4 * s), radius=int(14 * s), outline=(35, 18, 6, 235), width=max(2, int(2.2 * s)))
        d.rounded_rectangle((6 * s, 6 * s, W - 7 * s, H - 7 * s), radius=int(12 * s), outline=(255, 205, 140, 95), width=max(1, int(s)))
        for cx, cy in ((16 * s, 16 * s), (W - 16 * s, 16 * s), (16 * s, H - 16 * s), (W - 16 * s, H - 16 * s)):
            r = 5.5 * s
            d.ellipse((cx - r - s, cy - r - s, cx + r + s, cy + r + s), fill=(30, 15, 5, 130))
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(120, 108, 92, 255), outline=(40, 30, 20, 255))
            d.ellipse((cx - r * 0.55, cy - r * 0.75, cx + r * 0.25, cy - r * 0.05), fill=(190, 178, 160, 160))
            d.line((cx - r * 0.7, cy + r * 0.45, cx + r * 0.7, cy - r * 0.45), fill=(35, 28, 20, 255), width=max(1, int(1.4 * s)))
        # occhio a LED: sede incavata
        cx, cy = L["orb_c"]
        R = L["orb_r"]
        d.ellipse((cx - R - 5 * s, cy - R - 3 * s, cx + R + 5 * s, cy + R + 7 * s), fill=(255, 205, 140, 75))        # bordo luce in basso
        d.ellipse((cx - R - 4 * s, cy - R - 4 * s, cx + R + 4 * s, cy + R + 4 * s), fill=(40, 22, 8, 255))
        d.ellipse((cx - R, cy - R, cx + R, cy + R), fill=(26, 18, 10, 255))
        # divisore inciso
        yline = L["name_y"] + int(L["W"] * 0.145)
        self.divider_y = yline
        d.line((pad, yline, W - pad, yline), fill=(40, 20, 6, 220), width=max(2, int(2 * s)))
        d.line((pad, yline + 2 * s, W - pad, yline + 2 * s), fill=(255, 205, 140, 90), width=max(1, int(s)))
        # fessura dell'onda e guida di avanzamento
        wx0, wy0, wx1, wy1 = L["wave"]
        d.rounded_rectangle((wx0 - 3 * s, wy0 - 3 * s, wx1 + 3 * s, wy1 + 4 * s), radius=int(8 * s), fill=(255, 205, 140, 70))
        d.rounded_rectangle((wx0 - 2 * s, wy0 - 2 * s, wx1 + 2 * s, wy1 + 2 * s), radius=int(7 * s), fill=(40, 22, 8, 255))
        d.rounded_rectangle((wx0, wy0, wx1, wy1), radius=int(6 * s), fill=(26, 18, 10, 255))
        px0, py0, px1, py1 = L["prog"]
        d.rounded_rectangle((px0, py0, px1, py1), radius=3, fill=(40, 22, 8, 235))
        # logo WALL-E in basso a destra
        lx, ly, lw, lh = L["logo"]
        if self.logo_src is not None:
            logo = self.logo_src.resize((lw, lh), Image.LANCZOS)
            sh = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
            sh.paste((255, 205, 140, 110), mask=logo.getchannel("A"))        # leggero rilievo chiaro sotto le lettere
            img.alpha_composite(sh, (lx + 1, ly + 2))
            img.alpha_composite(logo, (lx, ly))
        self.photo = ImageTk.PhotoImage(img.convert("RGB"))
        self.cv.itemconfigure(self.bg_item, image=self.photo)
        self.cv.tag_lower(self.bg_item)

    def place_items(self):
        """(Ri)crea gli elementi dinamici nelle posizioni del layout."""
        cv, L = self.cv, self.L
        cv.delete("ui")
        pad, lamp = L["pad"], L["lamp"]
        y_title = pad + L["title_h"] // 2
        self.lamp_item = cv.create_oval(pad, y_title - lamp, pad + 2 * lamp, y_title + lamp, fill=STATES["avvio"][0],
                                        outline="#120c05", width=max(2, lamp // 3), tags="ui")
        self.t_title = cv.create_text(pad + 2 * lamp + int(L["W"] * 0.03), y_title, anchor="w", text="", fill=INK,
                                      font=self.fonts["title"], tags="ui")
        self.t_sub = cv.create_text(pad, pad + L["title_h"] + 2, anchor="nw", text="", fill=INK2, font=self.fonts["sub"],
                                    width=L["W"] - 2 * pad, tags="ui")
        self.t_emo = cv.create_text(L["W"] // 2, L["name_y"], anchor="n", text="", fill=INK, font=self.fonts["emo"], tags="ui")
        self.t_emo_sub = cv.create_text(L["W"] // 2, L["name_y"] + int(L["W"] * 0.088), anchor="n", text="", fill=INK2,
                                        font=self.fonts["tiny"], tags="ui")
        self.emo_lamp = cv.create_oval(0, 0, 0, 0, fill="#6b5a45", outline="#120c05", width=2, tags="ui")
        px0, py0, px1, py1 = L["prog"]
        self.prog_item = cv.create_rectangle(px0, py0, px0, py1, fill=AMBER, width=0, tags="ui")
        self.ph_item = cv.create_line(0, 0, 0, 0, fill="#ff4d3d", width=2, state="hidden", tags="ui")
        # LED del livello microfono e info in basso a sinistra
        lx, ly, lw, lh = L["logo"]
        base_y = ly + lh
        self.led_items = []
        r = max(3, int(L["W"] * 0.014))
        for i in range(6):
            x = pad + i * (r * 3.1) + r
            self.led_items.append(cv.create_oval(x - r, base_y - lh * 0.78 - r, x + r, base_y - lh * 0.78 + r,
                                                 fill="#3a2a18", outline="#120c05", width=1, tags="ui"))
        self.t_info = cv.create_text(pad, base_y - lh * 0.30, anchor="w", text="", fill=INK, font=self.fonts["tiny"], tags="ui")
        self.refresh_texts()
        self.position_entry()

    def refresh_texts(self):
        state, text = self.cur_state
        color, title = STATES.get(state, ("#6b5a45", state))
        cv = self.cv
        cv.itemconfigure(self.lamp_item, fill=color)
        cv.itemconfigure(self.t_title, text=self.heading(title))
        if state == "ascolto" and not text:
            text = "scrivi una frase (Invio)" if self.typed else "di' “Wall-E” e parla"
        elif state == "animazione":
            text = f"{text} · di' “stop”" if text else "di' “stop”"
        show = state in ("avvio", "carico", "penso", "trascrivo", "ascolto", "animazione", "suono", "parlo", "errore")
        cv.itemconfigure(self.t_sub, text=text if show else "")
        self.update_emotion_text()
        cv.itemconfigure(self.t_info, text=f"ascolto {'on' if not self.asst.paused else 'off'}  ·  vol {int(self.vol * 100)}%"
                                           + ("  ·  muto" if self.asst.muto else ""))

    def update_emotion_text(self):
        cv = self.cv
        name = self.emotion
        cv.itemconfigure(self.t_emo, text=self.heading(name or "Tranquillo"))
        cv.itemconfigure(self.t_emo_sub, text=self.emo_sub_text if self.emotion else "")
        # lampada del colore dell'emozione accanto al nome
        x0, y0, x1, y1 = cv.bbox(self.t_emo)
        r = max(4, self.L["lamp"] - 1)
        cx, cy = x0 - r - 8, (y0 + y1) / 2
        cv.coords(self.emo_lamp, cx - r, cy - r, cx + r, cy + r)
        cv.itemconfigure(self.emo_lamp, fill=self.emotion_color(name) if name else "#6b5a45")

    emo_sub_text = ""

    def position_entry(self):
        L = self.L
        if self.entry_shown:
            h = int(L["H"] * 0.058)
            self.cv.coords(self.entry_win, L["pad"], L["wave_top"] - 8)
            self.cv.itemconfigure(self.entry_win, width=L["W"] - 2 * L["pad"], height=h, state="normal")
            self.cv.tag_raise(self.entry_win)
        else:
            self.cv.itemconfigure(self.entry_win, state="hidden")

    # ------------------------------------------------------------ chat
    def add(self, tag, text):
        self.lines.append((tag, text))
        del self.lines[:-60]
        if self.L:
            self.render_chat()

    def clear_chat(self):
        self.lines = []
        self.render_chat()

    def render_chat(self):
        if not self.L:
            return
        cv, L = self.cv, self.L
        cv.delete("chat")
        top = getattr(self, "divider_y", L["name_y"] + int(L["W"] * 0.15)) + int(L["W"] * 0.03)
        y = L["wave_top"] - int(L["H"] * 0.012) - (int(L["H"] * 0.058) + 10 if self.entry_shown else 0)
        gap = max(3, int(L["W"] * 0.012))
        for tag, text in reversed(self.lines):
            fkey, color = TAGS[tag]
            tid = cv.create_text(L["pad"], y, anchor="sw", text=text, fill=color, font=self.fonts[fkey], width=L["chat_w"], tags="chat")
            x0, y0, x1, y1 = cv.bbox(tid)
            if y0 < top:
                cv.delete(tid)
                break
            y = y0 - gap

    def draw_wave(self):
        cv = self.cv
        cv.delete("wave")
        if not self.L or self.wave_audio is None:
            return
        x0, y0, x1, y1 = self.L["wave"]
        n = max(10, int((x1 - x0 - 8) / 3))
        pk = fxm.peaks(self.wave_audio, n)
        mid = (y0 + y1) / 2
        sc = (y1 - y0) / 2 * 0.86 / max(0.25, float(np.abs(pk).max()))
        step = (x1 - x0 - 8) / n
        for i, (lo, hi) in enumerate(pk):
            xx = x0 + 4 + i * step + step / 2
            cv.create_line(xx, mid - hi * sc - 1, xx, mid - lo * sc + 1, fill=AMBER, width=max(1, int(step) - 1), tags="wave")
        cv.tag_raise("ui")

    # ------------------------------------------------------------ thread dell'assistente
    def worker(self):
        try:
            self.asst.setup()
            self.asst.set_volume(self.vol ** 1.5)
            if not self.typed:
                self.asst.run_mic()
        except SystemExit as ex:
            self.q.put(("error", {"text": str(ex) or "Errore all'avvio"}))
        except Exception as ex:
            self.q.put(("error", {"text": f"Errore: {ex}"}))

    # ------------------------------------------------------------ comandi
    def stop(self):
        if self.asst.bank:
            threading.Thread(target=self.asst.stop_all, daemon=True).start()

    def toggle_listen(self):
        self.asst.paused = not self.listen_var.get()
        if self.asst.bank:
            self.asst.idle_status()
        self.refresh_texts()

    def flip_listen(self):
        self.listen_var.set(not self.listen_var.get())
        self.toggle_listen()

    def toggle_mute(self):
        self.asst.muto = self.mute_var.get()
        self.refresh_texts()

    def flip_mute(self):
        self.mute_var.set(not self.mute_var.get())
        self.toggle_mute()

    def change_volume(self, d):
        self.vol = min(1.0, max(0.0, self.vol + d))
        self.asst.set_volume(self.vol ** 1.5)
        self.refresh_texts()

    def toggle_full(self):
        self.fullscreen = not self.fullscreen
        self.attributes("-fullscreen", self.fullscreen)

    def show_entry(self):
        self.entry_shown = True
        if self.L:
            self.position_entry()
            self.render_chat()
        self.entry.focus_set()

    def hide_entry(self):
        if self.entry_shown and not self.typed:
            self.entry_shown = False
            self.position_entry()
            self.render_chat()
        self.focus_set()

    def send(self, _=None):
        text = self.entry.get().strip()
        self.entry.delete(0, "end")
        if text and self.asst.brain:
            self.add("user", f"› {text}")
            threading.Thread(target=self.asst.handle_text, args=(text,), daemon=True).start()
        self.hide_entry()

    def on_close(self):
        self.asst.close()
        self.destroy()
        os._exit(0)

    # ------------------------------------------------------------ stato / emozione
    def emotion_color(self, name):
        try:
            return self.asst.bank.data["emotions"][name]["color"]
        except Exception:
            return AMBER

    def set_emotion(self, name, sub=""):
        self.emotion = name
        self.emotion_at = time.time()
        self.emo_sub_text = sub
        if self.L:
            self.update_emotion_text()

    def set_state(self, state, text=""):
        self.cur_state = (state, text)
        if self.L:
            self.refresh_texts()

    # ------------------------------------------------------------ eventi
    def handle(self, kind, d):
        if kind == "status":
            self.set_state(d["state"], d.get("text", ""))
        elif kind == "ready":
            self.add("sys", f"pronto · {d['model'][:28]}")
            self.add("sys", "scrivi una frase" if self.typed else "di' “Wall-E” e parla")
        elif kind == "heard":
            if d["used"]:
                self.add("user", f"› {d['text']}")
            else:
                self.add("ign", f"› {d['text']}  (non usata)")
        elif kind == "plan":
            p = d["plan"]
            if p["azione"] == "stop":
                what = "stop"
            elif p["azione"] == "animazione":
                what = p["animazione"] + (" ↻" if p["ripeti"] else "")
            else:
                what = p["emozione"] or "—"
            self.add("plan", f"◆ capito: {what}  ({d['seconds']:.1f}s)")
            if p["azione"] == "animazione":
                self.set_emotion(p["animazione"], "animazione")
            elif p["emozione"]:
                self.set_emotion(p["emozione"], "emozione")
        elif kind == "play":
            self.add("play", "♪ " + d["label"].replace(": ", " · "))
        elif kind == "say":
            self.add("say", "WALL-E: " + d["text"])
        elif kind == "stopped":
            self.add("sys", "■ stop")
        elif kind == "error":
            self.add("err", "! " + d["text"])
            self.set_state("errore", d["text"][:90])

    # ------------------------------------------------------------ ciclo grafico
    def tick(self):
        try:
            while True:
                kind, d = self.q.get_nowait()
                self.handle(kind, d)
        except queue.Empty:
            pass
        a = self.asst
        now = time.time()
        target = 0.0
        pl = a.player
        playing = False
        if pl is not None and self.L:
            pos = pl.position()
            L = self.L
            if pos:
                playing = True
                if pl.label != self.last_label:
                    self.last_label = pl.label
                    self.wave_audio = pl.current
                    self.env = self.make_env(pl.current)
                    self.draw_wave()
                frac = pos[0] / pos[1]
                x0, y0, x1, y1 = L["wave"]
                xx = x0 + 4 + frac * (x1 - x0 - 8)
                self.cv.coords(self.ph_item, xx, y0 + 2, xx, y1 - 2)
                self.cv.itemconfigure(self.ph_item, state="normal")
                px0, py0, px1, py1 = L["prog"]
                self.cv.coords(self.prog_item, px0, py0, px0 + frac * (px1 - px0), py1)
                if self.env is not None and len(self.env):
                    target = float(self.env[min(int(pos[0] / 0.02), len(self.env) - 1)])
            else:
                self.cv.itemconfigure(self.ph_item, state="hidden")
                px0, py0, px1, py1 = L["prog"]
                self.cv.coords(self.prog_item, px0, py0, px0, py1)
        mic = 0.0
        if not playing and a.lis is not None:
            mic = min(1.0, a.lis.last_level * 25)
            target = mic
        self.level = 0.55 * self.level + 0.45 * target
        if a.bank is not None and self.cur_state[0] == "animazione" and not a.bank.busy():
            a.idle_status()
        if self.emotion and now - self.emotion_at > 20 and not (a.bank and a.bank.busy()):
            self.set_emotion(None)
        if self.L:
            self.draw_orb(now)
            self.draw_leds(self.level if playing else mic)
        self.after(40, self.tick)

    @staticmethod
    def make_env(x):
        mono = abs(x).max(axis=1) if x.ndim > 1 else abs(x)
        hop = int(44100 * 0.02)
        n = len(mono) // hop
        if n < 1:
            return None
        env = mono[: n * hop].reshape(n, hop).max(axis=1)
        return env / (float(env.max()) or 1.0)

    def draw_leds(self, lv):
        on = int(round(min(1.0, lv) * len(self.led_items)))
        for i, it in enumerate(self.led_items):
            col = "#8cff3a" if i < on and i < 4 else ("#ffe14d" if i < on and i == 4 else ("#ff4d3d" if i < on else "#3a2a18"))
            self.cv.itemconfigure(it, fill=col)

    def draw_orb(self, now):
        cv, L = self.cv, self.L
        cv.delete("orb")
        cx, cy = L["orb_c"]
        R = L["orb_r"]
        state = self.cur_state[0]
        color = self.emotion_color(self.emotion) if self.emotion else (
            "#3f5a18" if state in ("ascolto", "pausa", "avvio") else "#a8741c")
        if state == "pausa":
            color = "#5a4a38"
        pulse = 1 + 0.04 * math.sin(now * 2.0) + 0.28 * self.level
        base = R * 0.50
        rmax = R * 0.93
        for i in range(4, 0, -1):                       # alone, sempre dentro la sede
            r = min(base * pulse * (1 + 0.16 * i), rmax)
            cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=blend(color, "#1a120a", 0.82 - 0.14 * (5 - i) * 0.5), width=0, tags="orb")
        r = min(base * pulse, rmax)
        cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=blend(color, "#1a120a", 0.10), outline=blend(color, "#ffffff", 0.35), width=2, tags="orb")
        ri = r * 0.60
        cv.create_oval(cx - ri, cy - ri, cx + ri, cy + ri, fill=blend(color, "#000000", 0.35), width=0, tags="orb")
        cv.create_arc(cx - r * 0.78, cy - r * 0.78, cx + r * 0.78, cy + r * 0.78, start=110, extent=48, style="arc",
                      outline=blend(color, "#ffffff", 0.6), width=max(2, int(r * 0.07)), tags="orb")
        if state in ("penso", "trascrivo", "carico", "avvio"):
            ang = (now * 240) % 360
            rr = min(r * 1.28, rmax)
            cv.create_arc(cx - rr, cy - rr, cx + rr, cy + rr, start=-ang, extent=70, style="arc", outline=STATES[state][0],
                          width=max(3, int(R * 0.07)), tags="orb")


def main():
    args = asm.build_parser().parse_args()
    DisplayApp(args).mainloop()


if __name__ == "__main__":
    main()
