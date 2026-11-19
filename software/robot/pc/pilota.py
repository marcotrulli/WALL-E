"""Lato PC: PILOTA - guida continua dei cingoli dalla scena della percezione (~10 volte al secondo).

Il regista (LLM) gli dice solo COSA fare ("esplora", "vai verso la persona", "gira", "fermo") e quanto veloce;
il pilota guida da solo, fotogramma per fotogramma, e manda al Pi  guida {sx, dx}  (-100..100).

Regole (semplici, poi le sostituira' il ML):
  - ostacolo vicino davanti -> ruota sul posto verso la direzione libera (o indietreggia se non c'e')
  - esplora   -> avanti, sterzando verso il settore piu' libero; piu' l'ostacolo e' vicino piu' rallenta
  - vai_verso -> sterza verso il bersaglio (classe YOLO); si ferma a ~0,7 m; se non lo vede ruota piano a cercarlo
  - avanti    -> dritto (corregge piano verso lo spazio libero) e CONTINUA finche' non gli si dice altro; davanti un
                 ostacolo vicino -> si ferma e avvisa il regista (on_block), che decide se girare, aggirare o finire
  - gira_sinistra / gira_destra -> ruota sul posto;  fermo -> 0
Sicurezza: scena vecchia (> 0,6 s) o percezione assente -> 0. Il Pi in piu' limita la velocita' e ferma tutto se la
guida smette di arrivare (guida_scadenza_ms) o se la missione non e' attiva.
"""
import threading
import time

MODI = ("esplora", "avanti", "indietro", "vai_verso", "gira_sinistra", "gira_destra", "fermo")


class Pilota:
    def __init__(self, robot, percezione, log=print, hz=10, vel_max=55):
        self.robot, self.perc, self.log = robot, percezione, log
        self.period = 1.0 / hz
        self.vel_max = vel_max
        self.goal = {"modo": "fermo", "bersaglio": None, "velocita": 40}
        self.cmd = (0, 0)
        self.reason = "fermo"
        self.arrived = False
        self.alive = False
        self.lock = threading.Lock()
        self._lost = 0
        self.on_block = None                         # chiamata (una volta) quando "avanti" trova un ostacolo
        self._blocked = False
        self._evade = None                           # aggiramento in corso: (verso +1 destra/-1 sinistra, istante d'inizio)

    def set_goal(self, modo, bersaglio=None, velocita=None):
        if modo not in MODI:
            modo = "fermo"
        with self.lock:
            self.goal = {"modo": modo, "bersaglio": bersaglio if bersaglio not in (None, "", "nessuno") else None,
                         "velocita": max(0, min(self.vel_max, int(velocita if velocita is not None else self.goal["velocita"])))}
            self.arrived = False
            self._blocked = False
            self._evade = None

    def start(self):
        if not self.alive:
            self.alive = True
            threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self.set_goal("fermo")
        self.alive = False
        self._send(0, 0, "fermo")

    def _send(self, sx, dx, reason):
        sx, dx = int(max(-100, min(100, round(sx)))), int(max(-100, min(100, round(dx))))
        self.cmd, self.reason = (sx, dx), reason
        if self.robot:
            self.robot.notify("guida", sx=sx, dx=dx)

    def _loop(self):
        while self.alive:
            t0 = time.monotonic()
            try:
                sx, dx, why = self.decide()
            except Exception as ex:
                sx, dx, why = 0, 0, f"errore: {ex}"
            self._send(sx, dx, why)
            time.sleep(max(0.0, self.period - (time.monotonic() - t0)))

    # ------------------------------------------------------------------ la regola di guida
    def decide(self):
        with self.lock:
            g = dict(self.goal)
        sc = self.perc.scene if self.perc else None
        if g["modo"] == "fermo" or g["velocita"] == 0:
            return 0, 0, "fermo"
        if not sc or time.time() - sc["t"] > 0.6:
            return 0, 0, "visione assente: fermo"
        v = g["velocita"]
        if g["modo"] == "indietro":                  # retromarcia: STESSA velocita' costante su entrambi i cingoli (la camera guarda avanti: niente da vedere)
            return -v, -v, f"indietro dritto a {v}"
        if g["modo"] == "gira_sinistra":
            return -v * 0.6, v * 0.6, "giro a sinistra"
        if g["modo"] == "gira_destra":
            return v * 0.6, -v * 0.6, "giro a destra"
        sec = sc.get("settori") or {}
        near = sc.get("soglia", 0.8)
        # Una distanza NaN/infinita (modello di profondita' in difficolta') NON vale "via libera": confronti con NaN sono sempre falsi
        # e il robot avanzerebbe a tutta velocita'. Un valore non valido conta come ostacolo a 0 m.
        def _dist(k):
            x = sec.get(k, 99)
            return x if isinstance(x, (int, float)) and x == x and abs(x) != float("inf") else 0.0
        c, l, r = _dist("centro"), _dist("sinistra"), _dist("destra")

        target = None
        if g["modo"] == "vai_verso" and g["bersaglio"]:
            cands = [o for o in sc["oggetti"] if o["classe"] == g["bersaglio"]]
            if cands:
                target = max(cands, key=lambda o: o["conf"] * (o["box"][2] - o["box"][0]))
        if g["modo"] == "avanti":
            if c < near:
                if not self._blocked:
                    self._blocked = True
                    if self.on_block:
                        threading.Thread(target=self.on_block, args=(c,), daemon=True).start()
                return 0, 0, f"ostacolo a {c} m davanti: mi fermo"
            self._blocked = False
            # "vai avanti" = VELOCITA' COSTANTE e UGUALE sui due cingoli: niente sterzo dalle distanze (rumorose) e niente rallentamento
            # a gradini. Prima i due cingoli andavano a velocita' diverse (fino a +-20% di sterzo e un rallentamento variabile)
            # e il robot storceva. Davanti si ferma comunque se trova un ostacolo (controllo sopra).
            return v, v, f"avanti dritto a {v} (libero {c} m)"
        # ostacolo vicino davanti (se non e' il bersaglio stesso)
        target_close = target is not None and target.get("dist", 99) < near * 1.2
        if self._evade is not None and (c >= near * 1.3 or target_close):
            self._evade = None                                         # via libera con un po' di margine: l'aggiramento e' finito
        if (c < near and not target_close) or self._evade is not None:
            # AGGIRAMENTO PULITO: prima i cingoli si FERMANO (0,5 s), poi un solo giro sul posto con il verso SCELTO UNA VOLTA e tenuto
            # fino a via libera (+30% di margine), a velocita' costante e uguale sui due lati. Prima il verso si rideterminava a ogni
            # fotogramma (sx/dx con distanze rumorose) e i cingoli passavano da avanti a indietro in un attimo, senza fermarsi.
            now = time.time()
            if self._evade is None:
                free = sc.get("direzione_libera", "nessuna")
                verso = -1 if (free == "sinistra" or (free == "nessuna" and l > r)) else 1
                self._evade = (verso, now)
            verso, t0 = self._evade
            if now - t0 > 8.0:                                          # non riesce a liberarsi: si ferma e lo dice (come "avanti")
                if not self._blocked:
                    self._blocked = True
                    if self.on_block:
                        threading.Thread(target=self.on_block, args=(c,), daemon=True).start()
                return 0, 0, f"bloccato a {c} m: mi fermo"
            if now - t0 < 0.5:
                return 0, 0, f"ostacolo a {c} m: mi fermo prima di girare"
            return 35 * verso, -35 * verso, f"ostacolo a {c} m: giro a {'destra' if verso > 0 else 'sinistra'}"
        slow = max(0.35, min(1.0, (c - near) / max(0.1, near)))       # rallenta avvicinandosi
        if g["modo"] == "vai_verso":
            if target is None:
                self._lost += 1
                return 25, -25, f"cerco {g['bersaglio']}: ruoto piano"
            self._lost = 0
            cx = (target["box"][0] + target["box"][2]) / 2
            err = cx - 0.5
            d = target.get("dist", 99)
            if d < 0.7:
                self.arrived = True
                return 0, 0, f"arrivato vicino a {g['bersaglio']} ({d} m)"
            sp = v * min(slow, max(0.3, (d - 0.7) / 1.0))
            return sp * (1 + 1.4 * err), sp * (1 - 1.4 * err), f"verso {g['bersaglio']} ({d} m, err {err:+.2f})"
        # esplora: avanti verso il settore piu' libero
        steer = (r - l) / max(0.3, max(r, l))                         # >0 = destra piu' libera
        steer = max(-1.0, min(1.0, steer))
        sp = v * slow
        return sp * (1 + 0.5 * steer), sp * (1 - 0.5 * steer), f"esploro (centro {c} m, sterzo {steer:+.2f})"
