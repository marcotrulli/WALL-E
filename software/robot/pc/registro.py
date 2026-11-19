"""Lato PC: REGISTRO dei dati (per la futura memoria RAG e per addestrare il modello ML che sostituira' l'LLM).

Ogni decisione (frase -> piano, passo di missione -> azione), ogni evento importante e ogni tuo giudizio
(pulsanti 👍/👎 + "avrebbe dovuto...") finisce in  D:\\WALL-E\\dati\\AAAA-MM-GG\\eventi.jsonl  (una riga JSON per voce),
con il fotogramma della camera salvato accanto in  foto\\<id>.jpg  quando c'e'.

    reg = Registro()
    rid = reg.log("decisione", {"frase": ..., "contesto": ..., "risposta": ..., "secondi": ...}, jpg=bytes)
    reg.feedback(rid, +1, "")          # oppure -1 e la correzione
Nessun dato lascia il PC.
"""
import itertools
import json
import os
import threading
import time

try:
    from common import cartella_dati
except ImportError:                                  # modulo usato da fuori della cartella robot
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from common import cartella_dati

BASE = os.environ.get("WALLE_DATI", cartella_dati("dati"))


class Registro:
    def __init__(self, base=BASE):
        self.base = base
        self.lock = threading.Lock()
        self.ids = itertools.count(1)
        self.last_id = None
        self.session = time.strftime("%H%M%S")
        self.con_memoria = os.environ.get("WALLE_SENZA_MEMORIA") != "1"      # ogni voce che e' un ricordo finisce anche nella memoria RAG

    def _dir(self):
        d = os.path.join(self.base, time.strftime("%Y-%m-%d"))
        os.makedirs(os.path.join(d, "foto"), exist_ok=True)
        return d

    def log(self, tipo, dati, jpg=None):
        """Scrive la voce. Un disco pieno o non scrivibile NON deve fermare il robot: l'errore si segnala (una volta ogni minuto)."""
        with self.lock:
            rid = f"{time.strftime('%Y%m%d')}-{self.session}-{next(self.ids):05d}"
            if tipo in ("decisione", "passo_missione"):
                self.last_id = rid
            try:
                d = self._dir()
                rec = {"id": rid, "t": time.time(), "ora": time.strftime("%H:%M:%S"), "tipo": tipo, **dati}
                if jpg:
                    rel = os.path.join("foto", rid + ".jpg")
                    with open(os.path.join(d, rel), "wb") as f:
                        f.write(jpg)
                    rec["foto"] = rel
                with open(os.path.join(d, "eventi.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            except (OSError, ValueError) as ex:
                if time.time() - getattr(self, "_ultimo_errore", 0) > 60:
                    self._ultimo_errore = time.time()
                    print(f"[registro] scrittura non riuscita ({ex}): dato perso, il robot continua", flush=True)
            if self.con_memoria:
                try:
                    from pc.memoria import memoria
                    m = memoria()
                    if m is not None:
                        m.da_registro(tipo, dati, rid)
                except Exception:
                    pass
            return rid

    def feedback(self, rid, voto, correzione=""):
        return self.log("giudizio", {"rif": rid, "voto": voto, "correzione": correzione})

    def conta_oggi(self):
        p = os.path.join(self._dir(), "eventi.jsonl")
        if not os.path.exists(p):
            return 0
        with open(p, encoding="utf-8") as f:
            return sum(1 for _ in f)
