#!/usr/bin/env python3
"""Aspetta che il Raspberry sia acceso e raggiungibile (porta SSH 22), fino a --secondi (default 120).
Cosi' si puo' lanciare la scorciatoia WALL-E appena dato corrente al Pi: il boot dura circa un minuto.
Esce con 0 se il Pi risponde, 1 se no."""
import argparse
import socket
import sys
import time
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import PI_IP  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--ip", default=PI_IP)
ap.add_argument("--secondi", type=int, default=120)
a = ap.parse_args()
fine = time.time() + a.secondi
primo = True
while time.time() < fine:
    try:
        socket.create_connection((a.ip, 22), timeout=2).close()
        print("Raspberry raggiungibile." if primo else "Raspberry acceso e raggiungibile.")
        sys.exit(0)
    except OSError:
        if primo:
            print(f"Aspetto il Raspberry ({a.ip}), fino a {a.secondi} s ...")
            primo = False
        time.sleep(2)
print("Il Raspberry non risponde: acceso? sulla stessa rete?")
sys.exit(1)
