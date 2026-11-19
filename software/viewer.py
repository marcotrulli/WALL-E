#!/usr/bin/env python3
"""Viewer live della camera del Raspberry (finestra Tkinter, solo Pillow).
Uso: python viewer.py [--url http://192.168.1.188:8080/stream]
Richiede: pip install pillow
Tasti: ESC o chiudi finestra per uscire, S salva uno snapshot.
"""
import os
import argparse
import io
import threading
import time
import tkinter as tk
import urllib.request

from PIL import Image, ImageTk

SOI, EOI = b"\xff\xd8", b"\xff\xd9"
latest = {"jpg": None, "n": 0, "err": ""}


def reader(url):
    while True:
        try:
            r = urllib.request.urlopen(url, timeout=10)
            latest["err"] = ""
            buf = b""
            while True:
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
                    latest["jpg"] = buf[s:e + 2]
                    latest["n"] += 1
                    buf = buf[e + 2:]
        except Exception as ex:
            latest["err"] = f"Riconnessione... ({ex})"
            time.sleep(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=f"http://{os.environ.get('WALLE_PI_IP', '192.168.1.188')}:8080/stream")
    args = ap.parse_args()
    threading.Thread(target=reader, args=(args.url,), daemon=True).start()

    root = tk.Tk()
    root.title("WALL-E - camera live")
    root.configure(bg="black")
    lbl = tk.Label(root, bg="black", fg="white", text="In attesa del video...")
    lbl.pack()
    state = {"last": 0, "t": time.time(), "fps": 0.0}

    def snap(_=None):
        if latest["jpg"]:
            name = time.strftime("snapshot_%Y%m%d_%H%M%S.jpg")
            open(name, "wb").write(latest["jpg"])
            print("Salvato", name)

    def tick():
        if latest["n"] != state["last"] and latest["jpg"]:
            img = Image.open(io.BytesIO(latest["jpg"]))
            ph = ImageTk.PhotoImage(img)
            lbl.configure(image=ph, text="")
            lbl.image = ph
            state["last"] = latest["n"]
            now = time.time()
            if now - state["t"] >= 1:
                state["fps"] = latest["n"] / max(now - state["t"], 1e-6)
        if latest["err"]:
            root.title("WALL-E - " + latest["err"])
        root.after(15, tick)

    def fps():
        n0 = latest["n"]
        def later():
            root.title(f"WALL-E - camera live  ({latest['n'] - n0} fps)")
            fps()
        root.after(1000, later)

    root.bind("<Escape>", lambda e: root.destroy())
    root.bind("s", snap)
    tick()
    fps()
    root.mainloop()


if __name__ == "__main__":
    main()
