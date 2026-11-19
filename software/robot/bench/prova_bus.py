"""Prova del bus del Pi: un ricevente che non legge piu' NON deve bloccare chi pubblica ne' gli altri riceventi.
    python bench/prova_bus.py"""
import json
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pi.bus import Broker, BusClient  # noqa: E402

PORT = 47911
br = Broker(PORT, log=lambda *a: None)
threading.Thread(target=br.serve_forever, daemon=True).start()
time.sleep(0.3)

# ricevente "bloccato": si iscrive a tutto e non legge mai (buffer piccolo per riempirlo presto)
morto = socket.socket()
morto.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
morto.connect(("127.0.0.1", PORT))
morto.sendall((json.dumps({"op": "hello", "nome": "bloccato", "sub": ["*"]}) + "\n").encode())

ricevuti = []
vivo = BusClient("loco", ["loco.*"], PORT, handler=lambda t, d, da: ricevuti.append(d.get("n")), heartbeat=False)
pub = BusClient("intera", [], PORT, heartbeat=False)
time.sleep(0.3)

t0 = time.time()
blob = "x" * 2000
for i in range(3000):
    pub.pub("loco.cmd", {"n": i, "pad": blob})
pub.pub("loco.stop", {"n": "STOP"})
durata = time.time() - t0
time.sleep(1.5)
ko = 0
for nome, ok in (("chi pubblica non resta bloccato (%.2f s per 3000 messaggi da 2 KB)" % durata, durata < 5),
                 ("il ricevente vivo li riceve tutti, in ordine", ricevuti[:3000] == list(range(3000))),
                 ("lo STOP arriva al ricevente vivo", "STOP" in ricevuti)):
    ko += not ok
    print(("OK  " if ok else "ERR ") + nome)
print("TUTTO OK" if not ko else f"{ko} ERRORI")
sys.exit(1 if ko else 0)
