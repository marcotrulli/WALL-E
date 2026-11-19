#!/usr/bin/env python3
"""WALL-E Audio Studio - libreria, etichette emozioni, animazioni ed editor di effetti per gli MP3 di WALL-E.

Sezioni:
  Libreria    sfoglia e ascolta gli MP3, assegna le emozioni
  Emozioni    gruppi come "Stupito", "Curioso"... con i suoni adatti
  Animazioni  sequenze o gruppi casuali di suoni, ognuno con i suoi effetti
  Editor      volume, tono, filtri, robot, vibrato, eco, riverbero... (non distruttivo) + esporta MP3

Uso: python walle_studio.py [cartella_audio]
"""
import copy
import json
import os
import queue
import random
import re
import shutil
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk, colorchooser

import customtkinter as ctk
import numpy as np
from PIL import Image

import audiofx as fxm

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
CONFIG_PATH = os.path.join(HERE, "walle_studio_config.json")
AUDIO_EXT = (".mp3", ".wav", ".ogg", ".flac", ".m4a")
MOD_DIR = "modificati"      # versioni modificate (MP3 veri), una per suono

# ------------------------------------------------------------------ tema
BG = "#17120e"
PANEL = "#241c15"
PANEL2 = "#33281d"
PANEL3 = "#3f3224"
ACCENT = "#f2b632"
ACCENT_H = "#ffcb52"
ACCENT_D = "#c98f14"
RED = "#e5322d"
TEXT = "#f3e9d8"
MUTED = "#a99a85"
GOOD = "#6fcf97"
BLUE = "#5bc0eb"
DARK_ON_ACCENT = "#1b1208"
FONT = "Segoe UI"

DEFAULT_EMOTIONS = [
    ("Stupito", "😮", "#f2b632"), ("Curioso", "🤔", "#5bc0eb"), ("Felice", "😄", "#6fcf97"),
    ("Triste", "😢", "#7a8cff"), ("Spaventato", "😨", "#b57edc"), ("Arrabbiato", "😠", "#e5322d"),
    ("Innamorato", "😍", "#ff7eb6"), ("Saluto", "👋", "#f29a32"), ("Sì", "✅", "#4caf7a"),
    ("No", "❌", "#d9534f"), ("Pensieroso", "💭", "#8fa3b0"),
]

# parole nel nome del file -> emozione (per il pulsante "Suggerisci dai nomi")
HINTS = {
    "Curioso": ("chirp", "what", "look", "wonder", "eyefix", "hmm"),
    "Stupito": ("wow", "woo", "stun", "aaah", "oh", "sun-open", "ah-"),
    "Felice": ("victory", "ta-da", "vocal-basic", "default", "spin", "hop", "dash"),
    "Triste": ("cry", "sigh", "lowhealth", "groan", "weak", "death"),
    "Spaventato": ("scared", "fall", "stun", "aaah"),
    "Arrabbiato": ("grr", "laser", "angry"),
    "Innamorato": ("eve",),
    "Saluto": ("walle-walle", "wall-e.mp3", "wall-e (", "hello"),
    "Pensieroso": ("scratch", "idle-look", "think"),
}


# ================================================================== dati
class Store:
    """Progetto salvato in <cartella_audio>/walle_studio.json."""

    def __init__(self, audio_dir):
        self.audio_dir = os.path.abspath(audio_dir)
        self.path = os.path.join(self.audio_dir, "walle_studio.json")
        self.data = {"version": 1, "emotions": {}, "clips": {}, "animations": {}, "mixes": {}}
        self.dur = {}
        self.load()
        if not self.data["emotions"]:
            for n, e, c in DEFAULT_EMOTIONS:
                self.data["emotions"][n] = {"emoji": e, "color": c, "clips": []}
            self.save()

    # -- file
    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            for k in ("emotions", "clips", "animations", "mixes"):
                self.data[k] = d.get(k, {})
            # vecchi elementi di animazione con una copia degli effetti: tornano a seguire il suono
            for a in self.data["animations"].values():
                for it in a.get("items", []):
                    fx = it.get("fx")
                    if fx is not None and (fxm.fx_is_default(fx) or fxm.clean_fx(fx) == self.clip_fx(it["clip"])):
                        it["fx"] = None
        except FileNotFoundError:
            pass
        except Exception as ex:
            messagebox.showwarning("Progetto", f"Non riesco a leggere {self.path}:\n{ex}\nParto da zero.")

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception as ex:
            messagebox.showerror("Salvataggio", f"Non riesco a salvare: {ex}")

    # -- percorsi
    def key_for(self, path):
        path = os.path.abspath(path)
        try:
            rel = os.path.relpath(path, self.audio_dir)
            if not rel.startswith(".."):
                return rel.replace("\\", "/")
        except ValueError:
            pass
        return path

    def path_for(self, key):
        return key if os.path.isabs(key) else os.path.join(self.audio_dir, key.replace("/", os.sep))

    def exists(self, key):
        return os.path.exists(self.path_for(key))

    def scan(self):
        keys = []
        for root, dirs, files in os.walk(self.audio_dir):
            if os.path.abspath(root) == self.audio_dir:
                dirs[:] = [d for d in dirs if d.lower() != MOD_DIR]   # le versioni modificate non sono suoni a se'
            for f in files:
                if f.lower().endswith(AUDIO_EXT):
                    keys.append(self.key_for(os.path.join(root, f)))
        keys.sort(key=lambda k: k.lower())
        return keys

    def duration(self, key):
        if key not in self.dur:
            try:
                self.dur[key] = fxm.duration_of(self.path_for(key))
            except Exception:
                self.dur[key] = 0.0
        return self.dur[key]

    def short(self, key):
        return os.path.splitext(os.path.basename(key))[0]

    # -- effetti per suono
    def clip_fx(self, key):
        return fxm.clean_fx(self.data["clips"].get(key, {}).get("fx"))

    def set_clip_fx(self, key, fx):
        """Salva la versione modificata del suono: ricetta + MP3 reale in modificati/. Vale ovunque."""
        if fxm.fx_is_default(fx):
            self.data["clips"].pop(key, None)
        else:
            self.data["clips"].setdefault(key, {})["fx"] = fxm.clean_fx(fx)
        self.save()
        self.render_mod(key)

    def mod_path(self, key):
        stem = os.path.splitext(key.replace("\\", "/"))[0]
        if os.path.isabs(stem):
            stem = os.path.basename(stem)
        return os.path.join(self.audio_dir, MOD_DIR, stem.replace("/", "__") + ".mp3")

    def render_mod(self, key):
        path = self.mod_path(key)
        fx = self.clip_fx(key)
        if fxm.fx_is_default(fx):
            if os.path.exists(path):
                os.remove(path)
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fxm.save_mp3(fxm.apply_fx(fxm.load_audio(self.path_for(key)), fx), path)

    def has_mod(self, key):
        return not fxm.fx_is_default(self.clip_fx(key))

    def item_fx(self, item):
        """Effetti di un elemento di animazione: i suoi (solo qui) oppure quelli del suono."""
        return fxm.clean_fx(item["fx"]) if item.get("fx") is not None else self.clip_fx(item["clip"])

    # -- emozioni
    def emotions_of(self, key):
        return [n for n, e in self.data["emotions"].items() if key in e["clips"]]

    def toggle_emotion(self, keys, name, on):
        lst = self.data["emotions"][name]["clips"]
        for k in keys:
            if on and k not in lst:
                lst.append(k)
            if not on and k in lst:
                lst.remove(k)
        self.save()

    # -- animazioni
    def new_animation(self, name):
        self.data["animations"][name] = {"mode": "sequence", "emotion": "", "items": []}
        self.save()


# ================================================================== widget comuni
def style_tree():
    st = ttk.Style()
    st.theme_use("clam")
    st.configure("W.Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT, rowheight=30,
                 borderwidth=0, font=(FONT, 11))
    st.layout("W.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    st.configure("W.Treeview.Heading", background=PANEL2, foreground=ACCENT, relief="flat",
                 font=(FONT, 10, "bold"), padding=(8, 6))
    st.map("W.Treeview", background=[("selected", ACCENT_D)], foreground=[("selected", DARK_ON_ACCENT)])
    st.map("W.Treeview.Heading", background=[("active", PANEL3)])


def make_tree(parent, columns, height=10, selectmode="extended"):
    """columns = [(id, titolo, larghezza, ancora, stretch)]"""
    box = ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=10)
    tree = ttk.Treeview(box, columns=[c[0] for c in columns], show="headings", style="W.Treeview",
                        selectmode=selectmode, height=height)
    for cid, title, width, anchor, stretch in columns:
        tree.heading(cid, text=title, anchor="w" if anchor == "w" else anchor)
        tree.column(cid, width=width, anchor=anchor, stretch=stretch)
    sb = ctk.CTkScrollbar(box, command=tree.yview, fg_color=PANEL, button_color=PANEL3,
                          button_hover_color=ACCENT_D)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
    sb.pack(side="right", fill="y", padx=(0, 4), pady=6)
    return box, tree


def btn(parent, text, command, kind="normal", width=None, **kw):
    colors = {
        "primary": (ACCENT, ACCENT_H, DARK_ON_ACCENT),
        "normal": (PANEL3, "#52412d", TEXT),
        "danger": ("#5a2623", RED, TEXT),
        "ghost": (PANEL2, PANEL3, TEXT),
    }[kind]
    opts = dict(text=text, command=command, fg_color=colors[0], hover_color=colors[1], text_color=colors[2],
                corner_radius=8, height=34, font=ctk.CTkFont(FONT, 13, "bold" if kind == "primary" else "normal"))
    if width:
        opts["width"] = width
    opts.update(kw)
    return ctk.CTkButton(parent, **opts)


def title_label(parent, text, size=22):
    return ctk.CTkLabel(parent, text=text, font=ctk.CTkFont(FONT, size, "bold"), text_color=TEXT)


def muted(parent, text, **kw):
    return ctk.CTkLabel(parent, text=text, font=ctk.CTkFont(FONT, 12), text_color=MUTED, **kw)


def fmt_dur(s):
    return f"{s:.1f}s" if s else "-"


class Wave(tk.Canvas):
    """Forma d'onda con cursore di riproduzione."""

    def __init__(self, master, height=110, **kw):
        super().__init__(master, height=height, bg=PANEL2, highlightthickness=0, **kw)
        self.x = None
        self.msg = "Seleziona un suono"
        self._pk = None
        self.bind("<Configure>", lambda e: self.redraw())

    def set_audio(self, x, msg=None, markers=None):
        self.x = x
        self.markers = list(markers or [])
        if msg:
            self.msg = msg
        self._pk = None
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20:
            return
        mid = h / 2
        self.create_line(0, mid, w, mid, fill=PANEL3)
        if self.x is None or len(self.x) == 0:
            self.create_text(w / 2, mid, text=self.msg, fill=MUTED, font=(FONT, 12))
            return
        n = max(w // 3, 10)
        pk = fxm.peaks(self.x, n)
        top = max(0.25, float(np.abs(pk).max()))
        sc = (h / 2 - 8) / top
        step = w / n
        for i, (lo, hi) in enumerate(pk):
            xx = i * step + step / 2
            self.create_line(xx, mid - hi * sc - 1, xx, mid - lo * sc + 1, fill=ACCENT, width=max(1, int(step) - 1))
        total = len(self.x) / fxm.SR
        for m in getattr(self, "markers", []):
            xx = m / total * w
            self.create_line(xx, 0, xx, h, fill=BLUE, dash=(3, 3))
        self.create_text(w - 8, 10, text=f"{total:.2f}s", fill=MUTED, anchor="e", font=(FONT, 9))

    def set_playhead(self, frac):
        self.delete("ph")
        if frac is None:
            return
        w, h = self.winfo_width(), self.winfo_height()
        xx = frac * w
        self.create_line(xx, 0, xx, h, fill=RED, width=2, tags="ph")


class EmotionDialog(ctk.CTkToplevel):
    def __init__(self, master, title, name="", emoji="🙂", color="#f2b632"):
        super().__init__(master)
        self.title(title)
        self.configure(fg_color=PANEL)
        self.geometry("380x280")
        self.resizable(False, False)
        self.transient(master)
        self.result = None
        self.color = color
        ctk.CTkLabel(self, text="Nome", text_color=MUTED).pack(anchor="w", padx=22, pady=(20, 2))
        self.e_name = ctk.CTkEntry(self, width=336, fg_color=PANEL2, border_color=PANEL3)
        self.e_name.insert(0, name)
        self.e_name.pack(padx=22)
        ctk.CTkLabel(self, text="Emoji (opzionale)", text_color=MUTED).pack(anchor="w", padx=22, pady=(12, 2))
        self.e_emoji = ctk.CTkEntry(self, width=100, fg_color=PANEL2, border_color=PANEL3, font=ctk.CTkFont(size=16))
        self.e_emoji.insert(0, emoji)
        self.e_emoji.pack(anchor="w", padx=22)
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(14, 0))
        ctk.CTkLabel(row, text="Colore", text_color=MUTED).pack(side="left")
        self.b_col = ctk.CTkButton(row, text="  ", width=60, fg_color=self.color, hover_color=self.color,
                                   command=self.pick)
        self.b_col.pack(side="left", padx=10)
        row2 = ctk.CTkFrame(self, fg_color="transparent")
        row2.pack(side="bottom", fill="x", padx=22, pady=18)
        btn(row2, "Annulla", self.destroy, "ghost", width=100).pack(side="right", padx=(8, 0))
        btn(row2, "OK", self.ok, "primary", width=100).pack(side="right")
        self.bind("<Return>", lambda e: self.ok())
        self.after(100, lambda: (self.grab_set(), self.e_name.focus_set()))

    def pick(self):
        c = colorchooser.askcolor(color=self.color, parent=self, title="Colore")[1]
        if c:
            self.color = c
            self.b_col.configure(fg_color=c, hover_color=c)

    def ok(self):
        name = self.e_name.get().strip()
        if name:
            self.result = (name, self.e_emoji.get().strip(), self.color)
            self.destroy()


def ask_text(master, title, label, initial=""):
    d = ctk.CTkInputDialog(text=label, title=title)
    try:
        d._entry.insert(0, initial)
    except Exception:
        pass
    v = d.get_input()
    return v.strip() if v and v.strip() else None


# ================================================================== pagina: Libreria
class LibraryPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.keys = []
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        title_label(top, "Libreria suoni").pack(side="left")
        self.count = muted(top, "")
        self.count.pack(side="left", padx=14, pady=(8, 0))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 8))
        self.q = tk.StringVar()
        self.q.trace_add("write", lambda *a: self.refresh())
        ctk.CTkEntry(bar, textvariable=self.q, placeholder_text="Cerca per nome...", width=240, height=34,
                     fg_color=PANEL2, border_color=PANEL3).pack(side="left")
        self.only = ctk.CTkOptionMenu(bar, values=["Tutti", "Senza emozione"], width=150, height=34, fg_color=PANEL2,
                                      button_color=PANEL3, button_hover_color=ACCENT_D, command=lambda v: self.refresh())
        self.only.pack(side="left", padx=8)
        btn(bar, "＋ Aggiungi file", self.add_files).pack(side="right")
        btn(bar, "📁 Aggiungi cartella", self.add_folder).pack(side="right", padx=8)
        btn(bar, "📂 Cambia cartella audio", self.change_dir, "ghost").pack(side="right")

        box, self.tree = make_tree(self, [
            ("name", "Nome", 330, "w", True), ("dur", "Durata", 80, "center", False),
            ("emo", "Emozioni", 320, "w", True), ("fx", "Versione modificata", 230, "w", False)], height=11)
        box.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        self.tree.bind("<Double-1>", lambda e: self.play(True))
        self.tree.bind("<space>", lambda e: (self.play(True), "break")[1])
        self.tree.bind("<Return>", lambda e: (self.play(True), "break")[1])

        player = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=10)
        player.pack(fill="x", pady=(10, 0))
        self.wave = Wave(player, height=96)
        self.wave.pack(fill="x", padx=10, pady=(10, 6))
        row = ctk.CTkFrame(player, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(0, 10))
        btn(row, "▶  Ascolta", lambda: self.play(True), "primary", width=120).pack(side="left")
        btn(row, "Originale", lambda: self.play(False), width=100).pack(side="left", padx=8)
        btn(row, "■", self.app.stop_all, "ghost", width=44).pack(side="left")
        self.info = muted(row, "")
        self.info.pack(side="left", padx=14)
        btn(row, "🎛  Apri nell'editor", self.to_editor, width=160).pack(side="right")

        self.chips_box = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=10)
        self.chips_box.pack(fill="x", pady=(10, 0))
        self.chip_btns = {}
        self.build_chips()

    # -- elenco
    def selection(self):
        return [k for k in self.tree.selection() if k in self.keys or self.app.store.exists(k)]

    def refresh(self):
        st = self.app.store
        all_keys = st.scan()
        text = self.q.get().strip().lower()
        self.keys = [k for k in all_keys if text in k.lower()]
        if self.only.get() == "Senza emozione":
            self.keys = [k for k in self.keys if not st.emotions_of(k)]
        sel = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        for k in self.keys:
            self.tree.insert("", "end", iid=k, values=self.row_values(k))
        keep = [k for k in sel if k in self.keys]
        if keep:
            self.tree.selection_set(keep)
            self.tree.see(keep[0])
        tagged = sum(1 for k in all_keys if st.emotions_of(k))
        self.count.configure(text=f"{len(all_keys)} suoni  ·  {tagged} con emozione")
        self.on_select()

    def row_values(self, k):
        st = self.app.store
        return (st.short(k), fmt_dur(st.duration(k)), ", ".join(st.emotions_of(k)) or "—",
                fxm.fx_summary(st.clip_fx(k)) if st.has_mod(k) else "—")

    def update_row(self, k):
        if self.tree.exists(k):
            self.tree.item(k, values=self.row_values(k))

    def on_select(self):
        sel = self.selection()
        if not sel:
            self.wave.set_audio(None, "Seleziona un suono")
            self.info.configure(text="")
        else:
            k = sel[0]
            try:
                self.wave.set_audio(fxm.load_audio(self.app.store.path_for(k)))
            except Exception as ex:
                self.wave.set_audio(None, f"Impossibile leggere il file: {ex}")
            n = f"  (+{len(sel) - 1} altri)" if len(sel) > 1 else ""
            self.info.configure(text=f"{self.app.store.short(k)}{n}")
        self.update_chips()

    # -- ascolto
    def play(self, with_fx):
        sel = self.selection()
        if sel:
            self.app.play_key(sel[0], with_fx=with_fx, wave=self.wave)

    def to_editor(self):
        sel = self.selection()
        if sel:
            self.app.open_editor_clip(sel[0])

    # -- emozioni (chip)
    def build_chips(self):
        for w in self.chips_box.winfo_children():
            w.destroy()
        self.chip_btns = {}
        ctk.CTkLabel(self.chips_box, text="Emozioni dei suoni selezionati  (clic per assegnare / togliere)",
                     font=ctk.CTkFont(FONT, 12, "bold"), text_color=ACCENT).grid(row=0, column=0, columnspan=8,
                                                                                  sticky="w", padx=12, pady=(10, 4))
        per_row = 6
        for i, (name, e) in enumerate(self.app.store.data["emotions"].items()):
            b = ctk.CTkButton(self.chips_box, text=f"{e['emoji']} {name}".strip(), height=32, corner_radius=16,
                              fg_color=PANEL3, hover_color="#52412d", text_color=TEXT, border_width=2,
                              border_color=e["color"], font=ctk.CTkFont(FONT, 12),
                              command=lambda n=name: self.toggle(n))
            b.grid(row=1 + i // per_row, column=i % per_row, padx=6, pady=4, sticky="ew")
            self.chip_btns[name] = b
        for c in range(per_row):
            self.chips_box.grid_columnconfigure(c, weight=1, uniform="chip")
        ctk.CTkFrame(self.chips_box, height=6, fg_color="transparent").grid(row=20, column=0)
        self.update_chips()

    def update_chips(self):
        sel = self.selection()
        st = self.app.store
        for name, b in self.chip_btns.items():
            e = st.data["emotions"].get(name)
            on = bool(sel) and e and all(k in e["clips"] for k in sel)
            part = bool(sel) and e and not on and any(k in e["clips"] for k in sel)
            b.configure(fg_color=e["color"] if on else (PANEL3 if not part else "#5b4a33"),
                        text_color=DARK_ON_ACCENT if on else TEXT,
                        state="normal" if sel else "disabled")

    def toggle(self, name):
        sel = self.selection()
        if not sel:
            return
        st = self.app.store
        on = not all(k in st.data["emotions"][name]["clips"] for k in sel)
        st.toggle_emotion(sel, name, on)
        for k in sel:
            self.update_row(k)
        self.update_chips()
        self.app.pages["emotions"].dirty = True

    # -- file
    def add_files(self):
        files = filedialog.askopenfilenames(title="Scegli gli audio", filetypes=[("Audio", "*.mp3 *.wav *.ogg *.flac *.m4a")])
        self.import_files(files)

    def add_folder(self):
        d = filedialog.askdirectory(title="Scegli una cartella con audio")
        if d:
            fl = [os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs if f.lower().endswith(AUDIO_EXT)]
            self.import_files(fl)

    def import_files(self, files):
        st = self.app.store
        n = 0
        for f in files:
            if os.path.abspath(os.path.dirname(f)).startswith(st.audio_dir):
                continue
            dst = os.path.join(st.audio_dir, os.path.basename(f))
            base, ext = os.path.splitext(dst)
            i = 1
            while os.path.exists(dst):
                dst = f"{base} ({i}){ext}"
                i += 1
            shutil.copy2(f, dst)
            n += 1
        self.refresh()
        if files:
            messagebox.showinfo("Aggiunti", f"{n} file copiati in {st.audio_dir}")

    def change_dir(self):
        d = filedialog.askdirectory(title="Cartella degli audio", initialdir=self.app.store.audio_dir)
        if d:
            self.app.set_audio_dir(d)


# ================================================================== pagina: Emozioni
class EmotionsPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.current = None
        self.dirty = True
        title_label(self, "Emozioni").pack(anchor="w")
        muted(self, "Crea gruppi come “Stupito” o “Curioso” e scegli quali suoni stanno bene in ognuno.").pack(anchor="w")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, pady=(12, 0))
        left = ctk.CTkFrame(body, fg_color=PANEL, corner_radius=10, width=300)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        self.listbox = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self.listbox.pack(fill="both", expand=True, padx=6, pady=(8, 4))
        row = ctk.CTkFrame(left, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=(0, 8))
        btn(row, "＋ Nuova", self.add, "primary", width=88).grid(row=0, column=0, padx=2, pady=2)
        btn(row, "Modifica", self.edit, width=88).grid(row=0, column=1, padx=2, pady=2)
        btn(row, "Elimina", self.delete, "danger", width=88).grid(row=0, column=2, padx=2, pady=2)
        btn(row, "✨ Suggerisci dai nomi dei file", self.suggest, "ghost").grid(row=1, column=0, columnspan=3,
                                                                              sticky="ew", padx=2, pady=(6, 0))

        right = ctk.CTkFrame(body, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True)
        head = ctk.CTkFrame(right, fg_color=PANEL, corner_radius=10)
        head.pack(fill="x")
        self.h_title = ctk.CTkLabel(head, text="", font=ctk.CTkFont(FONT, 22, "bold"), text_color=TEXT)
        self.h_title.pack(side="left", padx=16, pady=14)
        self.h_count = muted(head, "")
        self.h_count.pack(side="left")
        btn(head, "🎲  Suona a caso", self.play_random, "primary", width=150).pack(side="right", padx=12)

        box, self.tree = make_tree(right, [("name", "Suono", 330, "w", True), ("dur", "Durata", 80, "center", False),
                                           ("fx", "Effetti salvati", 240, "w", False)], height=12)
        box.pack(fill="both", expand=True, pady=(10, 0))
        self.tree.bind("<Double-1>", lambda e: self.play_sel())
        self.tree.bind("<space>", lambda e: (self.play_sel(), "break")[1])
        row = ctk.CTkFrame(right, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        btn(row, "▶  Ascolta", self.play_sel, width=110).pack(side="left")
        btn(row, "➕ Aggiungi i suoni selezionati in Libreria", self.add_from_lib, "primary").pack(side="left", padx=8)
        btn(row, "➖ Togli dall'emozione", self.remove_sel, "danger").pack(side="left")

    def on_show(self):
        self.rebuild_list()

    def rebuild_list(self):
        for w in self.listbox.winfo_children():
            w.destroy()
        em = self.app.store.data["emotions"]
        if self.current not in em:
            self.current = next(iter(em), None)
        for name, e in em.items():
            sel = name == self.current
            b = ctk.CTkButton(self.listbox, text=f"{e['emoji']}  {name}      {len(e['clips'])}", anchor="w", height=40,
                              corner_radius=8, font=ctk.CTkFont(FONT, 14, "bold" if sel else "normal"),
                              fg_color=e["color"] if sel else PANEL2, hover_color=e["color"] if sel else PANEL3,
                              text_color=DARK_ON_ACCENT if sel else TEXT, command=lambda n=name: self.select(n))
            b.pack(fill="x", pady=3)
        self.fill_clips()

    def select(self, name):
        self.current = name
        self.rebuild_list()

    def fill_clips(self):
        st = self.app.store
        self.tree.delete(*self.tree.get_children())
        e = st.data["emotions"].get(self.current)
        if not e:
            self.h_title.configure(text="")
            self.h_count.configure(text="")
            return
        self.h_title.configure(text=f"{e['emoji']}  {self.current}")
        self.h_count.configure(text=f"{len(e['clips'])} suoni")
        for k in e["clips"]:
            miss = not st.exists(k)
            self.tree.insert("", "end", iid=k, values=(("⚠ " if miss else "") + st.short(k),
                                                       fmt_dur(0 if miss else st.duration(k)),
                                                       fxm.fx_summary(st.clip_fx(k))))

    def sel(self):
        return list(self.tree.selection())

    def play_sel(self):
        s = self.sel()
        if s:
            self.app.play_key(s[0])

    def play_random(self):
        e = self.app.store.data["emotions"].get(self.current)
        ok = [k for k in (e["clips"] if e else []) if self.app.store.exists(k)]
        if ok:
            k = random.choice(ok)
            self.tree.selection_set(k)
            self.app.play_key(k)

    def add_from_lib(self):
        sel = self.app.pages["library"].selection()
        if not sel:
            messagebox.showinfo("Emozioni", "Prima seleziona uno o più suoni nella Libreria, poi torna qui.")
            return
        self.app.store.toggle_emotion(sel, self.current, True)
        self.app.pages["library"].refresh()
        self.rebuild_list()

    def remove_sel(self):
        s = self.sel()
        if s:
            self.app.store.toggle_emotion(s, self.current, False)
            self.app.pages["library"].refresh()
            self.rebuild_list()

    def add(self):
        d = EmotionDialog(self, "Nuova emozione")
        self.wait_window(d)
        if d.result:
            n, em, c = d.result
            if n in self.app.store.data["emotions"]:
                messagebox.showwarning("Emozioni", "Esiste già un'emozione con questo nome.")
                return
            self.app.store.data["emotions"][n] = {"emoji": em, "color": c, "clips": []}
            self.app.store.save()
            self.current = n
            self.app.emotions_changed()

    def edit(self):
        st = self.app.store
        e = st.data["emotions"].get(self.current)
        if not e:
            return
        d = EmotionDialog(self, "Modifica emozione", self.current, e["emoji"], e["color"])
        self.wait_window(d)
        if d.result:
            n, em, c = d.result
            new = {"emoji": em, "color": c, "clips": e["clips"]}
            if n != self.current:
                if n in st.data["emotions"]:
                    messagebox.showwarning("Emozioni", "Esiste già un'emozione con questo nome.")
                    return
                st.data["emotions"] = {(n if k == self.current else k): (new if k == self.current else v)
                                       for k, v in st.data["emotions"].items()}
                for a in st.data["animations"].values():
                    if a.get("emotion") == self.current:
                        a["emotion"] = n
                self.current = n
            else:
                st.data["emotions"][n] = new
            st.save()
            self.app.emotions_changed()

    def delete(self):
        e = self.app.store.data["emotions"].get(self.current)
        if e and messagebox.askyesno("Elimina", f"Eliminare l'emozione “{self.current}”?\n"
                                               "I file audio restano dove sono."):
            del self.app.store.data["emotions"][self.current]
            self.app.store.save()
            self.app.emotions_changed()

    def suggest(self):
        st = self.app.store
        keys = st.scan()
        plan = {}
        for k in keys:
            name = k.lower()
            for emo, words in HINTS.items():
                if emo in st.data["emotions"] and any(w in name for w in words):
                    plan.setdefault(emo, []).append(k)
        total = sum(len(v) for v in plan.values())
        if not total:
            messagebox.showinfo("Suggerimenti", "Non ho trovato corrispondenze nei nomi dei file.")
            return
        if not messagebox.askyesno("Suggerisci dai nomi",
                                   f"Posso assegnare {total} etichette in base al nome dei file "
                                   "(es. “cry” → Triste, “chirp” → Curioso).\n"
                                   "Non toglie nulla di quello che hai già fatto, e puoi correggere dopo. Procedo?"):
            return
        for emo, ks in plan.items():
            st.toggle_emotion(ks, emo, True)
        self.app.pages["library"].refresh()
        self.rebuild_list()


# ================================================================== pagina: Animazioni
class AnimationsPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.current = None
        title_label(self, "Animazioni").pack(anchor="w")
        muted(self, "Un'animazione è un gruppo di suoni (es. 3 versi diversi), ognuno con i propri effetti. "
                    "Puoi suonarli in sequenza oppure uno a caso.").pack(anchor="w")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, pady=(12, 0))
        left = ctk.CTkFrame(body, fg_color=PANEL, corner_radius=10, width=280)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.pack_propagate(False)
        self.listbox = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self.listbox.pack(fill="both", expand=True, padx=6, pady=(8, 4))
        row = ctk.CTkFrame(left, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=(0, 8))
        btn(row, "＋ Nuova", self.add, "primary", width=80).grid(row=0, column=0, padx=2, pady=2)
        btn(row, "Rinomina", self.rename, width=80).grid(row=0, column=1, padx=2, pady=2)
        btn(row, "Elimina", self.delete, "danger", width=80).grid(row=0, column=2, padx=2, pady=2)
        btn(row, "Duplica", self.duplicate, "ghost").grid(row=1, column=0, columnspan=3, sticky="ew", padx=2, pady=(6, 0))

        right = ctk.CTkFrame(body, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True)
        head = ctk.CTkFrame(right, fg_color=PANEL, corner_radius=10)
        head.pack(fill="x")
        self.h_title = ctk.CTkLabel(head, text="", font=ctk.CTkFont(FONT, 20, "bold"), text_color=TEXT)
        self.h_title.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 2), columnspan=3)
        ctk.CTkLabel(head, text="Come suonare", text_color=MUTED).grid(row=1, column=0, padx=(16, 8), pady=(0, 12), sticky="w")
        self.mode = ctk.CTkSegmentedButton(head, values=["Sequenza", "Uno a caso"], command=self.set_mode,
                                           selected_color=ACCENT, selected_hover_color=ACCENT_H, text_color=TEXT,
                                           unselected_color=PANEL3, fg_color=PANEL3, unselected_hover_color="#52412d")
        self.mode.grid(row=1, column=1, pady=(0, 12), sticky="w")
        ctk.CTkLabel(head, text="Emozione collegata", text_color=MUTED).grid(row=1, column=2, padx=(24, 8), pady=(0, 12))
        self.emo = ctk.CTkOptionMenu(head, values=["—"], width=160, fg_color=PANEL3, button_color=PANEL3,
                                     button_hover_color=ACCENT_D, command=self.set_emotion)
        self.emo.grid(row=1, column=3, pady=(0, 12))
        btn(head, "▶  Riproduci animazione", self.play_all, "primary", width=190).grid(row=0, column=4, rowspan=2, padx=16)
        head.grid_columnconfigure(3, weight=1)

        box, self.tree = make_tree(right, [("n", "#", 40, "center", False), ("name", "Suono", 300, "w", True),
                                           ("gap", "Pausa dopo", 100, "center", False),
                                           ("w", "Peso", 70, "center", False),
                                           ("p", "Probabilità", 100, "center", False),
                                           ("fx", "Effetti", 280, "w", True)], height=9,
                                   selectmode="browse")
        box.pack(fill="both", expand=True, pady=(10, 0))
        self.tree.bind("<Double-1>", lambda e: self.play_item())
        self.tree.bind("<space>", lambda e: (self.play_item(), "break")[1])
        row = ctk.CTkFrame(right, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        btn(row, "➕ Aggiungi dalla Libreria", self.add_items, "primary").pack(side="left")
        btn(row, "▶ Prova", self.play_item, width=80).pack(side="left", padx=8)
        btn(row, "🎛 Effetti…", self.edit_fx, width=110).pack(side="left")
        btn(row, "↺ Segui il suono", self.follow, "ghost", width=120).pack(side="left", padx=(8, 0))
        btn(row, "⬆", lambda: self.move(-1), "ghost", width=40).pack(side="left", padx=(8, 2))
        btn(row, "⬇", lambda: self.move(1), "ghost", width=40).pack(side="left")
        btn(row, "➖ Togli", self.remove_item, "danger", width=90).pack(side="right")
        row2 = ctk.CTkFrame(right, fg_color="transparent")
        row2.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(row2, text="Pausa dopo il suono selezionato (ms):", text_color=MUTED).pack(side="left")
        self.gap_var = tk.StringVar(value="150")
        ctk.CTkEntry(row2, textvariable=self.gap_var, width=80, fg_color=PANEL2, border_color=PANEL3).pack(side="left", padx=8)
        btn(row2, "Imposta", self.set_gap, "ghost", width=80).pack(side="left")
        ctk.CTkLabel(row2, text="Peso (più alto = esce più spesso):", text_color=MUTED).pack(side="left", padx=(26, 0))
        self.weight_var = tk.StringVar(value="50")
        ctk.CTkEntry(row2, textvariable=self.weight_var, width=70, fg_color=PANEL2, border_color=PANEL3).pack(side="left", padx=8)
        btn(row2, "Imposta", self.set_weight, "ghost", width=80).pack(side="left")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_fields())

    # -- dati
    def anim(self):
        return self.app.store.data["animations"].get(self.current)

    def on_show(self):
        self.rebuild_list()

    def rebuild_list(self):
        for w in self.listbox.winfo_children():
            w.destroy()
        an = self.app.store.data["animations"]
        if self.current not in an:
            self.current = next(iter(an), None)
        for name, a in an.items():
            sel = name == self.current
            ctk.CTkButton(self.listbox, text=f"🎞  {name}      {len(a['items'])}", anchor="w", height=40, corner_radius=8,
                          font=ctk.CTkFont(FONT, 14, "bold" if sel else "normal"),
                          fg_color=ACCENT if sel else PANEL2, hover_color=ACCENT_H if sel else PANEL3,
                          text_color=DARK_ON_ACCENT if sel else TEXT,
                          command=lambda n=name: self.select(n)).pack(fill="x", pady=3)
        if not an:
            muted(self.listbox, "Nessuna animazione.\nCrea la prima con “＋ Nuova”.").pack(pady=24)
        self.fill_items()

    def select(self, name):
        self.current = name
        self.rebuild_list()

    def fill_items(self, keep=None):
        st = self.app.store
        a = self.anim()
        self.tree.delete(*self.tree.get_children())
        emos = ["—"] + list(st.data["emotions"].keys())
        self.emo.configure(values=emos)
        if not a:
            self.h_title.configure(text="Crea o scegli un'animazione")
            return
        self.h_title.configure(text=f"🎞  {self.current}")
        self.mode.set("Sequenza" if a["mode"] == "sequence" else "Uno a caso")
        self.emo.set(a.get("emotion") or "—")
        weights = [self.weight_of(it) for it in a["items"]]
        wsum = sum(weights)
        for i, it in enumerate(a["items"]):
            miss = "⚠ " if not st.exists(it["clip"]) else ""
            if it.get("fx") is not None:
                fxt = "solo qui: " + fxm.fx_summary(it["fx"])
            else:
                fxt = "segue il suono" + (f"  ({fxm.fx_summary(st.clip_fx(it['clip']))})" if st.has_mod(it["clip"]) else "")
            prob = f"{100 * weights[i] / wsum:.0f}%" if a["mode"] == "random" and wsum > 0 else "—"
            self.tree.insert("", "end", iid=str(i), values=(i + 1, miss + st.short(it["clip"]), f"{it.get('gap_ms', 150)} ms",
                                                            f"{weights[i]:g}", prob, fxt))
        if keep is not None and self.tree.exists(str(keep)):
            self.tree.selection_set(str(keep))

    @staticmethod
    def weight_of(it):
        try:
            return max(0.0, float(it.get("weight", 50)))
        except (TypeError, ValueError):
            return 50.0

    def sel_index(self):
        s = self.tree.selection()
        return int(s[0]) if s else None

    # -- azioni elenco animazioni
    def add(self):
        n = ask_text(self, "Nuova animazione", "Nome dell'animazione (es. “sorpresa”):")
        if n:
            if n in self.app.store.data["animations"]:
                messagebox.showwarning("Animazioni", "Esiste già un'animazione con questo nome.")
                return
            self.app.store.new_animation(n)
            self.current = n
            self.rebuild_list()

    def rename(self):
        if not self.anim():
            return
        n = ask_text(self, "Rinomina", "Nuovo nome:", self.current)
        if n and n != self.current:
            an = self.app.store.data["animations"]
            if n in an:
                messagebox.showwarning("Animazioni", "Esiste già un'animazione con questo nome.")
                return
            self.app.store.data["animations"] = {(n if k == self.current else k): v for k, v in an.items()}
            self.current = n
            self.app.store.save()
            self.rebuild_list()

    def duplicate(self):
        a = self.anim()
        if a:
            n = f"{self.current} copia"
            while n in self.app.store.data["animations"]:
                n += "+"
            self.app.store.data["animations"][n] = copy.deepcopy(a)
            self.app.store.save()
            self.current = n
            self.rebuild_list()

    def delete(self):
        if self.anim() and messagebox.askyesno("Elimina", f"Eliminare l'animazione “{self.current}”?"):
            del self.app.store.data["animations"][self.current]
            self.app.store.save()
            self.rebuild_list()

    def set_mode(self, v):
        a = self.anim()
        if a:
            a["mode"] = "sequence" if v == "Sequenza" else "random"
            self.app.store.save()
            self.fill_items(keep=self.sel_index())

    def set_emotion(self, v):
        a = self.anim()
        if a:
            a["emotion"] = "" if v == "—" else v
            self.app.store.save()

    # -- elementi
    def add_items(self):
        a = self.anim()
        if not a:
            messagebox.showinfo("Animazioni", "Crea prima un'animazione con “＋ Nuova”.")
            return
        sel = self.app.pages["library"].selection()
        if not sel:
            messagebox.showinfo("Animazioni", "Seleziona uno o più suoni nella Libreria, poi torna qui.")
            return
        for k in sel:
            a["items"].append({"clip": k, "fx": None, "gap_ms": 150, "weight": 50})
        self.app.store.save()
        self.rebuild_list()

    def remove_item(self):
        i, a = self.sel_index(), self.anim()
        if a is not None and i is not None:
            del a["items"][i]
            self.app.store.save()
            self.fill_items()

    def move(self, d):
        i, a = self.sel_index(), self.anim()
        if a is None or i is None or not 0 <= i + d < len(a["items"]):
            return
        a["items"][i], a["items"][i + d] = a["items"][i + d], a["items"][i]
        self.app.store.save()
        self.fill_items(keep=i + d)

    def load_fields(self):
        i, a = self.sel_index(), self.anim()
        if a is not None and i is not None:
            self.gap_var.set(str(a["items"][i].get("gap_ms", 150)))
            self.weight_var.set(f"{self.weight_of(a['items'][i]):g}")

    def set_weight(self):
        i, a = self.sel_index(), self.anim()
        if a is None or i is None:
            messagebox.showinfo("Peso", "Seleziona prima un suono dell'animazione.")
            return
        try:
            w = float(self.weight_var.get().replace(",", "."))
        except ValueError:
            messagebox.showwarning("Peso", "Scrivi un numero (per esempio 32 o 87).")
            return
        a["items"][i]["weight"] = max(0.0, min(1000.0, w))
        self.app.store.save()
        self.fill_items(keep=i)

    def set_gap(self):
        i, a = self.sel_index(), self.anim()
        if a is None or i is None:
            return
        try:
            g = max(0, min(10000, int(float(self.gap_var.get()))))
        except ValueError:
            return
        a["items"][i]["gap_ms"] = g
        self.app.store.save()
        self.fill_items(keep=i)

    def play_item(self):
        i, a = self.sel_index(), self.anim()
        if a is not None and i is not None:
            it = a["items"][i]
            self.app.play_key(it["clip"], fx=self.app.store.item_fx(it))

    def play_all(self):
        if self.anim():
            self.app.play_animation(self.current)

    def follow(self):
        i, a = self.sel_index(), self.anim()
        if a is not None and i is not None:
            a["items"][i]["fx"] = None
            self.app.store.save()
            self.fill_items(keep=i)

    def edit_fx(self):
        i, a = self.sel_index(), self.anim()
        if a is None or i is None:
            messagebox.showinfo("Animazioni", "Seleziona un elemento dell'animazione.")
            return
        it = a["items"][i]
        name, idx = self.current, i

        def apply(fx):
            self.app.store.data["animations"][name]["items"][idx]["fx"] = fxm.clean_fx(fx)
            self.app.store.save()
            self.app.show("animations")
            self.fill_items(keep=idx)

        def reset():
            self.app.store.data["animations"][name]["items"][idx]["fx"] = None
            self.app.store.save()
            self.app.show("animations")
            self.fill_items(keep=idx)

        self.app.open_editor(it["clip"], self.app.store.item_fx(it), apply,
                             f"{self.app.store.short(it['clip'])}  ·  elemento {i + 1} di “{name}”  (modifica solo qui)",
                             apply_label="✔  Applica solo a questo elemento", back="animations",
                             on_reset=reset, reset_label="↺ Segui il suono")


# ================================================================== pagina: Editor
class FxSlider(ctk.CTkFrame):
    def __init__(self, master, label, lo, hi, fmt, on_change, log=False):
        super().__init__(master, fg_color="transparent")
        self.lo, self.hi, self.fmt, self.log, self.cb = lo, hi, fmt, log, on_change
        self.lab = ctk.CTkLabel(self, text=label, anchor="w", text_color=TEXT, font=ctk.CTkFont(FONT, 12), width=118)
        self.lab.grid(row=0, column=0, sticky="w")
        self.s = ctk.CTkSlider(self, from_=0, to=1, number_of_steps=400, height=16, command=self._moved,
                               progress_color=ACCENT, button_color=ACCENT, button_hover_color=ACCENT_H, fg_color=PANEL3)
        self.s.grid(row=0, column=1, sticky="ew", padx=8)
        self.val = ctk.CTkLabel(self, text="", anchor="e", text_color=ACCENT, font=ctk.CTkFont(FONT, 12, "bold"), width=84)
        self.val.grid(row=0, column=2)
        self.grid_columnconfigure(1, weight=1)
        self.set(lo)

    def _to_s(self, v):
        v = min(max(v, self.lo), self.hi)
        if self.log:
            return float(np.log(v / self.lo) / np.log(self.hi / self.lo))
        return (v - self.lo) / (self.hi - self.lo) if self.hi > self.lo else 0.0

    def _from_s(self, s):
        return self.lo * (self.hi / self.lo) ** s if self.log else self.lo + s * (self.hi - self.lo)

    def _moved(self, s):
        self.val.configure(text=self.fmt.format(self._from_s(s)))
        self.cb()

    def get(self):
        return self._from_s(self.s.get())

    def set(self, v):
        self.s.set(self._to_s(v))
        self.val.configure(text=self.fmt.format(v))

    def set_range(self, lo, hi):
        self.lo, self.hi = lo, max(hi, lo + 0.01)


class EditorPage(ctk.CTkFrame):
    SLIDERS = {
        "Base": [("gain_db", "Volume", -24, 12, "{:+.1f} dB", False), ("start_s", "Taglia inizio", 0, 1, "{:.2f} s", False),
                 ("end_s", "Taglia fine", 0, 1, "{:.2f} s", False), ("fade_in", "Dissolvenza in", 0, 2, "{:.2f} s", False),
                 ("fade_out", "Dissolvenza out", 0, 2, "{:.2f} s", False)],
        "Tono e colore": [("pitch_st", "Tono", -12, 12, "{:+.1f} st", False),
                          ("highpass", "Taglia bassi", 20, 2000, "{:.0f} Hz", True),
                          ("lowpass", "Taglia acuti", 500, 20000, "{:.0f} Hz", True),
                          ("distortion", "Distorsione", 0, 1, "{:.0%}", False)],
        "Voce robot": [("robot", "Robot", 0, 1, "{:.0%}", False), ("robot_hz", "Frequenza robot", 20, 400, "{:.0f} Hz", True),
                       ("vibrato", "Vibrato", 0, 1, "{:.0%}", False), ("vibrato_hz", "Velocità vibrato", 1, 14, "{:.1f} Hz", False)],
        "Spazio": [("echo_mix", "Eco", 0, 1, "{:.0%}", False), ("echo_ms", "Ritardo eco", 40, 900, "{:.0f} ms", False),
                   ("echo_fb", "Ripetizioni eco", 0, 0.9, "{:.0%}", False),
                   ("reverb_mix", "Riverbero", 0, 1, "{:.0%}", False), ("reverb_time", "Durata riverbero", 0.2, 5, "{:.1f} s", False)],
    }

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.key = None
        self.src = None
        self.fx = fxm.new_fx()
        self.on_apply = None
        self.back = "library"
        self._job = None
        self._busy = False

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x")
        title_label(top, "Editor effetti").pack(side="left")
        self.target = ctk.CTkLabel(top, text="", text_color=MUTED, font=ctk.CTkFont(FONT, 13))
        self.target.pack(side="left", padx=16, pady=(8, 0))
        self.pick_map = {}
        self.pick = ctk.CTkOptionMenu(top, values=["—"], width=300, height=34, fg_color=PANEL2, button_color=PANEL3,
                                      button_hover_color=ACCENT_D, dynamic_resizing=False, command=self.pick_changed)
        self.pick.pack(side="right")
        ctk.CTkLabel(top, text="Suono:", text_color=MUTED).pack(side="right", padx=(0, 8))

        card = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=10)
        card.pack(fill="x", pady=(10, 0))
        self.wave = Wave(card, height=90)
        self.wave.pack(fill="x", padx=10, pady=(10, 6))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(0, 10))
        btn(row, "▶  Anteprima con effetti", self.preview, "primary", width=190).pack(side="left")
        btn(row, "Originale", self.preview_original, width=100).pack(side="left", padx=8)
        btn(row, "■", self.app.stop_all, "ghost", width=44).pack(side="left")
        self.sum = muted(row, "")
        self.sum.pack(side="left", padx=14)
        self.dur = muted(row, "")
        self.dur.pack(side="right")

        pr = ctk.CTkFrame(self, fg_color="transparent")
        pr.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(pr, text="Preset rapidi:", text_color=MUTED).pack(side="left", padx=(0, 8))
        for name in fxm.PRESETS:
            ctk.CTkButton(pr, text=name, height=28, corner_radius=14, fg_color=PANEL3, hover_color="#52412d",
                          text_color=TEXT, font=ctk.CTkFont(FONT, 12), width=10,
                          command=lambda n=name: self.preset(n)).pack(side="left", padx=3)

        sc = ctk.CTkScrollableFrame(self, fg_color="transparent")
        sc.pack(fill="both", expand=True, pady=(8, 0))
        self.sl = {}
        cols = [ctk.CTkFrame(sc, fg_color="transparent"), ctk.CTkFrame(sc, fg_color="transparent")]
        cols[0].pack(side="left", fill="both", expand=True, padx=(0, 6), anchor="n")
        cols[1].pack(side="left", fill="both", expand=True, padx=(6, 0), anchor="n")
        for gi, (group, items) in enumerate(self.SLIDERS.items()):
            c = ctk.CTkFrame(cols[gi % 2], fg_color=PANEL, corner_radius=10)
            c.pack(fill="x", pady=6)
            ctk.CTkLabel(c, text=group, font=ctk.CTkFont(FONT, 14, "bold"), text_color=ACCENT).pack(anchor="w", padx=14, pady=(10, 2))
            for key, label, lo, hi, fmt, log in items:
                s = FxSlider(c, label, lo, hi, fmt, self.changed, log)
                s.pack(fill="x", padx=14, pady=3)
                self.sl[key] = s
            ctk.CTkFrame(c, height=6, fg_color="transparent").pack()
        c = ctk.CTkFrame(cols[0], fg_color=PANEL, corner_radius=10)
        c.pack(fill="x", pady=6)
        self.sw_rev = ctk.CTkSwitch(c, text="Inverti (suona al contrario)", command=self.changed, progress_color=ACCENT,
                                    button_color=TEXT, button_hover_color="#fff")
        self.sw_rev.pack(anchor="w", padx=14, pady=(12, 6))
        self.sw_norm = ctk.CTkSwitch(c, text="Normalizza (porta al massimo volume pulito)", command=self.changed,
                                     progress_color=ACCENT, button_color=TEXT, button_hover_color="#fff")
        self.sw_norm.pack(anchor="w", padx=14, pady=(0, 12))

        bar = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=10)
        bar.pack(fill="x", pady=(8, 0))
        self.b_apply = btn(bar, "💾  Salva sul suono", self.apply, "primary", width=200)
        self.b_apply.pack(side="left", padx=10, pady=10)
        btn(bar, "📤  Esporta come nuovo MP3…", self.export, width=220).pack(side="left", padx=4)
        btn(bar, "Azzera cursori", lambda: self.preset("Originale"), "ghost", width=120).pack(side="left", padx=4)
        self.b_reset = btn(bar, "↺ Torna all'originale", self.reset, "danger", width=190)
        self.b_reset.pack(side="left", padx=4)
        self.status = muted(bar, "")
        self.status.pack(side="right", padx=14)

    # -- selezione del suono
    def on_show(self):
        keys = self.app.store.scan()
        self.pick_map = {self.app.store.short(k): k for k in keys}
        names = list(self.pick_map) or ["—"]
        self.pick.configure(values=names)
        if self.src is None and keys:
            sel = self.app.pages["library"].selection()
            self.app.open_editor_clip(sel[0] if sel else keys[0])
        elif self.key:
            self.pick.set(self.app.store.short(self.key))

    def pick_changed(self, name):
        key = self.pick_map.get(name)
        if key:
            self.app.open_editor_clip(key)

    # -- caricamento
    def load(self, key, fx, on_apply, label, apply_label, back, on_reset=None, reset_label="↺ Torna all'originale"):
        self.key = key
        self.on_apply = on_apply
        self.on_reset = on_reset
        self.b_reset.configure(text=reset_label)
        self.back = back
        self.b_apply.configure(text=apply_label)
        self.target.configure(text=label if label != self.app.store.short(key) else "", text_color=TEXT)
        self.pick.set(self.app.store.short(key))
        self.src = fxm.load_audio(self.app.store.path_for(key))
        total = len(self.src) / fxm.SR
        self.sl["start_s"].set_range(0, total)
        self.sl["end_s"].set_range(0, total)
        self.set_fx(fxm.clean_fx(fx))
        self.status.configure(text="")

    def set_fx(self, fx):
        self.fx = fxm.clean_fx(fx)
        for k, s in self.sl.items():
            s.set(self.fx[k])
        (self.sw_rev.select if self.fx["reverse"] else self.sw_rev.deselect)()
        (self.sw_norm.select if self.fx["normalize"] else self.sw_norm.deselect)()
        self.refresh_wave()

    def read_fx(self):
        fx = {k: round(s.get(), 4) for k, s in self.sl.items()}
        fx["reverse"] = bool(self.sw_rev.get())
        fx["normalize"] = bool(self.sw_norm.get())
        # i valori "spenti" degli slider a scala logica restano esattamente quelli di default
        if fx["lowpass"] > 19000:
            fx["lowpass"] = 20000.0
        if fx["highpass"] < 25:
            fx["highpass"] = 20.0
        return fx

    def changed(self):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(140, self.refresh_wave)

    def refresh_wave(self):
        self._job = None
        if self.src is None:
            return
        self.fx = fxm.clean_fx(self.read_fx())
        y = fxm.apply_fx(self.src, self.fx)
        self.wave.set_audio(y)
        self.sum.configure(text=fxm.fx_summary(self.fx))
        self.dur.configure(text=f"{len(self.src) / fxm.SR:.2f}s  →  {len(y) / fxm.SR:.2f}s")
        self._out = y

    def preset(self, name):
        if self.src is None:
            return
        base = fxm.new_fx(**fxm.PRESETS[name])
        base["start_s"], base["end_s"] = (0.0, 0.0) if name == "Originale" else (self.fx["start_s"], self.fx["end_s"])
        if name != "Originale":
            base["gain_db"] = base["gain_db"] or self.fx["gain_db"]
        self.set_fx(base)

    # -- ascolto
    def preview(self):
        if self.src is None:
            return
        if self._job:
            self.after_cancel(self._job)
            self.refresh_wave()
        self.app.play_array(self._out, self.app.store.short(self.key) + " (con effetti)", self.wave)

    def preview_original(self):
        if self.src is not None:
            self.app.play_array(self.src, self.app.store.short(self.key) + " (originale)", None)

    # -- salvataggio
    def apply(self):
        if self.src is None or not self.on_apply:
            return
        if self._job:
            self.after_cancel(self._job)
            self.refresh_wave()
        self.on_apply(self.fx)
        self.status.configure(text="✔ Salvato: aggiornato in tutte le emozioni e animazioni"
                              if self.back == "library" else "✔ Applicato", text_color=GOOD)
        self.after(2500, lambda: self.status.configure(text=""))

    def reset(self):
        if self.src is None:
            return
        if self.on_reset:
            self.on_reset()
            return
        if self.app.store.has_mod(self.key) and not messagebox.askyesno(
                "Torna all'originale", "Cancello la versione modificata di questo suono?\n"
                                       "Tornerà com'era in tutte le emozioni e animazioni. L'originale non cambia."):
            return
        self.app.store.set_clip_fx(self.key, fxm.new_fx())
        self.set_fx(fxm.new_fx())
        self.app.refresh_views()
        self.status.configure(text="✔ Tornato all'originale", text_color=GOOD)
        self.after(2500, lambda: self.status.configure(text=""))

    def export(self):
        if self.src is None:
            return
        if self._job:
            self.after_cancel(self._job)
            self.refresh_wave()
        st = self.app.store
        out_dir = os.path.join(st.audio_dir, "esportati")
        os.makedirs(out_dir, exist_ok=True)
        path = filedialog.asksaveasfilename(title="Esporta come nuovo MP3", initialdir=out_dir, defaultextension=".mp3",
                                            initialfile=st.short(self.key) + "_nuovo.mp3", filetypes=[("MP3", "*.mp3")])
        if not path:
            return
        try:
            fxm.save_mp3(self._out, path)
        except Exception as ex:
            messagebox.showerror("Esporta", f"Non sono riuscito a scrivere l'MP3:\n{ex}")
            return
        new = st.key_for(path)
        # il nuovo suono eredita le emozioni dell'originale
        for e in st.emotions_of(self.key):
            st.toggle_emotion([new], e, True)
        self.app.pages["library"].refresh()
        messagebox.showinfo("Esportato", f"Creato {os.path.basename(path)}\n"
                                         "(è un suono nuovo e indipendente, già nella Libreria con le stesse emozioni dell'originale).")


# ================================================================== pagina: Unisci suoni
class MixPage(ctk.CTkFrame):
    """Mette in fila due o piu' suoni, con pause o fusioni continue, e salva il risultato con un nome."""

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.pieces = []          # {"clip": key, "gap_ms": int, "mod": bool}
        self._out = None
        self._job = None
        title_label(self, "Unisci suoni").pack(anchor="w")
        muted(self, "Metti in fila due o più suoni, aggiungi pause oppure lascia che l'algoritmo li fonda in modo continuo. "
                    "Poi salva il risultato con un nome: diventa un suono nuovo della Libreria.").pack(anchor="w")

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", pady=(10, 6))
        ctk.CTkLabel(top, text="Nome del nuovo suono", text_color=MUTED).pack(side="left")
        self.name_var = tk.StringVar()
        ctk.CTkEntry(top, textvariable=self.name_var, width=260, height=34, fg_color=PANEL2, border_color=PANEL3,
                     placeholder_text="es. saluto lungo").pack(side="left", padx=10)
        btn(top, "Nuovo mix", self.clear, "ghost", width=100).pack(side="left")
        ctk.CTkLabel(top, text="   Apri un mix salvato:", text_color=MUTED).pack(side="left")
        self.saved = ctk.CTkOptionMenu(top, values=["—"], width=220, height=34, fg_color=PANEL2, button_color=PANEL3,
                                       button_hover_color=ACCENT_D, command=self.open_mix)
        self.saved.pack(side="left", padx=8)

        box, self.tree = make_tree(self, [("n", "#", 40, "center", False), ("name", "Suono", 330, "w", True),
                                          ("gap", "Pausa dopo", 110, "center", False),
                                          ("ver", "Versione", 140, "center", False), ("dur", "Durata", 80, "center", False)],
                                   height=5, selectmode="browse")
        box.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_fields())
        self.tree.bind("<Double-1>", lambda e: self.play_piece())

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", pady=(8, 0))
        btn(row, "➕ Aggiungi dalla Libreria", self.add, "primary").pack(side="left")
        btn(row, "▶ Prova", self.play_piece, width=80).pack(side="left", padx=8)
        btn(row, "⬆", lambda: self.move(-1), "ghost", width=40).pack(side="left", padx=(0, 2))
        btn(row, "⬇", lambda: self.move(1), "ghost", width=40).pack(side="left")
        btn(row, "Versione: originale ⇄ modificata", self.toggle_version, width=230).pack(side="left", padx=8)
        btn(row, "➖ Togli", self.remove, "danger", width=90).pack(side="right")
        row2 = ctk.CTkFrame(self, fg_color="transparent")
        row2.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(row2, text="Pausa dopo il suono selezionato (ms):", text_color=MUTED).pack(side="left")
        self.gap_var = tk.StringVar(value="0")
        ctk.CTkEntry(row2, textvariable=self.gap_var, width=80, fg_color=PANEL2, border_color=PANEL3).pack(side="left", padx=8)
        btn(row2, "Imposta", self.set_gap, "ghost", width=80).pack(side="left")
        btn(row2, "Stessa pausa per tutti", self.set_gap_all, "ghost", width=170).pack(side="left", padx=8)
        muted(row2, "0 ms = i due suoni vengono uniti in modo continuo").pack(side="left", padx=8)

        opt = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=10)
        opt.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(opt, text="Rendi tutto più continuo", font=ctk.CTkFont(FONT, 14, "bold"),
                     text_color=ACCENT).grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 2))
        sw = dict(progress_color=ACCENT, button_color=TEXT, button_hover_color="#fff", command=self.changed)
        self.sw_trim = ctk.CTkSwitch(opt, text="Taglia i silenzi a inizio e fine di ogni suono", **sw)
        self.sw_match = ctk.CTkSwitch(opt, text="Pareggia il volume dei suoni", **sw)
        self.sw_cont = ctk.CTkSwitch(opt, text="Fondi i suoni senza pausa (dissolvenza incrociata + allineamento onda)", **sw)
        self.sw_norm = ctk.CTkSwitch(opt, text="Normalizza il risultato finale", **sw)
        for s in (self.sw_trim, self.sw_match, self.sw_cont, self.sw_norm):
            s.select()
        self.sw_trim.grid(row=1, column=0, sticky="w", padx=14, pady=3)
        self.sw_match.grid(row=2, column=0, sticky="w", padx=14, pady=3)
        self.sw_cont.grid(row=1, column=1, sticky="w", padx=14, pady=3)
        self.sw_norm.grid(row=2, column=1, sticky="w", padx=14, pady=3)
        self.xf = FxSlider(opt, "Durata della fusione", 20, 400, "{:.0f} ms", self.changed)
        self.xf.set(120)
        self.xf.grid(row=3, column=0, columnspan=2, sticky="ew", padx=14, pady=(4, 10))
        opt.grid_columnconfigure(0, weight=1)
        opt.grid_columnconfigure(1, weight=1)

        card = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=10)
        card.pack(fill="both", expand=True, pady=(10, 0))
        self.wave = Wave(card, height=80)
        self.wave.pack(fill="both", expand=True, padx=10, pady=(10, 6))
        r = ctk.CTkFrame(card, fg_color="transparent")
        r.pack(fill="x", padx=10, pady=(0, 10))
        btn(r, "▶  Ascolta il mix", self.preview, "primary", width=150).pack(side="left")
        btn(r, "■", self.app.stop_all, "ghost", width=44).pack(side="left", padx=8)
        self.info = muted(r, "")
        self.info.pack(side="left", padx=10)
        btn(r, "💾  Salva come nuovo suono", self.save, "primary", width=220).pack(side="right")
        self.refresh()

    # -- dati
    def on_show(self):
        names = list(self.app.store.data.get("mixes", {}))
        self.saved.configure(values=names or ["—"])
        self.fill()

    def sel_index(self):
        s = self.tree.selection()
        return int(s[0]) if s else None

    def options(self):
        return {"trim": bool(self.sw_trim.get()), "match": bool(self.sw_match.get()),
                "continuous": bool(self.sw_cont.get()), "normalize": bool(self.sw_norm.get()),
                "xfade_ms": float(self.xf.get())}

    def piece_audio(self, p):
        st = self.app.store
        x = fxm.load_audio(st.path_for(p["clip"]))
        if p.get("mod", True):
            fx = st.clip_fx(p["clip"])
            if not fxm.fx_is_default(fx):
                x = fxm.apply_fx(x, fx)
        return x

    def fill(self, keep=None):
        st = self.app.store
        self.tree.delete(*self.tree.get_children())
        for i, p in enumerate(self.pieces):
            ok = st.exists(p["clip"])
            ver = "modificata" if (p.get("mod", True) and st.has_mod(p["clip"])) else "originale"
            self.tree.insert("", "end", iid=str(i), values=(
                i + 1, ("" if ok else "⚠ ") + st.short(p["clip"]),
                "continuo" if p["gap_ms"] == 0 and i < len(self.pieces) - 1 else (f"{p['gap_ms']} ms" if i < len(self.pieces) - 1 else "—"),
                ver, fmt_dur(st.duration(p["clip"]) if ok else 0)))
        if keep is not None and self.tree.exists(str(keep)):
            self.tree.selection_set(str(keep))
        self.refresh()

    def load_fields(self):
        i = self.sel_index()
        if i is not None:
            self.gap_var.set(str(self.pieces[i]["gap_ms"]))

    # -- azioni sull'elenco
    def add(self):
        sel = self.app.pages["library"].selection()
        if not sel:
            messagebox.showinfo("Unisci", "Seleziona uno o più suoni nella Libreria, poi torna qui.")
            return
        for k in sel:
            self.pieces.append({"clip": k, "gap_ms": 0, "mod": True})
        self.fill()

    def remove(self):
        i = self.sel_index()
        if i is not None:
            del self.pieces[i]
            self.fill()

    def move(self, d):
        i = self.sel_index()
        if i is None or not 0 <= i + d < len(self.pieces):
            return
        self.pieces[i], self.pieces[i + d] = self.pieces[i + d], self.pieces[i]
        self.fill(keep=i + d)

    def toggle_version(self):
        i = self.sel_index()
        if i is not None:
            self.pieces[i]["mod"] = not self.pieces[i].get("mod", True)
            self.fill(keep=i)

    def _gap(self):
        try:
            return max(0, min(10000, int(float(self.gap_var.get().replace(",", ".")))))
        except ValueError:
            messagebox.showwarning("Pausa", "Scrivi un numero di millisecondi (per esempio 250).")
            return None

    def set_gap(self):
        i, g = self.sel_index(), self._gap()
        if i is not None and g is not None:
            self.pieces[i]["gap_ms"] = g
            self.fill(keep=i)

    def set_gap_all(self):
        g = self._gap()
        if g is not None:
            for p in self.pieces:
                p["gap_ms"] = g
            self.fill(keep=self.sel_index())

    def play_piece(self):
        i = self.sel_index()
        if i is not None:
            self.app.play_array(self.piece_audio(self.pieces[i]), self.app.store.short(self.pieces[i]["clip"]), None)

    # -- risultato
    def changed(self):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(150, self.refresh)

    def refresh(self):
        self._job = None
        good = [p for p in self.pieces if self.app.store.exists(p["clip"])]
        if not good:
            self._out = None
            self.wave.set_audio(None, "Aggiungi almeno un suono per vedere il mix")
            self.info.configure(text="")
            return
        try:
            out, joints = fxm.join_clips([self.piece_audio(p) for p in good], [p["gap_ms"] for p in good], self.options())
        except Exception as ex:
            self._out = None
            self.wave.set_audio(None, f"Errore: {ex}")
            return
        self._out = out
        self.wave.set_audio(out, markers=joints)
        n = len(good)
        self.info.configure(text=f"{n} suoni  ·  {len(out) / fxm.SR:.2f} s" + ("" if n > 1 else "  (ne serve più di uno per unire)"))

    def preview(self):
        if self._job:
            self.after_cancel(self._job)
            self.refresh()
        if self._out is not None:
            self.app.play_array(self._out, "mix: " + (self.name_var.get().strip() or "anteprima"), self.wave)

    # -- salvataggio
    def save(self):
        if self._job:
            self.after_cancel(self._job)
            self.refresh()
        if self._out is None or len(self.pieces) < 2:
            messagebox.showinfo("Unisci", "Aggiungi almeno due suoni.")
            return
        name = re.sub(r'[\\/:*?"<>|]+', "_", self.name_var.get().strip()).strip(". ")
        if not name:
            messagebox.showinfo("Unisci", "Scrivi un nome per il nuovo suono.")
            return
        st = self.app.store
        folder = os.path.join(st.audio_dir, "creati")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name + ".mp3")
        if os.path.exists(path) and name not in st.data.setdefault("mixes", {}) and not messagebox.askyesno(
                "Esiste già", f"Esiste già un suono “{name}” in creati. Lo sovrascrivo?"):
            return
        try:
            fxm.save_mp3(self._out, path)
        except Exception as ex:
            messagebox.showerror("Salva", f"Non sono riuscito a scrivere l'MP3:\n{ex}")
            return
        st.data["mixes"][name] = {"pieces": copy.deepcopy(self.pieces), "opts": self.options()}
        st.dur.pop(st.key_for(path), None)
        st.save()
        self.app.pages["library"].refresh()
        self.on_show()
        messagebox.showinfo("Salvato", f"Creato “{name}.mp3” in Audio MP3\\creati.\nLo trovi nella Libreria come suono nuovo: "
                                       "puoi dargli emozioni, effetti o metterlo in un'animazione.")

    def open_mix(self, name):
        m = self.app.store.data.get("mixes", {}).get(name)
        if not m:
            return
        self.pieces = copy.deepcopy(m["pieces"])
        o = m.get("opts", {})
        for s, k in ((self.sw_trim, "trim"), (self.sw_match, "match"), (self.sw_cont, "continuous"), (self.sw_norm, "normalize")):
            (s.select if o.get(k, True) else s.deselect)()
        self.xf.set(o.get("xfade_ms", 120))
        self.name_var.set(name)
        self.fill()

    def clear(self):
        self.pieces = []
        self.name_var.set("")
        self.fill()


# ================================================================== app
class App(ctk.CTk):
    def __init__(self, audio_dir):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title("WALL-E Audio Studio")
        self.geometry("1320x860")
        self.minsize(1120, 740)
        self.configure(fg_color=BG)
        self.cfg = self.load_cfg()
        style_tree()
        self.store = Store(audio_dir)
        self.player = fxm.Player()
        self.seq_token = 0
        self.active_wave = None
        self.msgq = queue.Queue()
        self.last_label = ""
        self.icon_imgs = {}

        self.build_sidebar()
        self.main = ctk.CTkFrame(self, fg_color="transparent")
        self.main.pack(side="top", fill="both", expand=True, padx=(0, 18), pady=(16, 6))
        self.bottom = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, height=64)
        self.build_bottom()

        self.pages = {"library": LibraryPage(self.main, self), "emotions": EmotionsPage(self.main, self),
                      "animations": AnimationsPage(self.main, self), "mix": MixPage(self.main, self),
                      "editor": EditorPage(self.main, self)}
        self.show("library")
        self.pages["library"].refresh()
        self.after(40, self.tick)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind("<Escape>", lambda e: self.stop_all())

    # -- config
    def load_cfg(self):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_cfg(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    # -- layout
    def image(self, name, width):
        k = (name, width)
        if k not in self.icon_imgs:
            try:
                im = Image.open(os.path.join(ASSETS, name))
                h = int(im.height * width / im.width)
                self.icon_imgs[k] = ctk.CTkImage(light_image=im, dark_image=im, size=(width, h))
            except Exception:
                self.icon_imgs[k] = None
        return self.icon_imgs[k]

    def build_sidebar(self):
        sb = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0, width=230)
        sb.pack(side="left", fill="y")
        sb.pack_propagate(False)
        logo = self.image("logo_light.png", 180)
        if logo:
            ctk.CTkLabel(sb, text="", image=logo).pack(pady=(26, 2))
        else:
            title_label(sb, "WALL·E", 26).pack(pady=(26, 2))
        ctk.CTkLabel(sb, text="AUDIO STUDIO", font=ctk.CTkFont(FONT, 12, "bold"), text_color=ACCENT).pack(pady=(0, 22))
        self.nav = {}
        for key, text in (("library", "🎵   Libreria"), ("emotions", "😮   Emozioni"),
                          ("animations", "🎞   Animazioni"), ("mix", "🧩   Unisci suoni"),
                          ("editor", "🎛   Editor effetti")):
            b = ctk.CTkButton(sb, text=text, anchor="w", height=46, corner_radius=10, font=ctk.CTkFont(FONT, 15),
                              fg_color="transparent", hover_color=PANEL3, text_color=TEXT,
                              command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=14, pady=3)
            self.nav[key] = b
        mascot = self.image("walle.png", 150)
        if mascot:
            ctk.CTkLabel(sb, text="", image=mascot).pack(side="bottom", pady=(0, 24))

    def build_bottom(self):
        self.bottom.pack(side="bottom", fill="x")
        self.bottom.pack_propagate(False)
        btn(self.bottom, "■  Stop", self.stop_all, "danger", width=90).pack(side="left", padx=(18, 10), pady=14)
        self.now = ctk.CTkLabel(self.bottom, text="Pronto", anchor="w", width=250, text_color=TEXT,
                                font=ctk.CTkFont(FONT, 13, "bold"))
        self.now.pack(side="left")
        self.prog = ctk.CTkProgressBar(self.bottom, height=8, progress_color=ACCENT, fg_color=PANEL3)
        self.prog.set(0)
        self.prog.pack(side="left", fill="x", expand=True, padx=14)
        devs = fxm.output_devices()
        self.dev_map = {"Predefinito di sistema": None}
        self.dev_map.update({n: i for n, i in devs})
        saved = self.cfg.get("device")
        if saved not in self.dev_map:
            saved = next((n for n in self.dev_map if "asus" in n.lower()), "Predefinito di sistema")
        self.dev = ctk.CTkOptionMenu(self.bottom, values=list(self.dev_map), width=260, height=32, fg_color=PANEL2,
                                     button_color=PANEL3, button_hover_color=ACCENT_D, command=self.set_device)
        self.dev.set(saved)
        self.player_dev(saved)
        self.dev.pack(side="right", padx=(8, 18))
        ctk.CTkLabel(self.bottom, text="🔊", font=ctk.CTkFont(size=16)).pack(side="right")
        self.vol = ctk.CTkSlider(self.bottom, from_=0, to=1, width=120, height=16, command=self.set_volume,
                                 progress_color=ACCENT, button_color=ACCENT, button_hover_color=ACCENT_H, fg_color=PANEL3)
        self.vol.set(self.cfg.get("volume", 0.8))
        self.player_vol(self.vol.get())
        self.vol.pack(side="right", padx=8)

    def player_dev(self, name):
        self.player.device = self.dev_map.get(name)

    def player_vol(self, v):
        self.player.volume = float(v) ** 1.5

    def set_device(self, name):
        self.player_dev(name)
        self.cfg["device"] = name
        self.save_cfg()

    def set_volume(self, v):
        self.player_vol(v)
        self.cfg["volume"] = round(float(v), 3)
        self.save_cfg()

    def show(self, name):
        for k, p in self.pages.items():
            p.pack_forget()
            self.nav[k].configure(fg_color=PANEL3 if k == name else "transparent",
                                  text_color=ACCENT if k == name else TEXT)
        self.pages[name].pack(fill="both", expand=True)
        if hasattr(self.pages[name], "on_show"):
            self.pages[name].on_show()

    def set_audio_dir(self, d):
        self.stop_all()
        self.store = Store(d)
        self.cfg["audio_dir"] = self.store.audio_dir
        self.save_cfg()
        self.pages["library"].build_chips()
        self.pages["library"].refresh()
        self.pages["emotions"].current = None
        self.pages["animations"].current = None
        self.pages["mix"].clear()

    def refresh_views(self):
        self.pages["library"].refresh()
        self.pages["emotions"].fill_clips()
        self.pages["animations"].fill_items()

    def emotions_changed(self):
        self.pages["library"].build_chips()
        self.pages["library"].refresh()
        self.pages["emotions"].rebuild_list()
        self.pages["animations"].fill_items()

    # -- editor
    def open_editor_clip(self, key):
        def apply(fx):
            self.store.set_clip_fx(key, fx)
            self.refresh_views()

        self.open_editor(key, self.store.clip_fx(key), apply, self.store.short(key),
                         apply_label="💾  Salva (aggiorna ovunque)", back="library")

    def open_editor(self, key, fx, on_apply, label, apply_label, back, on_reset=None, reset_label="↺ Torna all'originale"):
        try:
            self.pages["editor"].load(key, fx, on_apply, label, apply_label, back, on_reset, reset_label)
        except Exception as ex:
            messagebox.showerror("Editor", f"Non riesco ad aprire il suono:\n{ex}")
            return
        self.show("editor")

    # -- audio
    def play_array(self, x, label, wave=None):
        try:
            self.seq_token += 1
            self.player.play(x, label)
            self.active_wave = wave
        except RuntimeError as ex:
            messagebox.showerror("Audio", str(ex))

    def play_key(self, key, fx=None, with_fx=True, wave=None):
        st = self.store
        try:
            x = fxm.load_audio(st.path_for(key))
        except Exception as ex:
            messagebox.showerror("Audio", f"Non riesco a leggere {st.short(key)}:\n{ex}")
            return
        use = (st.clip_fx(key) if fx is None else fxm.clean_fx(fx)) if with_fx else None
        y = fxm.apply_fx(x, use) if use and not fxm.fx_is_default(use) else x
        self.play_array(y, st.short(key), wave)

    def play_animation(self, name):
        a = self.store.data["animations"].get(name)
        if not a or not a["items"]:
            messagebox.showinfo("Animazioni", "Questa animazione è vuota.")
            return
        self.player.stop()
        self.seq_token += 1
        token = self.seq_token
        items = [copy.deepcopy(i) for i in a["items"]]
        if a["mode"] == "random":
            ws = [AnimationsPage.weight_of(i) for i in items]
            items = [random.choices(items, weights=ws if sum(ws) > 0 else None, k=1)[0]]
        st = self.store

        def run():
            for n, it in enumerate(items):
                if token != self.seq_token:
                    return
                try:
                    x = fxm.apply_fx(fxm.load_audio(st.path_for(it["clip"])), st.item_fx(it))
                    ok = self.player.play_blocking(x, f"{name}  ({n + 1}/{len(items)})  {st.short(it['clip'])}")
                except Exception as ex:
                    self.msgq.put(f"Animazione: {ex}")
                    return
                if not ok or token != self.seq_token:
                    return
                end = time.monotonic() + it.get("gap_ms", 150) / 1000
                while time.monotonic() < end:
                    if token != self.seq_token:
                        return
                    time.sleep(0.01)

        self.active_wave = None
        threading.Thread(target=run, daemon=True).start()

    def stop_all(self):
        self.seq_token += 1
        self.player.stop()

    def tick(self):
        pos = self.player.position()
        if pos:
            frac = pos[0] / pos[1]
            self.prog.set(frac)
            lab = getattr(self.player, "label", "")
            if lab != self.last_label:
                self.now.configure(text="▶  " + lab[:34])
                self.last_label = lab
            if self.active_wave is not None:
                self.active_wave.set_playhead(frac)
        else:
            if self.last_label != "":
                self.prog.set(0)
                self.now.configure(text="Pronto")
                self.last_label = ""
                if self.active_wave is not None:
                    self.active_wave.set_playhead(None)
        try:
            while True:
                messagebox.showerror("Audio", self.msgq.get_nowait())
        except queue.Empty:
            pass
        self.after(40, self.tick)

    def on_close(self):
        self.stop_all()
        self.store.save()
        self.destroy()


def default_audio_dir():
    if len(sys.argv) > 1 and os.path.isdir(sys.argv[1]):
        return sys.argv[1]
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            d = json.load(f).get("audio_dir")
            if d and os.path.isdir(d):
                return d
    except Exception:
        pass
    guess = os.path.abspath(os.path.join(HERE, "..", "Audio MP3"))
    return guess if os.path.isdir(guess) else HERE


if __name__ == "__main__":
    App(default_audio_dir()).mainloop()
