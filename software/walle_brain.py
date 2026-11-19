"""WALL-E - cervello: collega la frase che dici ai suoni creati in Audio Studio.

  frase  ->  IA (BIONIC) capisce il senso  ->  {emozione, azione, animazione, ripeti, parla}
         ->  suona un verso dell'emozione, oppure avvia un'animazione (anche in ripetizione fino a "stop")

Usa il progetto di walle_studio.py (Audio MP3\\walle_studio.json): emozioni, animazioni, pesi, effetti.
Le descrizioni che aiutano l'IA a capire cosa significa ogni emozione/animazione si possono cambiare
in comandi_voce.json (viene creato al primo avvio).
"""
import difflib
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request

import audiofx as fxm

HERE = os.path.dirname(os.path.abspath(__file__))
COMMANDS_PATH = os.path.join(HERE, "comandi_voce.json")

DEFAULT_COMMANDS = {
    "_come_si_usa": "Descrivi con parole tue quando WALL-E deve usare ogni emozione o animazione: l'IA le legge. "
                    "'stop' sono le parole che fermano un'animazione in ripetizione.",
    "stop": ["stop", "fermo", "ferma", "fermati", "basta", "alt"],
    "ripeti_finche_stop": ["Movimento"],
    "scorciatoie": {
        "Movimento": ["vai avanti", "avanti", "muoviti", "cammina", "avanza", "andiamo"],
        "Nuova Task": ["nuovo compito", "nuovo lavoro", "lavoro per te", "compito per te", "nuova missione"],
        "Task Finita": ["hai finito", "missione compiuta", "compito finito", "lavoro finito", "ce l'hai fatta", "ben fatto"],
        "Giocherelloso": ["divertiti", "giochiamo", "vuoi giocare", "fai il bravo"],
    },
    "emozioni": {
        "Stupito": "sorpresa, meraviglia, 'wow', notizie inaspettate, cose incredibili",
        "Curioso": "curiosita': vuole capire o scoprire qualcosa, domande, cose nuove",
        "Felice": "gioia, complimenti, buone notizie, vittorie, qualcuno e' gentile con lui",
        "Triste": "tristezza, delusione, rimproveri, parole cattive o di rifiuto ('ti odio'), solitudine",
        "Spaventato": "paura, pericolo, minacce, rumori forti, qualcosa di inquietante",
        "Arrabbiato": "rabbia, irritazione, insulti, ingiustizie, qualcuno lo provoca",
        "Innamorato": "affetto, amore, EVE, complimenti dolci",
        "Saluto": "saluti: ciao, buongiorno, buonasera, arrivederci",
        "Sì": "conferma, assenso, risposta affermativa",
        "No": "rifiuto, negazione, disaccordo, risposta negativa",
        "Pensieroso": "riflessione, dubbio, domande difficili o filosofiche",
    },
    "animazioni": {
        "Movimento": "WALL-E si muove: 'vai avanti', 'avanza', 'cammina', 'muoviti', 'vai'. Azione continua.",
        "Giocherelloso": "gioca, si diverte, e' vivace: 'divertiti', 'giochiamo', 'fai il bravo'.",
        "Nuova Task": "gli viene dato un nuovo compito o un ordine da eseguire ('hai un nuovo compito', 'ho un lavoro per te', 'devi pulire...', 'devi fare...'). Ha la precedenza sulle emozioni.",
        "Task Finita": "ha finito un compito ('hai finito?', 'missione compiuta', 'bravo, ce l'hai fatta', 'lavoro finito'). Ha la precedenza sulle emozioni.",
        "Saluti": "saluto lungo e caloroso quando qualcuno arriva o se ne va.",
        "Arrabbiato": "sfogo di rabbia prolungato.",
        "Sorpreso": "grande sorpresa prolungata, esplosione di stupore.",
    },
}


def load_commands():
    cmds = json.loads(json.dumps(DEFAULT_COMMANDS))
    try:
        with open(COMMANDS_PATH, encoding="utf-8") as f:
            user = json.load(f)
        for k in ("emozioni", "animazioni"):
            cmds[k].update(user.get(k, {}))
        cmds["stop"] = user.get("stop", cmds["stop"])
        cmds["ripeti_finche_stop"] = user.get("ripeti_finche_stop", cmds["ripeti_finche_stop"])
        cmds["scorciatoie"] = user.get("scorciatoie", cmds["scorciatoie"])
    except FileNotFoundError:
        try:
            with open(COMMANDS_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_COMMANDS, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    except Exception as ex:
        print(f"(comandi_voce.json non leggibile: {ex}; uso i valori di default)")
    return cmds


def norm(text):
    text = text.lower().replace("-", "")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9àèéìòù' ]", " ", text)).strip()


def has_stop_word(text, stop_words):
    for w in norm(text).split():
        for s in stop_words:
            if w == s or difflib.SequenceMatcher(None, w, s).ratio() >= 0.8:
                return True
    return False


# ================================================================== suoni
class SoundBank:
    """Legge il progetto di Audio Studio e riproduce versi ed animazioni."""

    def __init__(self, audio_dir, player):
        self.dir = os.path.abspath(audio_dir)
        self.path = os.path.join(self.dir, "walle_studio.json")
        self.player = player
        self.data = {"emotions": {}, "clips": {}, "animations": {}}
        self._mtime = None
        self._last = {}
        self._stop = threading.Event()
        self._thread = None
        self.current_anim = ""
        self.hook = None          # funzione(stato, testo) chiamata quando carica/suona/avvia animazioni
        self.load()

    def _hook(self, state, text=""):
        if self.hook:
            try:
                self.hook(state, text)
            except Exception:
                pass

    # -- dati
    def load(self):
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            raise SystemExit(f"Non trovo il progetto: {self.path}\nApri prima walle_studio.py e crea emozioni e animazioni.")
        if m != self._mtime:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.data = {k: d.get(k, {}) for k in ("emotions", "clips", "animations")}
            self._mtime = m

    def path_for(self, key):
        return key if os.path.isabs(key) else os.path.join(self.dir, key.replace("/", os.sep))

    def exists(self, key):
        return os.path.exists(self.path_for(key))

    def clip_fx(self, key):
        return fxm.clean_fx(self.data["clips"].get(key, {}).get("fx"))

    def item_fx(self, item):
        return fxm.clean_fx(item["fx"]) if item.get("fx") is not None else self.clip_fx(item["clip"])

    def audio(self, key, fx):
        x = fxm.load_audio(self.path_for(key))
        return x if fxm.fx_is_default(fx) else fxm.apply_fx(x, fx)

    def emotions(self):
        """Emozioni usabili: quelle con almeno un suono esistente (escluse le generiche)."""
        out = {}
        for name, e in self.data["emotions"].items():
            if name.lower() in ("generale", "generali"):
                continue
            ok = [k for k in e.get("clips", []) if self.exists(k)]
            if ok:
                out[name] = ok
        return out

    def animations(self):
        return {n: a for n, a in self.data["animations"].items() if any(self.exists(i["clip"]) for i in a.get("items", []))}

    @staticmethod
    def short(key):
        return os.path.splitext(os.path.basename(key))[0]

    # -- riproduzione
    def pick(self, emotion):
        clips = self.emotions().get(emotion)
        if not clips:
            return None
        pool = [k for k in clips if k != self._last.get(emotion)] or clips
        k = random.choice(pool)
        self._last[emotion] = k
        return k

    def play_emotion(self, emotion):
        """Suona un verso dell'emozione e aspetta che finisca. Ritorna il nome del suono (o None)."""
        k = self.pick(emotion)
        if not k:
            return None
        self.stop()
        label = f"{emotion}: {self.short(k)}"
        self._hook("carico", label)
        x = self.audio(k, self.clip_fx(k))
        self._hook("suono", label)
        self.player.play_blocking(x, label)
        return self.short(k)

    def start_animation(self, name, loop=False, max_seconds=600):
        """Avvia un'animazione in un thread. Se loop e' vero si ripete finche' non chiami stop()."""
        self.stop()
        self.current_anim = name
        self._stop = threading.Event()
        ev = self._stop
        self._thread = threading.Thread(target=self._run, args=(name, loop, max_seconds, ev), daemon=True)
        self._thread.start()

    def _pause(self, sec, ev):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            if ev.is_set():
                return False
            time.sleep(0.01)
        return True

    def _run(self, name, loop, max_seconds, ev):
        t0 = time.monotonic()
        self._hook("animazione", name)
        try:
            while not ev.is_set():
                self.load()
                a = self.data["animations"].get(name)
                items = [i for i in (a or {}).get("items", []) if self.exists(i["clip"])]
                if not items:
                    return
                if a["mode"] == "random":
                    ws = [max(0.0, float(i.get("weight", 50))) for i in items]
                    steps = [random.choices(items, weights=ws if sum(ws) > 0 else None, k=1)[0]]
                else:
                    steps = items
                for n, it in enumerate(steps):
                    if ev.is_set():
                        return
                    x = self.audio(it["clip"], self.item_fx(it))
                    if not self.player.play_blocking(x, f"{name}: {self.short(it['clip'])}") or ev.is_set():
                        return
                    if not self._pause(it.get("gap_ms", 150) / 1000, ev):
                        return
                if not loop or time.monotonic() - t0 > max_seconds:
                    return
                if not self._pause(0.25, ev):
                    return
        except Exception as ex:
            print("  (errore animazione:", ex, ")")

    def stop(self):
        self._stop.set()
        self.player.stop()

    def busy(self):
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()


# ================================================================== decisione dell'IA
def http_json(url, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class Brain:
    def __init__(self, api, model, bank, cmds):
        self.api, self.model, self.bank, self.cmds = api, model, bank, cmds
        self.history = []

    def system_prompt(self):
        emos = self.bank.emotions()
        anims = self.bank.animations()
        d = self.cmds
        lines_e = "\n".join(f"- {n}: {d['emozioni'].get(n, '')}" for n in emos)
        lines_a = "\n".join(f"- {n}: {d['animazioni'].get(n, '')}" for n in anims)
        giorni = ["lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica"]
        t = time.localtime()
        ora = f"{giorni[t.tm_wday]} {time.strftime('%d/%m/%Y, ore %H:%M', t)}"
        return (
            "Sei il cervello di WALL-E, un piccolo robot dolce e curioso che comunica soprattutto con versi e suoni. "
            "L'utente ti parla in italiano. Capisci il SIGNIFICATO di quello che dice (non solo le parole) e decidi come "
            "reagirebbe WALL-E. Rispondi SOLO con un oggetto JSON.\n\n"
            f"EMOZIONI disponibili (campo \"emozione\"):\n{lines_e}\n\n"
            f"ANIMAZIONI disponibili (campo \"animazione\"):\n{lines_a}\n\n"
            "Regole:\n"
            "- \"azione\": \"niente\" per una normale reazione emotiva; \"animazione\" se l'utente ti dà un comando che "
            "corrisponde a un'animazione (es. \"vai avanti\" -> Movimento); \"stop\" se ti dice di fermarti.\n"
            "- \"ripeti\": true se il comando è un'azione continua (andare avanti, muoversi: continua finché non dice stop), "
            "false se è un gesto singolo (un saluto, una reazione).\n"
            "- \"emozione\": scegli sempre quella che WALL-E proverebbe davvero. Una frase cattiva come \"ti odio\" fa "
            "stare male WALL-E (Triste) o lo irrita (Arrabbiato) a seconda del tono; un complimento lo rende Felice; "
            "una domanda curiosa lo rende Curioso. Usa \"nessuna\" solo per i comandi puri.\n"
            "- \"parla\": una risposta a voce molto breve (max 2 frasi) SOLO se l'utente ha fatto una domanda o chiede "
            "un'informazione. Per reazioni emotive e comandi lascia \"\" (WALL-E reagisce solo con i suoni).\n"
            f"Adesso è {ora}."
        )

    def examples(self):
        """Esempi (frase -> risposta JSON) solo con emozioni e animazioni che esistono davvero."""
        emos, anims = self.bank.emotions(), self.bank.animations()
        t = time.strftime("%H:%M")
        ex = []

        def add(frase, emo="nessuna", azione="niente", anim="nessuna", ripeti=False, parla=""):
            if (emo == "nessuna" or emo in emos) and (anim == "nessuna" or anim in anims):
                ex.append((frase, {"emozione": emo, "azione": azione, "animazione": anim, "ripeti": ripeti, "parla": parla}))

        add("ciao wall-e!", "Saluto")
        add("io ti odio", "Triste")
        add("sei un robot inutile", "Arrabbiato")
        add("che ore sono?", "Curioso", parla=f"Sono le {t}.")
        add("qual è la capitale della Francia?", "Pensieroso", parla="Parigi.")
        add("vai avanti", "nessuna", "animazione", "Movimento", True)
        add("fermati", "nessuna", "stop")
        add("hai finito? bravo, ce l'hai fatta", "nessuna", "animazione", "Task Finita")
        add("ho un nuovo lavoro per te", "nessuna", "animazione", "Nuova Task")
        add("devi pulire tutta questa stanza", "nessuna", "animazione", "Nuova Task")
        add("come stai oggi?", "Felice", parla="Sto bene, grazie!")
        add("buonanotte wall-e", "Saluto")
        add("attento, dietro di te c'è un mostro!", "Spaventato")
        add("sei il mio migliore amico", "Innamorato")
        return ex

    def schema(self):
        emos = list(self.bank.emotions()) + ["nessuna"]
        anims = list(self.bank.animations()) + ["nessuna"]
        return {"type": "object", "additionalProperties": False,
                "required": ["emozione", "azione", "animazione", "ripeti", "parla"],
                "properties": {"emozione": {"type": "string", "enum": emos},
                               "azione": {"type": "string", "enum": ["niente", "animazione", "stop"]},
                               "animazione": {"type": "string", "enum": anims},
                               "ripeti": {"type": "boolean"}, "parla": {"type": "string"}}}

    def shortcut(self, text):
        """Frasi chiave scritte in comandi_voce.json -> animazione diretta, senza chiedere all'IA."""
        low = " " + norm(text) + " "
        anims = self.bank.animations()
        for anim, phrases in self.cmds.get("scorciatoie", {}).items():
            if anim in anims and any(" " + norm(ph) + " " in low for ph in phrases):
                return {"emozione": None, "azione": "animazione", "animazione": anim,
                        "ripeti": anim in self.cmds.get("ripeti_finche_stop", []), "parla": ""}
        return None

    def decide(self, text, image_b64=None):
        """Ritorna un dizionario {emozione, azione, animazione, ripeti, parla} validato."""
        self.bank.load()
        quick = self.shortcut(text)
        if quick:
            return quick
        content = text if not image_b64 else [{"type": "text", "text": text},
                                              {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image_b64}}]
        shots = []
        for frase, piano in self.examples():
            shots += [{"role": "user", "content": frase}, {"role": "assistant", "content": json.dumps(piano, ensure_ascii=False)}]
        msgs = [{"role": "system", "content": self.system_prompt()}] + shots + self.history + [{"role": "user", "content": content}]
        payload = {"model": self.model, "messages": msgs, "max_tokens": 200, "temperature": 0.3,
                   "response_format": {"type": "json_schema", "json_schema": {"name": "reazione", "strict": True,
                                                                              "schema": self.schema()}}}
        try:
            res = http_json(self.api + "/chat/completions", payload, timeout=120)
        except urllib.error.HTTPError:
            payload.pop("response_format")   # il server non supporta lo schema: chiedo il JSON a parole
            res = http_json(self.api + "/chat/completions", payload, timeout=120)
        raw = res["choices"][0]["message"]["content"]
        plan = self.parse(raw)
        if plan["azione"] == "animazione" and plan["animazione"] in self.cmds.get("ripeti_finche_stop", []):
            plan["ripeti"] = True
        self.history += [{"role": "user", "content": text},
                         {"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)}]
        del self.history[:-8]
        return plan

    def parse(self, raw):
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            d = json.loads(m.group(0)) if m else {}
        except json.JSONDecodeError:
            d = {}
        emos, anims = self.bank.emotions(), self.bank.animations()
        emo = d.get("emozione")
        if emo not in emos:
            emo = next((e for e in emos if isinstance(emo, str) and e.lower() == emo.lower()), None)
        azione = d.get("azione") if d.get("azione") in ("niente", "animazione", "stop") else "niente"
        anim = d.get("animazione")
        if anim not in anims:
            anim = next((a for a in anims if isinstance(anim, str) and a.lower() == anim.lower()), None)
        if azione == "animazione" and not anim:
            azione = "niente"
        return {"emozione": emo, "azione": azione, "animazione": anim if azione == "animazione" else None,
                "ripeti": bool(d.get("ripeti")) and azione == "animazione", "parla": str(d.get("parla") or "").strip()}
