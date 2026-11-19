#!/usr/bin/env python3
"""Prova del firmware della scheda stampante parlando il protocollo vero (stesse librerie del Pi: walle_proto, link).

  python prova_scheda.py serial:///dev/ttyUSB0?baud=115200          (sul Pi, con i programmi del robot FERMI)
  python prova_scheda.py serial://COM12?baud=115200 --movimento      (scheda collegata al PC)

Senza --movimento NON gira nessun motore (prove solo di protocollo e di sicurezza).
Con --movimento: i motori devono essere LIBERI (senza carico) e le braccia/cingoli lontani da ostacoli.
ATTENZIONE: aprire la seriale RESETTA la scheda (DTR): lo script aspetta il riavvio.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import walle_proto as P  # noqa: E402
from link import open_link  # noqa: E402

risultati = []


def verifica(nome, ok, dettaglio=""):
    risultati.append(ok)
    print(("OK   " if ok else "FALLITO ") + nome + (f"  [{dettaglio}]" if dettaglio and not ok else ""))


class Scheda:
    def __init__(self, url):
        self.link = open_link(url)
        self.q = int(time.time()) % 1_000_000 + 1000
        self.righe = []
        self.t_apertura = time.monotonic()
        self.ha_parlato = False        # finche' la scheda non parla NON si scrive: in avvio il bootloader si blocca con qualunque byte

    def leggi(self, durata, hb=True):
        """Raccoglie le righe valide per 'durata' secondi. Come il Pi vero manda un HB ogni 0,5 s (hb=False: sta zitto)."""
        fine, out, ultimo_hb = time.monotonic() + durata, [], 0.0
        while time.monotonic() < fine:
            if hb and (self.ha_parlato or time.monotonic() - self.t_apertura > 4.0) and time.monotonic() - ultimo_hb >= 0.5:
                ultimo_hb = time.monotonic()
                self.link.write_line(P.hb(int(ultimo_hb) % 1000))
            raw = self.link.read_line(timeout=0.1)
            if not raw:
                continue
            if raw.strip("\x00 \r\n"):
                self.ha_parlato = True       # (il byte nullo isolato all'inizio e' il rumore del reset, non una riga)
            try:
                out.append(P.decode(raw))
            except P.ProtoError as ex:
                out.append(f"RIGA ROVINATA ({ex}): {raw}")
        self.righe += out
        return out

    def manda(self, nome, *extra, **kw):
        self.q += 1
        self.link.write_line(P.cmd(nome, self.q, *extra, **kw))
        return self.q

    def risposta(self, q, durata=1.0):
        for r in self.leggi(durata):
            if not isinstance(r, str) and r.kind in ("ACK", "ERR") and r.head == str(q):
                return r
        return None


def trova(righe, kind, head=None):
    return [r for r in righe if not isinstance(r, str) and r.kind == kind and (head is None or r.head == head)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--movimento", action="store_true", help="prova anche i motori (liberi, senza carico)")
    a = ap.parse_args()

    s = Scheda(a.url)
    print("attendo il riavvio della scheda (3,5 s)...")
    righe = s.leggi(3.5)
    brutte = [r for r in righe if isinstance(r, str) and not r.startswith("RIGA ROVINATA (manca il checksum): \x00")]
    verifica("la scheda parla il formato giusto (nessuna riga rovinata in uscita)", not brutte, brutte[:1])
    verifica("annuncia EVT:AVVIO con la versione", any(r.get("VER") for r in trova(righe, "EVT", "AVVIO")), righe[:3])
    verifica("manda HB periodici (almeno 3 in 3 s)", len(trova(righe, "HB")) >= 3, len(trova(righe, "HB")))

    # --- protocollo
    q = s.manda("PING_INESISTENTE")
    r = s.risposta(q)
    verifica("comando sconosciuto -> ERR CMD_SCONOSCIUTO", r is not None and r.kind == "ERR" and ("CMD_SCONOSCIUTO", None) in r.extra(), r)

    s.link.write_line("CMD:STOP,Q:5*00")              # checksum sbagliato
    verifica("riga col checksum sbagliato scartata (nessuna risposta)", not [x for x in s.leggi(0.7) if not isinstance(x, str) and x.kind in ("ACK", "ERR") and x.head == "5"])

    q = s.manda("STOP")
    r1 = s.risposta(q)
    s.link.write_line(P.cmd("STOP", q))              # stesso Q ripetuto
    r2 = s.risposta(q)
    verifica("STOP confermato con ACK", r1 is not None and r1.kind == "ACK", r1)
    verifica("Q ripetuto: riconfermato, non rieseguito", r2 is not None and r2.kind == "ACK", r2)

    q = s.manda("MOVE", ID="braccio_stepper_sinistro", POS=40, VEL=50)
    r = s.risposta(q)
    verifica("MOVE prima di HOME -> ERR NON_AZZERATO", r is not None and r.kind == "ERR" and ("NON_AZZERATO", None) in r.extra(), r)

    q = s.manda("RUN", ID="cingolo_inesistente", DIR="AVANTI", VEL=10)
    r = s.risposta(q)
    verifica("RUN su un ID sconosciuto -> ERR ID_SCONOSCIUTO", r is not None and r.kind == "ERR", r)

    q = s.manda("TURN", DIR="SU", DEG=20, VEL=50)
    r = s.risposta(q)
    verifica("TURN malformato -> ERR TURN_MALFORMATO", r is not None and r.kind == "ERR" and ("TURN_MALFORMATO", None) in r.extra(), r)

    # --- watchdog: il Pi tace
    s.manda("STOP")
    s.leggi(0.5)
    print("sto zitto 2 s: la scheda deve fare STOP da sola (EVT:WATCHDOG)...")
    verifica("watchdog: dopo il silenzio arriva EVT:WATCHDOG", bool(trova(s.leggi(2.5, hb=False), "EVT", "WATCHDOG")))

    # --- movimento vero (solo con --movimento)
    if a.movimento:
        for cing in ("cingolo_sinistro", "cingolo_destro"):
            print(f"\n{cing}: VEL 15 per ~0.8 s (deve girare piano e fermarsi da solo)")
            fine, visti = time.monotonic() + 0.8, []
            while time.monotonic() < fine:
                q = s.manda("RUN", ID=cing, DIR="AVANTI", VEL=15)
                visti += s.leggi(0.2)
            visti += s.leggi(1.5)
            stati = [r.get("STATUS") for r in trova(visti, "ID", cing)]
            verifica(f"{cing}: STATUS AVANTI poi FERMO (non rinnovato = si ferma da solo)", stati[:1] == ["AVANTI"] and stati[-1:] == ["FERMO"], stati)
        print("\ncurva TURN DX 30 gradi a VEL 20")
        q = s.manda("TURN", DIR="DX", DEG=30, VEL=20)
        righe = s.leggi(6.0)
        verifica("TURN termina con EVT:FINITO", any(r.get("Q") == str(q) for r in trova(righe, "EVT", "FINITO")))
        q = s.manda("STOP")
        s.leggi(0.5)

    print(f"\n{sum(risultati)}/{len(risultati)} prove superate")
    sys.exit(0 if all(risultati) else 1)


if __name__ == "__main__":
    main()
