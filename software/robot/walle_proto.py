"""WALL-E - libreria comune del protocollo (usata da PC, Raspberry, ESP32 simulato e scheda simulata).

Righe di testo  (Pi <-> ESP32, Pi <-> scheda stampante), vedi comunicazioni software\\readme_comunicazioni.txt:

    CMD:MOVE,Q:42,ID:smart_servo_3,POS:45,VEL:50*5A
    \\_____________________________________/ \\_/
                    corpo                   checksum

  - una riga per messaggio, terminata da \\n
  - coppie CHIAVE:VALORE separate da virgole, poi '*' e il checksum
  - checksum = somma dei byte ASCII del corpo (tutto cio' che sta prima di '*'), modulo 256,
    scritto con 2 cifre esadecimali MAIUSCOLE
  - il TIPO della riga e' la prima chiave: CMD, ACK, ERR, EVT, HB, ID (= telemetria / stato di un motore)
  - numeri: interi o decimali col punto, anche negativi (es. POS:-10, V:11.93)
  - caratteri ammessi nel corpo: lettere, cifre, _ . - : ,

Messaggi JSON (PC <-> Pi): busta comune {v, t, ts, id} con t = cmd | ack | tel | evt | hb | hello.
"""
import itertools
import json
import re
import time

PROTO_VERSION = 1
LINE_TYPES = ("CMD", "ACK", "ERR", "EVT", "HB", "ID")
_BODY_OK = re.compile(r"^[A-Za-z0-9_.:,\-]+$")


# ------------------------------------------------------------------ checksum
def checksum(body):
    """Somma dei byte ASCII del corpo, modulo 256, come 2 cifre esadecimali maiuscole."""
    return "%02X" % (sum(body.encode("ascii")) & 0xFF)


def fmt_value(v):
    """Numeri senza unita': 45, -10, 11.93. Stringhe cosi' come sono (senza virgole o due punti)."""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e9:
            return str(int(v))
        return ("%.2f" % v).rstrip("0").rstrip(".")
    s = str(v)
    if any(c in s for c in ",:*\n\r"):
        raise ValueError(f"valore non ammesso in una riga: {s!r}")
    return s


# ------------------------------------------------------------------ righe
class Line:
    """Una riga del protocollo gia' decodificata.

    kind  : tipo (CMD, ACK, ERR, EVT, HB, ID)
    head  : valore della prima chiave (per CMD il comando, per EVT l'evento, per ACK/ERR il Q, per ID il motore)
    pairs : lista ordinata di (chiave, valore-stringa)
    """

    __slots__ = ("kind", "head", "pairs", "raw")

    def __init__(self, pairs, raw=""):
        self.pairs = pairs
        self.kind = pairs[0][0]
        self.head = pairs[0][1]
        self.raw = raw

    def get(self, key, default=None):
        for k, v in self.pairs:
            if k == key:
                return v
        return default

    def num(self, key, default=None):
        v = self.get(key)
        if v is None:
            return default
        try:
            f = float(v)
        except ValueError:
            return default
        return int(f) if f == int(f) else f

    def extra(self):
        """Coppie dopo la prima (per ERR: il motivo e' la seconda 'chiave' senza valore)."""
        return self.pairs[1:]

    def as_dict(self):
        return {k: v for k, v in self.pairs}

    def __repr__(self):
        return f"Line({self.raw or encode(self.pairs)!r})"


class ProtoError(ValueError):
    """Riga non valida: viene SCARTATA (non eseguita, non confermata)."""


def encode(pairs):
    """[('CMD','MOVE'),('Q',42),...] -> 'CMD:MOVE,Q:42,...*CS' (senza a capo)."""
    parts = []
    for k, v in pairs:
        k = str(k)
        if v is None:                         # chiave senza valore (es. ERR:44,ID_SCONOSCIUTO)
            parts.append(k)
        else:
            parts.append(f"{k}:{fmt_value(v)}")
    body = ",".join(parts)
    if not _BODY_OK.match(body):
        raise ValueError(f"caratteri non ammessi: {body!r}")
    return f"{body}*{checksum(body)}"


def decode(raw):
    """'CMD:MOVE,...*5A' -> Line. Solleva ProtoError se la riga e' rovinata (checksum, formato, tipo)."""
    s = raw.strip()
    if "*" not in s:
        raise ProtoError("manca il checksum")
    body, _, cs = s.rpartition("*")
    if len(cs) != 2 or any(c not in "0123456789ABCDEF" for c in cs):
        raise ProtoError("checksum malformato")
    if not body or not _BODY_OK.match(body):
        raise ProtoError("caratteri non ammessi")
    if checksum(body) != cs:
        raise ProtoError("checksum sbagliato")
    pairs = []
    for i, part in enumerate(body.split(",")):
        if not part:
            raise ProtoError("coppia vuota")
        if ":" in part:
            k, _, v = part.partition(":")
            if not k or ":" in v:
                raise ProtoError(f"coppia malformata: {part}")
            pairs.append((k, v))
        elif i > 0:
            pairs.append((part, None))        # motivo di ERR
        else:
            raise ProtoError("la prima coppia deve avere un valore")
    if pairs[0][0] not in LINE_TYPES:
        raise ProtoError(f"tipo sconosciuto: {pairs[0][0]}")
    return Line(pairs, raw=s)


# ---- costruttori comodi
def cmd(name, q, *extra, **kw):
    """cmd('MOVE', 42, ID='smart_servo_3', POS=45, VEL=50)  ->  riga.
    Le coppie in 'extra' (tuple) vanno dopo Q nell'ordine dato (serve per MOVEG: ('smart_servo_3', 45))."""
    pairs = [("CMD", name), ("Q", q)]
    pairs += list(extra)
    pairs += list(kw.items())
    return encode(pairs)


def ack(q):
    return encode([("ACK", q)])


def err(q, reason):
    return encode([("ERR", q), (reason, None)])


def evt(name, **kw):
    return encode([("EVT", name)] + list(kw.items()))


def hb(n):
    return encode([("HB", n)])


def status(motor_id, **kw):
    return encode([("ID", motor_id)] + list(kw.items()))


# ------------------------------------------------------------------ JSON PC <-> Pi
_ids = itertools.count(1)


def now_ms():
    return int(time.time() * 1000)


def envelope(t, **fields):
    """Busta comune dei messaggi JSON: {v, t, ts, id, ...}."""
    d = {"v": PROTO_VERSION, "t": t, "ts": now_ms(), "id": next(_ids)}
    d.update(fields)
    return d


def jdump(d):
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))


def _no_costanti(c):
    raise ValueError(f"valore non ammesso nel JSON: {c}")      # NaN, Infinity: un 'clamp' con NaN porterebbe un motore al massimo


def jload(s):
    d = json.loads(s, parse_constant=_no_costanti)
    if not isinstance(d, dict) or d.get("v") != PROTO_VERSION or d.get("t") not in ("cmd", "ack", "tel", "evt", "hb", "hello"):
        raise ProtoError("busta JSON non valida")
    return d
