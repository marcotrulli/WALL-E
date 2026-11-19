"""Lato PC: REGISTA delle missioni + UMORE di WALL-E.

  "vai ed esplora la casa"  ->  missione "esplora"
  ogni ~3 s (o subito quando gli parli) l'LLM riceve: fotogramma, scena continua della percezione, umore,
  stato del robot, osservazioni gia' fatte, tue istruzioni -> decide (schema STRICT):
      modo del pilota (esplora / vai_verso / gira / fermo) + bersaglio + velocita'
      gesto (solo comportamenti senza cingoli), occhi SX/DX, verso, umore, osservazione, missione finita?
  intanto il PILOTA guida da solo 10 volte al secondo. Fine: obiettivo raggiunto, tempo scaduto, "stop",
  oppure un guaio (dispositivo muto, watchdog). Tutto finisce nel registro (D:\\WALL-E\\dati).

UMORE: curiosita', gioia, paura, energia (0-1). Cambia con gli eventi (cose nuove viste, persone, mano stretta,
motore caldo, lavoro lungo) e con la scelta dell'LLM; torna piano verso la calma. Entra in ogni decisione.
"""
import base64
import io
import json
import queue
import random
import threading
import time
import urllib.request

UMORI = ("curioso", "felice", "tranquillo", "spaventato", "stanco", "annoiato")


class Umore:
    BASE = {"curiosita": 0.5, "gioia": 0.5, "paura": 0.1, "energia": 0.8}
    TARGET = {"curioso": {"curiosita": 0.85}, "felice": {"gioia": 0.85, "paura": 0.05},
              "tranquillo": {"paura": 0.05, "curiosita": 0.45}, "spaventato": {"paura": 0.8, "gioia": 0.3},
              "stanco": {"energia": 0.25}, "annoiato": {"curiosita": 0.2, "gioia": 0.35}}

    def __init__(self):
        self.v = dict(self.BASE)
        self.lock = threading.Lock()
        self.t = time.time()

    def _add(self, **d):
        with self.lock:
            for k, x in d.items():
                self.v[k] = max(0.0, min(1.0, self.v[k] + x))

    def tick(self):
        """Ritorno lento verso la calma (e l'energia cala un po' col tempo)."""
        now = time.time()
        dt, self.t = now - self.t, now
        with self.lock:
            for k, b in self.BASE.items():
                self.v[k] += (b - self.v[k]) * min(1.0, dt / 120)
            self.v["energia"] = max(0.15, self.v["energia"] - dt / 3600 * 0.1)

    def da_llm(self, label):
        for k, x in self.TARGET.get(label, {}).items():
            with self.lock:
                self.v[k] += (x - self.v[k]) * 0.5

    def evento(self, nome, **info):
        reaz = {"FORZA": dict(gioia=0.08, paura=0.1, curiosita=0.05), "TEMP_ALTA": dict(energia=-0.25, gioia=-0.1),
                "NON_RISPONDE": dict(paura=0.2, gioia=-0.15), "COMPORTAMENTO_FALLITO": dict(gioia=-0.08),
                "PERSONA": dict(gioia=0.12, curiosita=0.05), "NUOVO_OGGETTO": dict(curiosita=0.1),
                "COMPLIMENTO": dict(gioia=0.15), "CATTIVERIA": dict(gioia=-0.2, paura=0.05)}.get(nome)
        if reaz:
            self._add(**reaz)

    def dominante(self):
        v = self.v
        if v["paura"] > 0.55:
            return "spaventato"
        if v["energia"] < 0.3:
            return "stanco"
        if v["gioia"] > 0.7:
            return "felice"
        if v["curiosita"] > 0.7:
            return "curioso"
        if v["curiosita"] < 0.3:
            return "annoiato"
        return "tranquillo"

    def testo(self):
        v = self.v
        return (f"umore: {self.dominante()} (curiosita' {v['curiosita']:.2f}, gioia {v['gioia']:.2f}, "
                f"paura {v['paura']:.2f}, energia {v['energia']:.2f})")


class Regista:
    def __init__(self, api, model, catalogo, robot, perc, pilota, umore, registro, reader=None, log=print, on_update=None,
                 passo_s=3.0, max_s=300):
        """reader: chi ha l'ultimo fotogramma JPEG (attributo .jpg), cioe' il lettore della camera."""
        self.api, self.model, self.cat = api, model, catalogo
        self.reader = reader
        self.robot, self.perc, self.pilota = robot, perc, pilota
        self.umore, self.reg, self.log = umore, registro, log
        self.on_update = on_update or (lambda info: None)
        self.passo_s, self.max_s = passo_s, max_s
        self.active = False
        self.info = {}
        self.inbox = queue.Queue()
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.classes = sorted(set(getattr(getattr(perc, "det", None), "names", {}).values())) or ["person"]
        self.gesti = [g for g in catalogo.get("comportamenti_fermi", list(catalogo["comportamenti"]))]
        self._last_sound = 0.0
        self._last_emo = None
        self._seen = set()

    # ------------------------------------------------------------------ comandi
    def start(self, tipo, obiettivo="", bersaglio=None):
        if self.active:
            self.stop("nuova missione")
        tipo = tipo if tipo in ("esplora", "cerca", "segui", "avanti") else "esplora"
        if tipo == "segui":
            bersaglio = "person"
        self.info = {"tipo": tipo, "obiettivo": obiettivo or {"esplora": "esplorare la casa", "segui": "seguire la persona",
                                                               "cerca": "cercare qualcosa", "avanti": "andare avanti"}[tipo],
                     "bersaglio": bersaglio, "inizio": time.time(), "passi": 0, "osservazioni": [], "istruzioni": [],
                     "stato": "in corso", "ultima": None}
        try:                                                  # com'e' andata le volte scorse con compiti simili (PRIMA di registrare questa)
            from pc.memoria import memoria
            mem = memoria()
            self._ricordi = mem.contesto(self.info["obiettivo"], tipi=("missione",), max_chars=450, recenti=0) if mem else ""
        except Exception:
            self._ricordi = ""
        ok, err = self.robot.send_cmd("missione", attiva=True, nome=tipo)
        if not ok:
            self.log("il robot ha rifiutato la missione:", err)
            return False
        self.active = True
        self._gen = getattr(self, "_gen", 0) + 1          # il ciclo di una missione vecchia (stop+start rapidi) deve uscire da solo
        self.max_s = 120 if tipo == "avanti" else 300
        self.pilota.on_block = self._ostacolo
        self.pilota.set_goal("vai_verso" if bersaglio else ("avanti" if tipo == "avanti" else "esplora"), bersaglio, 35)
        self.pilota.start()
        self.reg.log("missione_inizio", {k: self.info[k] for k in ("tipo", "obiettivo", "bersaglio")})
        self.log(f"MISSIONE {tipo}: {self.info['obiettivo']}")
        threading.Thread(target=self._loop, args=(self._gen,), daemon=True).start()
        self._notify()
        return True

    def stop(self, motivo="stop"):
        if not self.active:
            return
        self.active = False
        self.wake.set()
        self.pilota.stop()
        self.robot.send_cmd("missione", attiva=False, nome=self.info.get("tipo", ""))
        self.info["stato"] = f"finita: {motivo}"
        self.reg.log("missione_fine", {"tipo": self.info.get("tipo"), "motivo": motivo, "passi": self.info.get("passi"),
                                       "durata_s": round(time.time() - self.info.get("inizio", time.time()))})
        self.log(f"missione finita ({motivo})")
        self._notify()

    def _ostacolo(self, dist):
        """Il pilota si e' fermato davanti a un ostacolo: il regista decide subito cosa fare."""
        if self.active:
            self.istruzione(f"[evento] ostacolo a {dist} m davanti, mi sono fermato: aggira (gira) o, se il compito e' "
                            "raggiunto, finisci")

    def istruzione(self, testo):
        """Una tua frase durante la missione: entra nel prossimo passo, subito."""
        self.info.setdefault("istruzioni", []).append(testo)
        self.inbox.put(testo)
        self.wake.set()

    def evento(self, e):
        """Eventi dal robot durante la missione."""
        ev = e.get("evt")
        self.umore.evento(ev)
        if not self.active:
            return
        if ev in ("DISPOSITIVO_MUTO", "WATCHDOG"):
            # questo metodo gira nel thread che LEGGE dal robot: stop() manda un comando e ne aspetta l'ACK, che solo quel thread
            # potrebbe leggere -> andrebbe sempre in timeout. Si fa in un thread a parte.
            threading.Thread(target=self.stop, args=(f"guasto: {ev}",), daemon=True).start()
        elif ev == "FORZA":
            self.pilota.set_goal("fermo")
            self.istruzione(f"[evento] qualcuno ti tocca: {e.get('parte')}")
        elif ev in ("TEMP_ALTA", "NON_RISPONDE", "COMPORTAMENTO_FALLITO"):
            self.istruzione(f"[evento] problema: {ev} {e.get('parte', e.get('comportamento', ''))}")

    def _notify(self):
        try:
            self.on_update(dict(self.info, attiva=self.active, umore=dict(self.umore.v), umore_nome=self.umore.dominante(),
                                pilota={"modo": self.pilota.goal["modo"], "bersaglio": self.pilota.goal["bersaglio"],
                                        "cmd": self.pilota.cmd, "motivo": self.pilota.reason}))
        except Exception:
            pass

    # ------------------------------------------------------------------ ciclo
    def _loop(self, gen):
        while self.active and gen == getattr(self, "_gen", 0):
            self.wake.clear()
            if time.time() - self.info["inizio"] > self.max_s:
                self.stop("tempo scaduto")
                break
            t0 = time.time()
            try:
                self.step()
            except Exception as ex:
                self.log("errore regista:", ex)
            # passo ogni passo_s CONTANDO il tempo dell'LLM (se ci ha messo di piu', si riparte subito)
            self.wake.wait(max(0.2, self.passo_s - (time.time() - t0)))

    def _regole_avanti(self, a):
        """'vai avanti' non deve spegnersi per un capriccio dell'LLM: i motori restano accesi finche' non c'e' un
        motivo vero (stop dell'utente, ostacolo, compito con punto d'arrivo raggiunto, tempo massimo)."""
        i = self.info
        if i.get("tipo") != "avanti":
            return a
        bloccato = self.pilota._blocked
        generico = i.get("obiettivo", "").strip().lower() in ("", "andare avanti", "avanti", "andare dritto", "andare avanti dritto")
        if bloccato:
            if a["modo_pilota"] == "fermo" or a.get("missione_finita"):
                self.stop("ostacolo davanti")             # davanti non si passa e il regista non sa aggirarlo
                return a
            return a                                       # puo' girare per aggirare
        if generico:
            a["missione_finita"] = False                   # senza punto d'arrivo finisce solo con stop/ostacolo/tempo
        if a["modo_pilota"] != "avanti" and not a.get("missione_finita"):
            a["modo_pilota"] = "avanti"                    # niente 'fermo', 'esplora' o giri senza ostacolo
            a["velocita"] = max(a.get("velocita") or 0, 25)
        if a.get("missione_finita"):
            a["modo_pilota"], a["velocita"] = "fermo", 0
        return a

    def schema(self):
        emos = list(self.cat["emozioni"]) + ["nessuna"]
        return {"type": "object", "additionalProperties": False,
                "required": ["modo_pilota", "bersaglio", "velocita", "gesto", "occhi_sx", "occhi_dx", "emozione", "umore",
                             "osservazione", "missione_finita"],
                "properties": {
                    "modo_pilota": {"type": "string", "enum": ["esplora", "avanti", "indietro", "vai_verso", "gira_sinistra", "gira_destra", "fermo"]},
                    "bersaglio": {"type": "string", "enum": self.classes + ["nessuno"]},
                    "velocita": {"type": "integer", "minimum": 0, "maximum": 55},
                    "gesto": {"type": "string", "enum": self.gesti},
                    "occhi_sx": {"type": "string", "enum": list(self.cat["occhi"])},
                    "occhi_dx": {"type": "string", "enum": list(self.cat["occhi"])},
                    "emozione": {"type": "string", "enum": emos},
                    "umore": {"type": "string", "enum": list(UMORI)},
                    "osservazione": {"type": "string", "maxLength": 160},
                    "missione_finita": {"type": "boolean"}}}

    def prompt(self):
        i = self.info
        return (
            "Sei il REGISTA di WALL-E, un piccolo robot su cingoli dolce e curioso, durante una missione. "
            "Un PILOTA automatico guida i cingoli in continuo dalla camera ed evita gli ostacoli da solo: tu decidi "
            "solo COSA fare (modo del pilota, bersaglio, velocita') e come WALL-E si esprime (gesto, occhi, verso, umore). "
            "Rispondi SOLO con il JSON richiesto.\n"
            f"MISSIONE: {i['tipo']} - obiettivo: {i['obiettivo']}.\n"
            "Modi del pilota: avanti (va DRITTO e continua finche' non cambi modo: e' per 'vai avanti', 'vai davanti "
            "alla porta', 'vai la'; se trova un ostacolo si ferma da solo e tu ricevi un [evento]), esplora (gira per l'ambiente verso lo spazio libero), vai_verso (si avvicina al bersaglio, "
            "una classe di oggetto che la visione riconosce), gira_sinistra / gira_destra (ruota sul posto per guardarsi "
            "intorno), fermo. Velocita' 0-55 (25 prudente, 40 normale).\n"
            "Regole: \n"
            "- Usa la VISIONE CONTINUA (oggetti, distanze, spazio libero) e l'immagine per capire dove sei.\n"
            "- Se vedi il bersaglio della missione usa vai_verso con quel bersaglio; quando ci sei vicino (meno di 1 m) "
            "e l'obiettivo e' raggiunto metti missione_finita true.\n"
            "- Esplora: cambia direzione ogni tanto (gira) per vedere zone nuove; non ripetere sempre la stessa cosa.\n"
            "- gesto quasi sempre 'nessuno'; un gesto (guarda_sinistra, annuisci, saluto...) solo quando ha senso "
            "(es. saluto se trovi una persona).\n"
            "- emozione 'nessuna' salvo quando succede qualcosa di nuovo (una persona, un oggetto interessante, un problema).\n"
            "- Le [istruzioni] dell'utente hanno la precedenza. '[evento]' = cosa e' successo al tuo corpo.\n"
            "- osservazione: una frase breve su cosa vedi e cosa fai (servira' come memoria).\n"
            "- Se c'e' un problema (motore caldo, non risponde, ostacolo che non riesci a superare) rallenta, fermati o "
            "metti missione_finita true.")

    def step(self):
        self.umore.tick()
        i = self.info
        jpg = getattr(self.reader, "jpg", None)
        instr = []
        while not self.inbox.empty():
            instr.append(self.inbox.get_nowait())
        sc = self.perc.scene if self.perc else None
        for o in (sc or {}).get("oggetti", []):                     # cose nuove e persone -> umore
            if o["classe"] not in self._seen:
                self._seen.add(o["classe"])
                self.umore.evento("PERSONA" if o["classe"] == "person" else "NUOVO_OGGETTO")
        ctx = [f"tempo di missione: {int(time.time() - i['inizio'])} s, passi: {i['passi']}",
               self.perc.summary_text() if self.perc else "visione: assente",
               self.umore.testo(),
               "robot: " + self.robot.context_text(),
               f"pilota ora: {self.pilota.goal['modo']} {self.pilota.goal['bersaglio'] or ''} ({self.pilota.reason})"]
        if getattr(self, "_ricordi", ""):
            ctx.append("ricordi di missioni simili (impara da come sono andate): " + self._ricordi)
        if i["osservazioni"]:
            ctx.append("osservazioni precedenti: " + " | ".join(i["osservazioni"][-5:]))
        if instr:
            ctx.append("[istruzioni dell'utente, PRIORITARIE]: " + " | ".join(instr))
        text = "\n".join(ctx)
        content = [{"type": "text", "text": text}]
        if jpg:
            from PIL import Image
            im = Image.open(io.BytesIO(jpg)).convert("RGB")
            im.thumbnail((768, 768))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
            content.insert(0, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}})
        payload = {"model": self.model, "max_tokens": 220, "temperature": 0.4, "reasoning_effort": "none",
                   "messages": [{"role": "system", "content": self.prompt()}, {"role": "user", "content": content}],
                   "response_format": {"type": "json_schema", "json_schema": {"name": "passo", "strict": True, "schema": self.schema()}}}
        t0 = time.time()
        req = urllib.request.Request(self.api + "/chat/completions", json.dumps(payload).encode(), {"Content-Type": "application/json"})
        d = json.loads(urllib.request.urlopen(req, timeout=60).read())
        secs = round(time.time() - t0, 2)
        try:
            a = json.loads(d["choices"][0]["message"]["content"])
        except (ValueError, KeyError):
            self.log("risposta del regista non valida")
            return
        if not self.active:
            return
        i["passi"] += 1
        i["ultima"] = dict(a, secondi=secs)
        if a.get("osservazione"):
            i["osservazioni"].append(a["osservazione"])
        a = self._regole_avanti(a)
        if not self.active:
            return
        # pilota
        bers = a.get("bersaglio") if a.get("bersaglio") != "nessuno" else None
        if i["tipo"] == "segui":
            bers = bers or "person"
        self.pilota.set_goal(a.get("modo_pilota", "fermo"), bers, a.get("velocita", 35))
        # espressione (versi non troppo spesso)
        self.umore.da_llm(a.get("umore"))
        fields = {"occhi_sx": a.get("occhi_sx"), "occhi_dx": a.get("occhi_dx")}
        g = a.get("gesto")
        if g and g != "nessuno" and (g != getattr(self, "_last_gesto", None) or time.time() - getattr(self, "_t_gesto", 0) > 15):
            fields["comportamento"] = g                     # lo stesso gesto non prima di 15 s
            self._last_gesto, self._t_gesto = g, time.time()
        emo = a.get("emozione")
        clips = self.cat["emozioni"].get(emo, [])
        if clips and (emo != self._last_emo or time.time() - self._last_sound > 12):
            fields["suono"], fields["emozione"] = random.choice(clips), emo
            self._last_sound, self._last_emo = time.time(), emo
        self.robot.esprimi(**fields)
        rid = self.reg.log("passo_missione", {"missione": {k: i[k] for k in ("tipo", "obiettivo")}, "contesto": text,
                                              "risposta": a, "secondi": secs, "modello": self.model}, jpg=jpg)
        i["ultima"]["id"] = rid
        self.log(f"passo {i['passi']} ({secs}s): {a.get('modo_pilota')} {bers or ''} v{a.get('velocita')} · "
                 f"{a.get('umore')} · {a.get('osservazione')}")
        self._notify()
        if a.get("missione_finita"):
            self.stop("obiettivo raggiunto")
