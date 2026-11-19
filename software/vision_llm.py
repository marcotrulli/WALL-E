#!/usr/bin/env python3
"""WALL-E - camera del Raspberry analizzata da un modello vision locale (BIONIC LM).

Mostra il video live e, accanto, la descrizione che il modello da' dei frame.
Parla con il server locale di BIONIC (API compatibile OpenAI, default http://127.0.0.1:5000/v1).

Uso:
  python vision_llm.py                       # finestra con video + analisi continua
  python vision_llm.py --once                # un solo frame, stampa la risposta
  python vision_llm.py --no-gui              # solo testo nel terminale
  python vision_llm.py --api http://127.0.0.1:5000/v1 --model nome --prompt "..."
Richiede: pip install pillow
"""
import os
import argparse
import base64
import io
import json
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import scrolledtext

from PIL import Image, ImageTk

SOI, EOI = b"\xff\xd8", b"\xff\xd9"
DEFAULT_PROMPT = ("Sei gli occhi del robot WALL-E. Descrivi in italiano, in modo breve e concreto, "
                  "cosa vedi: oggetti, persone, eventuali pericoli. Massimo due frasi.")

latest = {"jpg": None, "n": 0, "err": ""}


# ---------------------------------------------------------------- video dal Pi
def stream_reader(url):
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
            latest["err"] = f"Camera: riconnessione... ({ex})"
            time.sleep(2)


# ---------------------------------------------------------------- LLM (BIONIC)
def http_json(url, payload=None, timeout=10):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def pick_model(api, wanted):
    """Ritorna il nome del modello da usare (o solleva eccezione se il server non risponde)."""
    models = [m["id"] for m in http_json(api + "/models")["data"]]
    models = [m for m in models if "embed" not in m.lower()]
    if wanted:
        return wanted
    if not models:
        raise RuntimeError("Nessun modello in BIONIC: scaricane uno con supporto immagini "
                           "(es. Qwen3-VL, Gemma 3) e riprova.")
    for key in ("qwen2.5-vl", "qwen3-vl", "gemma-3", "-vl", "llava", "pixtral"):
        for m in models:
            if key in m.lower():
                return m
    return models[0]


def prepare_image(jpg, max_side):
    im = Image.open(io.BytesIO(jpg)).convert("RGB")
    im.thumbnail((max_side, max_side))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return base64.b64encode(out.getvalue()).decode()


def ask_llm(api, model, prompt, jpg, max_side=768, max_tokens=120):
    b64 = prepare_image(jpg, max_side)
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}},
        ]}],
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream": False,
    }
    t0 = time.time()
    res = http_json(api + "/chat/completions", payload, timeout=180)
    text = res["choices"][0]["message"]["content"].strip()
    return text, time.time() - t0


# ---------------------------------------------------------------- modalita' testo
def run_cli(args):
    threading.Thread(target=stream_reader, args=(args.url,), daemon=True).start()
    while latest["jpg"] is None:
        time.sleep(0.2)
    model = pick_model(args.api, args.model)
    print(f"Modello: {model}")
    while True:
        text, dt = ask_llm(args.api, model, args.prompt, latest["jpg"], args.size)
        print(f"[{time.strftime('%H:%M:%S')}] ({dt:.1f}s) {text}\n", flush=True)
        if args.once:
            return
        time.sleep(args.every)


# ---------------------------------------------------------------- finestra
def run_gui(args):
    threading.Thread(target=stream_reader, args=(args.url,), daemon=True).start()

    root = tk.Tk()
    root.title("WALL-E - visione")
    root.configure(bg="#111")
    state = {"model": args.model, "paused": False, "prompt": args.prompt,
             "status": "Collegamento a BIONIC...", "last_text": "", "log_new": []}

    video = tk.Label(root, bg="black", fg="white", text="In attesa del video...")
    video.grid(row=0, column=0, rowspan=3, padx=6, pady=6)

    status = tk.Label(root, bg="#111", fg="#9cf", anchor="w", justify="left",
                      wraplength=420, text=state["status"])
    status.grid(row=0, column=1, sticky="ew", padx=6, pady=(6, 0))

    out = scrolledtext.ScrolledText(root, width=52, height=22, wrap="word",
                                    bg="#1b1b1b", fg="#eee", font=("Segoe UI", 11))
    out.grid(row=1, column=1, sticky="nsew", padx=6, pady=6)

    box = tk.Frame(root, bg="#111")
    box.grid(row=2, column=1, sticky="ew", padx=6, pady=(0, 6))
    prompt_var = tk.StringVar(value=args.prompt)
    entry = tk.Entry(box, textvariable=prompt_var, bg="#222", fg="#eee", insertbackground="#eee")
    entry.pack(side="left", fill="x", expand=True)

    def toggle():
        state["paused"] = not state["paused"]
        btn.configure(text="Riprendi" if state["paused"] else "Pausa")

    def ask_now():
        state["force"] = True

    btn = tk.Button(box, text="Pausa", command=toggle)
    btn.pack(side="left", padx=4)
    tk.Button(box, text="Analizza ora", command=ask_now).pack(side="left")
    root.columnconfigure(1, weight=1)
    root.rowconfigure(1, weight=1)

    def add_log(msg):
        state["log_new"].append(msg)

    def worker():
        api = args.api
        while True:
            try:
                if not state["model"]:
                    state["model"] = pick_model(api, None)
                state["status"] = f"Modello: {state['model']}  -  {api}"
                break
            except Exception as ex:
                state["status"] = f"BIONIC non raggiungibile su {api}: {ex}. Avvia il server locale in BIONIC."
                time.sleep(3)
        while True:
            force = state.pop("force", False)
            if (state["paused"] and not force) or latest["jpg"] is None:
                time.sleep(0.3)
                continue
            try:
                text, dt = ask_llm(api, state["model"], prompt_var.get() or DEFAULT_PROMPT,
                                   latest["jpg"], args.size)
                add_log(f"[{time.strftime('%H:%M:%S')}  {dt:.1f}s]\n{text}\n")
            except Exception as ex:
                add_log(f"[errore] {ex}\n")
                time.sleep(3)
                continue
            end = time.time() + args.every
            while time.time() < end and not state.get("force"):
                time.sleep(0.1)

    threading.Thread(target=worker, daemon=True).start()

    seen = {"n": 0}

    def tick():
        if latest["n"] != seen["n"] and latest["jpg"]:
            im = Image.open(io.BytesIO(latest["jpg"]))
            im.thumbnail((args.view_width, args.view_width * 3 // 4 + 200))
            ph = ImageTk.PhotoImage(im)
            video.configure(image=ph, text="")
            video.image = ph
            seen["n"] = latest["n"]
        st = latest["err"] or state["status"]
        if status.cget("text") != st:
            status.configure(text=st)
        while state["log_new"]:
            out.insert("end", state["log_new"].pop(0) + "\n")
            out.see("end")
        root.after(15, tick)

    root.bind("<Escape>", lambda e: root.destroy())
    tick()
    root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=f"http://{os.environ.get('WALLE_PI_IP', '192.168.1.188')}:8080/stream")
    ap.add_argument("--api", default="http://127.0.0.1:5000/v1", help="server locale di BIONIC")
    ap.add_argument("--model", default=None, help="nome modello (default: il primo caricato)")
    ap.add_argument("--prompt", default=DEFAULT_PROMPT)
    ap.add_argument("--every", type=float, default=1.0, help="pausa fra un'analisi e la successiva (s)")
    ap.add_argument("--size", type=int, default=768, help="lato massimo del frame inviato al modello")
    ap.add_argument("--view-width", type=int, default=800)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--no-gui", action="store_true")
    args = ap.parse_args()
    args.api = args.api.rstrip("/")
    if args.once or args.no_gui:
        run_cli(args)
    else:
        run_gui(args)


if __name__ == "__main__":
    main()
