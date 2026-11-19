"""PRESENZA: chi c'e' davanti alla camera, se lo conosce, e la CURIOSITA' verso le persone nuove.

Ogni ~0,3 s (quando la percezione vede una persona) trova i volti nel fotogramma e li SEGUE nel tempo (una "traccia" per volto):
  - dopo alcune osservazioni coerenti decide: persona NOTA (somiglia a una conosciuta, con un margine sulla seconda), NUOVA (non somiglia
    a nessuna) o INCERTA (nel mezzo: non fa niente, e' meglio di sbagliare);
  - NOTA  -> la saluta per nome (display in italiano + verso felice), aggiorna le visite, ogni tanto impara un volto un po' diverso;
  - NUOVA -> e' curioso: verso di WALL-E + sul display "Ciao! Non ci conosciamo ancora. Come ti chiami?"; la prossima frase detta e' il
             nome ("Marco", "sono Marco"): impara il volto, poi chiede "cosa ti piace?" e ricorda la risposta come fatto;
  - mentre parli: "mi piace il caffe'", "ho un cane che si chiama Briciola"... li segna da solo tra i fatti della persona.
Non disturba: niente curiosita' durante missioni o animazioni, al massimo 3 domande al giorno, mai due di fila ravvicinate, e se non
rispondi aspetta 10 minuti. Si puo' spegnere (curiosita = False). I volti sono numeri (128 valori), non foto.

    p = Presenza(mem, volti, robot, cat, get_img=..., get_persone=..., occupato=...)
    threading.Thread(target=p.run, args=(stop_event,), daemon=True).start()
    r = p.ascolta("Marco")            # None = non e' per me; altrimenti {"parla": "..."} (frase gia' mostrata sul display)
"""
import random
import re
import threading
import time

import numpy as np

from pc import persone

T_MATCH = 0.45              # coseno minimo per dire "e' lei" (stessa persona 0,65-0,95; sfocati/di profilo anche 0,4)
MARGINE = 0.08              # vantaggio minimo sulla seconda persona piu' simile
T_NUOVO = 0.28              # sotto questo, con tutte le osservazioni, e' un volto che non conosce
OSS_MIN = 3                 # osservazioni di un volto prima di decidere
ETA_INCERTO = 14.0          # dopo tanti secondi senza decisione si lascia perdere
TRACCIA_PERSA_S = 4.0
SALUTO_MIN_S = 1800         # stessa persona: un saluto ogni mezz'ora al massimo
NUOVA_VISITA_S = 600
DOMANDE_AL_GIORNO = 3
PAUSA_DOMANDE_S = 600
ATTESA_NOME_S = 30
ATTESA_RISPOSTA_S = 40
IMPARA_OGNI_S = 300
RIFIUTI = {"no", "non", "niente", "dopo", "boh", "basta", "zitto", "tace", "lasciami", "stop", "silenzio", "nulla", "ciao"}

CHIEDI = ["Ciao! Non ci conosciamo ancora. Come ti chiami?", "Oh, una faccia nuova! Io sono WALL-E. Tu come ti chiami?",
          "Ehi, ciao! Non ti ho mai visto. Come ti chiami?"]
PIACERE = ["Piacere di conoscerti, {n}! Cosa ti piace fare?", "{n}... che bel nome! Mi racconti qualcosa di te?",
           "Piacere, {n}! Dimmi una cosa che ti piace."]
GRAZIE = ["Interessante! Me lo ricordo.", "Che bello, grazie {n}! Lo tengo a mente.", "Ah, bello! Lo segno."]
RIVEDERTI = ["Ciao {n}! Che bello rivederti.", "Ehi, {n}! Ciao!", "{n}! Ciao, come va?"]


class Traccia:
    def __init__(self, tid, f, now, cam="testa"):
        self.id, self.prima, self.ultima, self.cam = tid, now, now, cam
        self.box = f["box"]
        self.embs, self.impara_embs, self.sims = [], [], []
        self.stato, self.pid, self.n = "osservo", None, 0

    def centro(self):
        x, y, w, h = self.box
        return (x + w / 2, y + h / 2)

    def lato(self):
        return max(self.box[2], self.box[3])


class Presenza:
    def __init__(self, mem, volti, robot, cat, get_img=None, get_persone=None, occupato=None, log=print, hz=3.0, orologio=time.time):
        self.mem, self.volti, self.robot, self.cat, self.log = mem, volti, robot, cat, log
        self.get_img = get_img or (lambda: None)
        self.get_persone = get_persone or (lambda: 1)
        self.occupato = occupato or (lambda: False)
        self.e_comando = lambda testo: False          # chi integra: True se la frase e' un comando (non va presa per un nome/risposta)
        self.on_attesa = None                         # chi integra: chiamata(secondi) quando WALL-E fa una domanda: il microfono deve ascoltare
                                                      # la risposta anche senza il "Wall-E" davanti
        self.hz, self.ora = hz, orologio
        self.sorgenti = {"testa": (self.get_img, self.get_persone)}      # camere da cui arrivano i volti: {nome: (get_img, get_persone)}
        self.curiosita = True
        self.tracce = []
        self._tid = 0
        self.attesa = None                            # {"tipo": "nome"|"risposta", "scade": t, "embs": [...], "pid": ...}
        self.ultimo_saluto = {}
        self.domande = []                             # istanti delle domande fatte (per il limite giornaliero)
        self.ultima_domanda = 0.0
        self.ultimo_dire = 0.0
        self.ultimo_impara = {}
        self.eventi = []                              # per i test e per l'app: ("noto"|"nuovo"|"incerto"|"perso", dettaglio)
        self.lock = threading.RLock()

    # ------------------------------------------------------------------ ciclo
    def aggiungi_sorgente(self, nome, get_img, get_persone):
        """Un'altra camera (busto...) da cui cercare volti. Le tracce sono separate per camera: due volti uguali su due camere sono due tracce."""
        self.sorgenti[nome] = (get_img, get_persone)

    def togli_sorgente(self, nome):
        self.sorgenti.pop(nome, None)
        with self.lock:
            self.tracce = [t for t in self.tracce if t.cam != nome]

    def run(self, stop=None):
        while not (stop and stop.is_set()):
            try:
                qualcuno = False
                for nome, (get_img, get_persone) in list(self.sorgenti.items()):
                    if get_persone() > 0 and self.volti.disponibile:
                        img = get_img()
                        self.elabora(self.volti.trova(img) if img is not None else [], self.ora(), nome)
                        qualcuno = True
                    else:
                        self.elabora([], self.ora(), nome)
                time.sleep(1.0 / self.hz if qualcuno else 0.5)
            except Exception as ex:
                if time.time() - getattr(self, "_err_t", 0) > 30:
                    self._err_t = time.time()
                    self.log(f"[presenza] errore: {ex!r}")
                time.sleep(1.0)

    # ------------------------------------------------------------------ un fotogramma
    def elabora(self, facce, now, cam="testa"):
        with self.lock:
            if len(self.eventi) > 200:
                del self.eventi[:100]                       # la cronologia degli eventi non cresce all'infinito
            usate = set()
            for f in facce:
                if not f.get("ok") or f.get("emb") is None:
                    continue
                tr = self._traccia_per(f, now, usate, cam)
                usate.add(tr.id)
                tr.ultima, tr.box = now, f["box"]
                tr.n += 1
                tr.embs = (tr.embs + [f["emb"]])[-12:]
                if f.get("impara"):
                    tr.impara_embs = (tr.impara_embs + [f["emb"]])[-8:]
                top = self.mem.riconosci_top(f["emb"], 2)
                tr.sims.append((top[0][0], top[0][2]) if top else (None, -1.0))
                tr.sims = tr.sims[-12:]
            for tr in list(self.tracce):
                if now - tr.ultima > TRACCIA_PERSA_S:
                    self.tracce.remove(tr)
                    self.eventi.append(("perso", tr.id))
                    continue
                if tr.stato in ("osservo", "noto") and tr.n >= OSS_MIN and tr.ultima == now:
                    self._decidi(tr, now)
            if self.attesa and now > self.attesa["scade"]:
                self._attesa_scaduta(now)

    def _traccia_per(self, f, now, usate, cam="testa"):
        x, y, w, h = f["box"]
        c = (x + w / 2, y + h / 2)
        migliore, dist = None, 1e9
        for tr in self.tracce:
            if tr.id in usate or tr.cam != cam or now - tr.ultima > TRACCIA_PERSA_S:
                continue
            tc = tr.centro()
            d = ((tc[0] - c[0]) ** 2 + (tc[1] - c[1]) ** 2) ** 0.5
            if d < dist and d < 0.9 * max(tr.lato(), max(w, h)):
                migliore, dist = tr, d
        if migliore is None:
            self._tid += 1
            migliore = Traccia(self._tid, f, now, cam)
            self.tracce.append(migliore)
        return migliore

    # ------------------------------------------------------------------ decisione su un volto
    def _decidi(self, tr, now):
        media = np.mean(np.stack(tr.embs), axis=0)
        media = media / (np.linalg.norm(media) or 1.0)
        top = self.mem.riconosci_top(media, 2)
        if top:
            pid, nome, sim = top[0]
            secondo = top[1][2] if len(top) > 1 else -1.0
            voti = sum(1 for p, s in tr.sims if p == pid and s >= T_MATCH * 0.85)
            if sim >= T_MATCH and sim - secondo >= MARGINE and voti >= max(2, int(0.6 * len(tr.sims))):
                if tr.stato != "noto" or tr.pid != pid:
                    tr.stato, tr.pid = "noto", pid
                    self._noto(tr, pid, nome, sim, now)
                else:
                    persone.vista(pid, time.time())
                    self._impara(tr, pid, sim, now)
                return
        migliore_singola = max([s for _, s in tr.sims] or [-1.0])
        miglior_media = top[0][2] if top else -1.0
        if miglior_media < T_NUOVO and migliore_singola < T_NUOVO + 0.1 and tr.n >= OSS_MIN + 1:
            if len(tr.impara_embs) >= 2:
                if not getattr(tr, "annunciato", False):
                    tr.annunciato = True
                    self.eventi.append(("nuovo", tr.id))
                if self._nuovo(tr, now):
                    tr.stato = "chiesto"
                return                                    # e' nuova: se adesso non puo' chiedere, riprova ai prossimi fotogrammi
        if now - tr.prima > ETA_INCERTO and tr.stato == "osservo":
            tr.stato = "incerto"
            self.eventi.append(("incerto", tr.id))

    # ------------------------------------------------------------------ persona nota
    def _noto(self, tr, pid, nome, sim, now):
        p = self.mem.persona(pid)
        if not p:
            return
        self.eventi.append(("noto", pid))
        prima = p["vista"] or 0
        nuova = time.time() - prima > NUOVA_VISITA_S
        self.mem.persona_vista(pid, nuova)
        persone.vista(pid)
        if not self.attesa and tr is max((t for t in self.tracce if t.ultima == tr.ultima), key=lambda t: t.lato(), default=tr):
            persone.imposta_corrente(pid)                    # chi parla e' probabilmente chi sta piu' vicino
        self._impara(tr, pid, sim, now)
        if now - self.ultimo_saluto.get(pid, -1e9) < SALUTO_MIN_S or self.occupato() or now - self.ultimo_dire < 15:
            return
        self.ultimo_saluto[pid] = now
        giorni = int((time.time() - prima) // 86400)
        if giorni >= 2:
            testo = f"Ciao {p['nome']}! Era da {giorni} giorni che non ti vedevo."
        elif nuova and giorni >= 1:
            testo = f"Ciao {p['nome']}! Che bello rivederti."
        else:
            testo = random.choice(RIVEDERTI).format(n=p["nome"])
        self._dici(testo, "Felice", "felice", "felici", now)

    def _impara(self, tr, pid, sim, now):
        """Ogni tanto aggiunge un volto un po' diverso (luce, angolo): solo se e' sicuro che sia lei e il volto e' buono."""
        if sim < 0.55 or not tr.impara_embs or now - self.ultimo_impara.get(pid, -1e9) < IMPARA_OGNI_S:
            return
        e = tr.impara_embs[-1]
        top = self.mem.riconosci_top(e, 1)
        if top and top[0][0] == pid and top[0][2] < 0.85:
            if self.mem.volto_aggiungi(pid, e, 0.8):
                self.ultimo_impara[pid] = now

    # ------------------------------------------------------------------ persona nuova: curiosita'
    def _puo_chiedere(self, now):
        if not self.curiosita or self.attesa or self.occupato():
            return False
        self.domande = [t for t in self.domande if now - t < 86400]
        return len(self.domande) < DOMANDE_AL_GIORNO and now - self.ultima_domanda >= PAUSA_DOMANDE_S and now - self.ultimo_dire >= 15

    def _nuovo(self, tr, now):
        """True se ha fatto la domanda. Se adesso non puo' (missione in corso, pausa tra le domande...) ritorna False e il volto resta in
        osservazione: appena puo', chiede."""
        if not self._puo_chiedere(now):
            return False
        self.domande.append(now)
        self.ultima_domanda = now
        self.attesa = {"tipo": "nome", "scade": now + ATTESA_NOME_S, "embs": list(tr.impara_embs), "traccia": tr.id}
        self._dici(random.choice(CHIEDI), "Curioso", "curioso", "curiosi", now)
        self._avvisa(ATTESA_NOME_S)
        return True

    def _attesa_scaduta(self, now):
        a, self.attesa = self.attesa, None
        if a and a["tipo"] == "nome":
            self.ultima_domanda = now                 # non ha risposto: niente altre domande per un po'
            self.log("[presenza] nessuna risposta al nome: la persona resta sconosciuta")

    # ------------------------------------------------------------------ cosa dice la persona
    def ascolta(self, testo, adesso=None):
        """Una frase detta. Ritorna None se non e' per la presenza (va avanti il flusso normale), altrimenti {"parla": ...}: l'ha gestita
        lei (nome, risposta, presentazione) e la frase NON deve andare all'IA."""
        now = adesso or self.ora()
        testo = re.sub(r"^(?:ehi[\s,]+)?wall[\s\-]*e[\s,.:!]*", "", (testo or "").strip(), flags=re.I).strip()      # "Wall-E, Marco" -> "Marco"
        if not testo or (len(testo) > 6 and len(set(testo.lower())) < 4):      # vuoto o rumore del microfono ("ahhhhhh")
            return None
        with self.lock:
            a = self.attesa
            if a and now > a["scade"]:
                self._attesa_scaduta(now)
                a = None
            parole = re.findall(r"[\wÀ-ÿ']+", testo.lower())
            if a:
                if self.e_comando(testo) or (parole and parole[0] in ("stop", "basta", "fermati", "ferma") and a["tipo"] == "nome"):
                    self.attesa = None
                    return None
                if a["tipo"] == "nome":
                    nome = persone.estrai_nome(testo, atteso=True)
                    if nome:
                        return self._impara_persona(nome, a["embs"], now)
                    if set(parole) & RIFIUTI or len(parole) > 4:
                        self.attesa = None
                        self.ultima_domanda = now
                        if set(parole) & RIFIUTI:
                            return self._rispondi("Va bene, magari un'altra volta.", "Curioso", None, "aperti", now)
                        return None
                    return None
                if a["tipo"] == "risposta":
                    self.attesa = None
                    if len(parole) < 2 or set(parole) & RIFIUTI:
                        return self._rispondi("Va bene, non fa niente.", "Curioso", None, "aperti", now)
                    p = self.mem.persona(a["pid"])
                    if p:
                        fatto = persone.estrai_fatto(testo) or testo
                        self.mem.fatto_aggiungi(a["pid"], f"{p['nome']} ha detto: «{fatto}»", fonte="risposta", importanza=0.6)
                        return self._rispondi(random.choice(GRAZIE).format(n=p["nome"]), "Felice", "felice", "felici", now)
                    return None
            # fuori da una domanda: "mi chiamo Marco" e i fatti personali
            nome = persone.estrai_nome(testo, atteso=False)
            if nome:
                return self._presenta(nome, now)
            fatto = persone.estrai_fatto(testo)
            pid = persone.persona_corrente()
            if fatto and pid is not None:
                p = self.mem.persona(pid)
                if p:
                    self.mem.fatto_aggiungi(pid, f"{p['nome']} ha detto: «{fatto}»", fonte="auto", importanza=0.55)
                    self.robot.show(chat=f"(mi segno che {p['nome']}: {fatto})", tipo="sys")
            return None

    def _faccia_corrente(self):
        """Impronte del volto piu' grande e recente, per abbinare un nome detto spontaneamente."""
        tr = max((t for t in self.tracce if t.impara_embs), key=lambda t: (t.ultima, t.lato()), default=None)
        return list(tr.impara_embs) if tr else []

    def _impara_persona(self, nome, embs, now):
        self.attesa = None
        pid = self.mem.persona_crea(nome)
        if pid is None:
            return None
        for e in embs[:8]:
            self.mem.volto_aggiungi(pid, e, 0.8)
        persone.imposta_corrente(pid)
        persone.vista(pid)
        self.ultimo_saluto[pid] = now
        self.mem.episodio_unico("incontro", f"ho conosciuto {nome}", "ok", testo=f"ho conosciuto {nome}: mi ha detto il suo nome e ho imparato il suo volto",
                                persona_id=pid, importanza=0.6)
        self.eventi.append(("appreso", pid))
        self.attesa = {"tipo": "risposta", "scade": now + ATTESA_RISPOSTA_S, "pid": pid, "embs": []}
        self._avvisa(ATTESA_RISPOSTA_S)
        return self._rispondi(random.choice(PIACERE).format(n=nome), "Felice", "felice", "felici", now)

    def _presenta(self, nome, now):
        """'Mi chiamo Marco' detto di propria iniziativa: vale per il volto che ha davanti (se ce n'e' uno)."""
        embs = self._faccia_corrente()
        pid_prima = persone.persona_corrente()
        esistente = self.mem.persona_per_nome(nome)
        if esistente:
            pid = esistente["id"]
        else:
            pid = self.mem.persona_crea(nome)
            if pid is None:
                return None
            if pid_prima is not None and embs:
                top = self.mem.riconosci_top(embs[-1], 1)
                if top and top[0][0] == pid_prima and top[0][2] >= 0.65:
                    # lo stesso volto che conoscevo con un altro nome, e ne e' sicuro: e' un nome nuovo per la stessa persona
                    self.mem.persona_elimina(pid)
                    self.mem.persona_rinomina(pid_prima, nome)
                    persone.imposta_corrente(pid_prima)
                    return self._rispondi(f"Ah, quindi ti chiami {nome}! Da adesso ti chiamo cosi'.", "Felice", "felice", "felici", now)
        for e in embs[:8]:
            top = self.mem.riconosci_top(e, 1)
            if not top or top[0][0] == pid or top[0][2] < 0.45:
                self.mem.volto_aggiungi(pid, e, 0.8)
        persone.imposta_corrente(pid)
        persone.vista(pid)
        self.ultimo_saluto[pid] = now
        return self._rispondi(f"Piacere, {nome}! Mi ricordero' di te." if not esistente else f"Ciao {nome}!", "Felice", "felice", "felici", now)

    # ------------------------------------------------------------------ espressione: verso di WALL-E + frase sul display
    def _rispondi(self, testo, emo, gesto, occhi, now):
        self._dici(testo, emo, gesto, occhi, now)
        return {"parla": "", "missione": "nessuna", "_corpo": True, "_memoria": testo}

    def _dici(self, testo, emo, gesto, occhi, now):
        """Frase in italiano sul display e un verso di WALL-E (nessuna voce parlata): e' cosi' che WALL-E 'parla'."""
        self.ultimo_dire = now
        try:
            self.robot.show(chat="WALL-E: " + testo, tipo="say")
            campi = {}
            if gesto and gesto in (self.cat or {}).get("comportamenti", {}):
                campi["comportamento"] = gesto
            if occhi and occhi in ((self.cat or {}).get("occhi") or {occhi: 1}):
                campi["occhi_sx"] = campi["occhi_dx"] = occhi
            em = (self.cat or {}).get("emozioni", {})
            clips = em.get(emo) or [c for v in em.values() for c in v]
            if clips:
                campi["suono"], campi["emozione"] = random.choice(clips), (emo if emo in em else None)
                if campi["emozione"] is None:
                    campi.pop("emozione")
            if campi:
                self.robot.esprimi(**campi)
        except Exception as ex:
            self.log(f"[presenza] espressione non riuscita: {ex!r}")
        self.log(f"[presenza] WALL-E: {testo}")

    def _avvisa(self, secondi):
        try:
            if self.on_attesa:
                self.on_attesa(secondi)
        except Exception:
            pass

    def persone_presenti(self):
        return persone.presenti()
