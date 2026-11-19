"""MEMORIA di WALL-E (RAG): cosa ha fatto e come e' andata, i compiti con la loro sequenza, le persone che conosce.

Un database SQLite locale (D:\\WALL-E\\memoria\\memoria.db) con ricerca testuale FTS5 (bm25, senza accenti, con prefissi per le
forme dell'italiano: "ricordo/ricordi/ricordare"). Nessuna rete, nessun modello da scaricare; nessun dato lascia il PC.

  EPISODI    missioni (con i PASSI nell'ordine in cui sono avvenuti e l'esito), azioni a voce, animazioni, piani dell'IA, dialoghi,
             eventi (qualcuno lo tocca, un motore scalda...). Si riempiono DA SOLI: il Registro (pc/registro.py) li gira qui.
  PERSONE    nome, quante volte e quando l'ha vista, FATTI personali ("gli piace il caffe'"), e i VOLTI come numeri (embedding
             SFace da 128 valori: NON si salvano foto).
  RAG        cerca(domanda) -> i ricordi piu' pertinenti (bm25 + quanto sono recenti + quanto sono importanti);
             contesto(frase) -> un blocchetto di testo per l'LLM ("RICORDI: ...", "PERSONE: ...").
  PRIVACY    tutto si vede e si cancella dalla scheda "Memoria" dell'app o a voce ("dimentica tutto di me").

    m = memoria()
    pid = m.persona_crea("Marco"); m.fatto_aggiungi(pid, "Marco ha detto: mi piace il caffe'")
    print(m.contesto("che cosa piace a Marco?"))
"""
import json
import math
import os
import re
import sqlite3
import threading
import time
import unicodedata

import numpy as np

try:
    from common import cartella_dati
except ImportError:                                  # modulo usato da fuori della cartella robot
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from common import cartella_dati

PATH = os.environ.get("WALLE_MEMORIA", cartella_dati("memoria", "memoria.db"))
MAX_VOLTI = 16                       # embedding per persona (i piu' diversi)
STOP = set("""il lo la i gli le un uno una di a da in con su per tra fra e ed o ma che chi cui non si mi ti ci vi ne
 e' era sono sei siamo hai ha abbiamo hanno ho del dello della dei degli delle al allo alla ai agli alle dal dallo dalla dai dagli
 dalle nel nello nella nei negli nelle sul sullo sulla sui sugli sulle come cosa quale quando dove perche quanto questo questa
 quello quella ancora anche gia poi molto piu meno mio mia tuo tua suo sua wall walle fai fare fatto fatta dimmi dire detto
 ricordi ricordo ricordare ricorda ricordati sai sapere puoi vuoi voglio""".split())
ESITI = ("ok", "parziale", "fallita", "interrotta")


def _senza_accenti(t):
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _radice(w):
    """Radice grossolana per la ricerca a prefisso (minimo 4 lettere): "ricordare" -> "ricord", "caffe" -> "caff", "palla" -> "pall"."""
    if len(w) >= 7:
        return w[:-3]
    if len(w) >= 5:
        return w[:max(4, len(w) - 2)]
    return w


# parole diverse con lo stesso senso per il robot ("la ricerca della palla" = missione "cerca"): si cercano entrambe
SINONIMI = {"ricerca": ["cerca"], "cercare": ["cerca"], "cercato": ["cerca"], "trovare": ["cerca"], "trovato": ["cerca"], "trova": ["cerca"],
            "esplorare": ["esplora"], "esplorato": ["esplora"], "esplorazione": ["esplora"], "seguire": ["segui"], "seguito": ["segui"],
            "bloccato": ["ostacolo"], "bloccata": ["ostacolo"], "ostacoli": ["ostacolo"], "sbagliato": ["fallita"], "fallito": ["fallita"],
            "fallire": ["fallita"], "errore": ["fallita"], "riuscito": ["ok", "raggiunto"], "riuscita": ["ok", "raggiunto"],
            "successo": ["ok", "raggiunto"], "arrivato": ["raggiunto"], "arrivare": ["raggiunto"], "mangia": ["piace"], "beve": ["piace"],
            "preferisce": ["piace"], "preferito": ["piace"], "preferita": ["piace"], "amico": ["amica"], "animale": ["cane", "gatto"]}


def parole_chiave(testo, massimo=8):
    out, visti = [], set()
    for w in re.findall(r"[a-z0-9]+", _senza_accenti(testo)):
        if len(w) < 3 or w in STOP or w in visti:
            continue
        visti.add(w)
        out.append(w)
        for extra in SINONIMI.get(w, []):
            if extra not in visti:
                visti.add(extra)
                out.append(extra)
    return out[:massimo]


def quando(t, adesso=None):
    """Tempo in italiano: 'adesso', '12 minuti fa', 'oggi alle 15:03', 'ieri alle 09:10', '3 giorni fa', 'il 12/10'."""
    adesso = adesso or time.time()
    d = adesso - t
    if d < 90:
        return "adesso"
    if d < 3600:
        return f"{int(d // 60)} minuti fa"
    lt, ln = time.localtime(t), time.localtime(adesso)
    ora = time.strftime("%H:%M", lt)
    giorni = (time.mktime(time.struct_time((ln.tm_year, ln.tm_mon, ln.tm_mday, 0, 0, 0, 0, 0, -1)))
              - time.mktime(time.struct_time((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)))) / 86400
    giorni = int(round(giorni))
    if giorni == 0:
        return f"oggi alle {ora}"
    if giorni == 1:
        return f"ieri alle {ora}"
    if giorni < 7:
        return f"{giorni} giorni fa"
    return "il " + time.strftime("%d/%m", lt)


SCHEMA = """
CREATE TABLE IF NOT EXISTS episodi(
    id INTEGER PRIMARY KEY AUTOINCREMENT, t REAL NOT NULL, fine REAL, tipo TEXT NOT NULL, compito TEXT, esito TEXT,
    importanza REAL DEFAULT 0.4, testo TEXT, passi TEXT DEFAULT '[]', persona_id INTEGER, lezione TEXT, rif TEXT);
CREATE TABLE IF NOT EXISTS persone(
    id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, creata REAL, vista REAL, n_visite INTEGER DEFAULT 0, nota TEXT);
CREATE TABLE IF NOT EXISTS fatti(
    id INTEGER PRIMARY KEY AUTOINCREMENT, t REAL NOT NULL, persona_id INTEGER, testo TEXT NOT NULL, fonte TEXT, importanza REAL DEFAULT 0.6);
CREATE TABLE IF NOT EXISTS volti(
    id INTEGER PRIMARY KEY AUTOINCREMENT, persona_id INTEGER NOT NULL, t REAL, emb BLOB NOT NULL, qualita REAL);
CREATE INDEX IF NOT EXISTS ix_episodi_t ON episodi(t);
CREATE INDEX IF NOT EXISTS ix_episodi_rif ON episodi(rif);
CREATE INDEX IF NOT EXISTS ix_fatti_p ON fatti(persona_id);
CREATE INDEX IF NOT EXISTS ix_volti_p ON volti(persona_id);
CREATE VIRTUAL TABLE IF NOT EXISTS ricordi USING fts5(testo, tipo UNINDEXED, rif UNINDEXED, tokenize='unicode61 remove_diacritics 2');
"""


class Memoria:
    def __init__(self, path=None):
        self.path = path or PATH
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self.lock = threading.RLock()
        self.con = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        with self.lock:
            if self.path != ":memory:":
                self.con.execute("PRAGMA journal_mode=WAL")
            self.con.execute("PRAGMA synchronous=NORMAL")
            self.con.executescript(SCHEMA)
            self.con.commit()
        self._miss = None                 # episodio della missione in corso
        self._rid = {}                    # id del registro -> id episodio (per i giudizi)
        self.osservatori = []             # funzioni chiamate quando cambia qualcosa (la scheda Memoria si aggiorna)

    # ------------------------------------------------------------------ attrezzi
    def _q(self, sql, args=(), uno=False, commit=False):
        with self.lock:
            cur = self.con.execute(sql, args)
            r = cur.fetchone() if uno else cur.fetchall()
            if commit:
                self.con.commit()
            return r

    def _w(self, sql, args=()):
        with self.lock:
            cur = self.con.execute(sql, args)
            self.con.commit()
            return cur.lastrowid

    def _cambiato(self):
        for f in list(self.osservatori):
            try:
                f()
            except Exception:
                pass

    def _indicizza(self, rif, tipo, testo):
        with self.lock:
            self.con.execute("DELETE FROM ricordi WHERE rif=?", (rif,))
            if testo:
                self.con.execute("INSERT INTO ricordi(testo, tipo, rif) VALUES (?,?,?)", (testo, tipo, rif))
            self.con.commit()

    # ------------------------------------------------------------------ episodi
    def episodio_inizia(self, tipo, compito="", testo="", persona_id=None, rif=None, importanza=0.4):
        eid = self._w("INSERT INTO episodi(t, tipo, compito, esito, testo, persona_id, rif, importanza) VALUES (?,?,?,?,?,?,?,?)",
                      (time.time(), tipo, compito, "in corso", testo or compito, persona_id, rif, importanza))
        self._indicizza(f"e:{eid}", tipo, f"{tipo} {compito} {testo}")
        if rif:
            self._rid[rif] = eid
        return eid

    def episodio_passo(self, eid, testo):
        """Aggiunge un passo alla sequenza dell'episodio (nell'ordine in cui avviene)."""
        with self.lock:
            r = self._q("SELECT passi FROM episodi WHERE id=?", (eid,), uno=True)
            if not r:
                return
            passi = json.loads(r["passi"] or "[]")
            if len(passi) < 60:
                passi.append({"t": round(time.time(), 1), "passo": str(testo)[:200]})
            self._w("UPDATE episodi SET passi=? WHERE id=?", (json.dumps(passi, ensure_ascii=False), eid))

    def episodio_chiudi(self, eid, esito="ok", lezione="", importanza=None, testo=None):
        if esito not in ESITI:
            esito = "ok"
        with self.lock:
            r = self._q("SELECT * FROM episodi WHERE id=?", (eid,), uno=True)
            if not r:
                return
            passi = json.loads(r["passi"] or "[]")
            riassunto = testo or r["testo"] or ""
            seq = " > ".join(p["passo"] for p in passi[:12])
            imp = importanza if importanza is not None else (0.7 if esito in ("fallita", "parziale") else r["importanza"])
            self._w("UPDATE episodi SET fine=?, esito=?, lezione=?, importanza=?, testo=? WHERE id=?",
                    (time.time(), esito, lezione, imp, riassunto, eid))
            self._indicizza(f"e:{eid}", r["tipo"], f"{r['tipo']} {r['compito']} {riassunto} {esito} {lezione} {seq}")
        self._cambiato()

    def episodio_unico(self, tipo, compito, esito="ok", testo="", lezione="", importanza=0.4, persona_id=None, rif=None, passi=None):
        eid = self.episodio_inizia(tipo, compito, testo, persona_id, rif, importanza)
        for p in passi or []:
            self.episodio_passo(eid, p)
        self.episodio_chiudi(eid, esito, lezione, importanza, testo or compito)
        return eid

    def episodio(self, eid):
        r = self._q("SELECT * FROM episodi WHERE id=?", (eid,), uno=True)
        return self._ep(r) if r else None

    @staticmethod
    def _ep(r):
        d = dict(r)
        d["passi"] = [p["passo"] for p in json.loads(d.get("passi") or "[]")]
        return d

    def recenti(self, n=5, tipi=None, da=None):
        sql, args = "SELECT * FROM episodi", []
        cond = []
        if tipi:
            cond.append("tipo IN (%s)" % ",".join("?" * len(tipi)))
            args += list(tipi)
        if da:
            cond.append("t >= ?")
            args.append(da)
        if cond:
            sql += " WHERE " + " AND ".join(cond)
        sql += " ORDER BY t DESC LIMIT ?"
        return [self._ep(r) for r in self._q(sql, args + [int(n)])]

    def descrivi(self, e, passi=True):
        """Una riga leggibile: 'ieri alle 09:10 · missione cerca: la palla — esito: ok · passi: gira > avanti'."""
        s = f"{quando(e['t'])} · {e['tipo']}"
        if e.get("compito"):
            s += f" «{e['compito']}»"
        if e.get("esito") and e["esito"] != "in corso":
            s += f" → {e['esito']}"
        elif e.get("esito") == "in corso":
            s += " (in corso)"
        if e.get("lezione"):
            s += f" ({e['lezione']})"
        if passi and e.get("passi"):
            s += " · passi: " + " > ".join(x[:40] for x in e["passi"][:6])
        return s

    # ------------------------------------------------------------------ persone
    def persona_crea(self, nome, nota=""):
        nome = self.pulisci_nome(nome)
        if not nome:
            return None
        r = self._q("SELECT id FROM persone WHERE lower(nome)=lower(?)", (nome,), uno=True)
        if r:
            return r["id"]
        pid = self._w("INSERT INTO persone(nome, creata, vista, n_visite, nota) VALUES (?,?,?,?,?)", (nome, time.time(), time.time(), 1, nota))
        self._indicizza(f"p:{pid}", "persona", f"persona {nome} {nota}")
        self._cambiato()
        return pid

    @staticmethod
    def pulisci_nome(nome):
        nome = re.sub(r"[^A-Za-zÀ-ÿ' \-]", "", nome or "").strip(" '-")
        nome = re.sub(r"\s+", " ", nome)
        if not (2 <= len(nome) <= 24):
            return ""
        return " ".join(p[:1].upper() + p[1:].lower() if not p.isupper() or len(p) > 3 else p for p in nome.split())

    def persona(self, pid):
        r = self._q("SELECT * FROM persone WHERE id=?", (pid,), uno=True)
        return dict(r) if r else None

    def persona_per_nome(self, nome):
        r = self._q("SELECT * FROM persone WHERE lower(nome)=lower(?)", (self.pulisci_nome(nome) or nome,), uno=True)
        return dict(r) if r else None

    def persone(self):
        out = []
        for r in self._q("SELECT * FROM persone ORDER BY vista DESC"):
            d = dict(r)
            d["n_volti"] = self._q("SELECT COUNT(*) c FROM volti WHERE persona_id=?", (d["id"],), uno=True)["c"]
            d["n_fatti"] = self._q("SELECT COUNT(*) c FROM fatti WHERE persona_id=?", (d["id"],), uno=True)["c"]
            out.append(d)
        return out

    def persona_vista(self, pid, nuova_visita=False):
        if nuova_visita:
            self._w("UPDATE persone SET vista=?, n_visite=n_visite+1 WHERE id=?", (time.time(), pid))
        else:
            self._w("UPDATE persone SET vista=? WHERE id=?", (time.time(), pid))

    def persona_rinomina(self, pid, nome):
        nome = self.pulisci_nome(nome)
        if not nome:
            return False
        self._w("UPDATE persone SET nome=? WHERE id=?", (nome, pid))
        self._indicizza(f"p:{pid}", "persona", f"persona {nome}")
        self._cambiato()
        return True

    def persona_elimina(self, pid):
        """Cancella la persona con i suoi fatti e i suoi volti (gli episodi restano, senza il suo nome)."""
        with self.lock:
            for r in self._q("SELECT id FROM fatti WHERE persona_id=?", (pid,)):
                self.con.execute("DELETE FROM ricordi WHERE rif=?", (f"f:{r['id']}",))
            self.con.execute("DELETE FROM fatti WHERE persona_id=?", (pid,))
            self.con.execute("DELETE FROM volti WHERE persona_id=?", (pid,))
            self.con.execute("DELETE FROM ricordi WHERE rif=?", (f"p:{pid}",))
            self.con.execute("UPDATE episodi SET persona_id=NULL WHERE persona_id=?", (pid,))
            self.con.execute("DELETE FROM persone WHERE id=?", (pid,))
            self.con.commit()
        self._cambiato()

    # ---- fatti
    def fatto_aggiungi(self, pid, testo, fonte="detto", importanza=0.6):
        testo = " ".join((testo or "").split())[:300]
        if not testo:
            return None
        norm = _senza_accenti(testo)
        for r in self._q("SELECT id, testo FROM fatti WHERE persona_id IS ?", (pid,)):
            if _senza_accenti(r["testo"]) == norm:                       # gia' saputo: aggiorno solo la data
                self._w("UPDATE fatti SET t=? WHERE id=?", (time.time(), r["id"]))
                return r["id"]
        fid = self._w("INSERT INTO fatti(t, persona_id, testo, fonte, importanza) VALUES (?,?,?,?,?)", (time.time(), pid, testo, fonte, importanza))
        nome = (self.persona(pid) or {}).get("nome", "")
        self._indicizza(f"f:{fid}", "fatto", f"{nome} {testo}")
        self._cambiato()
        return fid

    def fatti(self, pid):
        return [dict(r) for r in self._q("SELECT * FROM fatti WHERE persona_id IS ? ORDER BY t DESC", (pid,))]

    def fatto_elimina(self, fid):
        with self.lock:
            self.con.execute("DELETE FROM fatti WHERE id=?", (fid,))
            self.con.execute("DELETE FROM ricordi WHERE rif=?", (f"f:{fid}",))
            self.con.commit()
        self._cambiato()

    # ---- volti
    @staticmethod
    def _norm(emb):
        e = np.asarray(emb, dtype=np.float32).reshape(-1)
        n = float(np.linalg.norm(e))
        return e / n if n > 0 else e

    def volto_aggiungi(self, pid, emb, qualita=1.0):
        """Salva l'embedding; con MAX_VOLTI pieno toglie quello piu' simile agli altri (si tengono i piu' diversi)."""
        e = self._norm(emb)
        with self.lock:
            righe = self._q("SELECT id, emb FROM volti WHERE persona_id=?", (pid,))
            if len(righe) >= MAX_VOLTI:
                E = np.stack([np.frombuffer(r["emb"], dtype=np.float32) for r in righe] + [e])
                S = E @ E.T
                np.fill_diagonal(S, -1)
                ridondante = int(np.argmax(S.max(axis=1)))
                if ridondante == len(righe):
                    return False                                          # il nuovo e' un doppione di uno che c'e' gia'
                self.con.execute("DELETE FROM volti WHERE id=?", (righe[ridondante]["id"],))
            self.con.execute("INSERT INTO volti(persona_id, t, emb, qualita) VALUES (?,?,?,?)", (pid, time.time(), e.tobytes(), qualita))
            self.con.commit()
        return True

    def riconosci_top(self, emb, n=2):
        """Le n persone piu' simili: [(persona_id, nome, somiglianza)], dalla piu' simile. Coseno SFace: stessa persona ~0.65-0.95 (meno
        se il volto e' sfocato o di profilo), persone diverse ~0.0-0.25."""
        e = self._norm(emb)
        with self.lock:
            righe = self._q("SELECT v.persona_id pid, v.emb emb, p.nome nome FROM volti v JOIN persone p ON p.id=v.persona_id")
        per = {}
        for r in righe:
            s = float(np.frombuffer(r["emb"], dtype=np.float32) @ e)
            if r["pid"] not in per or s > per[r["pid"]][1]:
                per[r["pid"]] = [r["nome"], s]
        return sorted(((pid, v[0], v[1]) for pid, v in per.items()), key=lambda x: -x[2])[:n]

    def riconosci(self, emb):
        """(persona_id, nome, somiglianza) della piu' simile, o (None, None, -1.0) se non conosce nessun volto."""
        top = self.riconosci_top(emb, 1)
        return top[0] if top else (None, None, -1.0)

    # ------------------------------------------------------------------ RAG
    def cerca(self, domanda, k=4, persona_id=None, tipi=None, adesso=None):
        """I ricordi piu' pertinenti: [{rif, tipo, testo, t, punteggio}]. bm25 sul testo + recenza (14 giorni) + importanza."""
        adesso = adesso or time.time()
        radici = [_radice(w) for w in parole_chiave(domanda)]
        trovati = []
        if radici:
            q = " OR ".join(f'"{r}"*' if len(r) >= 4 else f'"{r}"' for r in radici)       # prefisso solo da 4 lettere: "com*" prenderebbe "come"
            try:
                righe = self._q("SELECT rif, tipo, testo, bm25(ricordi) AS r FROM ricordi WHERE ricordi MATCH ? ORDER BY r LIMIT 40", (q,))
            except sqlite3.OperationalError:
                righe = []
            if righe:
                peggiore = max(-r["r"] for r in righe) or 1.0
                for r in righe:
                    if tipi and r["tipo"] not in tipi:
                        continue
                    base = -r["r"] / peggiore
                    t, imp, pid = self._meta(r["rif"])
                    if t is None:
                        continue
                    if persona_id is not None and r["rif"].startswith(("f:", "p:")) and pid != persona_id and r["tipo"] == "fatto":
                        base *= 0.5                                       # fatto di un'altra persona: meno pertinente
                    rec = math.exp(-max(0.0, adesso - t) / 86400 / 14)
                    trovati.append({"rif": r["rif"], "tipo": r["tipo"], "testo": r["testo"], "t": t,
                                    "punteggio": round(0.6 * base + 0.2 * rec + 0.2 * (imp or 0.4), 3)})
        trovati.sort(key=lambda x: -x["punteggio"])
        return trovati[:k]

    def _meta(self, rif):
        tipo, _, n = rif.partition(":")
        if tipo == "e":
            r = self._q("SELECT t, importanza, persona_id FROM episodi WHERE id=?", (int(n),), uno=True)
        elif tipo == "f":
            r = self._q("SELECT t, importanza, persona_id FROM fatti WHERE id=?", (int(n),), uno=True)
        elif tipo == "p":
            r = self._q("SELECT vista t, 0.5 importanza, id persona_id FROM persone WHERE id=?", (int(n),), uno=True)
        else:
            r = None
        return (r["t"], r["importanza"], r["persona_id"]) if r else (None, None, None)

    def _riga_ricordo(self, x):
        tipo, _, n = x["rif"].partition(":")
        if tipo == "e":
            e = self.episodio(int(n))
            return self.descrivi(e) if e else None
        if tipo == "f":
            r = self._q("SELECT testo FROM fatti WHERE id=?", (int(n),), uno=True)
            return f"{quando(x['t'])}: {r['testo']}" if r else None
        if tipo == "p":
            p = self.persona(int(n))
            return f"conosco {p['nome']} (visto {quando(p['vista'])}, {p['n_visite']} visite)" if p else None
        return None

    def contesto(self, frase="", persone=(), max_chars=800, recenti=2, tipi=None):
        """Blocchetto per l'LLM. persone = persona_id presenti ora. Vuoto se non c'e' niente di utile."""
        righe = []
        gia_detti = set()                                         # fatti gia' nella riga PERSONA: non si ripetono come RICORDO
        for pid in persone:
            p = self.persona(pid)
            if not p:
                continue
            f = self.fatti(pid)[:4]
            gia_detti.update(x["id"] for x in f)
            righe.append(f"PERSONA {p['nome']}: vista {p['n_visite']} volte, ultima {quando(p['vista'])}"
                         + ("; " + "; ".join(x["testo"] for x in f) if f else ""))
        presenti = set(persone)
        trovati = self.cerca(frase, k=4, persona_id=next(iter(presenti), None), tipi=tipi) if frase else []
        visti = set()
        for x in trovati:
            if x["rif"].startswith("p:") and int(x["rif"][2:]) in presenti:
                continue
            if x["rif"].startswith("f:") and int(x["rif"][2:]) in gia_detti:
                continue
            r = self._riga_ricordo(x)
            if r and r not in visti:
                visti.add(r)
                righe.append("RICORDO " + r)
        if recenti and not tipi:
            for e in self.recenti(recenti, tipi=("missione", "azione", "animazione", "piano")):
                r = self.descrivi(e, passi=False)
                if r not in visti:
                    visti.add(r)
                    righe.append("RECENTE " + r)
        out, n = [], 0
        for r in righe:
            if n + len(r) + 3 > max_chars:
                break
            out.append(r)
            n += len(r) + 3
        return " | ".join(out)

    # ------------------------------------------------------------------ dal Registro
    def da_registro(self, tipo, dati, rid=None):
        """Chiamata da Registro.log per OGNI voce: tiene solo quelle che sono ricordi. Non solleva mai."""
        try:
            with self.lock:
                self._da_registro(tipo, dati, rid)
                if len(self._rid) > 400:                      # solo i giudizi recenti servono: tolgo i piu' vecchi
                    for k in list(self._rid)[:200]:
                        del self._rid[k]
        except Exception as ex:
            if time.time() - getattr(self, "_err_t", 0) > 60:
                self._err_t = time.time()
                print(f"[memoria] voce {tipo} non registrata ({ex!r})", flush=True)

    def _da_registro(self, tipo, dati, rid):
        if tipo == "missione_inizio":
            if self._miss:
                self.episodio_chiudi(self._miss, "interrotta", "ne e' partita un'altra")
            self._miss = self.episodio_inizia("missione", f"{dati.get('tipo')}: {dati.get('obiettivo')}",
                                              f"missione {dati.get('tipo')}, obiettivo {dati.get('obiettivo')}", rif=rid, importanza=0.6)
        elif tipo == "passo_missione" and self._miss:
            a = dati.get("risposta") or {}
            if isinstance(a, dict):
                self.episodio_passo(self._miss, f"{a.get('modo_pilota', '?')}{' ' + str(a['bersaglio']) if a.get('bersaglio') not in (None, 'nessuno') else ''}"
                                    f" — {a.get('osservazione', '')}")
        elif tipo == "missione_fine" and self._miss:
            motivo = str(dati.get("motivo") or "")
            esito, lezione = esito_missione(motivo)
            self.episodio_chiudi(self._miss, esito, lezione, testo=f"missione {dati.get('tipo')} finita dopo {dati.get('passi')} passi in "
                                                                     f"{dati.get('durata_s')} s: {motivo}")
            self._miss = None
        elif tipo == "corpo":
            a = dati.get("azione") or {}
            if isinstance(a, dict) and any(k in a for k in ("cingolo", "cingoli", "gira", "sequenza", "comportamento", "pose", "verso", "occhi")):
                ok = bool(dati.get("ok"))
                self.episodio_unico("azione", a.get("descr") or dati.get("frase", ""), "ok" if ok else "fallita",
                                    testo=f"a voce: «{dati.get('frase', '')}» → {a.get('descr', '')}",
                                    lezione="" if ok else f"rifiutata: {dati.get('errore', '')}", importanza=0.35 if ok else 0.65, rif=rid)
        elif tipo == "animazione":
            ok = bool(dati.get("ok"))
            self.episodio_unico("animazione", str(dati.get("animazione", "")), "ok" if ok else "fallita",
                                testo=f"animazione {dati.get('animazione')} (frase «{dati.get('frase', '')}»)",
                                lezione="" if ok else str(dati.get("errore", "")), rif=rid)
        elif tipo == "piano_ia":
            g = dati.get("gruppo") or {}
            fasi = [f.get("nome", "") for f in (g.get("fasi") or []) if isinstance(f, dict)]
            self.episodio_unico("piano", str(dati.get("richiesta", "")), "ok", testo=f"piano dell'IA «{g.get('nome', '')}» in {len(fasi)} fasi",
                                passi=fasi, rif=rid, importanza=0.5)
        elif tipo == "decisione" and not dati.get("da_robot"):
            r = dati.get("risposta") or {}
            if isinstance(r, dict) and dati.get("frase"):
                self.episodio_unico("dialogo", dati["frase"], "ok", rif=rid, importanza=0.3,
                                    testo=f"mi ha detto «{dati['frase']}» e ho fatto: {r.get('comportamento', '')} {r.get('emozione', '')}"
                                          + (f" dicendo «{r['parla']}»" if r.get("parla") else ""))
        elif tipo == "evento":
            ev = str(dati.get("evento", ""))
            if ev in ("FORZA", "TEMP_ALTA", "NON_RISPONDE", "COMPORTAMENTO_FALLITO", "WATCHDOG"):
                self.episodio_unico("evento", ev, "ok", testo=f"evento {ev} {dati.get('parte', dati.get('comportamento', ''))}", importanza=0.5)
        elif tipo == "giudizio":
            eid = self._rid.get(dati.get("rif"))
            if eid:
                voto = int(dati.get("voto") or 0)
                corr = str(dati.get("correzione") or "")
                with self.lock:
                    r = self._q("SELECT * FROM episodi WHERE id=?", (eid,), uno=True)
                    if r:
                        lez = (r["lezione"] or "") + (f" | giudizio {'positivo' if voto > 0 else 'negativo'}" + (f": avrebbe dovuto {corr}" if corr else ""))
                        self._w("UPDATE episodi SET importanza=?, lezione=? WHERE id=?", (0.9 if voto < 0 else 0.7, lez.strip(" |"), eid))
                        self._indicizza(f"e:{eid}", r["tipo"], f"{r['tipo']} {r['compito']} {r['testo']} {lez}")

    # ------------------------------------------------------------------ manutenzione
    def pulisci(self, adesso=None):
        """Dimentica i dialoghi vecchi (>60 giorni) e le azioni banali vecchie (>120 giorni); missioni, piani, fatti e persone restano."""
        adesso = adesso or time.time()
        with self.lock:
            vecchi = self._q("SELECT id FROM episodi WHERE (tipo='dialogo' AND t<?) OR (tipo IN ('azione','animazione','evento') AND t<? AND importanza<0.7)",
                             (adesso - 60 * 86400, adesso - 120 * 86400))
            for r in vecchi:
                self.con.execute("DELETE FROM ricordi WHERE rif=?", (f"e:{r['id']}",))
                self.con.execute("DELETE FROM episodi WHERE id=?", (r["id"],))
            self.con.commit()
        return len(vecchi)

    def statistiche(self):
        c = lambda t: self._q(f"SELECT COUNT(*) c FROM {t}", uno=True)["c"]   # noqa: E731
        return {"episodi": c("episodi"), "persone": c("persone"), "fatti": c("fatti"), "volti": c("volti")}

    def episodio_elimina(self, eid):
        with self.lock:
            self.con.execute("DELETE FROM episodi WHERE id=?", (eid,))
            self.con.execute("DELETE FROM ricordi WHERE rif=?", (f"e:{eid}",))
            self.con.commit()
        self._cambiato()

    def chiudi(self):
        try:
            with self.lock:
                if self._miss:
                    self.episodio_chiudi(self._miss, "interrotta", "il programma si e' chiuso")
                self.con.close()
        except Exception:
            pass


def esito_missione(motivo):
    """Dal motivo con cui finisce una missione: (esito, lezione)."""
    m = _senza_accenti(motivo)
    if "raggiunto" in m:
        return "ok", ""
    if "ostacolo" in m:
        return "fallita", "bloccato da un ostacolo davanti"
    if "tempo scaduto" in m or "tempo" in m:
        return "parziale", "tempo scaduto prima di finire"
    if "guasto" in m:
        return "fallita", motivo
    if "nuova missione" in m:
        return "interrotta", "sostituita da un'altra missione"
    return "interrotta", "fermata prima della fine" if m else ""


_ISTANZA = {}
_LOCK = threading.Lock()


def memoria(path=None):
    """La memoria condivisa del programma (una sola, creata alla prima richiesta). Se il disco non c'e', ritorna None e il robot va avanti
    senza; riprova ad aprirla dopo 60 secondi (il disco D: puo' tornare)."""
    with _LOCK:
        if _ISTANZA.get("m") is None and time.time() - _ISTANZA.get("fallita", 0) > 60:
            try:
                _ISTANZA["m"] = Memoria(path)
                _ISTANZA["m"].pulisci()
            except Exception as ex:
                print(f"[memoria] non disponibile ({ex!r}): il robot va avanti senza", flush=True)
                _ISTANZA["m"] = None
                _ISTANZA["fallita"] = time.time()
        return _ISTANZA.get("m")
