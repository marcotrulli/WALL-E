"""Test veloce del protocollo a righe e del WebSocket:  python test_proto.py"""
import threading
import time

import walle_proto as P
import ws


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg)
    assert cond, msg


# righe
line = P.cmd("MOVE", 42, ID="smart_servo_3", POS=45, VEL=50)
check(line.startswith("CMD:MOVE,Q:42,ID:smart_servo_3,POS:45,VEL:50*"), f"codifica MOVE -> {line}")
d = P.decode(line)
check(d.kind == "CMD" and d.head == "MOVE" and d.num("POS") == 45 and d.get("ID") == "smart_servo_3", "decodifica MOVE")

g = P.cmd("MOVEG", 43, ("smart_servo_3", 45), ("smart_servo_4", -10), ("servo_2", 30), TIME=800)
dg = P.decode(g)
check(dg.num("smart_servo_4") == -10 and dg.num("TIME") == 800, f"MOVEG con negativi -> {g}")

t = P.status("smart_servo_3", POS=43, VEL=58, V=11.93, I=2.1, TEMP=40, TORQUE=10, STATUS="OK")
check(P.decode(t).num("V") == 11.93 and P.decode(t).kind == "ID", f"telemetria -> {t}")

e = P.err(44, "ID_SCONOSCIUTO")
de = P.decode(e)
check(de.kind == "ERR" and de.head == "44" and de.extra()[0][0] == "ID_SCONOSCIUTO", f"ERR con motivo -> {e}")

for bad, why in [(line[:-1] + ("0" if line[-1] != "0" else "1"), "checksum sbagliato"),
                 (line.replace("smart_servo_3", "smart_servo_8"), "ID cambiato senza ricalcolo"),
                 ("CMD:MOVE,Q:1", "senza checksum"),
                 ("XYZ:1*" + P.checksum("XYZ:1"), "tipo sconosciuto")]:
    try:
        P.decode(bad)
        check(False, f"scarta riga rovinata ({why})")
    except P.ProtoError as ex:
        check(True, f"scarta riga rovinata ({why}): {ex}")

# websocket
got = []


def handler(conn):
    while True:
        m = conn.recv()
        if m is None:
            return
        conn.send("eco:" + m)


stop = threading.Event()
threading.Thread(target=ws.serve, args=("127.0.0.1", 18765, handler, stop), daemon=True).start()
time.sleep(0.3)
c = ws.connect("ws://127.0.0.1:18765/")
c.send("ciao àèì " + "x" * 70000)
r = c.recv()
check(r is not None and r.startswith("eco:ciao àèì") and len(r) == 4 + 9 + 70000, "WebSocket eco (utf-8, messaggio lungo)")
c.close()
stop.set()
print("\nTutto ok.")
