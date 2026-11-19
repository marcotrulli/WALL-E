"""Lato PC: AUTONOMIA da riga di comando (usata da assistente_robot.py; l'app walle_pc.py ha la sua copia).

Una frase detta a WALL-E puo' diventare:
  - un gesto / emozione / verso   (il cervello sceglie comportamento, occhi, suono: risposta immediata)
  - una MISSIONE che dura nel tempo ("vai avanti", "vai davanti alla porta", "esplora", "cerca la palla", "seguimi"):
    parte la percezione (YOLO + profondita'), il PILOTA guida i cingoli 10 volte al secondo e il REGISTA (LLM con la
    camera) decide cosa fare ogni ~3 s. I motori restano accesi finche' non succede una di queste cose:
      1. dici "stop"/"basta" (anche senza "Wall-E")           3. ostacolo che non si supera -> il regista decide
      2. dai un altro ordine (diventa un'istruzione)            4. il compito e' compiuto (il regista guarda la camera)
      (+ tempo massimo, guasto di un motore, visione che manca: in quel caso i motori si fermano da soli)
"""
import json
import os
import threading
import time

from pc.corpo import sembra_corpo
from pc.funzioni import interpreta as corpo_interpreta
from pc.animazioni import Motore as MotoreAnimazioni, imposta_motore
from pc.cervello import Cervello, pick_model
from pc.pilota import Pilota
from pc.regista import Regista, Umore
from pc.registro import Registro

MISSIONI_PILOTA = ("avanti", "esplora", "cerca", "segui")


class Autonomia:
    def __init__(self, robot, api, cat, cam_url, parla=True, log=print):
        self.robot, self.api, self.cat, self.cam_url, self.log = robot, api, cat, cam_url, log
        self.parla = parla
        self.umore, self.registro = Umore(), Registro()
        self.brain = None
        self.reader = self.perc = self.pilota = self.regista = None
        self.presenza = None                  # volti e curiosita' (si accende insieme alla visione)
        self.on_dialogo = None                # chi integra: chiamata(secondi) quando WALL-E fa una domanda e aspetta la risposta a voce
        self._occhi_mtime = "mai"             # config/occhi.json: se cambia, le espressioni nuove vanno al robot e nel catalogo dell'IA
        self.lock = threading.Lock()
        self._stop_perc = threading.Event()
        self._vis_lock = threading.Lock()
        self._piano_id = 0                  # numero dell'ultimo piano chiesto all'IA (STOP o una nuova richiesta lo annullano)
        self.anim = MotoreAnimazioni(lambda: self.robot, cat, get_perc=self._get_perc, in_missione=lambda: self.in_missione, log=log)
        imposta_motore(self.anim)

    # ---------------------------------------------------------------- avvio pigro
    def _cervello(self):
        if self.brain is None:
            self.brain = Cervello(self.api, pick_model(self.api), self.cat, parla=self.parla)
        return self.brain

    def _visione(self):
        """Camera + percezione + pilota + regista: si accendono alla prima missione (poi restano accesi)."""
        if self.regista is not None:
            return
        if time.time() - getattr(self, "_visione_fallita_t", 0) < 30:      # appena fallita: non ricaricare i modelli a ogni richiesta
            raise RuntimeError("la visione non si e' avviata poco fa: riprovo tra qualche secondo")
        from pc.percezione import MjpegReader, Percezione
        self.log("missione: accendo la visione (YOLO + profondita')...")
        self._stop_perc = threading.Event()               # un evento nuovo per ogni tentativo
        self.reader = MjpegReader(self.cam_url)
        from urllib.parse import urlparse
        from pc.camere import Camere
        self.camere = Camere(urlparse(self.cam_url).hostname, self.cat)         # le camere del robot (oggi "testa"; "busto" quando ci sara')
        self._extra = {}                                                      # lettori delle altre camere, solo di quelle accese sul robot
        for n in self.camere.altre():
            if self.camere.attiva(n):
                self._extra[n] = MjpegReader(self.camere.url(n))
        try:
            self.perc = Percezione(profondita="fusione")
            threading.Thread(target=self.perc.run, args=(self.reader, None, self._stop_perc, self._extra, self.camere.principale()), daemon=True).start()
            for _ in range(100):                           # aspetta la prima scena (max 10 s)
                if self.perc.scene:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("la camera non manda immagini")
        except Exception:
            # niente thread ne' lettori orfani: ogni tentativo fallito ne lasciava uno acceso (e un altro set di modelli sulla GPU)
            self._stop_perc.set()
            try:
                self.reader.stop()
            except Exception:
                pass
            self.reader = self.perc = None
            self._visione_fallita_t = time.time()
            raise
        self.pilota = Pilota(self.robot, self.perc, log=lambda *a: None)
        self._accendi_presenza()
        b = self._cervello()
        self.regista = Regista(b.api, b.model, self.cat, self.robot, self.perc, self.pilota, self.umore, self.registro,
                               reader=self.reader, log=self.log,
                               on_update=lambda info: self.robot.show(
                                   "ascolto", "", None) if not info.get("attiva") else None)

    def _accendi_presenza(self):
        """Volti: chi c'e' davanti alla camera, saluti per nome, curiosita' verso le persone nuove (pc/presenza.py). Se mancano i modelli dei
        volti o la memoria, non succede niente e il robot funziona lo stesso."""
        try:
            from pc import funzioni_memoria
            from pc.memoria import memoria
            from pc.presenza import Presenza
            from pc.volti import Volti
            mem, volti = memoria(), Volti()
            if mem is None or not volti.disponibile:
                self.log("volti: non attivi (" + (volti.errore or "memoria non disponibile") + ")")
                return
            import cv2
            import numpy as np
            rd, perc = self.reader, self.perc

            def img():
                jpg = getattr(rd, "jpg", None)
                return cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR) if jpg else None

            def occupato():
                return self.in_missione or bool(self.anim.attivo)

            self.presenza = Presenza(mem, volti, self.robot, self.cat, get_img=img,
                                     get_persone=lambda: ((perc.scene or {}).get("persone", 0) if perc else 0), occupato=occupato, log=self.log)
            self.presenza.e_comando = lambda t: bool(corpo_interpreta(t, self.cat, self.robot.tel))
            self.presenza.on_attesa = lambda s: self.on_dialogo(s) if self.on_dialogo else None
            for n in self._extra:
                self._presenza_camera(n)
            funzioni_memoria.SERVIZIO["presenza"] = self.presenza
            threading.Thread(target=self.presenza.run, args=(self._stop_perc,), daemon=True).start()
            self.log("volti: attivi (riconosco le persone, saluto per nome, sono curioso con chi non conosco)")
        except Exception as ex:
            self.presenza = None
            self.log(f"volti: non attivi ({ex!r})")

    def _presenza_camera(self, nome):
        """Anche i volti visti dalla camera `nome` contano (la Presenza li segue su tracce separate)."""
        import cv2
        import numpy as np
        rd = self._extra.get(nome)
        if self.presenza is None or rd is None:
            return

        def img():
            jpg = getattr(rd, "jpg", None)
            return cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR) if jpg else None
        self.presenza.aggiungi_sorgente(nome, img, lambda: ((self.perc.scene_extra.get(nome) or {}).get("persone", 0) if self.perc else 0))

    def _camera_evento(self, e):
        """Il Pi dice che una camera si e' accesa o spenta (evento CAMERA): la visione la aggiunge o la toglie, senza riavviare niente."""
        c = getattr(self, "camere", None)
        if c is None:
            return
        nome = c.evento(e)
        if nome == c.principale() or self.regista is None:
            return
        from pc.percezione import MjpegReader
        if c.attiva(nome) and nome not in self._extra:
            self._extra[nome] = MjpegReader(c.url(nome))
            self._presenza_camera(nome)
            self.log(f"camera '{nome}' accesa: la visione la guarda anche")
        elif not c.attiva(nome) and nome in self._extra:
            rd = self._extra.pop(nome)
            if self.presenza is not None:
                self.presenza.togli_sorgente(nome)
            try:
                rd.stop()
            except Exception:
                pass
            self.log(f"camera '{nome}' spenta")

    def _ricordi(self, text):
        """Blocchetto di memoria per l'LLM: persone presenti/che parlano + ricordi pertinenti + ultime cose fatte."""
        try:
            from pc import persone
            from pc.memoria import memoria
            m = memoria()
            if m is None:
                return ""
            cur = persone.persona_corrente()
            ids = list(dict.fromkeys(([cur] if cur is not None else []) + persone.presenti()))[:3]
            return m.contesto(text, persone=ids, max_chars=650)
        except Exception:
            return ""

    def aggiorna_catalogo(self, cat):
        """Dopo una riconnessione il Pi puo' avere un catalogo diverso (nuovi gesti, motori...): lo uso ovunque."""
        self.cat = cat
        self.anim.cat = cat
        if self.brain is not None:
            self.brain.cat = cat
        if self.regista is not None:
            self.regista.cat = cat

    def _get_perc(self, ensure=False):
        """Per le animazioni con condizioni di visione: la percezione (la accende se serve)."""
        if ensure and self.regista is None:
            with self._vis_lock:                              # una sola accensione, anche se la chiedono in due
                if self.regista is None:
                    try:
                        self._visione()
                    except Exception as ex:
                        self.log("animazioni: visione non disponibile:", ex)
        return self.perc

    def _crea_ed_esegui(self, richiesta):
        """L'IA crea la funzione: piano a fasi per il compito detto a voce -> controllo -> salvato (visibile nella scheda Animazioni, la
        richiesta diventa una frase vocale) -> eseguito. Gira in un thread: intanto il microfono resta in ascolto (anche per lo STOP)."""
        from pc import animazioni as A
        self._piano_id += 1
        mio = self._piano_id
        self.robot.show("penso", "Preparo un piano...", f"◆ preparo un piano per: {richiesta}", "plan")
        t0 = time.time()
        g, errs, piano = self._cervello().crea_animazione(richiesta, self.cat)
        if mio != self._piano_id:
            self.log("   piano annullato (STOP o nuova richiesta)")
            return
        if not g or errs:
            self.log("   piano dell'IA non valido:", errs)
            self.robot.show("errore", "Non riesco a fare il piano", "! piano non valido: " + "; ".join(errs[:2]), "err")
            return
        g = A.salva_creata(g, richiesta)
        self.registro.log("piano_ia", {"richiesta": richiesta, "gruppo": g, "secondi": round(time.time() - t0, 1)})
        ok, err = self.anim.avvia(g)
        self.log(f"   piano dell'IA '{g['nome']}' ({time.time() - t0:.1f} s, {len(g['fasi'])} fasi, salvato): {'parte' if ok else 'NON PARTE: ' + err}")
        self.robot.show("ascolto", "", f"◆ piano '{g['nome']}' ({len(g['fasi'])} fasi)" + ("" if ok else f"  ! {err}"), "plan" if ok else "err")

    # ---------------------------------------------------------------- uso
    @property
    def in_missione(self):
        return bool(self.regista and self.regista.active)

    def stop(self, motivo="stop a voce"):
        """STOP: vince su tutto."""
        self.anim.ferma(stop_robot=False)
        self._piano_id += 1                                     # se l'IA stava preparando un piano, non parte piu'
        if self.regista and self.regista.active:
            self.regista.active = False
            self.regista.info["stato"] = f"finita: {motivo}"
            self.pilota.stop()
            threading.Thread(target=self.regista.stop, args=(motivo,), daemon=True).start()
        self.robot.stop()

    def evento(self, e):
        if e.get("evt") == "CAMERA":
            self._camera_evento(e)
            return
        if self.regista and self.regista.active:
            self.regista.evento(e)
        else:
            self.umore.evento(e.get("evt"))

    def _corpo(self, text, c):
        """Comando al corpo capito senza LLM: movimento diretto dei motori o gesto del catalogo."""
        t0 = time.time()
        from pc.funzioni import esegui
        ok, err = esegui(c, self.robot, self.cat, self.in_missione)
        self.log(f"   CORPO ({time.time() - t0:.2f} s): {c['descr']}  {'OK' if ok else 'RIFIUTATO: ' + err}")
        self.robot.show(chat=f"◆ {c['descr']}" + ("" if ok else f"  ! {err}"), tipo="plan" if ok else "err")
        self.registro.log("corpo", {"frase": text, "azione": c, "ok": ok, "errore": err})
        return {"parla": "", "missione": "nessuna", "_corpo": True}

    def _aggiorna_occhi(self):
        """Se nell'editor hai salvato espressioni nuove (config/occhi.json): entrano nel catalogo che vede l'IA e vengono mandate al robot (occhi_sync)."""
        try:
            import occhi as O
            m = os.path.getmtime(O.CONFIG) if os.path.exists(O.CONFIG) else None
            if m == self._occhi_mtime:
                return
            self._occhi_mtime = m
            if m is None:
                return
            buone = {"versione": 1, "espressioni": [e for e in O.carica()["espressioni"] if not O.valida(e)]}
            O.aggiungi_al_catalogo(self.cat.setdefault("occhi", {}), buone)
            if buone["espressioni"]:
                threading.Thread(target=lambda: self.robot.send_cmd("occhi_sync", dati=buone), daemon=True).start()
                self.log(f"   occhi: {len(buone['espressioni'])} espressioni disegnate mandate al robot")
        except Exception as ex:
            self.log(f"   occhi: aggiornamento non riuscito ({ex!r})")

    def _memoria_testo(self, text):
        """Presenza (volti) se accesa, altrimenti solo i fatti personali. Ritorna un piano finto se la frase e' stata assorbita, altrimenti None."""
        try:
            if self.presenza is not None:
                return self.presenza.ascolta(text)
            from pc.funzioni_memoria import auto_fatto
            auto_fatto(text, self.robot)
        except Exception as ex:
            self.log(f"   memoria: {ex!r}")
        return None

    def ascolta(self, text, da_robot=False, image_b64=None):
        """Una frase (o un evento) -> decisione. Ritorna il piano dell'LLM."""
        self._aggiorna_occhi()
        if not da_robot:
            r = self._memoria_testo(text)                                 # "Marco" (risposta al "come ti chiami?"), "mi chiamo...", fatti personali
            if r:
                return r
        if not da_robot and self.anim.frase(text):                        # una animazione stava aspettando proprio questa frase
            self.robot.show(chat=f"› {text}  (per l'animazione)", tipo="user")
            return {"parla": "", "missione": "nessuna", "_corpo": True}
        if not da_robot:
            c = corpo_interpreta(text, self.cat, self.robot.tel)      # "alza il braccio sx", "servo 3 a 20 gradi"...
            if c:
                return self._corpo(text, c)
            elif sembra_corpo(text, self.cat):
                self.log(f"   CORPO: non ho capito quale motore/posizione: {text!r}")
                self.robot.show(chat="! non ho capito il motore: di' es. \"servo 2 a 30\", \"braccio stepper destro a 30\" o \"smart servo 3 a 20 gradi\"", tipo="err")
                self.robot.show("errore", "Motore non capito")
                return {"parla": "", "missione": "nessuna", "_corpo": True}
        if self.in_missione and not da_robot:
            self.robot.show(chat=f"› istruzione alla missione: {text}", tipo="sys")
            self.regista.istruzione(text)
            return None
        b = self._cervello()
        if not da_robot and image_b64 is None:                # la frase chiede una delle animazioni dell'utente? (selettore dedicato, ~0,7 s)
            nome = b.scegli_animazione(text)
            if nome != "nessuna":
                ok, err = self.anim.avvia(nome)
                self.log(f"   animazione scelta dall'IA (selettore): {nome}  {'OK' if ok else 'NON PARTE: ' + err}")
                self.robot.show(chat=f"◆ animazione '{nome}'" + ("" if ok else f"  ! {err}"), tipo="plan" if ok else "err")
                self.registro.log("animazione", {"frase": text, "animazione": nome, "ok": ok, "errore": err})
                return {"parla": "", "missione": "nessuna", "_corpo": True}
        ctx = self.robot.context_text() + " | " + self.umore.testo()
        if self.perc and self.perc.scene:
            ctx += " | " + self.perc.summary_text()
        ric = self._ricordi(text)
        if ric:
            ctx += " | ricordi: " + ric
        plan = b.decide(("[evento dal robot] " if da_robot else "") + text, ctx, image_b64)
        shown = {k: v for k, v in plan.items() if not k.startswith("_")}
        rid = self.registro.log("decisione", {"frase": text, "da_robot": da_robot, "contesto": ctx, "risposta": shown,
                                              "secondi": plan["_secondi"], "corretti": plan["_corretto"],
                                              "modello": b.model})
        self.log(f"   LLM ({plan['_secondi']} s): {json.dumps(shown, ensure_ascii=False)}  [{rid}]")
        mis = plan["missione"]
        self.robot.show(chat=f"◆ {plan['comportamento']} · {plan['emozione']} · occhi {plan['occhi_sx']}/{plan['occhi_dx']}"
                        + (f" · missione {mis}" if mis != "nessuna" else "") + f"  ({plan['_secondi']:.1f}s)", tipo="plan")
        if mis == "fine_missione":
            self.stop("chiesto a voce")
        if plan["ferma"]:
            self.robot.stop()
        cmd = b.to_command(plan)
        if mis in MISSIONI_PILOTA:
            # guida il pilota: niente comportamenti che userebbero i cingoli
            if cmd.get("comportamento") not in self.cat.get("comportamenti_fermi", []):
                cmd.pop("comportamento", None)
            cmd.pop("stato", None)
        anim = plan.get("animazione", "nessuna")
        if mis == "piano":
            cmd.pop("comportamento", None)
            cmd.pop("stato", None)
        if anim != "nessuna":                              # l'IA ha scelto un'animazione: niente gesto/stato in piu', parte lei
            cmd.pop("comportamento", None)
            cmd.pop("stato", None)
        ok, err = self.robot.esprimi(**cmd)
        if anim != "nessuna":
            ok2, err2 = self.anim.avvia(anim)
            self.log(f"   animazione scelta dall'IA: {anim}  {'OK' if ok2 else 'NON PARTE: ' + err2}")
            self.robot.show(chat=f"◆ animazione '{anim}'" + ("" if ok2 else f"  ! {err2}"), tipo="plan" if ok2 else "err")
        if not ok:
            self.log("   comando rifiutato:", err)
            self.robot.show(chat=f"! rifiutato: {err}", tipo="err")
        if mis == "piano":
            threading.Thread(target=self._crea_ed_esegui, args=(text,), daemon=True).start()
        if mis in MISSIONI_PILOTA:
            try:
                self._visione()
                if not self.regista.start(mis, plan["obiettivo"]):
                    self.robot.show(chat="! il robot ha rifiutato la missione", tipo="err")
            except Exception as ex:
                self.log("missione non partita:", ex)
                self.robot.show("errore", "Non vedo: missione annullata", f"! missione non partita: {ex}", "err")
        return plan
