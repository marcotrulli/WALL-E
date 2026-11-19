#!/usr/bin/env python3
"""WALL-E Display (sul Raspberry) - lo schermo verticale del busto, versione collegata al bus.

Stesso aspetto di ieri (lamiera arancione ammaccata, scritte incise, viti, occhio a LED, onda del suono, logo),
ma i dati arrivano dal bus invece che da un assistente locale:
  "stato", "loco.stato"           stato del robot e movimento in corso (titolo + lampada)
  "pc.cmd" mostra / mic / esprimi fase del PC (ti sento, capisco, penso), chat, livello del microfono Kinect
  "intera.suono"                  onda + inviluppo del verso che suona sulla TV (l'occhio pulsa a ritmo)
  "intera.occhi"                  animazione degli occhi SX/DX
  "pc.out"                        riflessi, limiti, guasti (righe di chat)
  "pc.collegato" / "pc.perso"
Tasti: Esc ferma tutto - F11 schermo intero - clic destro menu.
"""
import json
import math
import os
import queue
import sys
import time
import tkinter as tk
import tkinter.font as tkfont

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def to_photo(img):
    """PIL -> tk.PhotoImage passando da PNG (sul Pi manca PIL.ImageTk, Tk 8.6 legge il PNG da solo)."""
    import base64
    import io
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    return tk.PhotoImage(data=base64.b64encode(buf.getvalue()))

from common import ROOT, audio_dir, load_config, make_log
from pi.bus import BusClient

INK, INK2, INK3 = "#120c05", "#4a2a0c", "#7a1f0c"
SOCKET, AMBER = "#1a120a", "#ffb52e"
PC_STATES = {   # fase del PC -> (colore, titolo)
    "avvio": ("#4ad6ff", "Mi sveglio"), "ascolto": ("#8cff3a", "In ascolto"), "voce": ("#ffe14d", "Ti sento"),
    "trascrivo": ("#4ad6ff", "Capisco le parole"), "penso": ("#c39bff", "Sto pensando"),
    "pausa": ("#6b5a45", "Ascolto in pausa"), "errore": ("#ff4d3d", "Problema"),
}
ROBOT_STATES = {
    "fermo": ("#8cff3a", "Pronto"), "standby": ("#6b5a45", "Standby"), "movimento": ("#ffe14d", "In movimento"),
    "ascoltando": ("#8cff3a", "Ti ascolto"), "pensando": ("#c39bff", "Sto pensando"), "curiosando": ("#4ad6ff", "Curioso"),
    "esplorando": ("#4ad6ff", "Esploro"), "giocando": ("#ffe14d", "Gioco"), "dormendo": ("#6b5a45", "Dormo"),
}
TAGS = {"user": ("txt", INK), "ign": ("ign", INK2), "plan": ("tiny", INK2), "play": ("txt", INK3),
        "say": ("say", INK), "sys": ("tiny", INK2), "err": ("say", "#8b0000")}


def blend(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def make_texture(W, H):
    """Lamiera arancione bitorzoluta (identica al display del PC)."""
    rng = np.random.default_rng(11)

    def noise(sw, sh):
        a = rng.random((max(sh, 2), max(sw, 2))).astype(np.float32)
        im = Image.fromarray((a * 255).astype("uint8")).resize((W, H), Image.BICUBIC)
        return np.asarray(im, dtype=np.float32) / 255

    h = (0.42 * noise(W // 46 + 2, H // 46 + 2) + 0.30 * noise(W // 19 + 2, H // 19 + 2)
         + 0.18 * noise(W // 8 + 2, H // 8 + 2) + 0.10 * noise(W // 3 + 2, H // 3 + 2))
    cr = Image.new("L", (W, H), 0)
    dr = ImageDraw.Draw(cr)
    for _ in range(int(W * H / 6500)):
        r = int(rng.integers(7, 30))
        x, y = int(rng.integers(0, W)), int(rng.integers(0, H))
        dr.ellipse((x - r, y - r * rng.uniform(0.6, 1.0), x + r, y + r * rng.uniform(0.6, 1.0)), fill=int(rng.integers(90, 255)))
    cr = np.asarray(cr.filter(ImageFilter.GaussianBlur(3.2)), np.float32) / 255
    h = h - 0.55 * cr
    gy, gx = np.gradient(h)
    shade = -(gx + gy)
    shade = shade / (float(shade.std()) + 1e-6) * 15
    depth = np.clip((0.52 - h) * 2.4, 0, 1)
    base = np.array([232, 142, 42], np.float32)
    brown = np.array([160, 86, 32], np.float32)
    tb = (depth * 0.60 + np.clip((noise(W // 90 + 2, H // 90 + 2) - 0.5) * 0.5, 0, 0.2))[..., None]
    img = base * (1 - tb) + brown * tb
    img = img + shade[..., None] * np.array([1.0, 0.85, 0.6], np.float32)
    img *= (0.95 + 0.10 * noise(W // 24 + 2, H // 24 + 2))[..., None]
    img += ((noise(W // 2 + 2, H // 2 + 2) - 0.5) * 12)[..., None]
    rust = (np.clip((noise(W // 34 + 2, H // 34 + 2) - 0.70) * 6, 0, 1) * 0.42)[..., None]
    img = img * (1 - rust) + np.array([118, 58, 24], np.float32) * rust
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.minimum.reduce([xx, W - 1 - xx, yy, H - 1 - yy]).astype(np.float32)
    edge = np.clip(1 - d / (0.07 * min(W, H)), 0, 1) ** 1.6
    img *= (1 - 0.34 * edge)[..., None]
    out = Image.fromarray(np.clip(img, 0, 255).astype("uint8")).convert("RGBA")
    sc = ImageDraw.Draw(out, "RGBA")
    for _ in range(int(W * H / 30000)):
        x, y = int(rng.integers(0, W)), int(rng.integers(0, H))
        L = int(rng.integers(6, 22))
        a = rng.uniform(-0.7, 0.7)
        sc.line((x, y, x + L * math.cos(a), y + L * math.sin(a)), fill=(255, 205, 150, 34), width=1)
    return out


class Display(tk.Tk):
    def __init__(self, cfg, log, fullscreen=False):
        super().__init__()
        self.cfg, self.log = cfg, log
        self.title("WALL-E display")
        self.configure(bg="#7a3f12")
        self.geometry("380x680+10+10")
        self.minsize(220, 400)
        fams = set(tkfont.families())
        pick = lambda *names: next((n for n in names if n in fams), "TkDefaultFont")   # noqa: E731
        self.michroma = "Michroma" in fams
        self.fam_h = pick("Michroma", "Bahnschrift SemiBold", "DejaVu Sans Condensed", "DejaVu Sans", "Segoe UI Semibold")
        self.fam_b = pick("Bahnschrift", "DejaVu Sans Condensed", "DejaVu Sans", "Segoe UI")
        F = lambda fam, **k: tkfont.Font(family=fam, size=-12, **k)   # noqa: E731
        self.fonts = {"title": F(self.fam_h, weight="bold"), "emo": F(self.fam_h, weight="bold"), "sub": F(self.fam_b),
                      "txt": F(self.fam_b), "say": F(self.fam_h, weight="bold"), "ign": F(self.fam_b, slant="italic"),
                      "tiny": F(self.fam_b)}
        self.emo_colors = self._emotion_colors()
        self.q = queue.Queue()
        self.robot_state, self.moving = "standby", ""
        self.pc_phase, self.pc_text, self.pc_at, self.pc_on = "", "", 0.0, False
        self.emotion, self.emotion_at = None, 0.0
        self.eyes = ("aperti", "aperti")
        self.mic, self.mic_at = 0.0, 0.0
        self.sound = None              # (inizio, durata, picchi, inviluppo, id)
        self.level = 0.0
        self.lines = []
        self.L = None
        self.photo = None
        self.render_job = None
        self.fullscreen = False
        try:
            self.logo_src = Image.open(os.path.join(ROOT, "assets", "logo.png")).convert("RGBA")
        except Exception:
            self.logo_src = None
        self.cv = tk.Canvas(self, highlightthickness=0, bg="#c9701c")
        self.cv.pack(fill="both", expand=True)
        self.bg_item = self.cv.create_image(0, 0, anchor="nw")
        m = tk.Menu(self, tearoff=0, bg="#1a1710", fg="#f0e6d0", activebackground=AMBER, activeforeground="#000", bd=0)
        m.add_command(label="Ferma tutto (Esc)", command=self.stop)
        m.add_command(label="Schermo intero (F11)", command=self.toggle_full)
        m.add_command(label="Pulisci la chat", command=lambda: (self.lines.clear(), self.render_chat()))
        self.menu = m
        self.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        self.bind("<Escape>", lambda e: self.stop())
        self.bind("<F11>", lambda e: self.toggle_full())
        self.bind("<Configure>", self.on_resize)
        self.add("sys", "Mi sto preparando…")
        self.bus = BusClient("display", ["stato", "loco.stato", "pc.cmd", "intera.suono", "intera.occhi", "pc.out",
                                         "pc.collegato", "pc.perso"], cfg["bus"]["porta"],
                             lambda t, d, da: self.q.put((t, d)), log=log)
        if fullscreen:
            self.after(300, self.toggle_full)
        self.after(40, self.tick)

    def _emotion_colors(self):
        try:
            with open(os.path.join(audio_dir(self.cfg), "walle_studio.json"), encoding="utf-8") as f:
                return {k: v.get("color", AMBER) for k, v in json.load(f).get("emotions", {}).items()}
        except (OSError, ValueError):
            return {}

    # ------------------------------------------------------------ comandi
    def stop(self):
        self.bus.pub("pc.cmd", {"cmd": "stop", "id": "display"})
        self.add("sys", "■ stop")

    def toggle_full(self):
        self.fullscreen = not self.fullscreen
        self.attributes("-fullscreen", self.fullscreen)

    # ------------------------------------------------------------ geometria
    def on_resize(self, e):
        if e.widget is not self:
            return
        if self.render_job:
            self.after_cancel(self.render_job)
        self.render_job = self.after(150, self.relayout)

    def relayout(self):
        self.render_job = None
        W, H = self.winfo_width(), self.winfo_height()
        if W < 150 or H < 250:
            return
        pad = max(10, int(W * 0.06))
        title_h, sub_h = int(W * 0.082), int(W * 0.05)
        top = pad + title_h + sub_h + int(H * 0.012)
        logo_w = int(W * 0.46)
        logo_h = int(logo_w * (self.logo_src.height / self.logo_src.width)) if self.logo_src else int(W * 0.09)
        bottom_y = H - pad
        wave_h = max(26, int(H * 0.062))
        wave_bottom = bottom_y - logo_h - int(H * 0.04)
        orb_h = int(H * 0.22)
        self.L = {"W": W, "H": H, "pad": pad, "lamp": max(5, int(W * 0.027)), "title_h": title_h,
                  "orb_c": (W // 2, top + orb_h // 2), "orb_r": int(min(orb_h / 2, W * 0.34)),
                  "name_y": top + orb_h + int(H * 0.012), "logo": (W - pad - logo_w, bottom_y - logo_h, logo_w, logo_h),
                  "wave": (pad, wave_bottom - wave_h, W - pad, wave_bottom),
                  "prog": (pad, wave_bottom + 6, W - pad, wave_bottom + 10), "chat_w": W - 2 * pad,
                  "wave_top": wave_bottom - wave_h}
        k = 0.78 if self.michroma else 1.0
        px = lambda f: -max(9, int(W * f))   # noqa: E731
        for name, f in (("title", 0.060 * k), ("emo", 0.074 * k), ("sub", 0.040), ("txt", 0.046),
                        ("say", 0.046), ("ign", 0.042), ("tiny", 0.036)):
            self.fonts[name].configure(size=px(f))
        self.render_plate()
        self.place_items()
        self.render_chat()
        self.draw_wave()

    def heading(self, text):
        text = text.upper()
        return text if self.michroma else "   ".join(" ".join(w) for w in text.split(" "))

    def render_plate(self):
        L = self.L
        W, H, pad = L["W"], L["H"], L["pad"]
        img = make_texture(W, H)
        d = ImageDraw.Draw(img, "RGBA")
        s = max(1.0, W / 380)
        d.rounded_rectangle((3 * s, 3 * s, W - 4 * s, H - 4 * s), radius=int(14 * s), outline=(35, 18, 6, 235), width=max(2, int(2.2 * s)))
        d.rounded_rectangle((6 * s, 6 * s, W - 7 * s, H - 7 * s), radius=int(12 * s), outline=(255, 205, 140, 95), width=max(1, int(s)))
        for cx, cy in ((16 * s, 16 * s), (W - 16 * s, 16 * s), (16 * s, H - 16 * s), (W - 16 * s, H - 16 * s)):
            r = 5.5 * s
            d.ellipse((cx - r - s, cy - r - s, cx + r + s, cy + r + s), fill=(30, 15, 5, 130))
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(120, 108, 92, 255), outline=(40, 30, 20, 255))
            d.ellipse((cx - r * 0.55, cy - r * 0.75, cx + r * 0.25, cy - r * 0.05), fill=(190, 178, 160, 160))
            d.line((cx - r * 0.7, cy + r * 0.45, cx + r * 0.7, cy - r * 0.45), fill=(35, 28, 20, 255), width=max(1, int(1.4 * s)))
        cx, cy = L["orb_c"]
        R = L["orb_r"]
        d.ellipse((cx - R - 5 * s, cy - R - 3 * s, cx + R + 5 * s, cy + R + 7 * s), fill=(255, 205, 140, 75))
        d.ellipse((cx - R - 4 * s, cy - R - 4 * s, cx + R + 4 * s, cy + R + 4 * s), fill=(40, 22, 8, 255))
        d.ellipse((cx - R, cy - R, cx + R, cy + R), fill=(26, 18, 10, 255))
        self.divider_y = yline = L["name_y"] + int(W * 0.145)
        d.line((pad, yline, W - pad, yline), fill=(40, 20, 6, 220), width=max(2, int(2 * s)))
        d.line((pad, yline + 2 * s, W - pad, yline + 2 * s), fill=(255, 205, 140, 90), width=max(1, int(s)))
        wx0, wy0, wx1, wy1 = L["wave"]
        d.rounded_rectangle((wx0 - 3 * s, wy0 - 3 * s, wx1 + 3 * s, wy1 + 4 * s), radius=int(8 * s), fill=(255, 205, 140, 70))
        d.rounded_rectangle((wx0 - 2 * s, wy0 - 2 * s, wx1 + 2 * s, wy1 + 2 * s), radius=int(7 * s), fill=(40, 22, 8, 255))
        d.rounded_rectangle((wx0, wy0, wx1, wy1), radius=int(6 * s), fill=(26, 18, 10, 255))
        px0, py0, px1, py1 = L["prog"]
        d.rounded_rectangle((px0, py0, px1, py1), radius=3, fill=(40, 22, 8, 235))
        lx, ly, lw, lh = L["logo"]
        if self.logo_src is not None:
            logo = self.logo_src.resize((lw, lh), Image.LANCZOS)
            sh = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
            sh.paste((255, 205, 140, 110), mask=logo.getchannel("A"))
            img.alpha_composite(sh, (lx + 1, ly + 2))
            img.alpha_composite(logo, (lx, ly))
        self.photo = to_photo(img.convert("RGB"))
        self.cv.itemconfigure(self.bg_item, image=self.photo)
        self.cv.tag_lower(self.bg_item)

    def place_items(self):
        cv, L = self.cv, self.L
        cv.delete("ui")
        pad, lamp = L["pad"], L["lamp"]
        y_title = pad + L["title_h"] // 2
        self.lamp_item = cv.create_oval(pad, y_title - lamp, pad + 2 * lamp, y_title + lamp, fill="#6b5a45",
                                        outline=INK, width=max(2, lamp // 3), tags="ui")
        self.t_title = cv.create_text(pad + 2 * lamp + int(L["W"] * 0.03), y_title, anchor="w", fill=INK, font=self.fonts["title"], tags="ui")
        self.t_sub = cv.create_text(pad, pad + L["title_h"] + 2, anchor="nw", fill=INK2, font=self.fonts["sub"], width=L["W"] - 2 * pad, tags="ui")
        self.t_emo = cv.create_text(L["W"] // 2, L["name_y"], anchor="n", fill=INK, font=self.fonts["emo"], tags="ui")
        self.t_emo_sub = cv.create_text(L["W"] // 2, L["name_y"] + int(L["W"] * 0.088), anchor="n", fill=INK2, font=self.fonts["tiny"], tags="ui")
        self.emo_lamp = cv.create_oval(0, 0, 0, 0, fill="#6b5a45", outline=INK, width=2, tags="ui")
        px0, py0, px1, py1 = L["prog"]
        self.prog_item = cv.create_rectangle(px0, py0, px0, py1, fill=AMBER, width=0, tags="ui")
        self.ph_item = cv.create_line(0, 0, 0, 0, fill="#ff4d3d", width=2, state="hidden", tags="ui")
        lx, ly, lw, lh = L["logo"]
        base_y = ly + lh
        self.led_items = []
        r = max(3, int(L["W"] * 0.014))
        for i in range(6):
            x = pad + i * (r * 3.1) + r
            self.led_items.append(cv.create_oval(x - r, base_y - lh * 0.78 - r, x + r, base_y - lh * 0.78 + r,
                                                 fill="#3a2a18", outline=INK, width=1, tags="ui"))
        self.t_info = cv.create_text(pad, base_y - lh * 0.30, anchor="w", fill=INK, font=self.fonts["tiny"], tags="ui")
        self.refresh_texts()

    # ------------------------------------------------------------ testi
    def refresh_texts(self):
        if not self.L:
            return
        fresh = time.time() - self.pc_at < 8 and self.pc_phase in ("voce", "trascrivo", "penso", "errore")
        if fresh:
            color, title = PC_STATES[self.pc_phase]
            sub = self.pc_text
        else:
            color, title = ROBOT_STATES.get(self.robot_state, ("#6b5a45", self.robot_state))
            sub = f"▶ {self.moving}" if self.moving else ("" if self.pc_on else "PC non collegato")
            if not sub and self.pc_phase == "ascolto":
                sub = "di' “Wall-E” e parla"
        cv = self.cv
        cv.itemconfigure(self.lamp_item, fill=color)
        cv.itemconfigure(self.t_title, text=self.heading(title))
        cv.itemconfigure(self.t_sub, text=sub)
        cv.itemconfigure(self.t_emo, text=self.heading(self.emotion or "Tranquillo"))
        cv.itemconfigure(self.t_emo_sub, text=f"occhi  SX {self.eyes[0]}  ·  DX {self.eyes[1]}")
        x0, y0, x1, y1 = cv.bbox(self.t_emo)
        r = max(4, self.L["lamp"] - 1)
        cx, cy = x0 - r - 8, (y0 + y1) / 2
        cv.coords(self.emo_lamp, cx - r, cy - r, cx + r, cy + r)
        cv.itemconfigure(self.emo_lamp, fill=self.emo_colors.get(self.emotion, AMBER) if self.emotion else "#6b5a45")
        cv.itemconfigure(self.t_info, text=f"PC {'collegato' if self.pc_on else 'assente'}  ·  stato {self.robot_state}")

    def add(self, tag, text):
        self.lines.append((tag, text))
        del self.lines[:-60]
        self.render_chat()

    def render_chat(self):
        if not self.L:
            return
        cv, L = self.cv, self.L
        cv.delete("chat")
        top = getattr(self, "divider_y", L["name_y"] + int(L["W"] * 0.15)) + int(L["W"] * 0.03)
        y = L["wave_top"] - int(L["H"] * 0.012)
        gap = max(3, int(L["W"] * 0.012))
        for tag, text in reversed(self.lines):
            fkey, color = TAGS.get(tag, TAGS["sys"])
            tid = cv.create_text(L["pad"], y, anchor="sw", text=text, fill=color, font=self.fonts[fkey], width=L["chat_w"], tags="chat")
            x0, y0, x1, y1 = cv.bbox(tid)
            if y0 < top:
                cv.delete(tid)
                break
            y = y0 - gap

    def draw_wave(self):
        cv = self.cv
        cv.delete("wave")
        if not self.L or not self.sound or not self.sound[2]:
            return
        pk = self.sound[2]
        x0, y0, x1, y1 = self.L["wave"]
        n = len(pk)
        mid = (y0 + y1) / 2
        sc = (y1 - y0) / 2 * 0.86 / max(0.25, max(max(abs(a), abs(b)) for a, b in pk))
        step = (x1 - x0 - 8) / n
        for i, (lo, hi) in enumerate(pk):
            xx = x0 + 4 + i * step + step / 2
            cv.create_line(xx, mid - hi * sc - 1, xx, mid - lo * sc + 1, fill=AMBER, width=max(1, int(step) - 1), tags="wave")
        cv.tag_raise("ui")

    # ------------------------------------------------------------ messaggi dal bus
    def handle(self, t, d):
        if t == "stato":
            self.robot_state = d.get("stato", self.robot_state)
        elif t == "loco.stato":
            self.moving = d.get("comportamento", "") if d.get("fase") == "inizio" else ""
        elif t == "pc.collegato":
            self.pc_on = True
            self.add("sys", "PC collegato")
        elif t == "pc.perso":
            self.pc_on, self.pc_phase = False, ""
            self.add("err", "! PC sparito: standby")
        elif t == "intera.occhi":
            self.eyes = (d.get("sx", "?"), d.get("dx", "?"))
        elif t == "intera.suono":
            self.sound = (time.time(), max(0.1, d.get("durata", 1.0)), d.get("picchi") or [], d.get("inviluppo") or [], d.get("id"))
            if d.get("emozione") and d["emozione"] != "nessuna":
                self.emotion, self.emotion_at = d["emozione"], time.time()
            self.add("play", "♪ " + os.path.splitext(os.path.basename(d.get("id") or ""))[0]
                     + (f" · {d['emozione']}" if d.get("emozione") else ""))
            self.draw_wave()
        elif t == "pc.cmd":
            self.pc_on = True
            c = d.get("cmd")
            if c == "mic":
                self.mic, self.mic_at = float(d.get("livello", 0)), time.time()
                return
            if c == "mostra":
                if d.get("fase"):
                    self.pc_phase, self.pc_text, self.pc_at = d["fase"], d.get("testo", ""), time.time()
                if d.get("chat"):
                    self.add(d.get("chat_tipo", "sys"), d["chat"])
            elif c == "esprimi" and d.get("emozione") and d["emozione"] != "nessuna":
                self.emotion, self.emotion_at = d["emozione"], time.time()
            elif c == "stop" and d.get("id") != "display":
                self.add("sys", "■ stop")
        elif t == "pc.out" and d.get("t") == "evt":
            e = d.get("evt")
            if e == "RIFLESSO":
                self.add("err", f"! riflesso: {d.get('causa')} · {d.get('parte', '')}")
            elif e in ("COMPORTAMENTO_FALLITO", "COMANDO_RIFIUTATO"):
                self.add("err", f"! {d.get('comportamento', '')} non riuscito: {d.get('motivo', '')}")
            elif e == "LIMITE":
                self.add("sys", f"limite {d.get('parte', d.get('id_motore'))}: {d.get('richiesto')} → {d.get('applicato')}")
            elif e in ("TEMP_ALTA", "NON_RISPONDE", "DISPOSITIVO_MUTO", "WATCHDOG"):
                self.add("err", f"! {e} {d.get('parte', d.get('dev', ''))}")
        self.refresh_texts()

    # ------------------------------------------------------------ ciclo grafico (25 fps)
    def tick(self):
        try:
            for _ in range(50):
                self.handle(*self.q.get_nowait())
        except queue.Empty:
            pass
        now = time.time()
        target, playing = 0.0, False
        if self.L:
            L = self.L
            x0, y0, x1, y1 = L["wave"]
            px0, py0, px1, py1 = L["prog"]
            s = self.sound
            if s and now - s[0] < s[1]:
                playing = True
                frac = (now - s[0]) / s[1]
                xx = x0 + 4 + frac * (x1 - x0 - 8)
                self.cv.coords(self.ph_item, xx, y0 + 2, xx, y1 - 2)
                self.cv.itemconfigure(self.ph_item, state="normal")
                self.cv.coords(self.prog_item, px0, py0, px0 + frac * (px1 - px0), py1)
                if s[3]:
                    target = s[3][min(int((now - s[0]) / 0.02), len(s[3]) - 1)]
            else:
                self.cv.itemconfigure(self.ph_item, state="hidden")
                self.cv.coords(self.prog_item, px0, py0, px0, py1)
        mic = self.mic if now - self.mic_at < 1.0 else 0.0
        if not playing:
            target = mic
        self.level = 0.55 * self.level + 0.45 * target
        if self.emotion and now - self.emotion_at > 20 and not playing:
            self.emotion = None
            self.refresh_texts()
        if self.pc_phase and now - self.pc_at > 8 and self.pc_phase in ("voce", "trascrivo", "penso"):
            self.pc_phase = "ascolto"
            self.refresh_texts()
        busy = playing or mic > 0.03 or self.level > 0.02 or (now - self.pc_at < 8 and self.pc_phase in ("penso", "trascrivo"))
        if self.L:
            self.draw_orb(now)
            on = int(round(min(1.0, self.level if playing else mic) * 6))
            if on != getattr(self, "_leds_on", None):         # i LED solo quando cambiano
                self._leds_on = on
                for i, it in enumerate(self.led_items):
                    col = "#8cff3a" if i < on and i < 4 else ("#ffe14d" if i < on and i == 4 else ("#ff4d3d" if i < on else "#3a2a18"))
                    self.cv.itemconfigure(it, fill=col)
        # Pi 3A+: ogni ridisegno costa CPU al compositore -> 25 fps solo quando succede qualcosa, ~8 fps da fermo
        self.after(40 if busy else 120, self.tick)

    def draw_orb(self, now):
        cv, L = self.cv, self.L
        cx, cy = L["orb_c"]
        R = L["orb_r"]
        color = self.emo_colors.get(self.emotion, AMBER) if self.emotion else (
            "#5a4a38" if self.robot_state in ("standby", "dormendo") else "#3f5a18")
        pulse = 1 + 0.04 * math.sin(now * 2.0) + 0.28 * self.level
        spinning = time.time() - self.pc_at < 8 and self.pc_phase in ("penso", "trascrivo")
        key = (color, round(pulse * 60), spinning, int(now * 6) if spinning else 0, L["orb_r"])
        if key == getattr(self, "_orb_key", None):          # niente di cambiato: non ridisegno
            return
        self._orb_key = key
        cv.delete("orb")
        base, rmax = R * 0.50, R * 0.93
        for i in range(4, 0, -1):
            r = min(base * pulse * (1 + 0.16 * i), rmax)
            cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=blend(color, "#1a120a", 0.82 - 0.14 * (5 - i) * 0.5), width=0, tags="orb")
        r = min(base * pulse, rmax)
        cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=blend(color, "#1a120a", 0.10), outline=blend(color, "#ffffff", 0.35), width=2, tags="orb")
        ri = r * 0.60
        cv.create_oval(cx - ri, cy - ri, cx + ri, cy + ri, fill=blend(color, "#000000", 0.35), width=0, tags="orb")
        cv.create_arc(cx - r * 0.78, cy - r * 0.78, cx + r * 0.78, cy + r * 0.78, start=110, extent=48, style="arc",
                      outline=blend(color, "#ffffff", 0.6), width=max(2, int(r * 0.07)), tags="orb")
        if spinning:
            ang = (now * 240) % 360
            rr = min(r * 1.28, rmax)
            cv.create_arc(cx - rr, cy - rr, cx + rr, cy + rr, start=-ang, extent=70, style="arc",
                          outline=PC_STATES[self.pc_phase][0], width=max(3, int(R * 0.07)), tags="orb")


def main():
    cfg = load_config()
    log = make_log("display", "\033[91m")
    Display(cfg, log, fullscreen="--schermo-intero" in sys.argv).mainloop()


if __name__ == "__main__":
    main()
